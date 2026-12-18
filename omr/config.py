"""OMR sozlamalari. Chegaralar real titul suratlari bilan kalibrlanishi kerak
(scripts/evaluate_omr.py). Admin ularni app_settings orqali o'zgartira oladi."""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields


@dataclass
class OMRConfig:
    # --- doira qarori (fill = ichki disk o'rtacha qoraligi - baza) ---
    mark_threshold: float = 0.35      # shundan yuqori: bo'yalgan
    empty_threshold: float = 0.15     # shundan past: bo'sh
    dominance_ratio: float = 0.5      # ikkinchi doira birinchining shu ulushidan oshsa -> UNCERTAIN
    min_confidence: float = 0.55      # bundan past ishonchlilik -> UNCERTAIN
    id_min_confidence: float = 0.60   # ID ustunlari uchun qattiqroq

    # --- rasm sifati ---
    min_short_side_px: int = 900
    min_brightness: float = 70.0      # varaq o'rtacha yorqinligi (0-255)
    max_overexposed_frac: float = 0.55
    min_sharpness: float = 0.30       # halqa javobi bo'yicha (kalibrlanadi)
    min_alignment_score: float = 0.10 # halqa-javob o'rtachasi (moslashuvdan keyin); real suratlarda kalibrlang
    max_uneven_lighting: float = 0.60 # ogohlantirish (xato emas)
    max_rotation_deg: float = 40.0
    marker_border_margin_px: int = 3

    # --- moslashtirish ---
    align_search_px: int = 10
    row_band: int = 10                # blokni shuncha qatorli bandlarga bo'lib alohida moslash

    wide_ratio: float = 0.80           # kengroq o'lchov diski (qisman bo'yash uchun)

    # --- ism OCR ---
    name_match_threshold: float = 0.80
    name_partial_threshold: float = 0.55

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict | None) -> "OMRConfig":
        d = d or {}
        names = {f.name for f in fields(OMRConfig)}
        return OMRConfig(**{k: v for k, v in d.items() if k in names})
