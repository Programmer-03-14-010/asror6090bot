"""To'liq OMR pipeline: rasm -> sifat -> markerlar -> warp -> doiralar -> ID -> javoblar -> (OCR)."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import cv2
import numpy as np

from .answer_reader import AnswerResult, read_answers
from .bubble_detection import refine_group, ring_response, sample_fill
from .config import OMRConfig
from .id_reader import IDResult, read_digit_grid
from .image_quality import laplacian_sharpness, lighting_stats, pre_checks, preview_hints
from .ocr_name import OCREngine, prepare_name_crop
from .perspective import find_markers, rotation_degrees, warp_to_canvas
from .preprocess import limit_size, normalize_illumination, to_gray
from .template import SheetTemplate, default_template

MAX_INPUT_DIM = 3200


@dataclass
class ScanOutput:
    valid: bool
    invalid_reasons: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    metrics: Dict[str, float] = field(default_factory=dict)
    student_id: Optional[IDResult] = None
    test_id: Optional[IDResult] = None
    answers: List[AnswerResult] = field(default_factory=list)
    name_text: str = ""
    name_conf: float = 0.0
    warped: Optional[np.ndarray] = None
    timings: Dict[str, float] = field(default_factory=dict)

    def summary(self) -> dict:
        from collections import Counter
        c = Counter(a.status for a in self.answers)
        return {"valid": self.valid, "invalid_reasons": self.invalid_reasons, "warnings": self.warnings,
                "student_id": self.student_id.value if self.student_id else None,
                "test_id": self.test_id.value if self.test_id else None,
                "counts": dict(c), "metrics": self.metrics}


def _group_slices(tpl: SheetTemplate, band: int):
    """Javob bloklarini qator bandlariga bo'ladi: [(q_start, q_end), ...] (0-based, end exclusive)."""
    groups = []
    for b in tpl.blocks:
        s0 = b.first_q - 1
        for r0 in range(0, b.n_rows, band):
            a = s0 + r0
            z = min(s0 + r0 + band, s0 + b.n_rows, tpl.n_questions)
            if a < z:
                groups.append((a, z))
    return groups


def scan_image(img_bgr: np.ndarray, cfg: Optional[OMRConfig] = None, tpl: Optional[SheetTemplate] = None,
               ocr: Optional[OCREngine] = None) -> ScanOutput:
    cfg = cfg or OMRConfig()
    tpl = tpl or default_template()
    out = ScanOutput(valid=False)
    t0 = time.perf_counter()

    def tick(name: str, t_start: float) -> float:
        now = time.perf_counter()
        out.timings[name] = round((now - t_start) * 1000, 1)
        return now

    img, _ = limit_size(img_bgr, MAX_INPUT_DIM)
    gray = to_gray(img)
    t = tick("decode", t0)

    # 1) tezkor sifat
    issues, m = pre_checks(gray, cfg)
    out.metrics.update(m)
    if "LOW_RESOLUTION" in issues:
        out.invalid_reasons.append("LOW_RESOLUTION")
        return out
    if m["mean_brightness"] < cfg.min_brightness:
        out.invalid_reasons.append("TOO_DARK")
    if m["overexposed_frac"] > cfg.max_overexposed_frac and m.get("dark_frac", 0.0) < 0.004:
        out.invalid_reasons.append("OVEREXPOSED")
    if out.invalid_reasons:
        return out

    # 2) markerlar
    mk = find_markers(gray, tpl, border=cfg.marker_border_margin_px)
    t = tick("markers", t)
    out.metrics["marker_candidates"] = mk.n_candidates
    out.metrics["layout_score"] = round(mk.layout_score, 3)
    if not mk.ok:
        out.invalid_reasons.append({"CROPPED": "CROPPED"}.get(mk.reason, "NO_SHEET"))
        return out
    rot = abs((rotation_degrees(mk.points) + 45) % 90 - 45)
    out.metrics["rotation_deg"] = round(float(rot), 1)
    if rot > cfg.max_rotation_deg:
        out.invalid_reasons.append("TILTED")
        return out
    if rot > 20:
        out.warnings.append("TILTED")

    # 3) perspektiva
    warped = warp_to_canvas(img, mk.points, tpl)
    wg = to_gray(warped)
    t = tick("warp", t)

    # 4) yoritilish tekislash
    norm, bg = normalize_illumination(wg, feature_px=int(tpl.mm(5)))
    dark = 1.0 - norm.astype(np.float32) / 255.0
    light = lighting_stats(bg, margin=int(tpl.mm(12)))
    out.metrics.update({k: round(v, 3) for k, v in light.items()})
    if light["uneven"] > cfg.max_uneven_lighting:
        out.warnings.append("UNEVEN_LIGHTING")
    t = tick("normalize", t)

    # 5) halqa-javob bo'yicha moslashtirish (blok/band bo'yicha)
    r = tpl.radius_px
    R = ring_response(dark, r)
    ans_c = tpl.answer_centers().copy()               # (90,4,2)
    sid_c = tpl.digit_centers(tpl.student_id).copy()  # (nc,10,2)
    tid_c = tpl.digit_centers(tpl.test_id).copy()
    scores = []
    for (a, z) in _group_slices(tpl, cfg.row_band):
        pts = ans_c[a:z].reshape(-1, 2)
        dx, dy, best, base = refine_group(R, pts, cfg.align_search_px)
        ans_c[a:z] += np.array([dx, dy], np.float32)
        scores.append(best)
    for arr in (sid_c, tid_c):
        dx, dy, best, base = refine_group(R, arr.reshape(-1, 2), cfg.align_search_px)
        arr += np.array([dx, dy], np.float32)
        scores.append(best)
    ring_score = float(np.mean(scores))
    out.metrics["ring_score"] = round(ring_score, 3)
    out.metrics["ring_score_min"] = round(float(np.min(scores)), 3)
    out.metrics["sharpness_lap"] = round(laplacian_sharpness(wg, 1000), 2)
    t = tick("align", t)
    if ring_score < cfg.min_alignment_score or float(np.min(scores)) < cfg.min_alignment_score * 0.5:
        out.invalid_reasons.append("BLURRY_OR_MISALIGNED")
        out.warped = warped
        return out

    # 6) doira o'lchash: ichki disk (0.60r) va kengroq disk (0.80r); qisman bo'yalgan belgi
    #    markazdan chetda bo'lsa ham bo'sh deb hisoblanmasligi uchun ikkalasining kattasi olinadi
    groups = [ans_c.reshape(-1, 2), sid_c.reshape(-1, 2), tid_c.reshape(-1, 2)]
    fills_all = []
    for ratio in (tpl.inner_ratio, cfg.wide_ratio):
        parts = [sample_fill(dark, g, ratio * r) for g in groups]
        base_r = float(np.median(np.concatenate(parts)))
        out.metrics[f"baseline_{ratio:.2f}"] = round(base_r, 4)
        fills_all.append([np.clip(p_ - base_r, 0, 1) for p_ in parts])
    fa_, fs_, ft_ = [np.maximum(fills_all[0][i], fills_all[1][i]) for i in range(3)]
    fa = fa_.reshape(tpl.n_questions, len(tpl.options))
    fs = fs_.reshape(sid_c.shape[0], 10)
    ft = ft_.reshape(tid_c.shape[0], 10)
    t = tick("sample", t)

    # 7) qarorlar
    out.answers = read_answers(fa, tpl, cfg)
    out.student_id = read_digit_grid(fs, cfg)
    out.test_id = read_digit_grid(ft, cfg)
    tick("decide", t)

    # 8) ism OCR (ixtiyoriy)
    if ocr is not None:
        t1 = time.perf_counter()
        try:
            crop = prepare_name_crop(norm, tpl.name_box_px())
            out.name_text, out.name_conf = ocr.read(crop)
        except Exception as e:  # OCR xatosi skanerni to'xtatmasin
            out.warnings.append(f"OCR_FAILED:{type(e).__name__}")
        out.timings["ocr"] = round((time.perf_counter() - t1) * 1000, 1)

    out.warped = warped
    out.valid = True
    out.timings["total"] = round((time.perf_counter() - t0) * 1000, 1)
    return out


def preview_frame(img_bgr: np.ndarray, cfg: Optional[OMRConfig] = None, tpl: Optional[SheetTemplate] = None) -> dict:
    """Jonli kamera uchun yengil tekshiruv. Nuqtalar 0..1 ga normallashtirilgan."""
    cfg = cfg or OMRConfig()
    tpl = tpl or default_template()
    img, _ = limit_size(img_bgr, 800)
    gray = to_gray(img)
    h, w = gray.shape
    mk = find_markers(gray, tpl, border=cfg.marker_border_margin_px, work_max=800)
    hints, ready, metrics = preview_hints(gray, mk.ok, mk.reason, mk.points, cfg)
    quad = None
    if mk.ok and mk.points is not None:
        quad = [[round(float(x) / w, 4), round(float(y) / h, 4)] for x, y in mk.points]
    return {"found": mk.ok, "quad": quad, "hints": hints, "ready": ready,
            "metrics": {k: round(float(v), 2) for k, v in metrics.items()}}