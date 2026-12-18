"""Registratsiya markerlarini topish va perspektivani tuzatish."""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import List, Optional

import cv2
import numpy as np

from .preprocess import _odd, to_gray
from .template import SheetTemplate


@dataclass
class MarkerFind:
    ok: bool
    points: Optional[np.ndarray] = None      # (4,2) TL,TR,BR,BL -- asl rasm koordinatalarida
    reason: str = ""                          # NO_MARKERS | CROPPED | LAYOUT_MISMATCH
    n_candidates: int = 0
    touching_border: bool = False
    layout_score: float = 0.0
    sizes: List[float] = field(default_factory=list)


def _order_clockwise(pts: np.ndarray) -> np.ndarray:
    c = pts.mean(axis=0)
    ang = np.arctan2(pts[:, 1] - c[1], pts[:, 0] - c[0])
    return pts[np.argsort(ang)]          # tasvirda (y pastga) soat yo'nalishi


def _candidates(gray: np.ndarray, border: int):
    h, w = gray.shape
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    bs = _odd(0.12 * min(h, w))
    th = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, bs, 14)
    th = cv2.morphologyEx(th, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    cnts, _ = cv2.findContours(th, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    big = float(max(h, w))
    lo, hi = (0.010 * big) ** 2, (0.14 * big) ** 2
    cands, touching = [], False
    for c in cnts:
        area = cv2.contourArea(c)
        if area < lo or area > hi:
            continue
        (cx, cy), (rw, rh), _ = cv2.minAreaRect(c)
        if min(rw, rh) < 3:
            continue
        aspect = max(rw, rh) / min(rw, rh)
        if aspect > 1.7:
            continue
        rect_fill = area / (rw * rh)
        if rect_fill < 0.80:
            continue
        peri = cv2.arcLength(c, True)
        if len(cv2.approxPolyDP(c, 0.045 * peri, True)) > 5:   # doira/harf emas, to'rtburchak
            continue
        hull = cv2.convexHull(c)
        if area / max(cv2.contourArea(hull), 1.0) < 0.90:
            continue
        x, y, bw, bh = cv2.boundingRect(c)
        if x <= border or y <= border or x + bw >= w - border or y + bh >= h - border:
            touching = True
            continue
        pad = max(3, int(0.28 * max(bw, bh)))
        x0, y0 = max(0, x - pad), max(0, y - pad)
        x1, y1 = min(w, x + bw + pad), min(h, y + bh + pad)
        crop = th[y0:y1, x0:x1]
        ring_area = crop.size - bw * bh
        if ring_area <= 0:
            continue
        ring_fg = (cv2.countNonZero(crop) - cv2.countNonZero(th[y:y + bh, x:x + bw])) / ring_area
        if ring_fg > 0.30:
            continue
        m = cv2.moments(c)
        if m["m00"] <= 0:
            continue
        cands.append({"c": np.array([m["m10"] / m["m00"], m["m01"] / m["m00"]], np.float32),
                      "side": float(np.sqrt(rw * rh)), "area": area, "fill": rect_fill})
    return cands, touching


def _quad_ok(pts: np.ndarray) -> bool:
    poly = _order_clockwise(pts).astype(np.float32).reshape(-1, 1, 2)
    return bool(cv2.isContourConvex(poly))


def _homography(src: np.ndarray, tpl: SheetTemplate) -> np.ndarray:
    return cv2.getPerspectiveTransform(src.astype(np.float32), tpl.marker_centers_px())


def _layout_score(gray: np.ndarray, src: np.ndarray, tpl: SheetTemplate) -> float:
    """Markerlar kutilgan joyda, kutilgan o'lchamda ('to'liq qora kvadrat + atrofi oq') ekanini baholaydi.

    Eng yomon marker bo'yicha 0..1. To'g'ri yo'nalish va to'g'ri to'rtlikda ~0.9+, noto'g'ri yo'nalish,
    soxta kandidat yoki kesilgan titulda keskin past.
    """
    ppm = 3.0
    k = ppm / tpl.px_per_mm
    S = np.array([[k, 0, 0], [0, k, 0], [0, 0, 1]], np.float64)
    H = S @ cv2.getPerspectiveTransform(src.astype(np.float32), tpl.marker_centers_px()).astype(np.float64)
    size = (int(tpl.page_w * ppm), int(tpl.page_h * ppm))
    wp = cv2.warpPerspective(gray, H, size, flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REPLICATE)
    th = cv2.adaptiveThreshold(cv2.GaussianBlur(wp, (3, 3), 0), 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                               cv2.THRESH_BINARY_INV, 91, 12)
    worst = 1.0
    for m in tpl.markers:
        cx, cy = m.cx * ppm, m.cy * ppm
        half_in, half_o1, half_o2 = m.side * 0.46 * ppm, (m.side / 2 + 1.0) * ppm, (m.side / 2 + 3.0) * ppm
        x0, y0, x1, y1 = int(cx - half_o2), int(cy - half_o2), int(cx + half_o2), int(cy + half_o2)
        if x0 < 0 or y0 < 0 or x1 > size[0] or y1 > size[1]:
            return 0.0
        outer = th[y0:y1, x0:x1].astype(np.float32) / 255.0
        yy, xx = np.mgrid[y0:y1, x0:x1]
        dx, dy = np.abs(xx - cx), np.abs(yy - cy)
        cheb = np.maximum(dx, dy)
        fill = float(outer[cheb <= half_in].mean())
        halo_mask = (cheb >= half_o1) & (cheb <= half_o2)
        halo = float(outer[halo_mask].mean())
        worst = min(worst, fill, 1.0 - 2.0 * halo)
    return float(max(0.0, worst))


def find_markers(gray: np.ndarray, tpl: SheetTemplate, border: int = 3, work_max: int = 1400) -> MarkerFind:
    gray = to_gray(gray)
    h0, w0 = gray.shape
    s = min(1.0, work_max / float(max(h0, w0)))
    g = cv2.resize(gray, (int(w0 * s), int(h0 * s)), interpolation=cv2.INTER_AREA) if s < 1 else gray
    cands, touching = _candidates(g, border)
    if len(cands) < 4:
        return MarkerFind(False, None, "CROPPED" if touching else "NO_MARKERS", len(cands), touching)
    cands = sorted(cands, key=lambda c: -c["area"])[:12]
    combos = []
    for combo in itertools.combinations(range(len(cands)), 4):
        pts = np.array([cands[i]["c"] for i in combo], np.float32)
        sides = [cands[i]["side"] for i in combo]
        if max(sides) / max(min(sides), 1e-6) > 4.5 or not _quad_ok(pts):
            continue
        combos.append((cv2.contourArea(_order_clockwise(pts).reshape(-1, 1, 2)), combo))
    if not combos:
        return MarkerFind(False, None, "NO_MARKERS", len(cands), touching)
    combos.sort(key=lambda t: -t[0])
    best = None   # (score, pts_ordered, sides)
    for _, combo in combos[:20]:
        pts = _order_clockwise(np.array([cands[i]["c"] for i in combo], np.float32)) / s
        for rot in range(4):
            order = [(rot + i) % 4 for i in range(4)]
            sc = _layout_score(gray, pts[order], tpl)
            if best is None or sc > best[0] + 1e-6:
                best = (sc, pts[order].astype(np.float32), [cands[i]["side"] for i in combo])
    if best is None or best[0] < 0.80:
        return MarkerFind(False, None, "LAYOUT_MISMATCH", len(cands), touching, best[0] if best else 0.0)
    return MarkerFind(True, best[1], "", len(cands), touching, best[0], best[2])


def _refine_points(warped_gray: np.ndarray, src: np.ndarray, H: np.ndarray, tpl: SheetTemplate) -> np.ndarray:
    """Warp qilingan rasmda markerlar markazini aniqlab, manba nuqtalarini tuzatadi."""
    Hinv = np.linalg.inv(H)
    out = src.copy().astype(np.float64)
    th = cv2.adaptiveThreshold(cv2.GaussianBlur(warped_gray, (5, 5), 0), 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                               cv2.THRESH_BINARY_INV, 101, 14)
    for i, m in enumerate(tpl.markers):
        half = tpl.mm((m.side + 5.0) / 2)
        cx, cy = tpl.mm(m.cx), tpl.mm(m.cy)
        x0, y0, x1, y1 = int(cx - half), int(cy - half), int(cx + half), int(cy + half)
        win = th[max(0, y0):y1, max(0, x0):x1]
        if win.size == 0 or cv2.countNonZero(win) < 0.3 * tpl.mm(m.side) ** 2:
            continue
        mom = cv2.moments(win, binaryImage=True)
        if mom["m00"] <= 0:
            continue
        px, py = mom["m10"] / mom["m00"] + max(0, x0), mom["m01"] / mom["m00"] + max(0, y0)
        if abs(px - cx) > tpl.mm(2.5) or abs(py - cy) > tpl.mm(2.5):
            continue
        v = Hinv @ np.array([px, py, 1.0])
        out[i] = v[:2] / v[2]
    return out.astype(np.float32)


def warp_to_canvas(img: np.ndarray, pts: np.ndarray, tpl: SheetTemplate, refine: bool = True) -> np.ndarray:
    """Titulni standart o'lchamli (W,H) tekis rasmga keltiradi. img -- gray yoki BGR."""
    W, H = tpl.canvas_size
    src_pts = pts.astype(np.float32)
    # manba juda katta bo'lsa -- aliasing oldini olish uchun oldindan kichraytiramiz
    side_src = float(np.linalg.norm(src_pts[1] - src_pts[0]))
    side_dst = float(np.linalg.norm(tpl.marker_centers_px()[1] - tpl.marker_centers_px()[0]))
    ratio = side_src / max(side_dst, 1.0)
    if ratio > 1.6:
        f = 1.3 / ratio
        img = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
        src_pts = src_pts * f
    M = _homography(src_pts, tpl)
    warped = cv2.warpPerspective(img, M, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    if refine:
        g = to_gray(warped)
        new_src = _refine_points(g, src_pts, M, tpl)
        if np.max(np.abs(new_src - src_pts)) > 0.01:
            M2 = _homography(new_src, tpl)
            warped = cv2.warpPerspective(img, M2, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return warped


def rotation_degrees(pts: np.ndarray) -> float:
    """Yuqori chekka (TL->TR) ning gorizontaldan og'ishi (-180..180)."""
    d = pts[1] - pts[0]
    return float(np.degrees(np.arctan2(d[1], d[0])))
