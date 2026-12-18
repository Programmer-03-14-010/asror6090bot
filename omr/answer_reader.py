from __future__ import annotations

from dataclasses import dataclass
from typing import List

import numpy as np

from .config import OMRConfig
from .confidence import Decision, Status, decide
from .template import SheetTemplate


@dataclass
class AnswerResult:
    question: int          # 1-based
    status: str
    answer: str | None
    confidence: float
    fills: list


def read_answers(fills: np.ndarray, tpl: SheetTemplate, cfg: OMRConfig) -> List[AnswerResult]:
    """fills: (n_questions, n_options). Variantlar tartibi shablondan olinadi (taxmin yo'q)."""
    out: List[AnswerResult] = []
    for q in range(tpl.n_questions):
        d: Decision = decide(fills[q], cfg)
        ans = tpl.options[d.index] if d.index is not None else None
        out.append(AnswerResult(q + 1, d.status.value, ans, d.confidence, d.fills))
    return out
