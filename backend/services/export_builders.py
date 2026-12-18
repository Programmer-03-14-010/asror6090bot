"""Excel / CSV / PDF hisobot yaratish (sof funksiyalar -- bazaga bog'liq emas)."""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.lib.styles import ParagraphStyle

ASSETS = Path(__file__).resolve().parents[2] / "omr" / "assets"
HEADERS = ["O'rin", "O'quvchi ID", "Ism-familiya", "To'g'ri javoblar", "Noto'g'ri javoblar", "Bo'sh javoblar",
           "Noaniq javoblar", "Foiz", "Test ID", "Skan sanasi"]


@dataclass
class ResultRow:
    rank: int
    student_code: str
    full_name: str
    correct: int
    incorrect: int
    blank: int
    uncertain: int      # noaniq + ko'p belgilangan
    percent: float
    test_code: str
    scanned_at: datetime


def _row(r: ResultRow):
    return [r.rank, r.student_code, r.full_name, r.correct, r.incorrect, r.blank, r.uncertain,
            r.percent, r.test_code, r.scanned_at.strftime("%Y-%m-%d %H:%M")]


def build_xlsx(rows: List[ResultRow], title: str = "") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Natijalar"
    ws.append(HEADERS)
    head_fill = PatternFill("solid", fgColor="0B1B3B")
    thin = Side(style="thin", color="C8D0E0")
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = head_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for r in rows:
        ws.append(_row(r))
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.border = Border(top=thin, bottom=thin, left=thin, right=thin)
        row[7].number_format = '0.00"%"'
    widths = [8, 14, 34, 16, 18, 15, 16, 10, 10, 18]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    ws.row_dimensions[1].height = 32
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_csv(rows: List[ResultRow]) -> bytes:
    sio = io.StringIO()
    w = csv.writer(sio)
    w.writerow(HEADERS)
    for r in rows:
        w.writerow(_row(r))
    return ("\ufeff" + sio.getvalue()).encode("utf-8")      # Excel uchun BOM


_fonts = False


def _fonts_ready():
    global _fonts
    if not _fonts:
        pdfmetrics.registerFont(TTFont("DJ", str(ASSETS / "fonts" / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("DJB", str(ASSETS / "fonts" / "DejaVuSans-Bold.ttf")))
        _fonts = True


def build_pdf(rows: List[ResultRow], test_code: str, test_name: str, st: dict, app_name: str = "EXAM SCANNER",
              finalized_at: Optional[datetime] = None) -> bytes:
    _fonts_ready()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=14 * mm,
                            bottomMargin=16 * mm, title=f"Test {test_code} natijalari")
    h1 = ParagraphStyle("h1", fontName="DJB", fontSize=17, textColor=colors.HexColor("#0B1B3B"), leading=21)
    sub = ParagraphStyle("sub", fontName="DJ", fontSize=9, textColor=colors.HexColor("#55607a"), leading=12)
    story = []
    logo = ASSETS / "logo.png"
    if logo.exists():
        story.append(Image(str(logo), width=52 * mm, height=52 * mm * 179 / 607))
        story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(f"Test natijalari — #{test_code}", h1))
    when = (finalized_at or datetime.now()).strftime("%d.%m.%Y %H:%M")
    story.append(Paragraph(f"{test_name or 'Nomsiz test'} · yakunlangan: {when}", sub))
    story.append(Spacer(1, 4 * mm))
    stat_tbl = Table([["Qatnashchilar", "Eng yuqori", "O'rtacha", "Eng past", "O'rtacha foiz"],
                      [st["count"], st["max"], st["avg"], st["min"], f'{st["avg_percent"]}%']],
                     colWidths=[36 * mm] * 5)
    stat_tbl.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, 0), "DJ"), ("FONTNAME", (0, 1), (-1, 1), "DJB"),
        ("FONTSIZE", (0, 0), (-1, 0), 8), ("FONTSIZE", (0, 1), (-1, 1), 14),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#55607a")),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EEF2FB")),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#C8D0E0"))]))
    story += [stat_tbl, Spacer(1, 6 * mm)]
    short = ["O'rin", "ID", "Ism-familiya", "To'g'ri", "Noto'g'ri", "Bo'sh", "Noaniq", "Foiz", "Sana"]
    data = [short] + [[r.rank, r.student_code, r.full_name[:34], r.correct, r.incorrect, r.blank, r.uncertain,
                       f"{r.percent:.1f}%", r.scanned_at.strftime("%d.%m %H:%M")] for r in rows]
    tbl = Table(data, repeatRows=1, colWidths=[12 * mm, 20 * mm, 58 * mm, 15 * mm, 18 * mm, 13 * mm, 15 * mm, 16 * mm, 24 * mm])
    style = [("FONTNAME", (0, 0), (-1, 0), "DJB"), ("FONTNAME", (0, 1), (-1, -1), "DJ"),
             ("FONTSIZE", (0, 0), (-1, -1), 8), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0B1B3B")),
             ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("ALIGN", (0, 0), (-1, -1), "CENTER"),
             ("ALIGN", (2, 1), (2, -1), "LEFT"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
             ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C8D0E0")),
             ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F7FC")]),
             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    for i, r in enumerate(rows, start=1):
        if r.rank <= 3:
            style.append(("BACKGROUND", (0, i), (0, i), colors.HexColor(["#F6D365", "#D5D9E0", "#E8B58A"][r.rank - 1])))
    tbl.setStyle(TableStyle(style))
    story.append(tbl)

    def footer(c, d):
        c.saveState()
        c.setFont("DJ", 7.5)
        c.setFillColor(colors.HexColor("#7a849c"))
        c.drawString(12 * mm, 9 * mm, f"{app_name} · Asrorxo'ja Education")
        c.drawRightString(A4[0] - 12 * mm, 9 * mm, f"{d.page}-bet")
        c.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
