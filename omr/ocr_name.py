"""Ism-familiya OCR (ixtiyoriy dvigatel) va botdagi ism bilan solishtirish."""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Optional, Protocol, Tuple

import cv2
import numpy as np

_CYR = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j", "з": "z", "и": "i",
        "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
        "у": "u", "ф": "f", "х": "x", "ц": "ts", "ч": "ch", "ш": "sh", "ъ": "", "ь": "", "э": "e", "ю": "yu",
        "я": "ya", "ў": "o", "қ": "q", "ғ": "g", "ҳ": "h"}


def normalize_name(s: str) -> str:
    s = (s or "").lower()
    s = "".join(_CYR.get(ch, ch) for ch in s)
    s = re.sub(r"[ʻʼ’‘`'´]", "", s)
    s = s.replace("0", "o").replace("1", "i")           # OCR odatiy chalkashliklari
    s = re.sub(r"[^a-z\s]", " ", s)
    toks = sorted(t for t in s.split() if t)
    return " ".join(toks)


def compare_names(registered: str, ocr_text: str, match: float = 0.80, partial: float = 0.55) -> Tuple[str, float]:
    a, b = normalize_name(registered), normalize_name(ocr_text)
    if not b:
        return "UNREADABLE", 0.0
    score = SequenceMatcher(None, a, b).ratio()
    if score >= match:
        return "MATCH", round(score, 3)
    if score >= partial:
        return "PARTIAL", round(score, 3)
    return "MISMATCH", round(score, 3)


class OCREngine(Protocol):
    name: str

    def read(self, img_gray: np.ndarray) -> Tuple[str, float]: ...


def prepare_name_crop(norm_gray: np.ndarray, box: Tuple[int, int, int, int], inset: int = 9) -> np.ndarray:
    x0, y0, x1, y1 = box
    crop = norm_gray[y0 + inset:y1 - inset, x0 + inset:x1 - inset]
    ink = (crop < 150).astype(np.uint8) * 255
    ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((2, 2), np.uint8))
    out = 255 - ink
    out = cv2.resize(out, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    out = cv2.copyMakeBorder(out, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
    return out


class TesseractEngine:
    name = "tesseract"

    def __init__(self, lang: str = "eng"):
        import pytesseract  # noqa
        self.pt = pytesseract
        self.lang = lang
        self.pt.get_tesseract_version()

    def read(self, img: np.ndarray) -> Tuple[str, float]:
        cfg = "--psm 7 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
        d = self.pt.image_to_data(img, lang=self.lang, config=cfg, output_type=self.pt.Output.DICT)
        words, confs = [], []
        for t, c in zip(d["text"], d["conf"]):
            if t.strip():
                words.append(t.strip())
                try:
                    confs.append(max(0.0, float(c)) / 100.0)
                except ValueError:
                    pass
        return " ".join(words), (float(np.mean(confs)) if confs else 0.0)


class EasyOCREngine:
    """Qo'lda yozilgan matn uchun yaxshiroq. `pip install easyocr` (og'ir, torch kerak)."""
    name = "easyocr"

    def __init__(self, langs=("en",)):
        import easyocr
        self.reader = easyocr.Reader(list(langs), gpu=False)

    def read(self, img: np.ndarray) -> Tuple[str, float]:
        res = self.reader.readtext(img, detail=1, paragraph=False)
        if not res:
            return "", 0.0
        return " ".join(r[1] for r in res), float(np.mean([r[2] for r in res]))


def make_engine(kind: str = "tesseract") -> Optional[OCREngine]:
    try:
        if kind == "easyocr":
            return EasyOCREngine()
        if kind == "tesseract":
            return TesseractEngine()
    except Exception:
        return None
    return None
