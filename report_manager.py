"""Tablo + analiz özetinden PDF rapor üretimi."""

from __future__ import annotations

import io
from datetime import datetime
from typing import Any, Optional

from fpdf import FPDF


class ReportError(ValueError):
    """Rapor üretim hatası."""


def _safe_text(value: Any, limit: int = 120) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    replacements = {
        "ı": "i",
        "İ": "I",
        "ğ": "g",
        "Ğ": "G",
        "ü": "u",
        "Ü": "U",
        "ö": "o",
        "Ö": "O",
        "ş": "s",
        "Ş": "S",
        "ç": "c",
        "Ç": "C",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    text = "".join(ch if ord(ch) < 256 else "?" for ch in text)
    return text[:limit]


class _ReportPDF(FPDF):
    def header(self) -> None:
        self.set_font("Helvetica", "B", 11)
        self.cell(0, 8, "Melikgazi CBS Asistani - Analiz Raporu", align="L")
        self.ln(10)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("Helvetica", "", 8)
        self.cell(0, 8, f"Sayfa {self.page_no()}", align="C")


def build_preview_report_pdf(
    *,
    title: str,
    subtitle: Optional[str] = None,
    analysis_label: Optional[str] = None,
    columns: list[str],
    rows: list[dict[str, Any]],
    stats: Optional[dict[str, Any]] = None,
    map_note: Optional[str] = None,
) -> bytes:
    """Önizleme tablosundan PDF baytı üretir."""
    if not columns:
        raise ReportError("Rapor için sütun listesi gerekli.")

    pdf = _ReportPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=14)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 10, _safe_text(title, 100), ln=True)

    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, _safe_text(f"Tarih: {datetime.now().strftime('%d.%m.%Y %H:%M')}"), ln=True)
    if subtitle:
        pdf.cell(0, 6, _safe_text(subtitle), ln=True)
    if analysis_label:
        pdf.cell(0, 6, _safe_text(f"Analiz: {analysis_label}"), ln=True)

    if stats:
        stat_line = " · ".join(f"{key}: {value}" for key, value in stats.items())
        pdf.multi_cell(0, 6, _safe_text(stat_line))

    pdf.ln(4)

    if map_note:
        pdf.set_font("Helvetica", "I", 9)
        pdf.multi_cell(0, 5, _safe_text(map_note))
        pdf.ln(2)

    col_count = len(columns)
    page_width = pdf.w - pdf.l_margin - pdf.r_margin
    col_width = page_width / col_count

    pdf.set_font("Helvetica", "B", 9)
    pdf.set_fill_color(230, 240, 245)
    for col in columns:
        pdf.cell(col_width, 8, _safe_text(col, 40), border=1, fill=True)
    pdf.ln()

    pdf.set_font("Helvetica", "", 8)
    display_rows = rows[:80]
    for row in display_rows:
        for col in columns:
            pdf.cell(col_width, 7, _safe_text(row.get(col, ""), 60), border=1)
        pdf.ln()

    if len(rows) > len(display_rows):
        pdf.ln(2)
        pdf.set_font("Helvetica", "I", 8)
        pdf.cell(0, 6, _safe_text(f"... ve {len(rows) - len(display_rows)} kayit daha (PDF'de gosterilmedi)"), ln=True)

    buffer = io.BytesIO()
    pdf.output(buffer)
    return buffer.getvalue()
