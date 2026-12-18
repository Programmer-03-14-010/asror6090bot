"""Chop etiladigan titul varag'i (PDF) generatori.

Skaner ishlatadigan SheetTemplate'dan chizadi, shuning uchun koordinatalar bir xil.
Orqa fon oppoq (ixtiyoriy: watermark=True formulalar, shading=True qator fonlari). Tepada Asrorxo'ja Education logosi.
"""
from __future__ import annotations

from pathlib import Path

from reportlab.lib.colors import Color, black, white
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from .template import SheetTemplate, default_template

ASSETS = Path(__file__).parent / "assets"
_FONTS_READY = False

# Orqa fon formulalari -- faqat doiralar bilan kesishmaydigan bo'sh joylarda.
# (matn, x_mm, y_mm (tepadan), o'lcham pt, burchak)
MATH_SPOTS = [
    ("∫₀¹ x² dx = 1/3", 98, 31, 13, 0),
    ("a² + b² = c²", 150, 24, 12, 0),
    ("sin²x + cos²x = 1", 112, 24, 11, 0),
    ("Σ n = n(n+1)/2", 150, 31, 11, 0),
    ("x = (−b ± √(b²−4ac)) / 2a", 137, 114.2, 7.5, 0),
    ("e^(iπ) + 1 = 0", 140, 78, 14, 0),
    ("lim (1+1/n)ⁿ = e", 140, 85.5, 12, 0),
    ("(a+b)² = a² + 2ab + b²", 140, 93, 10, 0),
    ("log_a(xy) = log_a x + log_a y", 140, 100.5, 8.5, 0),
    ("π ≈ 3,14159", 140, 108, 12, 0),
    # bloklar orasidagi vertikal ustunlar
    ("f′(x) = lim [f(x+h) − f(x)] / h", 71.5, 273, 9, 90),
    ("Δ = b² − 4ac", 133.5, 250, 10, 90),
    ("√2 ≈ 1,414   φ = (1+√5)/2", 133.5, 190, 9, 90),
    ("n! = n·(n−1)!", 71.5, 175, 10, 90),
    ("∑ 1/k² = π²/6", 71.5, 130 + 0, 9, 90),
    # chekkalar
    ("tg α = sin α / cos α", 10, 200, 9, 90),
    ("S = πr²    V = ⁴⁄₃πr³", 203.5, 240, 9, 90),
]


def _ensure_fonts() -> None:
    global _FONTS_READY
    if _FONTS_READY:
        return
    pdfmetrics.registerFont(TTFont("DJ", str(ASSETS / "fonts" / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("DJB", str(ASSETS / "fonts" / "DejaVuSans-Bold.ttf")))
    _FONTS_READY = True


def build_sheet_pdf(out_path: str | Path, tpl: SheetTemplate | None = None,
                    app_name: str = "EXAM SCANNER", subtitle: str | None = None,
                    watermark: bool = False, shading: bool = False) -> Path:
    _ensure_fonts()
    tpl = tpl or default_template()
    subtitle = subtitle or f"Matematika · {tpl.n_questions} ta savol"
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    H = tpl.page_h
    c = canvas.Canvas(str(out_path), pagesize=(tpl.page_w * mm, tpl.page_h * mm))
    c.setTitle(f"{app_name} - javoblar varag'i")

    def Y(y):  # tepadan -> reportlab (pastdan)
        return (H - y) * mm

    # ---- orqa fon formulalari ----
    if watermark:
        c.setFillColor(Color(0.86, 0.88, 0.93))
        for text, x, y, size, ang in MATH_SPOTS:
            c.saveState()
            c.translate(x * mm, Y(y))
            c.rotate(ang)
            c.setFont("DJ", size)
            c.drawString(0, 0, text)
            c.restoreState()

    # ---- registratsiya markerlari ----
    c.setFillColor(black)
    for m in tpl.markers:
        s = m.side
        c.rect((m.cx - s / 2) * mm, Y(m.cy + s / 2), s * mm, s * mm, stroke=0, fill=1)

    # ---- sarlavha: logo + matn ----
    logo = ASSETS / "logo.png"
    if logo.exists():
        lh = 17.0
        lw = lh * 607 / 179
        c.drawImage(str(logo), 24 * mm, Y(9 + lh), width=lw * mm, height=lh * mm, mask="auto")
    c.setFillColor(black)
    c.setFont("DJB", 14)
    c.drawString(98 * mm, Y(14), "JAVOBLAR VARAG'I")
    c.setFont("DJ", 8.5)
    c.drawString(98 * mm, Y(19.5), subtitle)

    # ---- ism-familiya ----
    x0, y0, x1, y1 = tpl.name_box
    c.setFont("DJB", 7.5)
    c.drawString(x0 * mm, Y(y0 - 2), "ISM-FAMILIYA (BOSMA HARFLARDA, QORA RUCHKA BILAN)")
    c.setLineWidth(0.5)
    c.setStrokeColor(black)
    c.rect(x0 * mm, Y(y1), (x1 - x0) * mm, (y1 - y0) * mm, stroke=1, fill=0)
    # harf kataklari uchun yengil yo'riqchi chiziqlar
    c.setStrokeColor(Color(0.8, 0.8, 0.8))
    c.setLineWidth(0.25)
    step = (x1 - x0) / 28
    for i in range(1, 28):
        c.line((x0 + i * step) * mm, Y(y0), (x0 + i * step) * mm, Y(y0 + 2.2))
        c.line((x0 + i * step) * mm, Y(y1 - 2.2), (x0 + i * step) * mm, Y(y1))

    r = tpl.bubble_radius_mm

    def ring(cx, cy):
        c.setStrokeColor(black)
        c.setLineWidth(0.35)
        c.circle(cx * mm, Y(cy), r * mm, stroke=1, fill=0)

    # ---- ID gridlari ----
    for grid, title in ((tpl.student_id, "O'QUVCHI ID"), (tpl.test_id, "TEST ID")):
        c.setFillColor(black)
        c.setFont("DJB", 7.5)
        c.drawString((grid.x0 - 5) * mm, Y(grid.y0 - 8.5), title)
        c.setFont("DJ", 6.5)
        for row in range(grid.n_rows):
            cy = grid.y0 + row * grid.row_pitch
            c.drawRightString((grid.x0 - 4.0) * mm, Y(cy - 0.9), str(row))
            for col in range(grid.n_cols):
                ring(grid.x0 + col * grid.col_pitch, cy)

    # ---- yo'riqnoma (o'ng tomon) ----
    c.setFillColor(black)
    c.setFont("DJB", 7.5)
    c.drawString(140 * mm, Y(58.5), "QANDAY BO'YASH KERAK")
    c.setFont("DJ", 6.8)
    c.drawString(140 * mm, Y(62.6), "Doirani to'liq, qora/ko'k ruchka bilan bo'yang:")
    ex_y = 69.0
    ring(143, ex_y)
    c.setFillColor(black)
    c.circle(143 * mm, Y(ex_y), (r * 0.85) * mm, stroke=0, fill=1)
    c.setFillColor(black)
    c.setFont("DJ", 6.8)
    c.drawString(147 * mm, Y(ex_y - 0.8), "to'g'ri")
    ring(165, ex_y)
    c.setStrokeColor(black)
    c.setLineWidth(0.5)
    c.line((165 - 1.6) * mm, Y(ex_y - 1.6), (165 + 1.6) * mm, Y(ex_y + 1.6))
    c.line((165 - 1.6) * mm, Y(ex_y + 1.6), (165 + 1.6) * mm, Y(ex_y - 1.6))
    c.drawString(169 * mm, Y(ex_y - 0.8), "noto'g'ri")

    # ---- javoblar ----
    letters = tpl.options
    for b in tpl.blocks:
        c.setFillColor(black)
        c.setFont("DJB", 8)
        for o, ch in enumerate(letters):
            c.drawCentredString((b.x0 + o * b.opt_pitch) * mm, Y(b.y0 - 7.0), ch)
        for rr in range(b.n_rows):
            q = b.first_q + rr
            if q > tpl.n_questions:
                break
            cy = b.y0 + rr * b.row_pitch
            if shading and (rr // 5) % 2 == 0:
                c.setFillColor(Color(0.955, 0.96, 0.975))
                c.rect((b.number_x - 8) * mm, Y(cy + b.row_pitch / 2), (b.x0 + 3 * b.opt_pitch + 6 - b.number_x + 8) * mm,
                       b.row_pitch * mm, stroke=0, fill=1)
            c.setFillColor(black)
            c.setFont("DJB", 7.5)
            c.drawRightString(b.number_x * mm, Y(cy - 1.0), str(q))
            for o in range(len(letters)):
                ring(b.x0 + o * b.opt_pitch, cy)

    # ---- pastki satr ----
    c.setFillColor(Color(0.35, 0.35, 0.4))
    c.setFont("DJ", 6)
    c.drawCentredString(105 * mm, Y(280.5),
                        f"{app_name} · titul {tpl.name} · varaqni buklamang, burchak belgilarini yopmang")
    c.showPage()
    c.save()
    return out_path


if __name__ == "__main__":
    import sys
    print(build_sheet_pdf(sys.argv[1] if len(sys.argv) > 1 else "titul.pdf"))