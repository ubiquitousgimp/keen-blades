"""Keen API + PWA shell."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import math
import asyncio
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import auth, config, db, logins, scoring, tournament

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(_app):
    c = db.conn()
    applied = db.migrate(c)
    n = db.seed_blades(c)
    logging.getLogger("keen").info("migrations=%s seeded=%s version=%s auth=%s", applied or "none", n, VERSION, config.AUTH_MODE)
    threading.Thread(target=auth.prefetch_jwks, daemon=True).start()
    yield


os.umask(0o077)   # everything this process writes (database, session key, backups, logs) is the owner's only
_DEV = config.AUTH_MODE == "off"
app = FastAPI(title="Keen", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
# Order matters: the last one added runs first. Security headers and address checks → host check → identity gate → gzip → app.
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(auth.AccessGate)
if not _DEV:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[h for h in (config.PUBLIC_HOST, "127.0.0.1", "localhost", config.BIND_HOST) if h])


def _version() -> str:
    h = hashlib.sha256()
    for f in sorted(config.WEB_DIR.rglob("*")):
        if f.is_file() and "img/blades" not in str(f):
            h.update(f.relative_to(config.WEB_DIR).as_posix().encode()); h.update(f.read_bytes())
    return h.hexdigest()[:10]


VERSION = _version()
SHELL_TEXT = {".html", ".js", ".css", ".webmanifest", ".json", ".svg"}


_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "connect-src 'self'; manifest-src 'self'; worker-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def _from_another_site(request: Request) -> bool:
    """A request that changes something must come from this app's own pages. A login cookie can be sent on
    requests other sites make, so the browser's own word on where a request started is what stops another
    site from acting as the person signed in here, or from signing someone in as somebody else. Scripts
    send neither header and still need a valid login."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return False
    if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        return True
    origin = request.headers.get("origin")
    if origin is None:
        return False
    if origin == "null":
        # A browser hides the origin of a form it posts when told to send no referrer (a privacy setting or
        # extension can do that). It still says, in a header no page can set, whether the form was this
        # app's own; a sandboxed frame or a file on disk also says "null" but reports itself as cross-site.
        return request.headers.get("sec-fetch-site") != "same-origin"
    scheme, _, host = origin.partition("://")
    if host != request.headers.get("host"):
        return True
    # https always; plain http only where the app itself is being used over plain http (development, or a
    # password-mode install on a home network), never as a downgrade of an https site.
    return scheme != "https" and not (config.AUTH_MODE == "off" or (config.AUTH_MODE == "password" and scheme == request.url.scheme))


def _odd_address(request: Request) -> bool:
    """Every real address of this app is plain: no "..", ".", doubled or encoded slashes, no backslashes.
    Refusing the rest outright means the login check, the router and the file server can never disagree
    about which thing an address names (the way a login proxy and a server behind it can)."""
    path = request.scope.get("path", "")
    raw = (request.scope.get("raw_path") or b"").split(b"?")[0].lower()
    return ("\\" in path or "//" in path or "\x00" in path or any(part in (".", "..") for part in path.split("/"))
            or any(enc in raw for enc in (b"%2f", b"%5c", b"%2e", b"%00")))


@app.middleware("http")
async def security_headers(request: Request, call_next):
    if _odd_address(request):
        resp = JSONResponse({"detail": "bad address"}, status_code=400)
    elif _from_another_site(request):
        resp = JSONResponse({"detail": "this request came from another site"}, status_code=403)
    else:
        resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    # Nothing about the page goes to other sites. Not "no-referrer": under it a browser posts the sign-in
    # and sign-out forms with "Origin: null", which the check above would have to take on trust.
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    resp.headers["Content-Security-Policy"] = _CSP
    if not _DEV:  # browsers ignore this over plain http, so it is safe to send always
        resp.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.scope.get("path", "").startswith("/api/"):
        resp.headers["Cache-Control"] = "private, no-store"  # never let a proxy or the browser keep an API/export body
    return resp


@app.api_route("/healthz", methods=["GET", "HEAD"])   # needs no sign-in (container health checks), so it says nothing else
def healthz():
    db.conn().execute("SELECT 1")
    return {"ok": True}


# --- built-in sign-in (KEEN_AUTH=password; see logins.py). The gate lets these three through unsigned. ---
def _password_mode() -> None:
    if config.AUTH_MODE != "password":
        raise HTTPException(404)


@app.get("/login", include_in_schema=False)
def login_page(request: Request):
    _password_mode()
    c = db.conn()
    if logins.session_name(c, request.cookies.get(logins.COOKIE)):
        return RedirectResponse("/", status_code=303)
    return HTMLResponse(logins.page(none_yet=logins.count(c) == 0), headers={"Cache-Control": "no-store"})


@app.post("/api/login", include_in_schema=False)
async def login(request: Request):
    _password_mode()
    from urllib.parse import parse_qs
    # Anyone can call this, so nothing about it may be expensive before the limits below have had their say.
    length = request.headers.get("content-length", "")
    if not length.isdigit() or int(length) > 4096:
        raise HTTPException(413, "too long")
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > 4096:
            raise HTTPException(413, "too long")
    form = parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)
    name, password = form.get("name", [""])[0][:64], form.get("password", [""])[0]
    clean = logins.clean_name(name) or ""
    quiet = {"Cache-Control": "no-store"}
    key = logins.bucket(clean, request.cookies.get(logins.DEVICE))
    for _ in range(8):              # a full house usually clears within a moment: wait up to two seconds for a turn
        state, wait = logins.begin(key)
        if state != "busy":
            break
        await asyncio.sleep(0.25)
    if state == "wait":
        return HTMLResponse(logins.page(f"Too many wrong tries. Wait {max(1, round(wait / 60))} min and try again.", clean),
                            status_code=429, headers={**quiet, "Retry-After": str(wait)})
    if state == "busy":
        return HTMLResponse(logins.page("Busy right now. Try again in a moment.", clean), status_code=503, headers={**quiet, "Retry-After": str(wait)})
    def attempt():
        try:
            conn = db.conn()
        except BaseException:
            logins.cancel(key)      # the try never reached a password check: give its slot back
            raise
        return logins.sign_in(conn, name, password, key)
    found = await run_in_threadpool(attempt)   # hashing is slow on purpose
    if found is None:
        return HTMLResponse(logins.page("Wrong name or password.", clean), status_code=401, headers=quiet)
    who, epoch = found
    resp = RedirectResponse("/", status_code=303, headers=quiet)
    # https as the proxy reports it, or as the browser itself says in Origin (a proxy that forgot X-Forwarded-Proto)
    secure = request.url.scheme == "https" or request.headers.get("origin", "").lower().startswith("https://")
    resp.set_cookie(logins.COOKIE, logins.new_session(who, epoch), max_age=config.SESSION_DAYS * 86400, path="/",
                    httponly=True, samesite="lax", secure=secure)
    if logins.bucket(who, request.cookies.get(logins.DEVICE)) == who:        # first sign-in from this browser
        resp.set_cookie(logins.DEVICE, logins.new_device(who), max_age=365 * 86400, path="/", httponly=True, samesite="lax", secure=secure)
    return resp


@app.post("/api/logout", include_in_schema=False)
def logout():
    _password_mode()
    # What this browser saved for offline use is emptied by the page's own Sign out button before it posts
    # here, and by the service worker at the first refused request. (Not with a Clear-Site-Data header: in
    # Chrome that unregisters the worker mid-request, the page reloads itself and the sign-out is lost.)
    resp = RedirectResponse("/login", status_code=303, headers={"Cache-Control": "no-store"})
    resp.delete_cookie(logins.COOKIE, path="/")
    return resp


# --- state & blades ---------------------------------------------------------------------------------
@app.get("/api/state")
def get_state():
    return tournament.state(db.conn())


@app.get("/api/blades")
def list_blades():
    return tournament.blade_summaries(db.conn())


@app.get("/api/rankings")
def get_rankings():
    return tournament.rankings(db.conn())


def _blade(c, bid: int) -> dict:
    r = c.execute("SELECT * FROM blades WHERE id = ?", (bid,)).fetchone()
    if not r:
        raise HTTPException(404, "no such blade")
    return dict(r)


@app.get("/api/blades/{bid}")
def get_blade(bid: int):
    c = db.conn()
    b = _blade(c, bid)
    shaves = [dict(r) for r in c.execute("SELECT * FROM shaves WHERE blade_id = ? ORDER BY shaved_at DESC", (bid,))]
    for s in shaves:
        s["score"] = scoring.shave_score(s)
    st = scoring.blade_stats(shaves)
    seed = c.execute("SELECT position FROM seeding WHERE blade_id = ?", (bid,)).fetchone()
    return {**b, **st, "remaining": b["blades_owned"] - len(shaves), "tried": bool(shaves), "seed_position": seed[0] if seed else None, "shave_list": shaves}


def _num(v, lo: float, hi: float, what: str, integer: bool = False):
    """A finite number in [lo, hi]; bools and junk are rejected (never store inf/NaN: they poison every listing)."""
    if isinstance(v, bool) or v is None or v == "":
        raise HTTPException(422, f"{what} is required")
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise HTTPException(422, f"{what} must be a number")
    if not math.isfinite(f) or not lo <= f <= hi:
        raise HTTPException(422, f"{what} must be between {lo:g} and {hi:g}")
    if integer and f != int(f):
        raise HTTPException(422, f"{what} must be a whole number")
    return int(f) if integer else f


def _text(v, limit: int, what: str, required: bool = False) -> str:
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise HTTPException(422, f"{what} must be text")
    v = v.strip()
    if required and not v:
        raise HTTPException(422, f"{what} can't be empty")
    return v[:limit]


@app.patch("/api/blades/{bid}")
def patch_blade(bid: int, body: dict = Body(...)):
    c = db.conn(); _blade(c, bid)
    allowed = {
        "blades_owned": lambda v: _num(v, 0, 500, "Blades owned", integer=True),
        "cost_per_blade": lambda v: None if v in (None, "") else _num(v, 0, 100, "Cost per blade"),
        "notes": lambda v: _text(v, 2000, "Notes"), "origin": lambda v: _text(v, 40, "Origin"),
        "name": lambda v: _text(v, 80, "Name", required=True), "brand": lambda v: _text(v, 40, "Brand", required=True),
    }
    sets, vals = [], []
    for k, conv in allowed.items():
        if k in body:
            v = conv(body[k])
            sets.append(f"{k} = ?"); vals.append(v)
    if sets:
        c.execute(f"UPDATE blades SET {', '.join(sets)}, updated_at = ? WHERE id = ?", (*vals, db.now_iso(), bid))
    return get_blade(bid)


# --- shaves -------------------------------------------------------------------------------------------
def _rating(body: dict, key: str, lo: int, hi: int, required: bool):
    v = body.get(key)
    if v is None or v == "":
        if required:
            raise HTTPException(422, f"{key.capitalize()} is required")
        return None
    return _num(v, lo, hi, key.capitalize(), integer=True)


def _when(v) -> str:
    """shaved_at as UTC ISO; must fall between five years ago and one day ahead."""
    if not v:
        return db.now_iso()
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        d = d.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise HTTPException(422, "That date doesn't look right")
    now = datetime.now(timezone.utc)
    if not (now - timedelta(days=5 * 365) <= d <= now + timedelta(days=1)):
        raise HTTPException(422, "Shave dates must be within the last five years and not in the future")
    return d.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _int_id(v, what: str) -> int:
    if isinstance(v, bool):
        raise HTTPException(422, f"{what} is required")
    try:
        i = int(v)
    except (TypeError, ValueError):
        raise HTTPException(422, f"{what} is required")
    if not 0 < i < 2**31:
        raise HTTPException(404, f"no such {what}")
    return i


def _shave_out(c, row, blades=None) -> dict:
    blades = blades or {b["id"]: b for b in tournament.blade_summaries(c)}
    s = dict(row); b = blades.get(s["blade_id"])
    s["score"] = scoring.shave_score(s)
    s["blade"] = {k: b[k] for k in ("id", "slug", "brand", "name", "image")} if b else None
    return s


@app.get("/api/shaves")
def list_shaves(limit: int = 200):
    c = db.conn()
    blades = {b["id"]: b for b in tournament.blade_summaries(c)}
    return [_shave_out(c, r, blades) for r in c.execute("SELECT * FROM shaves ORDER BY shaved_at DESC, id DESC LIMIT ?", (max(1, min(limit, 1000)),))]


@app.get("/api/shaves/{sid}")
def get_shave(sid: int):
    c = db.conn()
    r = c.execute("SELECT * FROM shaves WHERE id = ?", (sid,)).fetchone()
    if not r:
        raise HTTPException(404, "no such shave")
    return _shave_out(c, r)


@app.post("/api/shaves", status_code=201)
def create_shave(body: dict = Body(...)):
    c = db.conn()
    b = _blade(c, _int_id(body.get("blade_id"), "blade"))
    client_id = _text(body.get("client_id"), 64, "client_id") or None
    with db.transaction(c):  # attach + insert + link under one lock, so a double tap can't claim a side twice
        if client_id:
            dup = c.execute("SELECT * FROM shaves WHERE client_id = ?", (client_id,)).fetchone()
            if dup:  # the first tap already saved it: answer the same way, change nothing
                return {"id": dup["id"], "phase": dup["phase"], "matchup_id": dup["matchup_id"], "side": dup["side"], "duplicate": True,
                        "state": tournament.state(c)}
        ph, mid, side = tournament.attach_shave(c, b["id"])
        required = ph == "sampler"
        vals = {
            "blade_id": b["id"], "shaved_at": _when(body.get("shaved_at")),
            "sharpness": _rating(body, "sharpness", 1, 5, required), "smoothness": _rating(body, "smoothness", 1, 5, required),
            "closeness": _rating(body, "closeness", 1, 5, required), "passes": _rating(body, "passes", 1, 3, False),
            "nicks": _rating(body, "nicks", 0, 50, False) or 0, "note": _text(body.get("note"), 2000, "Note"),
            "phase": ph, "matchup_id": mid, "side": side, "client_id": client_id,
        }
        sid = c.execute(
            "INSERT INTO shaves (blade_id, shaved_at, sharpness, smoothness, closeness, passes, nicks, note, phase, matchup_id, side, client_id) "
            "VALUES (:blade_id, :shaved_at, :sharpness, :smoothness, :closeness, :passes, :nicks, :note, :phase, :matchup_id, :side, :client_id)", vals).lastrowid
        if not tournament.link_shave(c, sid, mid, side):
            ph, mid, side = "free", None, None
            c.execute("UPDATE shaves SET phase = 'free', matchup_id = NULL, side = NULL WHERE id = ?", (sid,))
    return {"id": sid, "phase": ph, "matchup_id": mid, "side": side, "state": tournament.state(c)}


@app.patch("/api/shaves/{sid}")
def patch_shave(sid: int, body: dict = Body(...)):
    c = db.conn()
    if not c.execute("SELECT 1 FROM shaves WHERE id = ?", (sid,)).fetchone():
        raise HTTPException(404, "no such shave")
    sets, vals = [], []
    for k, lo, hi in (("sharpness", 1, 5), ("smoothness", 1, 5), ("closeness", 1, 5), ("passes", 1, 3), ("nicks", 0, 50)):
        if k in body:
            sets.append(f"{k} = ?"); vals.append(_rating(body, k, lo, hi, False))
    if "irritation" in body:
        v = _rating(body, "irritation", 0, 4, False)
        cur = c.execute("SELECT irritation FROM shaves WHERE id = ?", (sid,)).fetchone()[0]
        if v != cur:
            sets += ["irritation = ?", "irritation_at = ?"]; vals += [v, db.now_iso() if v is not None else None]
    if "note" in body:
        sets.append("note = ?"); vals.append(_text(body["note"], 2000, "Note"))
    if body.get("shaved_at"):  # an empty date means "leave it"
        sets.append("shaved_at = ?"); vals.append(_when(body["shaved_at"]))
    if sets:
        c.execute(f"UPDATE shaves SET {', '.join(sets)}, updated_at = ? WHERE id = ?", (*vals, db.now_iso(), sid))
    return {**_shave_out(c, c.execute("SELECT * FROM shaves WHERE id = ?", (sid,)).fetchone()), "state": tournament.state(c)}


@app.post("/api/shaves/{sid}/dismiss")
def dismiss_shave(sid: int):
    c = db.conn()
    if c.execute("UPDATE shaves SET irritation_dismissed_at = ?, updated_at = ? WHERE id = ?", (db.now_iso(), db.now_iso(), sid)).rowcount != 1:
        raise HTTPException(404, "no such shave")
    return {"ok": True}


@app.delete("/api/shaves/{sid}")
def delete_shave(sid: int):
    c = db.conn()
    with db.transaction(c):
        row = c.execute("SELECT blade_id FROM shaves WHERE id = ?", (sid,)).fetchone()
        if not row:
            raise HTTPException(404, "no such shave")
        c.execute("UPDATE matchups SET a_shave_id = NULL WHERE a_shave_id = ?", (sid,))
        c.execute("UPDATE matchups SET b_shave_id = NULL WHERE b_shave_id = ?", (sid,))
        c.execute("DELETE FROM shaves WHERE id = ?", (sid,))
        # sampler mode: a blade with no shaves left is untried again and drops out of the running order
        if tournament.mode(c) != "direct":
            c.execute("DELETE FROM seeding WHERE blade_id = ? AND NOT EXISTS (SELECT 1 FROM shaves WHERE blade_id = ?)", (row[0], row[0]))
    return {"ok": True, "state": tournament.state(c)}


# --- seeding & bracket -------------------------------------------------------------------------------
@app.get("/api/seeding")
def get_seeding():
    c = db.conn()
    blades = {b["id"]: b for b in tournament.blade_summaries(c)}
    return {"order": [blades[b] for b in tournament.seeding_list(c) if b in blades],
            "unslotted": [{"blade": blades[b], "suggested_index": tournament.suggested_position(c, b)} for b in tournament.unslotted(c)]}


@app.put("/api/seeding")
def put_seeding(body: dict = Body(...)):
    c = db.conn()
    order = body.get("order")
    if not isinstance(order, list):
        raise HTTPException(422, "order must be a list")
    try:
        tournament.set_seeding(c, [_int_id(x, "blade") for x in order])
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return get_seeding()


@app.post("/api/seeding/preset")
def post_preset():
    c = db.conn()
    try:
        tournament.preset_seeding(c)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return get_seeding()


@app.put("/api/settings")
def put_settings(body: dict = Body(...), request: Request = None):
    c = db.conn()
    if "mode" in body:
        if body["mode"] not in ("sampler", "direct"):
            raise HTTPException(422, "mode must be sampler or direct")
        t = tournament.current_tournament(c)
        if t and not t["completed_at"]:
            raise HTTPException(422, "The bracket is already built, so the mode can't change.")
        with db.transaction(c):
            db.set_setting(c, "mode", body["mode"])
            # a saved order from the other mode may contain blades the new mode can't seed; drop those
            if body["mode"] == "sampler":
                c.execute("DELETE FROM seeding WHERE blade_id NOT IN (SELECT DISTINCT blade_id FROM shaves)")
    if "owners" in body:
        if config.AUTH_MODE != "access":
            raise HTTPException(422, "Logins are managed on the server here (scripts/manage_logins.py).")
        emails = body["owners"]
        if not isinstance(emails, list) or not all(isinstance(e, str) and "@" in e and len(e) < 120 for e in emails) or not emails:
            raise HTTPException(422, "owners must be a list of email addresses")
        me = getattr(request.state, "identity", None) if request else None
        emails = sorted({e.strip().lower() for e in emails} | ({me} if me and "@" in me else set()))
        db.set_setting(c, "owners", emails)
    return tournament.state(c)


@app.get("/api/me")
def get_me(request: Request):
    c = db.conn()
    access = config.AUTH_MODE == "access"     # the owner list only exists behind Cloudflare Access
    return {"identity": getattr(request.state, "identity", None), "auth": config.AUTH_MODE,
            "owners": sorted(auth.owners(c)) if access else [], "env_owners": config.OWNERS if access else []}


@app.get("/api/tournament")
def get_tournament():
    return tournament.tournament_view(db.conn())


@app.post("/api/tournament", status_code=201)
def post_tournament(body: dict = Body(default={})):
    try:
        return tournament.create_tournament(db.conn(), int(body.get("size", 16)))
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@app.delete("/api/tournament")
def delete_tournament():
    try:
        tournament.abandon(db.conn())
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {"ok": True}


@app.post("/api/matchups/{mid}/decide")
def post_decide(mid: int, body: dict = Body(...)):
    try:
        return tournament.decide(db.conn(), mid, _int_id(body.get("winner_blade_id"), "blade"), _text(body.get("note"), 500, "Note"))
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@app.post("/api/matchups/{mid}/undo")
def post_undo(mid: int):
    try:
        return tournament.undo(db.conn(), mid)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@app.post("/api/matchups/{mid}/dismiss")
def post_dismiss_matchup(mid: int):
    if db.conn().execute("UPDATE matchups SET dismissed_at = ? WHERE id = ?", (db.now_iso(), mid)).rowcount != 1:
        raise HTTPException(404, "no such matchup")
    return {"ok": True}


@app.patch("/api/regions/{idx}")
def patch_region(idx: int, body: dict = Body(...)):
    c = db.conn(); t = tournament.current_tournament(c)
    if not t:
        raise HTTPException(404, "no bracket")
    name = _text(body.get("name"), 24, "Region name") or tournament.REGION_NAMES[idx % 4]
    if c.execute("UPDATE regions SET name = ? WHERE tournament_id = ? AND idx = ?", (name, t["id"], idx)).rowcount != 1:
        raise HTTPException(404, "no such region")
    return tournament.tournament_view(c)


# --- export -------------------------------------------------------------------------------------------
@app.get("/api/export.json")
def export_json():
    c = db.conn()
    tables = ("blades", "shaves", "seeding", "tournaments", "entrants", "regions", "matchups", "settings")
    with db.transaction(c):  # one consistent snapshot
        data = {t: [dict(r) for r in c.execute(f"SELECT * FROM {t}")] for t in tables}
    data["exported_at"] = db.now_iso()
    return Response(json.dumps(data, indent=1), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="keen-export.json"'})


@app.get("/api/export.csv")
def export_csv():
    c = db.conn()
    buf = io.StringIO(); w = csv.writer(buf)
    safe = lambda v: ("'" + v) if isinstance(v, str) and v[:1] in "=+-@\t\r" else v  # no spreadsheet formulas from notes
    w.writerow(["shave_id", "shaved_at", "blade_id", "brand", "name", "sharpness", "smoothness", "closeness", "passes", "nicks", "irritation", "irritation_at", "score", "provisional", "phase", "matchup_id", "side", "note"])
    for r in c.execute("SELECT s.*, b.brand, b.name FROM shaves s JOIN blades b ON b.id = s.blade_id ORDER BY s.shaved_at, s.id"):
        s = dict(r); sc = scoring.shave_score(s)
        w.writerow([s["id"], s["shaved_at"], s["blade_id"], safe(s["brand"]), safe(s["name"]), s["sharpness"], s["smoothness"], s["closeness"], s["passes"], s["nicks"],
                    s["irritation"], s["irritation_at"], sc["score"] if sc else "", sc["provisional"] if sc else "", s["phase"], s["matchup_id"], s["side"], safe(s["note"])])
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="keen-shaves.csv"'})


# --- static shell -------------------------------------------------------------------------------------
def _shell(name: str) -> Response:
    p = config.WEB_DIR / name
    body = p.read_text().replace("__V__", VERSION)
    mt = {"index.html": "text/html", "sw.js": "application/javascript", "manifest.webmanifest": "application/manifest+json"}[name]
    return Response(body, media_type=mt, headers={"Cache-Control": "no-store"})


@app.api_route("/", methods=["GET", "HEAD"])
def index():
    return _shell("index.html")


@app.get("/sw.js")
def sw():
    return _shell("sw.js")


@app.get("/manifest.webmanifest")
def manifest():
    return _shell("manifest.webmanifest")


@app.get("/{path:path}")
def static(path: str, request: Request):
    # Lower-case only: on a case-insensitive disk /SW.JS would name the same file as /sw.js while slipping
    # past the rules written for it.
    if path != path.lower():
        raise HTTPException(404)
    try:  # a NUL byte or an over-long name makes the filesystem calls raise: that is a 404, not a 500
        p = (config.WEB_DIR / path).resolve()
        ok = (p.is_relative_to(config.WEB_DIR) and p.is_file() and p.name not in ("index.html", "sw.js")
              and not any(part.startswith(".") for part in p.relative_to(config.WEB_DIR).parts))
    except (ValueError, OSError):
        ok = False
    if not ok:
        raise HTTPException(404)
    # "private": these files are only ever handed to someone signed in, so no shared cache may keep them.
    versioned = "private, max-age=31536000, immutable" if request.query_params.get("v") else "no-cache"
    if p.suffix in SHELL_TEXT and not path.startswith("vendor/"):
        # our own text assets reference each other with ?v=__V__
        mt = {".js": "application/javascript", ".css": "text/css", ".webmanifest": "application/manifest+json", ".json": "application/json", ".svg": "image/svg+xml", ".html": "text/html"}[p.suffix]
        return Response(_text_asset(p), media_type=mt, headers={"Cache-Control": versioned})
    resp = FileResponse(p)
    resp.headers["Cache-Control"] = versioned if path.startswith("vendor/") else "private, max-age=604800"
    return resp


_ASSET_CACHE: dict = {}


def _text_asset(p: Path) -> str:
    mtime = p.stat().st_mtime_ns
    hit = _ASSET_CACHE.get(str(p))
    if not hit or hit[0] != mtime:
        hit = _ASSET_CACHE[str(p)] = (mtime, p.read_text().replace("__V__", VERSION))
    return hit[1]
