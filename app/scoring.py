"""Per-shave and per-blade scores. All weights live in config.WEIGHTS."""
from __future__ import annotations

from . import config

PASS_EFF = {1: 1.0, 2: 0.5, 3: 0.0}


def shave_score(s: dict) -> dict | None:
    """0-100 score for one shave, or None when it has no ratings (bracket shaves may skip them).
    Missing irritation drops the comfort term and renormalises the rest; the result is provisional."""
    if s.get("sharpness") is None or s.get("smoothness") is None or s.get("closeness") is None:
        return None
    w = dict(config.WEIGHTS)
    parts = {
        "sharpness": (s["sharpness"] - 1) / 4,
        "smoothness": (s["smoothness"] - 1) / 4,
        "closeness": (s["closeness"] - 1) / 4,
        "passes": PASS_EFF.get(s.get("passes") or 2, 0.5),
    }
    provisional = s.get("irritation") is None
    if provisional:
        w.pop("comfort")
        total = sum(w.values())
        w = {k: v / total for k, v in w.items()}
    else:
        parts["comfort"] = (4 - s["irritation"]) / 4
    raw = sum(w[k] * parts[k] for k in w) * 100
    penalty = min(config.NICK_PENALTY * (s.get("nicks") or 0), config.NICK_PENALTY_MAX)
    return {"score": round(max(0.0, raw - penalty), 1), "provisional": provisional}


def blade_stats(shaves: list[dict]) -> dict:
    """Aggregate a blade's shaves: mean score, provisional flag, per-criterion means, irritation verdict."""
    scored = [(s, shave_score(s)) for s in shaves]
    scores = [r["score"] for _, r in scored if r]
    irr = [s["irritation"] for s in shaves if s.get("irritation") is not None]

    def mean(key):
        vals = [s[key] for s in shaves if s.get(key) is not None]
        return round(sum(vals) / len(vals), 2) if vals else None

    avg_irr = round(sum(irr) / len(irr), 2) if irr else None
    irritates = avg_irr is not None and len(irr) >= config.IRRITATES_MIN_SAMPLES and avg_irr >= config.IRRITATES_AVG
    watch = avg_irr is not None and not irritates and avg_irr >= config.IRRITATES_AVG  # one bad sample so far
    return {
        "shaves": len(shaves),
        "rated": len(scores),
        "score": round(sum(scores) / len(scores), 1) if scores else None,
        "provisional": any(r["provisional"] for _, r in scored if r),
        "pending_irritation": sum(1 for s in shaves if s.get("irritation") is None),
        "avg": {k: mean(k) for k in ("sharpness", "smoothness", "closeness", "passes", "nicks")},
        "avg_irritation": avg_irr,
        "irritates": irritates,
        "watch": watch,
        "nicks_total": sum(s.get("nicks") or 0 for s in shaves),
    }
