"""ID maydoni (raqamli bubble-grid) o'qish va Luhn tekshiruvi."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

import numpy as np

from .config import OMRConfig
from .confidence import Status, decide


def luhn_check_digit(payload: str) -> str:
    total, alt = 0, True
    for ch in reversed(payload):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return str((10 - total % 10) % 10)


def luhn_valid(code: str) -> bool:
    return len(code) >= 2 and code.isdigit() and luhn_check_digit(code[:-1]) == code[-1]


@dataclass
class IDResult:
    value: Optional[str]          # faqat hamma ustun aniq bo'lsa
    ok: bool
    columns: List[dict]


def read_digit_grid(fills: np.ndarray, cfg: OMRConfig) -> IDResult:
    """fills: (n_cols, 10)."""
    digits, cols, ok = [], [], True
    for c in range(fills.shape[0]):
        d = decide(fills[c], cfg, min_conf=cfg.id_min_confidence)
        cols.append({"col": c, "status": d.status.value, "digit": d.index, "confidence": d.confidence})
        if d.status == Status.ANSWERED and d.index is not None:
            digits.append(str(d.index))
        else:
            ok = False
            digits.append("?")
    return IDResult("".join(digits) if ok else None, ok, cols)
