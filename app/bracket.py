"""Single-elimination bracket: standard seed placement so the top seeds land in different regions.

Slot order for N entrants (N a power of two) is the classic expansion 1 → (1,2) → (1,4,2,3) →
(1,8,4,5,2,7,3,6) ...; consecutive pairs are the first-round matchups, consecutive quarters are the regions.
Seeds beyond the number of entrants are byes: a matchup with one empty side is decided at creation.
"""
from __future__ import annotations

import math


def seed_order(size: int) -> list[int]:
    order = [1]
    while len(order) < size:
        n = len(order) * 2
        order = [x for s in order for x in (s, n + 1 - s)]
    return order


def bracket_size(n_entrants: int, size: int | None = None) -> int:
    if size:
        return size
    return 1 << max(1, math.ceil(math.log2(max(2, n_entrants))))


def rounds(size: int) -> int:
    return int(math.log2(size))


def first_round(seeds: list[int | None], size: int) -> list[tuple[int | None, int | None]]:
    """seeds[i] is the blade id with seed i+1 (None past the entrant count). Returns (a, b) per slot."""
    order = seed_order(size)
    padded = list(seeds) + [None] * (size - len(seeds))
    by_seed = {i + 1: padded[i] for i in range(size)}
    return [(by_seed[order[i]], by_seed[order[i + 1]]) for i in range(0, size, 2)]


def region_of(round_no: int, slot: int, size: int) -> int | None:
    """Region index 0-3 for a matchup, None for the semis/final (which cross regions)."""
    per_region = (size // 4) >> round_no  # matchups per region in this round
    if per_region < 1:
        return None
    return slot // per_region


def round_name(round_no: int, size: int) -> str:
    left = rounds(size) - round_no  # rounds remaining after this one
    return {0: "Final", 1: "Semifinal", 2: "Quarterfinal", 3: "Round of 16", 4: "Round of 32"}.get(left, f"Round {round_no}")
