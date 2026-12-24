"""Scoring, bracket maths, the full sampler → seeding → bracket flow, prompts, and the Access gate."""
import os
import pathlib
import tempfile
import time
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

tmp = tempfile.mkdtemp()
os.environ["KEEN_DATA"] = tmp
os.environ["KEEN_AUTH"] = "access"
os.environ["KEEN_ACCESS_AUD"] = "test-aud"
os.environ["KEEN_ACCESS_TEAM"] = "example"
os.environ["KEEN_PUBLIC_HOST"] = "keen.example.test"
os.environ["KEEN_OWNERS"] = ""

from app import auth, bracket, config, db, scoring, tournament  # noqa: E402

config.DATA_DIR = pathlib.Path(tmp); config.DB_PATH = config.DATA_DIR / "t.db"
config.AUTH_MODE = "access"; config.ACCESS_AUD = "test-aud"; config.ACCESS_TEAM = "example"; config.OWNERS = []
ISS = "https://example.cloudflareaccess.com"

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(autouse=True)
def jwks(monkeypatch):
    # every test in this file runs behind the Cloudflare Access gate, whatever another test file last set
    monkeypatch.setattr(config, "DATA_DIR", pathlib.Path(tmp)); monkeypatch.setattr(config, "DB_PATH", pathlib.Path(tmp) / "t.db")
    monkeypatch.setattr(config, "AUTH_MODE", "access")
    jwk = jwt.PyJWK.from_dict({**jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True), "kid": "k1", "alg": "RS256", "use": "sig"})
    monkeypatch.setattr(auth, "_JWKS", {"keys": [jwk._jwk_data], "fetched": time.time(), "failed": 0.0, "fetching": False})
    monkeypatch.setattr(config, "OWNERS", [])


def token(email="owner@example.com", aud="test-aud", exp=None, iss=ISS, **extra):
    claims = {"aud": aud, "iat": int(time.time()), "exp": exp or int(time.time()) + 600, **({"email": email} if email else {}), **({"iss": iss} if iss else {}), **extra}
    return jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": "k1"})


@pytest.fixture
def conn():
    for f in config.DATA_DIR.glob("t.db*"):
        f.unlink()
    import app.db as dbm
    dbm._local.__dict__.clear()
    c = db.connect(); db.migrate(c); db.seed_blades(c); db.set_setting(c, "mode", "sampler")
    return c


# --- scoring ------------------------------------------------------------------------------------
def test_shave_score_matches_spec():
    s = {"sharpness": 5, "smoothness": 5, "closeness": 5, "passes": 1, "nicks": 0, "irritation": 0}
    assert scoring.shave_score(s) == {"score": 100.0, "provisional": False}
    s = {"sharpness": 3, "smoothness": 4, "closeness": 4, "passes": 2, "nicks": 1, "irritation": 1}
    # 0.3*0.75 + 0.3*0.75 + 0.2*0.75 + 0.1*0.5 + 0.1*0.5 = 0.70 → 70 - 5
    assert scoring.shave_score(s) == {"score": 65.0, "provisional": False}
    s["irritation"] = None  # drop comfort, renormalise: (0.3*0.75+0.2*0.75+0.1*0.5+0.1*0.5)/0.7 = 0.6786 → 67.9 - 5
    assert scoring.shave_score(s) == {"score": 62.9, "provisional": True}
    s["nicks"] = 9  # penalty capped at 20
    assert scoring.shave_score(s)["score"] == 47.9
    assert scoring.shave_score({"sharpness": None}) is None


def test_irritates_needs_two_samples():
    one = [{"sharpness": 5, "smoothness": 5, "closeness": 5, "passes": 1, "nicks": 0, "irritation": 4}]
    st = scoring.blade_stats(one)
    assert st["irritates"] is False and st["watch"] is True
    st = scoring.blade_stats(one * 2)
    assert st["irritates"] is True and st["avg_irritation"] == 4


# --- bracket maths -------------------------------------------------------------------------------
def test_seed_order_and_regions():
    assert bracket.seed_order(16) == [1, 16, 8, 9, 4, 13, 5, 12, 2, 15, 7, 10, 3, 14, 6, 11]
    fr = bracket.first_round(list(range(101, 130)), 32)  # 29 entrants → 3 byes
    assert len(fr) == 16 and sum(1 for a, b in fr if b is None) == 3
    assert fr[0] == (101, None)  # seed 1 vs seed 32 (bye)
    assert [bracket.region_of(1, s, 16) for s in range(8)] == [0, 0, 1, 1, 2, 2, 3, 3]
    assert bracket.region_of(3, 0, 16) is None and bracket.region_of(2, 3, 16) == 3
    assert bracket.round_name(4, 16) == "Final" and bracket.round_name(1, 16) == "Round of 16" and bracket.round_name(1, 32) == "Round of 32"


# --- flow ------------------------------------------------------------------------------------------
def log(c, bid, when=None, **r):
    ph, mid, side = tournament.attach_shave(c, bid)
    vals = {"sharpness": 4, "smoothness": 4, "closeness": 4, "passes": 2, "nicks": 0, **r}
    sid = c.execute("INSERT INTO shaves (blade_id, shaved_at, sharpness, smoothness, closeness, passes, nicks, phase, matchup_id, side) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)", (bid, when or db.now_iso(), vals["sharpness"], vals["smoothness"], vals["closeness"],
                                                   vals["passes"], vals["nicks"], ph, mid, side)).lastrowid
    tournament.link_shave(c, sid, mid, side)
    return sid, ph


def test_sampler_to_bracket_flow(conn):
    c = conn
    assert tournament.phase(c) == "sampler"
    order = tournament.sampler_order(c)
    assert len(order) == 29 and len(set(order)) == 29
    brands = [c.execute("SELECT brand FROM blades WHERE id = ?", (b,)).fetchone()[0] for b in order]
    assert all(not (brands[i] == brands[i + 1] == brands[i + 2]) for i in range(27)), "three of a brand in a row"
    # shave through the sampler; every shave is phase sampler and the next blade is always untried
    for i, bid in enumerate(order):
        st = tournament.state(c)
        assert st["today"]["blade"]["id"] == bid and st["today"]["kind"] == "sampler"
        sid, ph = log(c, bid, closeness=(i % 5) + 1)
        assert ph == "sampler"
        # slot it in at the suggested spot
        pos = tournament.suggested_position(c, bid)
        seeding = tournament.seeding_list(c); seeding.insert(pos, bid); tournament.set_seeding(c, seeding)
    assert tournament.phase(c) == "seeded"
    assert tournament.state(c)["today"]["kind"] == "seeded"
    # seeding sorted by score descending (closeness drives it here)
    scores = [tournament.scoring.blade_stats(tournament.shaves_by_blade(c)[b])["score"] for b in tournament.seeding_list(c)]
    assert scores == sorted(scores, reverse=True)
    # sweet sixteen
    t = tournament.create_tournament(c, 16)
    assert t["size"] == 16 and len(t["seeds"]) == 16 and len(t["matchups"]) == 15 and t["current_matchup_id"]
    r1 = [m for m in t["matchups"] if m["round"] == 1]
    assert all(m["a_blade_id"] and m["b_blade_id"] for m in r1)
    seeds = t["seeds"]
    assert {seeds[r1[0]["a_blade_id"]], seeds[r1[0]["b_blade_id"]]} == {1, 16}
    assert tournament.phase(c) == "bracket"
    # a second bracket can't start
    with pytest.raises(ValueError):
        tournament.create_tournament(c, 16)
    # play it out: shave a, shave b, decide higher seed, until a champion
    rounds_played = 0
    while tournament.phase(c) == "bracket":
        st = tournament.state(c)
        m = tournament.current_matchup(c)
        assert st["today"]["kind"] == "bracket" and st["today"]["blade"]["id"] == m["a_blade_id"] and st["today"]["side"] == "a"
        sid, ph = log(c, m["a_blade_id"]); assert ph == "bracket"
        st = tournament.state(c)
        assert st["today"]["blade"]["id"] == m["b_blade_id"] and st["today"]["side"] == "b" and st["decision"] is None
        log(c, m["b_blade_id"])
        st = tournament.state(c)
        assert st["today"]["kind"] == "decision" and st["decision"]["ready"] and not st["decision"]["prompt"]  # skin check first
        later = datetime.now(timezone.utc) + timedelta(hours=13)
        assert tournament.state(c, later)["decision"]["prompt"]
        m = c.execute("SELECT * FROM matchups WHERE id = ?", (m["id"],)).fetchone()
        assert m["a_shave_id"] and m["b_shave_id"]
        winner = m["a_blade_id"] if seeds[m["a_blade_id"]] < seeds[m["b_blade_id"]] else m["b_blade_id"]
        tournament.decide(c, m["id"], winner)
        rounds_played += 1
    assert rounds_played == 15
    t = tournament.tournament_view(c)
    assert t["completed_at"] and seeds[t["champion_blade_id"]] == 1
    assert tournament.state(c)["today"]["kind"] == "done"
    # the champion used 1 (sampler) + 4 (rounds) = 5 blades: a 5-pack can finish
    champ = t["champion_blade_id"]
    assert c.execute("SELECT COUNT(*) FROM shaves WHERE blade_id = ?", (champ,)).fetchone()[0] == 5
    # a free shave after the tournament isn't linked anywhere
    assert log(c, champ)[1] == "free"


def test_full_32_with_byes_and_undo(conn):
    c = conn
    for bid in tournament.sampler_order(c):
        log(c, bid)
    tournament.set_seeding(c, tournament.sampler_order(c))
    t = tournament.create_tournament(c, 32)
    byes = [m for m in t["matchups"] if m["note"] == "bye"]
    assert len(byes) == 3 and all(m["winner_blade_id"] for m in byes)
    assert {t["seeds"][m["winner_blade_id"]] for m in byes} == {1, 2, 3}
    # round 2 already has the bye winners placed
    r2 = {m["slot"]: m for m in t["matchups"] if m["round"] == 2}
    assert r2[0]["a_blade_id"] == byes[0]["winner_blade_id"]
    m = tournament.current_matchup(c)
    assert m["round"] == 1 and m["note"] == ""
    tournament.decide(c, m["id"], m["b_blade_id"])
    nxt = c.execute("SELECT * FROM matchups WHERE tournament_id = ? AND round = 2 AND slot = ?", (t["id"], m["slot"] // 2)).fetchone()
    assert m["b_blade_id"] in (nxt["a_blade_id"], nxt["b_blade_id"])
    tournament.undo(c, m["id"])
    nxt = c.execute("SELECT * FROM matchups WHERE id = ?", (nxt["id"],)).fetchone()
    assert m["b_blade_id"] not in (nxt["a_blade_id"], nxt["b_blade_id"])
    assert tournament.current_matchup(c)["id"] == m["id"]
    # inventory warning: an entrant with nothing left is flagged
    c.execute("UPDATE blades SET blades_owned = 1 WHERE id = ?", (m["a_blade_id"],))
    st = tournament.state(c)
    assert st["today"]["short"] and st["decision"] and not st["decision"]["ready"]
    tournament.abandon(c)
    assert tournament.phase(c) == "seeded" and c.execute("SELECT COUNT(*) FROM shaves WHERE matchup_id IS NOT NULL").fetchone()[0] == 0


def test_direct_mode(conn):
    c = conn
    db.set_setting(c, "mode", "direct")
    assert tournament.phase(c) == "seeded" and len(tournament.unslotted(c)) == 29
    order = tournament.preset_seeding(c)
    assert len(order) == 29 and tournament.unslotted(c) == []
    t = tournament.create_tournament(c, 32)
    assert len(t["seeds"]) == 29 and sum(1 for m in t["matchups"] if m["note"] == "bye") == 3
    m = tournament.current_matchup(c)
    assert log(c, m["a_blade_id"])[1] == "bracket"           # no sampler phase: shaves go straight into the bracket
    st = tournament.state(c)
    assert st["mode"] == "direct" and st["slot_prompts"] == [] and st["today"]["side"] == "b"
    # a champion from seed 4+ plays 5 rounds with 5 blades: never short
    assert all(x["remaining"] >= 4 for x in (st["decision"] or {"a": {"remaining": 9}})["a"] and [st["today"]["blade"]])


def test_irritation_prompt_timing(conn):
    c = conn
    bid = tournament.sampler_order(c)[0]
    now = datetime.now(timezone.utc)
    log(c, bid, when=(now - timedelta(hours=2)).isoformat().replace("+00:00", "Z"))
    st = tournament.state(c, now)
    assert st["pending_irritation"] == 1 and st["irritation_prompts"] == []  # too soon
    later = now + timedelta(hours=11)
    assert len(tournament.state(c, later)["irritation_prompts"]) == 1
    sid = c.execute("SELECT id FROM shaves").fetchone()[0]
    c.execute("UPDATE shaves SET irritation_dismissed_at = ? WHERE id = ?", (later.isoformat().replace("+00:00", "Z"), sid))
    assert tournament.state(c, later + timedelta(hours=1))["irritation_prompts"] == []  # dismissed: quiet for a while
    assert len(tournament.state(c, later + timedelta(hours=7))["irritation_prompts"]) == 1  # then back
    assert tournament.state(c, later)["pending_irritation"] == 1  # the badge never hides it


# --- API & gate ------------------------------------------------------------------------------------
@pytest.fixture
def client(conn):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app, base_url="http://keen.example.test") as cl:
        yield cl


def test_gate_and_owner_claim(client):
    assert client.get("/healthz").status_code == 200
    assert client.get("/api/state").status_code == 401
    assert client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": token(aud="other")}).status_code == 401
    assert client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": token(exp=int(time.time()) - 120)}).status_code == 401
    assert client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": "garbage"}).status_code == 401
    assert client.get("/healthz", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": token(iss="https://evil.cloudflareaccess.com")}).status_code == 401
    noexp = jwt.encode({"aud": "test-aud", "iat": int(time.time()), "email": "x@example.com", "iss": ISS}, KEY, algorithm="RS256", headers={"kid": "k1"})
    assert client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": noexp}).status_code == 401
    # a service token can't claim the app
    svc = token(email=None, common_name="abc123.access")
    assert client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": svc}).status_code == 403
    h = {"Cf-Access-Jwt-Assertion": token()}
    assert client.get("/api/state", headers=h).status_code == 200  # first login claims
    # cross-site writes are refused even with a valid identity; same-origin and header-less (curl) ones pass
    assert client.post("/api/tournament", headers={**h, "Sec-Fetch-Site": "same-site", "Origin": "https://other.example.test"}).status_code == 403
    assert client.post("/api/tournament", headers={**h, "Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/shaves/1/dismiss", headers={**h, "Sec-Fetch-Site": "same-origin", "Origin": "https://keen.example.test"}).status_code == 404
    assert client.post("/api/shaves/1/dismiss", headers=h).status_code == 404
    assert client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": token(email="other@example.com")}).status_code == 403
    assert db.get_setting(db.conn(), "owners") == ["owner@example.com"]
    # the owner can add a second login; /api/me shows it
    assert client.put("/api/settings", json={"owners": ["Other@Example.com"]}, headers=h).status_code == 200
    me = client.get("/api/me", headers=h).json()
    assert me["owners"] == ["other@example.com", "owner@example.com"] and me["auth"] == "access" and me["identity"] == "owner@example.com"
    assert client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": token(email="other@example.com")}).status_code == 200
    assert client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": token(email="third@example.com")}).status_code == 403
    client.cookies.set("CF_Authorization", token())
    assert client.get("/api/state").status_code == 200


def test_an_address_in_keen_owners_closes_the_list(client, monkeypatch):
    """With an e-mail address in KEEN_OWNERS nobody else can claim the app, however many get past Cloudflare."""
    monkeypatch.setattr(config, "OWNERS", ["owner@example.com", "abc123.access"])
    as_ = lambda **kw: {"Cf-Access-Jwt-Assertion": token(**kw)}
    assert client.get("/api/state", headers=as_()).status_code == 200
    assert client.get("/api/state", headers=as_(email="mallory@example.com")).status_code == 403
    assert client.get("/api/state", headers=as_(email=None, common_name="abc123.access")).status_code == 200
    assert db.get_setting(db.conn(), "owners", []) == []                    # nothing was claimed
    assert client.get("/api/state", headers=as_(email="mallory@example.com")).status_code == 403
    # only machine ids in KEEN_OWNERS: a person still has to be able to claim the app, once
    monkeypatch.setattr(config, "OWNERS", ["abc123.access"])
    assert client.get("/api/state", headers=as_(email="first@example.com")).status_code == 200
    assert client.get("/api/state", headers=as_(email="mallory@example.com")).status_code == 403
    assert db.get_setting(db.conn(), "owners", []) == ["first@example.com"]


def test_a_slow_key_download_holds_nobody_up(client, monkeypatch):
    """A token with an unknown key id forces one refresh; requests with a good token must not wait for it."""
    import threading
    started, release = threading.Event(), threading.Event()

    class Slow:
        def json(self):
            return {"keys": auth._JWKS["keys"]}

    def get(*a, **kw):
        started.set(); release.wait(5)
        return Slow()
    monkeypatch.setattr(auth.httpx, "get", get); monkeypatch.setattr(auth, "_FORCED", 0.0)
    db.set_setting(db.conn(), "owners", ["owner@example.com"])
    junk = jwt.encode({"aud": "test-aud", "iat": int(time.time()), "exp": int(time.time()) + 600, "email": "x@example.com", "iss": ISS},
                      KEY, algorithm="RS256", headers={"kid": "unknown"})
    out = []
    t = threading.Thread(target=lambda: out.append(client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": junk}).status_code)); t.start()
    assert started.wait(5)
    began = time.time()
    assert client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": token()}).status_code == 200
    assert time.time() - began < 2
    release.set(); t.join()
    assert out == [401]


def test_just_started_with_no_keys_yet(client, monkeypatch):
    """No signing keys at all (the app has just started): requests wait for the download under way instead of
    being refused, and one failed download does not shut the app for half a minute."""
    import threading
    good = auth._JWKS["keys"]
    db.set_setting(db.conn(), "owners", ["owner@example.com"])

    class Answer:
        def json(self):
            return {"keys": good}

    def slow(*a, **kw):
        time.sleep(0.5)
        return Answer()
    monkeypatch.setattr(auth, "_JWKS", {"keys": None, "fetched": 0.0, "failed": 0.0, "fetching": False})
    monkeypatch.setattr(auth.httpx, "get", slow)
    out = []
    threads = [threading.Thread(target=lambda: out.append(client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": token()}).status_code)) for _ in range(4)]
    for t in threads:
        t.start(); time.sleep(0.05)
    [t.join() for t in threads]
    assert out == [200] * 4
    # the first download fails (the network was not up yet); a few seconds later the next request tries again
    calls = []

    def down(*a, **kw):
        calls.append(1)
        raise auth.httpx.ConnectError("no route")
    monkeypatch.setattr(auth, "_JWKS", {"keys": None, "fetched": 0.0, "failed": 0.0, "fetching": False})
    monkeypatch.setattr(auth.httpx, "get", down)
    for _ in range(3):
        assert client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": token()}).status_code == 503
    assert len(calls) == 1                                              # not hammered meanwhile
    auth._JWKS["failed"] = time.time() - auth._JWKS_BACKOFF_EMPTY - 1
    monkeypatch.setattr(auth.httpx, "get", lambda *a, **kw: Answer())
    assert client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": token()}).status_code == 200
    # with keys in hand a failed refresh still backs off for the full time, and nobody waits or is refused
    calls.clear()
    monkeypatch.setattr(auth.httpx, "get", down)
    auth._JWKS["fetched"] = time.time() - auth._JWKS_TTL - 5
    for _ in range(3):
        assert client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": token()}).status_code == 200
    auth._JWKS["failed"] = time.time() - auth._JWKS_BACKOFF_EMPTY - 1   # three seconds on: too soon with keys in hand
    assert client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": token()}).status_code == 200 and len(calls) == 1


def test_gate_ignores_host_header_and_odd_paths(client):
    """Only the exact routed path /healthz skips the gate. A Host header that rewrites request.url, or a path
    that merely contains /healthz, must not. Addresses with encoded separators or dot segments are refused
    outright (400) before the gate, the router or the file server get to read them their own way."""
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json() == {"ok": True}          # open to anyone, so it says nothing else
    for host in ("keen.example.test/healthz?", "keen.example.test/healthz#", "evil.example"):
        assert client.get("/api/state", headers={"host": host}).status_code in (400, 401)
    for path in ("/healthz/", "/HEALTHZ", "/healthz;x", "/healthz/x", "/healthzz"):
        assert client.get(path).status_code == 401, path
    assert client.get("//healthz").status_code in (400, 401)          # the test client rewrites this one; curl gets 400
    for path in ("/healthz/..%2fapi/state", "/healthz%2f..%2fapi%2fstate", "/healthz/..%5cindex.html",
                 "/healthz/%2e%2e%2findex.html", "/js/%00", "/sw.js/..%2findex.html", "/healthz/%2E%2E/api/state", "/healthz\\..\\api"):
        assert client.get(path).status_code == 400, path
    h = {"Cf-Access-Jwt-Assertion": token()}
    for path in ("/js/..%2f..%2fapp/main.py", "/img/%2e%2e/%2e%2e/requirements.txt", "/SW.JS", "/Index.html"):
        assert client.get(path, headers=h).status_code in (400, 404), path     # signed in changes nothing about these


def test_api_round_trip(client):
    h = {"Cf-Access-Jwt-Assertion": token()}
    st = client.get("/api/state", headers=h).json()
    bid = st["today"]["blade"]["id"]
    # sampler requires ratings
    assert client.post("/api/shaves", json={"blade_id": bid}, headers=h).status_code == 422
    r = client.post("/api/shaves", json={"blade_id": bid, "sharpness": 4, "smoothness": 5, "closeness": 4, "passes": 2, "nicks": 1}, headers=h)
    assert r.status_code == 201 and r.json()["phase"] == "sampler"
    sid = r.json()["id"]
    st = r.json()["state"]
    assert st["slot_prompts"][0]["blade"]["id"] == bid and st["progress"]["tried"] == 1
    assert client.put("/api/seeding", json={"order": [bid]}, headers=h).json()["order"][0]["id"] == bid
    assert client.put("/api/seeding", json={"order": [bid, 999]}, headers=h).status_code == 422
    r = client.patch(f"/api/shaves/{sid}", json={"irritation": 1}, headers=h).json()
    assert r["irritation"] == 1 and r["irritation_at"] and r["score"]["provisional"] is False
    d = client.get(f"/api/blades/{bid}", headers=h).json()
    assert d["remaining"] == d["blades_owned"] - 1 and d["shave_list"][0]["id"] == sid
    assert client.patch(f"/api/blades/{bid}", json={"blades_owned": 7, "cost_per_blade": "0.25"}, headers=h).json()["blades_owned"] == 7
    for bad in ({"cost_per_blade": "inf"}, {"cost_per_blade": "nan"}, {"blades_owned": 1e300}, {"blades_owned": True}, {"cost_per_blade": -1}, {"name": ""}):
        assert client.patch(f"/api/blades/{bid}", json=bad, headers=h).status_code == 422, bad
    assert client.get("/api/blades", headers=h).status_code == 200
    for bad in ({"blade_id": "abc"}, {"blade_id": bid, "nicks": "Infinity"}, {"blade_id": bid, "shaved_at": "0001-01-01T00:00+05:00"}, {"blade_id": bid, "shaved_at": "9999-01-01T00:00:00Z"}):
        assert client.post("/api/shaves", json=bad, headers=h).status_code == 422, bad
    assert client.get("/api/shaves?limit=-1", headers=h).status_code == 200
    r = client.get("/api/export.csv", headers=h)
    assert r.text.count("\n") == 2 and r.headers["cache-control"] == "private, no-store"
    assert client.get("/api/state", headers=h).headers["cache-control"] == "private, no-store"
    assert client.get(f"/api/shaves/{sid}", headers=h).json()["id"] == sid
    assert "shaves" in client.get("/api/export.json", headers=h).json()
    assert client.get("/api/rankings", headers=h).json()["ranked"][0]["id"] == bid
    assert client.delete(f"/api/shaves/{sid}", headers=h).json()["state"]["progress"]["tried"] == 0
    assert client.get("/api/seeding", headers=h).json()["order"] == []
    # shell + caching
    r = client.get("/", headers=h); assert r.status_code == 200 and "__V__" not in r.text and r.headers["cache-control"] == "no-store"
    assert client.get("/js/app.js?v=abc", headers=h).headers["cache-control"].startswith("private, max-age=31536000")
    for path in ("/img/blades/astra-platinum.webp", "/icons/icon-192.png", "/styles.css", "/sw.js"):
        assert "public" not in client.get(path, headers=h).headers["cache-control"], path
    assert client.get("/", headers=h).headers["referrer-policy"] == "same-origin"
    assert client.put("/api/settings", json={"owners": ["x@example.com"]}, headers=h).status_code == 200      # Access mode only
    assert client.get("/../app/main.py", headers=h).status_code in (404, 400)
    assert client.get("/.hidden", headers=h).status_code == 404
    assert client.head("/healthz").status_code == 200
    assert "script-src 'self'" in client.get("/", headers=h).headers["content-security-policy"]


def test_direct_mode_delete_keeps_seeding_and_short_is_decidable(conn):
    c = conn
    db.set_setting(c, "mode", "direct")
    tournament.preset_seeding(c)
    assert len(tournament.seeding_list(c)) == 29
    t = tournament.create_tournament(c, 16)          # direct mode always builds the full 32
    assert t["size"] == 32 and t["total"] == 28
    m = tournament.current_matchup(c)
    sid, _ = log(c, m["a_blade_id"])
    from app.main import delete_shave
    delete_shave(sid)
    assert len(tournament.seeding_list(c)) == 29        # C3: nothing wiped
    # C4: a side with no blades left makes the matchup decidable right away
    c.execute("UPDATE blades SET blades_owned = 0 WHERE id = ?", (m["a_blade_id"],))
    st = tournament.state(c)
    assert st["today"]["kind"] == "decision" and st["decision"]["prompt"] and st["decision"]["short"] and "out of blades" in st["today"]["why"]
    tournament.decide(c, m["id"], m["b_blade_id"])
    assert tournament.current_matchup(c)["id"] != m["id"]
    # undoing a bye is refused; abandoning works, then a finished bracket can't be abandoned
    bye = next(x for x in tournament.tournament_view(c)["matchups"] if x["note"] == "bye")
    with pytest.raises(ValueError):
        tournament.undo(c, bye["id"])
    tournament.abandon(c)
    assert tournament.phase(c) == "seeded" and len(tournament.seeding_list(c)) == 29


def test_settled_uses_later_shave_and_offscript_stays_free(conn):
    c = conn
    db.set_setting(c, "mode", "direct"); tournament.preset_seeding(c); tournament.create_tournament(c, 32)
    m = tournament.current_matchup(c)
    now = datetime.now(timezone.utc)
    # side b shaved 30 h ago, side a just now: the prompt must wait for a's skin check
    log(c, m["b_blade_id"], when=(now - timedelta(hours=30)).isoformat().replace("+00:00", "Z"))
    assert tournament.state(c)["today"]["side"] == "a"
    log(c, m["a_blade_id"])
    st = tournament.state(c)
    assert st["decision"]["ready"] and not st["decision"]["settled"] and not st["decision"]["prompt"]
    assert tournament.state(c, now + timedelta(hours=13))["decision"]["prompt"]
    # a blade from a later matchup is an off-script (free) shave, not that matchup's official one
    later = [x for x in tournament.tournament_view(c)["matchups"] if x["round"] == 1 and x["id"] != m["id"] and x["a_blade_id"] and x["b_blade_id"]][0]
    assert log(c, later["a_blade_id"])[1] == "free"
    assert c.execute("SELECT a_shave_id FROM matchups WHERE id = ?", (later["id"],)).fetchone()[0] is None


def test_small_bracket_never_stalls(conn):
    c = conn
    order = tournament.sampler_order(c)
    for b in order:  # try everything (sampler mode), then seed only 5
        log(c, b)
    tournament.set_seeding(c, order)
    seeding = tournament.seeding_list(c)
    tournament.set_seeding(c, seeding[:5])
    # the other 24 tried blades are unslotted → refused until slotted; slot them, then build 16 → shrinks to fit the top 5? no: 29 entrants → 16 takes the top 16
    with pytest.raises(ValueError):
        tournament.create_tournament(c, 16)
    tournament.set_seeding(c, seeding)
    t = tournament.create_tournament(c, 16)
    assert t["size"] == 16 and len(t["seeds"]) == 16
    tournament.abandon(c)
    # a genuinely small field: delete all but 5 blades' shaves → only 5 tried, sampler phase again... instead test bracket_size directly
    assert bracket.bracket_size(5) == 8 and bracket.bracket_size(2) == 2 and bracket.bracket_size(16) == 16 and bracket.bracket_size(17) == 32
    fr = bracket.first_round(list(range(101, 106)), 8)
    assert all(a is not None for a, b in fr) and sum(1 for a, b in fr if b is None) == 3


def test_idempotent_shave_logging(client):
    h = {"Cf-Access-Jwt-Assertion": token()}
    client.put("/api/settings", json={"mode": "direct"}, headers=h)
    client.post("/api/seeding/preset", headers=h); client.post("/api/tournament", json={"size": 32}, headers=h)
    st = client.get("/api/state", headers=h).json()
    bid = st["today"]["blade"]["id"]
    body = {"blade_id": bid, "client_id": "tap-1"}
    r1 = client.post("/api/shaves", json=body, headers=h).json()
    r2 = client.post("/api/shaves", json=body, headers=h).json()
    assert r1["id"] == r2["id"] and r2.get("duplicate") and r1["phase"] == "bracket"
    assert client.get("/api/state", headers=h).json()["progress"]["shaves"] == 1
    # same blade, new tap without a client id: the side is taken, so it's a free shave
    r3 = client.post("/api/shaves", json={"blade_id": bid}, headers=h).json()
    assert r3["phase"] == "free"
    # editing: an empty date leaves the date alone; irritation_at only changes with irritation
    before = client.get(f"/api/shaves/{r1['id']}", headers=h).json()["shaved_at"]
    after = client.patch(f"/api/shaves/{r1['id']}", json={"shaved_at": "", "note": "x"}, headers=h).json()
    assert after["shaved_at"] == before and after["irritation_at"] is None
    # a finished bracket can't be abandoned; an unfinished one can
    assert client.delete("/api/tournament", headers=h).status_code == 200


def test_migration_runner_keeps_foreign_keys_safe(conn, tmp_path, monkeypatch):
    c = conn
    bid = tournament.sampler_order(c)[0]
    log(c, bid)
    mig = tmp_path / "mig"; mig.mkdir()
    for f in config.MIGRATIONS_DIR.glob("*.sql"):
        (mig / f.name).write_text(f.read_text())
    ddl = c.execute("SELECT sql FROM sqlite_master WHERE name = 'blades'").fetchone()[0].replace("CREATE TABLE blades", "CREATE TABLE blades_new")
    (mig / "099_rebuild_blades.sql").write_text(
        ddl + "; INSERT INTO blades_new SELECT * FROM blades; DROP TABLE blades; ALTER TABLE blades_new RENAME TO blades;")
    monkeypatch.setattr(config, "MIGRATIONS_DIR", mig)
    db.migrate(c)
    assert c.execute("SELECT COUNT(*) FROM shaves").fetchone()[0] == 1   # C6: no cascade wipe
    snaps = list((config.DATA_DIR / "backups").glob("keen-pre-099-*.db"))
    assert len(snaps) == 1 and snaps[0].stat().st_size > 0            # a copy was taken before the schema changed
    assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 1
