"""Doira qarori: ANSWERED / BLANK / MULTIPLE_MARK / UNCERTAIN va ishonchlilik."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional, Sequence

import numpy as np

from .config import OMRConfig


class Status(str, Enum):
    ANSWERED = "ANSWERED"
    BLANK = "BLANK"
    MULTIPLE_MARK = "MULTIPLE_MARK"
    UNCERTAIN = "UNCERTAIN"
    INVALID_IMAGE = "INVALID_IMAGE"


@dataclass
class Decision:
    status: Status
    index: Optional[int]
    confidence: float
    fills: list


def decide(fills: Sequence[float], cfg: OMRConfig, min_conf: Optional[float] = None) -> Decision:
    """Bitta savol (yoki ID ustuni) uchun qaror. Hech qachon noaniqni A/B/C/D deb tanlamaydi."""
    min_conf = cfg.min_confidence if min_conf is None else min_conf
    f = np.asarray(fills, dtype=float)
    order = np.argsort(f)[::-1]
    top, second = float(f[order[0]]), float(f[order[1]]) if len(f) > 1 else 0.0
    marked = [int(i) for i in np.where(f >= cfg.mark_threshold)[0]]
    fl = [round(float(x), 4) for x in f]

    if len(marked) >= 2:
        conf = float(np.clip(second / max(cfg.mark_threshold, 1e-6) / 1.5, 0, 1))
        return Decision(Status.MULTIPLE_MARK, None, round(conf, 3), fl)

    if len(marked) == 1:
        i = marked[0]
        strength = min(1.0, top / 0.55)
        sep = 1.0 - (second / top if top > 0 else 1.0)
        conf = 0.5 * strength + 0.5 * sep
        if second >= max(cfg.empty_threshold, cfg.dominance_ratio * top):
            return Decision(Status.UNCERTAIN, None, round(float(conf * 0.5), 3), fl)
        if conf < min_conf:
            return Decision(Status.UNCERTAIN, None, round(float(conf), 3), fl)
        return Decision(Status.ANSWERED, i, round(float(conf), 3), fl)

    if top <= cfg.empty_threshold:
        conf = float(np.clip(1.0 - top / cfg.mark_threshold, 0, 1))
        return Decision(Status.BLANK, None, round(conf, 3), fl)

    # yengil/qisman belgi: chegaradan past, lekin bo'sh emas
    conf = float(np.clip(top / cfg.mark_threshold, 0, 1)) * 0.5
    return Decision(Status.UNCERTAIN, None, round(conf, 3), fl)
