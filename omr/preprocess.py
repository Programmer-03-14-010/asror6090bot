"""Umumiy rasm yordamchilari: kulrang, kichraytirish, yoritilishni tekislash."""
from __future__ import annotations

import cv2
import numpy as np


def to_gray(img: np.ndarray) -> np.ndarray:
    if img.ndim == 2:
        return img
    if img.shape[2] == 4:
        img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def limit_size(img: np.ndarray, max_dim: int) -> tuple[np.ndarray, float]:
    h, w = img.shape[:2]
    s = min(1.0, max_dim / float(max(h, w)))
    if s < 1.0:
        img = cv2.resize(img, (int(round(w * s)), int(round(h * s))), interpolation=cv2.INTER_AREA)
    return img, s


def _odd(n: int) -> int:
    n = max(3, int(n))
    return n if n % 2 == 1 else n + 1


def estimate_background(gray: np.ndarray, feature_px: int) -> np.ndarray:
    """Qog'oz yorqinligi xaritasi (float32, gray bilan bir xil o'lcham).

    feature_px -- yo'qotilishi kerak bo'lgan eng katta belgi (doira/matn) o'lchami.
    """
    h, w = gray.shape
    f = 3
    small = cv2.resize(gray, (max(8, w // f), max(8, h // f)), interpolation=cv2.INTER_AREA)
    k = _odd(feature_px * 1.5 / f)
    se = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    bg = cv2.dilate(small, se)
    bg = cv2.medianBlur(bg, 5)
    bg = cv2.GaussianBlur(bg, (0, 0), sigmaX=max(2.0, k / 3.0))
    bg = cv2.resize(bg, (w, h), interpolation=cv2.INTER_LINEAR)
    return np.maximum(bg.astype(np.float32), 1.0)


def normalize_illumination(gray: np.ndarray, feature_px: int = 40) -> tuple[np.ndarray, np.ndarray]:
    """(norm, bg): norm -- qog'oz ~255 ga keltirilgan uint8; bg -- yorqinlik xaritasi."""
    bg = estimate_background(gray, feature_px)
    norm = np.clip(gray.astype(np.float32) / bg * 255.0, 0, 255).astype(np.uint8)
    return norm, bg
