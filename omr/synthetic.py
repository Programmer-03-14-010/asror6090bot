"""Sinov uchun: bo'sh titulni (haqiqiy PDF -> rasm) to'ldirish va telefon kamerasini simulyatsiya qilish.

DIQQAT: bu sintetik rasmlar faqat regressiya va chegaraviy holatlar uchun. Ular real titul
suratlari o'rnini BOSMAYDI -- kalibrlash uchun scripts/evaluate_omr.py bilan real dataset kerak.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple, Union

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .sheet_pdf import ASSETS, build_sheet_pdf
from .template import SheetTemplate, default_template

DPI = 200
_BLANK_CACHE: Dict[Tuple[str, int], np.ndarray] = {}


def render_blank(tpl: Optional[SheetTemplate] = None, dpi: int = DPI) -> np.ndarray:
    tpl = tpl or default_template()
    key = (tpl.name, dpi)
    if key in _BLANK_CACHE:
        return _BLANK_CACHE[key].copy()
    with tempfile.TemporaryDirectory() as td:
        pdf = Path(td) / "sheet.pdf"
        build_sheet_pdf(pdf, tpl)
        subprocess.run(["pdftoppm", "-r", str(dpi), "-png", "-singlefile", str(pdf), str(Path(td) / "sheet")], check=True)
        img = cv2.imread(str(Path(td) / "sheet.png"), cv2.IMREAD_COLOR)
    _BLANK_CACHE[key] = img
    return img.copy()


Spec = Union[None, str, Tuple]


def _paint(img: np.ndarray, cx: float, cy: float, r: float, level: int, rng, frac: float = 1.0,
           radius_scale: float = 0.85, color: Tuple[int, int, int] | None = None) -> None:
    """Qo'lda bo'yalgandek: markaz siljishi, notekis chekka, tekstura."""
    cx += rng.normal(0, 0.25 * r / 2.3)
    cy += rng.normal(0, 0.25 * r / 2.3)
    rr = r * radius_scale * rng.uniform(0.92, 1.05)
    ys, xs = np.mgrid[int(cy - rr - 3):int(cy + rr + 4), int(cx - rr - 3):int(cx + rr + 4)]
    d = np.sqrt((xs - cx) ** 2 + (ys - cy) ** 2)
    m = (d <= rr)
    if frac < 1.0:
        # qisman: disk yarmi (burchak bo'yicha) -- tasodifiy yo'nalishli segment
        ang = rng.uniform(0, 2 * np.pi)
        proj = (xs - cx) * np.cos(ang) + (ys - cy) * np.sin(ang)
        thr = rr * (1 - 2 * frac)
        m &= proj >= thr
    tex = rng.normal(0, 10, m.shape)
    val = np.clip(level + tex, 0, 255)
    sub = img[ys[0, 0]:ys[-1, 0] + 1, xs[0, 0]:xs[0, -1] + 1]
    alpha = cv2.GaussianBlur(m.astype(np.float32), (0, 0), 0.7)[..., None]
    base = val[..., None] if color is None else (np.array(color, np.float32)[None, None, :] * (val[..., None] / max(level, 1)))
    sub[:] = np.clip(sub * (1 - alpha) + base * alpha, 0, 255).astype(np.uint8)


def fill_sheet(blank: np.ndarray, answers: Sequence[Spec], student_id: str, test_id: str, name: str = "",
               tpl: Optional[SheetTemplate] = None, seed: int = 0, ink: int = 35,
               ink_color: Tuple[int, int, int] | None = None) -> np.ndarray:
    """answers[i]: None | 'A' | ('multi','AB') | ('light','B') | ('partial','C',frac) | ('erased','A','B')."""
    tpl = tpl or default_template()
    rng = np.random.default_rng(seed)
    img = blank.copy()
    k = DPI / 25.4
    r = tpl.bubble_radius_mm * k
    centers = tpl.answer_centers() / tpl.px_per_mm * k
    opts = tpl.options

    def mark(c, level, **kw):
        _paint(img, c[0], c[1], r, level, rng, color=ink_color, **kw)

    for q, spec in enumerate(answers):
        if spec is None:
            continue
        c = centers[q]
        if isinstance(spec, str):
            mark(c[opts.index(spec)], ink)
        elif spec[0] == "multi":
            for ch in spec[1]:
                mark(c[opts.index(ch)], ink)
        elif spec[0] == "light":
            mark(c[opts.index(spec[1])], int(spec[2]) if len(spec) > 2 else 205, radius_scale=0.8)
        elif spec[0] == "partial":
            mark(c[opts.index(spec[1])], ink, frac=spec[2])
        elif spec[0] == "erased":
            mark(c[opts.index(spec[1])], 225, radius_scale=0.9)   # o'chirilgan iz
            mark(c[opts.index(spec[2])], ink)
        else:
            raise ValueError(spec)

    for grid, value in ((tpl.student_id, student_id), (tpl.test_id, test_id)):
        cc = tpl.digit_centers(grid) / tpl.px_per_mm * k
        for col, ch in enumerate(value):
            if ch.isdigit():
                _paint(img, cc[col, int(ch), 0], cc[col, int(ch), 1], r, ink, rng, color=ink_color)

    if name:
        x0, y0, x1, y1 = [v * k for v in tpl.name_box]
        pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        d = ImageDraw.Draw(pil)
        font = ImageFont.truetype(str(ASSETS / "fonts" / "DejaVuSans-Bold.ttf"), int((y1 - y0) * 0.55))
        d.text((x0 + 12, y0 + (y1 - y0) * 0.18), name.upper(), fill=(25, 25, 60), font=font)
        img = cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR)
    return img


def camera_shot(sheet: np.ndarray, seed: int = 0, frame: Tuple[int, int] = (2400, 3200), fill: float = 0.88,
                rot_deg: float = 3.0, tilt: float = 0.04, blur: float = 0.0, noise: float = 3.0,
                gradient: float = 0.15, shadow: float = 0.0, jpeg_q: int = 88, shift: Tuple[float, float] = (0, 0),
                bg_color: Tuple[int, int, int] = (70, 90, 110), overexpose: float = 1.0, gamma: float = 1.0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    fw, fh = frame
    sh, sw = sheet.shape[:2]
    s = fill * min(fw / sw, fh / sh)
    tw, th = sw * s, sh * s
    cx, cy = fw / 2 + shift[0] * fw, fh / 2 + shift[1] * fh
    quad = np.array([[-tw / 2, -th / 2], [tw / 2, -th / 2], [tw / 2, th / 2], [-tw / 2, th / 2]], np.float64)
    a = np.radians(rot_deg)
    Rm = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    quad = quad @ Rm.T
    # perspektiva: yuqori/pastki va chap/o'ng tomonni torroq qilish
    quad[:, 0] *= 1 - tilt * (quad[:, 1] / (th / 2))
    quad[:, 1] *= 1 - 0.6 * tilt * (quad[:, 0] / (tw / 2))
    quad += np.array([cx, cy])
    src = np.array([[0, 0], [sw, 0], [sw, sh], [0, sh]], np.float32)
    H = cv2.getPerspectiveTransform(src, quad.astype(np.float32))
    bg = np.full((fh, fw, 3), bg_color, np.uint8)
    bg = (bg + rng.normal(0, 4, bg.shape)).clip(0, 255).astype(np.uint8)
    warped = cv2.warpPerspective(sheet, H, (fw, fh), flags=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC,
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))
    mask = cv2.warpPerspective(np.full((sh, sw), 255, np.uint8), H, (fw, fh), flags=cv2.INTER_LINEAR)
    mask = cv2.GaussianBlur(mask, (0, 0), 1.2).astype(np.float32)[..., None] / 255.0
    img = (warped * mask + bg * (1 - mask)).astype(np.float32)

    yy, xx = np.mgrid[0:fh, 0:fw].astype(np.float32)
    light = 1.0 - gradient * (xx / fw - 0.5) * 2 * 0.5 - gradient * (yy / fh - 0.5) * 0.6
    vign = 1.0 - 0.18 * (((xx - fw / 2) / (fw / 2)) ** 2 + ((yy - fh / 2) / (fh / 2)) ** 2)
    img *= (light * vign)[..., None]
    if shadow > 0:
        sm = np.zeros((fh, fw), np.float32)
        pts = np.array([[0, fh * 0.55], [fw * 0.55, fh * 0.35], [fw * 0.75, fh], [0, fh]], np.int32)
        cv2.fillPoly(sm, [pts], 1.0)
        sm = cv2.GaussianBlur(sm, (0, 0), fw * 0.03)
        img *= (1 - shadow * sm)[..., None]
    img = np.clip(img * overexpose, 0, 255)
    if gamma != 1.0:
        img = 255.0 * (img / 255.0) ** gamma
    img = img.astype(np.uint8)
    if blur > 0:
        img = cv2.GaussianBlur(img, (0, 0), blur)
    if noise > 0:
        img = np.clip(img.astype(np.float32) + rng.normal(0, noise, img.shape), 0, 255).astype(np.uint8)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, jpeg_q])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def random_answers(n: int, seed: int, p_blank: float = 0.0) -> List[Optional[str]]:
    rng = np.random.default_rng(seed)
    out: List[Optional[str]] = []
    for _ in range(n):
        out.append(None if rng.random() < p_blank else "ABCD"[rng.integers(0, 4)])
    return out
