"""Titul varag'i shabloni (geometriya).

Bitta manba: bir xil raqamlar ham PDF chizishda (omr/sheet_pdf.py), ham skanerlashda
ishlatiladi. Hamma o'lchamlar millimetrda (A4, chap-yuqori burchakdan). Shablonni JSON
orqali almashtirish mumkin (config/templates/*.json) -- real titul namunasi kelganda
faqat shu fayl o'zgaradi, kod emas.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List, Tuple

import numpy as np


@dataclass
class MarkerSpec:
    cx: float
    cy: float
    side: float


@dataclass
class DigitGridSpec:
    name: str
    x0: float          # birinchi ustun markazi
    y0: float          # birinchi qator (0 raqami) markazi
    col_pitch: float
    row_pitch: float
    n_cols: int
    n_rows: int = 10   # 0..9


@dataclass
class AnswerBlockSpec:
    first_q: int       # 1-based
    n_rows: int
    x0: float          # A doira markazi
    y0: float          # birinchi qator markazi
    row_pitch: float
    opt_pitch: float
    number_x: float    # savol raqami o'ng chegarasi (faqat chizish uchun)


@dataclass
class SheetTemplate:
    name: str = "A4-90-v1"
    version: int = 1
    page_w: float = 210.0
    page_h: float = 297.0
    px_per_mm: float = 6.0
    bubble_radius_mm: float = 2.3
    inner_ratio: float = 0.60
    n_questions: int = 90
    options: List[str] = field(default_factory=lambda: ["A", "B", "C", "D"])
    # tartib: TL (katta), TR, BR, BL
    markers: List[MarkerSpec] = field(default_factory=list)
    student_id: DigitGridSpec = None  # type: ignore
    test_id: DigitGridSpec = None  # type: ignore
    blocks: List[AnswerBlockSpec] = field(default_factory=list)
    name_box: Tuple[float, float, float, float] = (20.0, 40.0, 190.0, 52.0)

    # ---------------- hosila o'lchamlar ----------------
    @property
    def canvas_size(self) -> Tuple[int, int]:
        """(W, H) piksel -- normallashtirilgan titul o'lchami."""
        return int(round(self.page_w * self.px_per_mm)), int(round(self.page_h * self.px_per_mm))

    @property
    def radius_px(self) -> float:
        return self.bubble_radius_mm * self.px_per_mm

    def mm(self, v: float) -> float:
        return v * self.px_per_mm

    def marker_centers_px(self) -> np.ndarray:
        return np.array([[self.mm(m.cx), self.mm(m.cy)] for m in self.markers], dtype=np.float32)

    def answer_centers(self) -> np.ndarray:
        """(n_questions, n_options, 2) px -- (x, y)."""
        out = np.zeros((self.n_questions, len(self.options), 2), dtype=np.float32)
        for b in self.blocks:
            for r in range(b.n_rows):
                q = b.first_q - 1 + r
                if q >= self.n_questions:
                    continue
                for o in range(len(self.options)):
                    out[q, o] = (self.mm(b.x0 + o * b.opt_pitch), self.mm(b.y0 + r * b.row_pitch))
        return out

    def block_index_of_question(self, q0: int) -> int:
        for i, b in enumerate(self.blocks):
            if b.first_q - 1 <= q0 < b.first_q - 1 + b.n_rows:
                return i
        raise IndexError(q0)

    def digit_centers(self, grid: DigitGridSpec) -> np.ndarray:
        """(n_cols, 10, 2) px."""
        out = np.zeros((grid.n_cols, grid.n_rows, 2), dtype=np.float32)
        for c in range(grid.n_cols):
            for r in range(grid.n_rows):
                out[c, r] = (self.mm(grid.x0 + c * grid.col_pitch), self.mm(grid.y0 + r * grid.row_pitch))
        return out

    def name_box_px(self) -> Tuple[int, int, int, int]:
        x0, y0, x1, y1 = self.name_box
        return int(self.mm(x0)), int(self.mm(y0)), int(self.mm(x1)), int(self.mm(y1))

    def row_box_px(self, q0: int, pad_mm: float = 1.6) -> Tuple[int, int, int, int]:
        """Savol qatorining (raqam + 4 doira) kesim to'rtburchagi -- admin review uchun."""
        b = self.blocks[self.block_index_of_question(q0)]
        r = q0 - (b.first_q - 1)
        y = b.y0 + r * b.row_pitch
        x_left = b.number_x - 8.0
        x_right = b.x0 + 3 * b.opt_pitch + self.bubble_radius_mm + 2.0
        return (int(self.mm(x_left)), int(self.mm(y - self.bubble_radius_mm - pad_mm)),
                int(self.mm(x_right)), int(self.mm(y + self.bubble_radius_mm + pad_mm)))

    # ---------------- JSON ----------------
    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")

    @staticmethod
    def from_dict(d: dict) -> "SheetTemplate":
        d = dict(d)
        d["markers"] = [MarkerSpec(**m) for m in d["markers"]]
        d["student_id"] = DigitGridSpec(**d["student_id"])
        d["test_id"] = DigitGridSpec(**d["test_id"])
        d["blocks"] = [AnswerBlockSpec(**b) for b in d["blocks"]]
        d["name_box"] = tuple(d["name_box"])
        return SheetTemplate(**d)

    @staticmethod
    def from_json(path: str | Path) -> "SheetTemplate":
        return SheetTemplate.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


SUPPORTED_SIZES = (60, 90)


def default_template(student_id_digits: int = 4, test_id_digits: int = 4, n_questions: int = 90) -> SheetTemplate:
    """Standart A4 shablon: 90 savol = 3 blok x 30 qator, 60 savol = 3 blok x 20 qator.

    Markerlar, ID gridlari va bloklarning x/y koordinatalari ikkala o'lchamda bir xil;
    farqi faqat har blokdagi qatorlar soni.
    """
    if n_questions not in SUPPORTED_SIZES:
        raise ValueError(f"n_questions {SUPPORTED_SIZES} dan biri bo'lishi kerak")
    rows = n_questions // 3
    t = SheetTemplate()
    t.n_questions = n_questions
    t.name = f"A4-{n_questions}-v1"
    t.markers = [
        MarkerSpec(12, 12, 12),      # TL -- katta (yo'nalishni aniqlaydi)
        MarkerSpec(198, 12, 8),      # TR
        MarkerSpec(198, 285, 8),     # BR
        MarkerSpec(12, 285, 8),      # BL
    ]
    t.student_id = DigitGridSpec("student_id", x0=30, y0=66, col_pitch=7, row_pitch=5.2, n_cols=student_id_digits)
    t.test_id = DigitGridSpec("test_id", x0=100, y0=66, col_pitch=7, row_pitch=5.2, n_cols=test_id_digits)
    t.blocks = [
        AnswerBlockSpec(first_q=1 + i * rows, n_rows=rows, x0=x0 + 14, y0=128.0, row_pitch=5.0,
                        opt_pitch=8.0, number_x=x0 + 8)
        for i, x0 in enumerate((20.0, 82.0, 144.0))
    ]
    return t


def load_template(path: str | Path | None = None, n_questions: int = 90, student_id_digits: int = 4) -> SheetTemplate:
    if path and Path(path).exists():
        t = SheetTemplate.from_json(path)
        if t.n_questions != n_questions:
            raise ValueError(f"{path}: shablon {t.n_questions} savollik, kutilgani {n_questions}")
        return t
    return default_template(student_id_digits=student_id_digits, n_questions=n_questions)
