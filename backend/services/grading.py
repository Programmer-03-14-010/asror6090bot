"""Tekshirish: har bir savol bitta status. Noaniq javob hech qachon avtomatik 'noto'g'ri' emas."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence

ANSWERED, BLANK, MULTIPLE, UNCERTAIN = "ANSWERED", "BLANK", "MULTIPLE_MARK", "UNCERTAIN"
VALID = {ANSWERED, BLANK, MULTIPLE, UNCERTAIN}


@dataclass
class GradeResult:
    total: int
    correct: int
    incorrect: int
    blank: int
    multiple: int
    uncertain: int
    percent: float
    per_question: List[dict]

    @property
    def resolved(self) -> bool:
        return self.uncertain == 0


def grade(key: Sequence[str], statuses: Sequence[str], answers: Sequence[Optional[str]]) -> GradeResult:
    n = len(key)
    if not (len(statuses) == len(answers) == n):
        raise ValueError("savollar soni mos emas")
    c = w = b = m = u = 0
    pq = []
    for i in range(n):
        st, ans = statuses[i], answers[i]
        if st not in VALID:
            raise ValueError(f"noma'lum status: {st}")
        if st == ANSWERED:
            if ans is None:
                raise ValueError("ANSWERED javobsiz")
            ok = ans == key[i]
            c += ok
            w += (not ok)
            res = "correct" if ok else "incorrect"
        elif st == BLANK:
            b += 1; res = "blank"
        elif st == MULTIPLE:
            m += 1; res = "multiple"
        else:
            u += 1; res = "uncertain"
        pq.append({"q": i + 1, "status": st, "answer": ans, "result": res})
    if w != n - c - b - m - u:   # formula faqat barcha statuslar aniq bo'lganda ishlaydi -- tekshiruv
        raise AssertionError("hisob mos kelmadi")
    return GradeResult(n, c, w, b, m, u, round(c / n * 100, 2) if n else 0.0, pq)
