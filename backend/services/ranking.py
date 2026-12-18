"""Reyting: ball bo'yicha kamayish; teng ball -- teng o'rin (1,2,2,4)."""
from __future__ import annotations

from typing import Dict, List, Sequence


def competition_ranks(scores: Sequence[int]) -> List[int]:
    """Kiruvchi tartib saqlanadi; qaytgan ro'yxat har bir element o'rni."""
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    ranks = [0] * len(scores)
    prev, rank = None, 0
    for pos, i in enumerate(order, start=1):
        if scores[i] != prev:
            rank, prev = pos, scores[i]
        ranks[i] = rank
    return ranks


def stats(scores: Sequence[int], total: int = 90) -> Dict[str, float]:
    if not scores:
        return {"count": 0, "max": 0, "min": 0, "avg": 0.0, "avg_percent": 0.0}
    avg = sum(scores) / len(scores)
    return {"count": len(scores), "max": max(scores), "min": min(scores),
            "avg": round(avg, 2), "avg_percent": round(avg / total * 100, 2)}
