"""Rasm sifatini tekshirish: o'lcham, yorug'lik, xiralik, notekis yoritilish, kesilish."""
from __future__ import annotations

from typing import Dict, List, Tuple

import cv2
import numpy as np

from .config import OMRConfig
from .preprocess import to_gray


def laplacian_sharpness(gray: np.ndarray, width: int = 1000) -> float:
    h, w = gray.shape
    if w != width:
        gray = cv2.resize(gray, (width, int(h * width / w)), interpolation=cv2.INTER_AREA)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def pre_checks(gray: np.ndarray, cfg: OMRConfig) -> Tuple[List[str], Dict[str, float]]:
    """Titul topilmasdan oldingi tezkor tekshiruvlar."""
    h, w = gray.shape
    issues: List[str] = []
    m: Dict[str, float] = {"width": w, "height": h}
    if min(h, w) < cfg.min_short_side_px:
        issues.append("LOW_RESOLUTION")
    small = cv2.resize(gray, (max(32, w // 8), max(32, h // 8)), interpolation=cv2.INTER_AREA)
    m["mean_brightness"] = float(small.mean())
    m["overexposed_frac"] = float((small >= 250).mean())
    # Qora (<80) piksellar ulushi: toza oq fon + aniq qora markerlar bo'lsa (masalan, raqamli titul)
    # bu yuqori bo'ladi; haqiqiy yorug'lik urgan (glare) rasmda esa qora qolmaydi.
    m["dark_frac"] = float((small < 80).mean())
    return issues, m


def preview_hints(gray: np.ndarray, found_ok: bool, reason: str, quad: np.ndarray | None,
                  cfg: OMRConfig) -> Tuple[List[str], bool, Dict[str, float]]:
    """Jonli kamera ko'rsatmalari. Qaytaradi: (hints, ready, metrics)."""
    h, w = gray.shape
    hints: List[str] = []
    m: Dict[str, float] = {}
    mean_b = float(gray.mean())
    m["brightness"] = mean_b
    if mean_b < cfg.min_brightness:
        hints.append("TOO_DARK")
    if float((gray >= 250).mean()) > cfg.max_overexposed_frac:
        hints.append("TOO_BRIGHT")
    if not found_ok:
        hints.append({"CROPPED": "CROPPED"}.get(reason, "NO_SHEET"))
        return hints, False, m
    assert quad is not None
    area = cv2.contourArea(quad.reshape(-1, 1, 2).astype(np.float32))
    cover = area / float(h * w)
    m["coverage"] = cover
    if cover < 0.30:
        hints.append("TOO_FAR")
    sharp = laplacian_sharpness(gray, 640)
    m["sharpness"] = sharp
    if sharp < 8.0:
        hints.append("BLURRY")
    d = quad[1] - quad[0]
    dev = abs((np.degrees(np.arctan2(d[1], d[0])) + 45) % 90 - 45)
    m["rotation_deg"] = float(dev)
    if dev > 25:
        hints.append("TILTED")
    ready = not hints
    return hints, ready, m


def lighting_stats(bg: np.ndarray, margin: int) -> Dict[str, float]:
    core = bg[margin:-margin, margin:-margin]
    med = float(np.median(core))
    p5, p95 = np.percentile(core, [5, 95])
    return {"paper_brightness": med, "uneven": float((p95 - p5) / max(med, 1.0))}