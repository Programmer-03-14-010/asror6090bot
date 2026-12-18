"""Doiralarni o'lchash: halqa-javob orqali moslashtirish va ichki disk qoralik darajasi."""
from __future__ import annotations

from typing import Dict, List, Tuple

import cv2
import numpy as np


def ring_kernel(r: float) -> np.ndarray:
    half = int(np.ceil(1.9 * r))
    yy, xx = np.mgrid[-half:half + 1, -half:half + 1]
    d = np.sqrt(xx ** 2 + yy ** 2)
    ring = ((d >= r - 0.14 * r) & (d <= r + 0.14 * r)).astype(np.float32)
    outer = ((d >= 1.30 * r) & (d <= 1.60 * r)).astype(np.float32)
    k = ring / max(ring.sum(), 1) - outer / max(outer.sum(), 1)
    return k


def ring_response(dark: np.ndarray, r: float) -> np.ndarray:
    return cv2.filter2D(dark.astype(np.float32), cv2.CV_32F, ring_kernel(r), borderType=cv2.BORDER_REPLICATE)


def refine_group(R: np.ndarray, centers: np.ndarray, search: int) -> Tuple[float, float, float, float]:
    """centers (M,2). Qaytaradi: dx, dy, eng yaxshi o'rtacha javob, 0-siljishdagi javob."""
    H, W = R.shape
    xs = np.clip(np.round(centers[:, 0]).astype(int), 0, W - 1)
    ys = np.clip(np.round(centers[:, 1]).astype(int), 0, H - 1)
    n = 2 * search + 1
    grid = np.zeros((n, n), np.float32)
    for iy, dy in enumerate(range(-search, search + 1)):
        yy = np.clip(ys + dy, 0, H - 1)
        for ix, dx in enumerate(range(-search, search + 1)):
            xx = np.clip(xs + dx, 0, W - 1)
            grid[iy, ix] = R[yy, xx].mean()
    iy, ix = np.unravel_index(np.argmax(grid), grid.shape)

    def parab(a, b, c):
        den = a - 2 * b + c
        return 0.0 if abs(den) < 1e-9 else 0.5 * (a - c) / den

    sx = parab(grid[iy, ix - 1], grid[iy, ix], grid[iy, ix + 1]) if 0 < ix < n - 1 else 0.0
    sy = parab(grid[iy - 1, ix], grid[iy, ix], grid[iy + 1, ix]) if 0 < iy < n - 1 else 0.0
    return (ix - search + sx, iy - search + sy, float(grid[iy, ix]), float(grid[search, search]))


_MASKS: Dict[int, np.ndarray] = {}


def _disk(r: int) -> np.ndarray:
    if r not in _MASKS:
        yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
        _MASKS[r] = (xx ** 2 + yy ** 2 <= r * r)
    return _MASKS[r]


def sample_fill(dark: np.ndarray, centers: np.ndarray, r_inner: float) -> np.ndarray:
    """Har bir doira ichki diskida o'rtacha qoralik (0..1). centers (N,2) -> (N,)."""
    ri = max(2, int(round(r_inner)))
    mask = _disk(ri)
    H, W = dark.shape
    out = np.zeros(len(centers), np.float32)
    for i, (cx, cy) in enumerate(centers):
        x, y = int(round(cx)), int(round(cy))
        x0, y0, x1, y1 = x - ri, y - ri, x + ri + 1, y + ri + 1
        if x0 < 0 or y0 < 0 or x1 > W or y1 > H:
            out[i] = 0.0
            continue
        patch = dark[y0:y1, x0:x1]
        out[i] = float(patch[mask].mean())
    return out
