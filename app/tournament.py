"""Phase logic: sampler order, running seeding, bracket creation, decisions, and what to shave next."""
from __future__ import annotations

import random
import sqlite3
from datetime import datetime, timedelta, timezone

from . import bracket, config, db, scoring

REGION_NAMES = ["North", "East", "South", "West"]


# --- helpers ------------------------------------------------------------------------------------
def _dt(s: str | None) -> datetime | None:
    if not s:
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _age_h(s: str | None, now: datetime) -> float | None:
    d = _dt(s)
    return (now - d).total_seconds() / 3600 if d else None


def blade_rows(c: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in c.execute("SELECT * FROM blades ORDER BY brand, name")]


def shaves_by_blade(c: sqlite3.Connection) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for r in c.execute("SELECT * FROM shaves ORDER BY shaved_at"):
        out.setdefault(r["blade_id"], []).append(dict(r))
    return out


_IMG_V: dict[str, str] = {}


def image_url(path: str) -> str:
    """/img/blades/x.webp → /img/blades/x.webp?v=<content hash>, so edge/browser/SW caches bust when a crop is replaced."""
    if path not in _IMG_V:
        import hashlib
        f = config.WEB_DIR / path.lstrip("/")
        _IMG_V[path] = hashlib.sha256(f.read_bytes()).hexdigest()[:8] if f.is_file() else "0"
    return f"{path}?v={_IMG_V[path]}"


def blade_summaries(c: sqlite3.Connection) -> list[dict]:
    """Every blade with stats, remaining count, seeding position and tried flag."""
    by = shaves_by_blade(c)
    seeding = {r["blade_id"]: r["position"] for r in c.execute("SELECT * FROM seeding")}
    out = []
    for b in blade_rows(c):
        s = by.get(b["id"], [])
        st = scoring.blade_stats(s)
        b = {**b, "image": image_url(b["image"])}
        out.append({**b, **st, "remaining": b["blades_owned"] - len(s), "tried": bool(s),
                    "seed_position": seeding.get(b["id"]), "last_shaved_at": s[-1]["shaved_at"] if s else None})
    return out


# --- phase ----------------------------------------------------------------------------------------
def current_tournament(c: sqlite3.Connection) -> dict | None:
    r = c.execute("SELECT * FROM tournaments ORDER BY id DESC LIMIT 1").fetchone()
    return dict(r) if r else None


def mode(c: sqlite3.Connection) -> str | None:
    """'sampler' (try everything, then Sweet Sixteen) or 'direct' (seed everything, straight to a 32 bracket)."""
    return db.get_setting(c, "mode")


def phase(c: sqlite3.Connection) -> str:
    t = current_tournament(c)
    if t:
        return "done" if t["completed_at"] else "bracket"
    if mode(c) == "direct":
        return "seeded"
    untried = c.execute("SELECT COUNT(*) FROM blades b WHERE NOT EXISTS (SELECT 1 FROM shaves s WHERE s.blade_id = b.id)").fetchone()[0]
    return "sampler" if untried else "seeded"


# --- sampler --------------------------------------------------------------------------------------
def sampler_order(c: sqlite3.Connection) -> list[int]:
    """A fixed order through the untried blades that spreads brands and origins (no three Lords in a row)."""
    order = db.get_setting(c, "sampler_order")
    ids = {r["id"] for r in c.execute("SELECT id FROM blades")}
    if order and set(order) == ids:
        return order
    blades = blade_rows(c)
    rng = random.Random(1)
    rng.shuffle(blades)
    out: list[dict] = []
    pool = list(blades)
    while pool:
        # prefer a blade whose brand and origin differ from the last two picks
        recent = out[-2:]
        best = None
        for b in pool:
            clash = sum(1 for r in recent if r["brand"] == b["brand"]) * 2 + sum(1 for r in recent if r["origin"] == b["origin"])
            if best is None or clash < best[0]:
                best = (clash, b)
            if clash == 0:
                break
        out.append(best[1]); pool.remove(best[1])
    order = [b["id"] for b in out]
    db.set_setting(c, "sampler_order", order)
    return order


def next_sampler_blade(c: sqlite3.Connection) -> int | None:
    tried = {r[0] for r in c.execute("SELECT DISTINCT blade_id FROM shaves")}
    for bid in sampler_order(c):
        if bid not in tried:
            return bid
    return None


def seeding_list(c: sqlite3.Connection) -> list[int]:
    return [r["blade_id"] for r in c.execute("SELECT blade_id FROM seeding ORDER BY position")]


def set_seeding(c: sqlite3.Connection, order: list[int]) -> None:
    if mode(c) == "direct":
        allowed = {r[0] for r in c.execute("SELECT id FROM blades")}
        what = "blades in the inventory"
    else:
        allowed = {r[0] for r in c.execute("SELECT DISTINCT blade_id FROM shaves")}
        what = "blades you've tried"
    if len(set(order)) != len(order) or any(b not in allowed for b in order):
        raise ValueError(f"Only {what} can be seeded, each once.")
    with db.transaction(c):
        c.execute("DELETE FROM seeding")
        c.executemany("INSERT INTO seeding (blade_id, position) VALUES (?, ?)", [(b, i + 1) for i, b in enumerate(order)])


def unslotted(c: sqlite3.Connection) -> list[int]:
    """Blades that belong in the seeding but aren't placed yet: tried blades (sampler mode), or every blade (direct)."""
    if mode(c) == "direct":
        return [r["id"] for r in c.execute("SELECT id FROM blades WHERE id NOT IN (SELECT blade_id FROM seeding) ORDER BY brand, name")]
    rows = c.execute(
        "SELECT blade_id, MAX(shaved_at) m FROM shaves WHERE blade_id NOT IN (SELECT blade_id FROM seeding) "
        "GROUP BY blade_id ORDER BY m DESC").fetchall()
    return [r["blade_id"] for r in rows]


def preset_seeding(c: sqlite3.Connection) -> list[int]:
    """Fill the seeding from seed/ranking.json (community consensus), keeping any order already saved on top."""
    import json
    from . import config as cfg
    ranking = json.loads((cfg.SEED_PATH.parent / "ranking.json").read_text())
    by_slug = {r["slug"]: r["id"] for r in c.execute("SELECT id, slug FROM blades")}
    current = seeding_list(c)
    order = current + [by_slug[s] for s in ranking if s in by_slug and by_slug[s] not in current]
    order += [r["id"] for r in c.execute("SELECT id FROM blades ORDER BY brand, name") if r["id"] not in order]
    set_seeding(c, order)
    return order


def suggested_position(c: sqlite3.Connection, blade_id: int, by: dict | None = None) -> int:
    """0-based index where a blade's score would place it among the seeded blades."""
    by = by if by is not None else shaves_by_blade(c)
    score = scoring.blade_stats(by.get(blade_id, []))["score"]
    order = seeding_list(c)
    if score is None:
        return len(order)
    for i, bid in enumerate(order):
        other = scoring.blade_stats(by.get(bid, []))["score"]
        if other is not None and score > other:
            return i
    return len(order)


# --- bracket --------------------------------------------------------------------------------------
def create_tournament(c: sqlite3.Connection, size: int) -> dict:
    if size not in (16, 32):
        raise ValueError("Bracket size must be 16 or 32.")
    with db.transaction(c):  # every check inside the lock, so two taps can't build two brackets
        if phase(c) != "seeded":
            raise ValueError("The bracket is already built." if phase(c) in ("bracket",) else "Try every blade first.")
        if unslotted(c):
            raise ValueError("Seed every blade first." if mode(c) == "direct" else "Slot every tried blade into the seeding first.")
        order = seeding_list(c)
        if len(order) < 2:
            raise ValueError("Seed at least two blades first.")
        if mode(c) == "direct":
            size = 32
        entrants = order[:size]
        # Never leave a slot with two empty sides: shrink to the smallest bracket the entrants fill past half.
        size = min(size, bracket.bracket_size(len(entrants)))
        tid = c.execute("INSERT INTO tournaments (size) VALUES (?)", (size,)).lastrowid
        c.executemany("INSERT INTO entrants (tournament_id, blade_id, seed) VALUES (?, ?, ?)", [(tid, b, i + 1) for i, b in enumerate(entrants)])
        c.executemany("INSERT INTO regions (tournament_id, idx, name) VALUES (?, ?, ?)", [(tid, i, n) for i, n in enumerate(REGION_NAMES)])
        n_rounds = bracket.rounds(size)
        for r in range(1, n_rounds + 1):
            for s in range(size >> r):
                c.execute("INSERT INTO matchups (tournament_id, round, slot) VALUES (?, ?, ?)", (tid, r, s))
        for s, (a, b) in enumerate(bracket.first_round(entrants, size)):
            c.execute("UPDATE matchups SET a_blade_id = ?, b_blade_id = ? WHERE tournament_id = ? AND round = 1 AND slot = ?", (a, b, tid, s))
        # byes: one empty side decides itself
        for m in c.execute("SELECT * FROM matchups WHERE tournament_id = ? AND round = 1", (tid,)).fetchall():
            if (m["a_blade_id"] is None) != (m["b_blade_id"] is None):
                _decide(c, dict(m), m["a_blade_id"] or m["b_blade_id"], note="bye")
    return tournament_view(c)


def _decide(c: sqlite3.Connection, m: dict, winner: int, note: str = "") -> None:
    c.execute("UPDATE matchups SET winner_blade_id = ?, decided_at = ?, note = ? WHERE id = ?", (winner, db.now_iso(), note, m["id"]))
    t = c.execute("SELECT * FROM tournaments WHERE id = ?", (m["tournament_id"],)).fetchone()
    if m["round"] == bracket.rounds(t["size"]):
        c.execute("UPDATE tournaments SET champion_blade_id = ?, completed_at = ? WHERE id = ?", (winner, db.now_iso(), t["id"]))
        return
    col = "a_blade_id" if m["slot"] % 2 == 0 else "b_blade_id"
    c.execute(f"UPDATE matchups SET {col} = ? WHERE tournament_id = ? AND round = ? AND slot = ?",
              (winner, m["tournament_id"], m["round"] + 1, m["slot"] // 2))


def _current_matchup_row(c: sqlite3.Connection, matchup_id: int) -> dict:
    t = current_tournament(c)
    m = c.execute("SELECT * FROM matchups WHERE id = ?", (matchup_id,)).fetchone()
    if not m or not t or m["tournament_id"] != t["id"]:
        raise LookupError("That matchup isn't in the current bracket.")
    return dict(m)


def decide(c: sqlite3.Connection, matchup_id: int, winner: int, note: str = "") -> dict:
    with db.transaction(c):
        m = _current_matchup_row(c, matchup_id)
        if winner not in (m["a_blade_id"], m["b_blade_id"]) or None in (m["a_blade_id"], m["b_blade_id"]):
            raise ValueError("The winner has to be one of the two blades in this matchup.")
        if m["winner_blade_id"]:
            raise ValueError("Already decided. Undo it on the Bracket page first.")
        _decide(c, m, winner, note)
    return tournament_view(c)


def undo(c: sqlite3.Connection, matchup_id: int) -> dict:
    with db.transaction(c):
        m = _current_matchup_row(c, matchup_id)
        if not m["winner_blade_id"]:
            raise ValueError("Nothing to undo.")
        if m["note"] == "bye":
            raise ValueError("A bye can't be undone.")
        t = c.execute("SELECT * FROM tournaments WHERE id = ?", (m["tournament_id"],)).fetchone()
        if m["round"] < bracket.rounds(t["size"]):
            nxt = c.execute("SELECT * FROM matchups WHERE tournament_id = ? AND round = ? AND slot = ?",
                            (m["tournament_id"], m["round"] + 1, m["slot"] // 2)).fetchone()
            side = "a" if m["slot"] % 2 == 0 else "b"
            if nxt["winner_blade_id"] or nxt[f"{side}_shave_id"]:
                raise ValueError("Can't undo: the winner has already shaved in the next round.")
            c.execute(f"UPDATE matchups SET {side}_blade_id = NULL WHERE id = ?", (nxt["id"],))
        else:
            c.execute("UPDATE tournaments SET champion_blade_id = NULL, completed_at = NULL WHERE id = ?", (t["id"],))
        c.execute("UPDATE matchups SET winner_blade_id = NULL, decided_at = NULL, note = '' WHERE id = ?", (m["id"],))
    return tournament_view(c)


def abandon(c: sqlite3.Connection) -> None:
    """Delete the bracket in progress (shaves stay, unlinked). A finished bracket is history and is kept."""
    with db.transaction(c):
        t = current_tournament(c)
        if not t:
            raise ValueError("There's no bracket to delete.")
        if t["completed_at"]:
            raise ValueError("That bracket is finished; its result is kept.")
        c.execute("UPDATE shaves SET matchup_id = NULL, side = NULL WHERE matchup_id IN (SELECT id FROM matchups WHERE tournament_id = ?)", (t["id"],))
        c.execute("DELETE FROM tournaments WHERE id = ?", (t["id"],))


def current_matchup(c: sqlite3.Connection) -> dict | None:
    """The first undecided matchup with both blades known, in bracket order."""
    t = current_tournament(c)
    if not t or t["completed_at"]:
        return None
    r = c.execute("SELECT * FROM matchups WHERE tournament_id = ? AND winner_blade_id IS NULL AND a_blade_id IS NOT NULL "
                  "AND b_blade_id IS NOT NULL ORDER BY round, slot LIMIT 1", (t["id"],)).fetchone()
    return dict(r) if r else None


def tournament_view(c: sqlite3.Connection) -> dict | None:
    t = current_tournament(c)
    if not t:
        return None
    seeds = {r["blade_id"]: r["seed"] for r in c.execute("SELECT * FROM entrants WHERE tournament_id = ?", (t["id"],))}
    regions = [dict(r) for r in c.execute("SELECT idx, name FROM regions WHERE tournament_id = ? ORDER BY idx", (t["id"],))]
    ms = []
    for m in c.execute("SELECT * FROM matchups WHERE tournament_id = ? ORDER BY round, slot", (t["id"],)):
        d = dict(m)
        d["region"] = bracket.region_of(d["round"], d["slot"], t["size"])
        d["round_name"] = bracket.round_name(d["round"], t["size"])
        ms.append(d)
    cur = current_matchup(c)
    return {**t, "rounds": bracket.rounds(t["size"]), "seeds": seeds, "regions": regions, "matchups": ms,
            "current_matchup_id": cur["id"] if cur else None,
            "decided": sum(1 for m in ms if m["winner_blade_id"] and m["note"] != "bye"),
            "total": sum(1 for m in ms if m["note"] != "bye")}


# --- shaves ---------------------------------------------------------------------------------------
def attach_shave(c: sqlite3.Connection, blade_id: int) -> tuple[str, int | None, str | None]:
    """Where a new shave with this blade belongs: (phase, matchup_id, side)."""
    ph = phase(c)
    if ph == "bracket":
        # Only the matchup being played right now counts; a blade from a later matchup is an off-script shave.
        m = current_matchup(c)
        if m:
            if m["a_blade_id"] == blade_id and m["a_shave_id"] is None:
                return "bracket", m["id"], "a"
            if m["b_blade_id"] == blade_id and m["b_shave_id"] is None:
                return "bracket", m["id"], "b"
        return "free", None, None
    if ph == "sampler":
        tried = c.execute("SELECT 1 FROM shaves WHERE blade_id = ?", (blade_id,)).fetchone()
        return ("free" if tried else "sampler"), None, None
    return "free", None, None


def link_shave(c: sqlite3.Connection, shave_id: int, matchup_id: int | None, side: str | None) -> bool:
    """Attach the shave to its matchup side. False if that side was taken meanwhile (double tap): the caller
    should then store the shave as a free one."""
    if matchup_id and side:
        cur = c.execute(f"UPDATE matchups SET {side}_shave_id = ? WHERE id = ? AND {side}_shave_id IS NULL", (shave_id, matchup_id))
        return cur.rowcount == 1
    return True


# --- what the home screen needs -------------------------------------------------------------------
def state(c: sqlite3.Connection, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    ph = phase(c)
    blades = {b["id"]: b for b in blade_summaries(c)}

    def card(bid):
        b = blades.get(bid)
        return {k: b[k] for k in ("id", "slug", "brand", "name", "origin", "image", "remaining", "score", "provisional", "seed_position")} if b else None

    # 1. irritation prompts: old enough, not recently dismissed, newest first
    irr = []
    pending_total = 0
    for s in c.execute("SELECT * FROM shaves WHERE irritation IS NULL ORDER BY shaved_at DESC"):
        pending_total += 1
        age = _age_h(s["shaved_at"], now) or 0
        dismissed = _age_h(s["irritation_dismissed_at"], now)
        if age >= config.IRRITATION_DELAY_H and (dismissed is None or dismissed >= config.REPROMPT_GAP_H):
            irr.append({**dict(s), "blade": card(s["blade_id"])})

    # 2. slot-in prompts (sampler/seeded): tried blades not yet in the running order
    slots = []
    if ph in ("sampler", "seeded") and mode(c) != "direct":
        by = shaves_by_blade(c)
        for bid in unslotted(c):
            slots.append({"blade": card(bid), "suggested_index": suggested_position(c, bid, by)})

    # 3. today's blade / decision
    today = None
    decision = None
    t = tournament_view(c) if ph in ("bracket", "done") else None
    if ph == "sampler":
        nb = next_sampler_blade(c)
        done = c.execute("SELECT COUNT(DISTINCT blade_id) FROM shaves").fetchone()[0]
        today = {"blade": card(nb), "why": f"Sampler · {done + 1} of {len(blades)}", "kind": "sampler"}
    elif ph == "seeded":
        why = "Seed the field and build the bracket." if mode(c) == "direct" else "Every blade has been tried. Set the seeding and build the bracket."
        today = {"blade": None, "why": why, "kind": "seeded"}
    elif ph == "bracket":
        m = current_matchup(c)
        if m:
            m = next(x for x in t["matchups"] if x["id"] == m["id"])  # enriched with region/round_name
            a, b = card(m["a_blade_id"]), card(m["b_blade_id"])
            seeds = t["seeds"]
            region = t["regions"][m["region"]]["name"] if m["region"] is not None else None
            label = f"{m['round_name']}" + (f" · {region}" if region else "")
            sa, sb = seeds.get(m["a_blade_id"]), seeds.get(m["b_blade_id"])
            a_sh = dict(c.execute("SELECT * FROM shaves WHERE id = ?", (m["a_shave_id"],)).fetchone()) if m["a_shave_id"] else None
            b_sh = dict(c.execute("SELECT * FROM shaves WHERE id = ?", (m["b_shave_id"],)).fetchone()) if m["b_shave_id"] else None
            # a side that still has to shave but has no blade left
            short = [f"{x['brand']} {x['name']}" for x, sh in ((a, a_sh), (b, b_sh)) if x and sh is None and x["remaining"] <= 0]
            if a_sh is None:
                today = {"blade": a, "why": f"{label} · shave 1 of 2", "vs": f"#{sa} vs #{sb} {b['brand']} {b['name']}",
                         "kind": "bracket", "matchup_id": m["id"], "side": "a", "short": short}
            elif b_sh is None:
                today = {"blade": b, "why": f"{label} · shave 2 of 2", "vs": f"#{sb} vs #{sa} {a['brand']} {a['name']}",
                         "kind": "bracket", "matchup_id": m["id"], "side": "b", "short": short}
            dismissed = _age_h(m["dismissed_at"], now)
            ready = a_sh is not None and b_sh is not None
            # skin counts: prompt once the LATER shave's skin check is in (or it is old enough to be asked)
            later = max((a_sh, b_sh), key=lambda x: x["shaved_at"]) if ready else None
            settled = ready and (later["irritation"] is not None or (_age_h(later["shaved_at"], now) or 0) >= config.IRRITATION_DELAY_H)
            if ready or short:
                quiet = dismissed is not None and dismissed < config.REPROMPT_GAP_H
                decision = {"matchup": {**m, "label": label, "region": region}, "a": a, "b": b, "a_shave": a_sh, "b_shave": b_sh,
                            "short": short, "ready": ready, "settled": settled,
                            "prompt": (settled or bool(short)) and not quiet}
                vs = f"#{sa} {a['brand']} {a['name']} vs #{sb} {b['brand']} {b['name']}"
                if short:
                    why = f"{' and '.join(short)} {'is' if len(short) == 1 else 'are'} out of blades. Add more under Blades, or decide from memory."
                elif settled:
                    why = "Pick the winner to get your next blade."
                else:
                    why = "Both shaved. Best after tomorrow's skin check, but you can pick now."
                today = {"blade": None, "why": why, "vs": f"{label} · {vs}", "kind": "decision", "matchup_id": m["id"], "short": short}
    elif ph == "done":
        today = {"blade": card(t["champion_blade_id"]), "why": "Bracket won. Shave with whatever you like.", "kind": "done"}

    last = c.execute("SELECT * FROM shaves ORDER BY shaved_at DESC LIMIT 1").fetchone()
    tried = c.execute("SELECT COUNT(DISTINCT blade_id) FROM shaves").fetchone()[0]
    return {
        "phase": ph, "mode": mode(c), "today": today, "decision": decision, "irritation_prompts": irr, "pending_irritation": pending_total,
        "slot_prompts": slots, "last_shave": {**dict(last), "blade": card(last["blade_id"])} if last else None,
        "progress": {"tried": tried, "total": len(blades), "shaves": c.execute("SELECT COUNT(*) FROM shaves").fetchone()[0]},
        "tournament": t, "seeding": seeding_list(c),
        "config": {"irritation_delay_h": config.IRRITATION_DELAY_H, "reprompt_gap_h": config.REPROMPT_GAP_H},
    }


def rankings(c: sqlite3.Connection) -> dict:
    blades = blade_summaries(c)
    tried = [b for b in blades if b["tried"]]
    tried.sort(key=lambda b: (b["irritates"], -(b["score"] if b["score"] is not None else -1), b["brand"]))
    return {"ranked": tried, "untried": [b for b in blades if not b["tried"]]}
