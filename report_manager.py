"""Tablo + analiz özetinden PDF rapor üretimi."""

from __future__ import annotations

import io
import math
from datetime import datetime
from typing import Any, Optional

from fpdf import FPDF
from PIL import Image, ImageDraw


class ReportError(ValueError):
    """Rapor üretim hatası."""


DEFAULT_LAYER_COLORS = {
    "reference": "#d97706",
    "results": "#2a6aab",
}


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


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    value = str(hex_color or "#94a3b8").strip().lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) != 6:
        return (148, 163, 184)
    return tuple(int(value[index : index + 2], 16) for index in (0, 2, 4))


def _iter_positions(geometry: Optional[dict[str, Any]]):
    if not geometry:
        return
    geom_type = geometry.get("type")
    coords = geometry.get("coordinates")
    if geom_type == "Point" and isinstance(coords, (list, tuple)) and len(coords) >= 2:
        yield float(coords[0]), float(coords[1])
        return
    if geom_type == "MultiPoint" and isinstance(coords, list):
        for point in coords:
            if isinstance(point, (list, tuple)) and len(point) >= 2:
                yield float(point[0]), float(point[1])
        return
    if geom_type == "LineString" and isinstance(coords, list):
        for point in coords:
            if isinstance(point, (list, tuple)) and len(point) >= 2:
                yield float(point[0]), float(point[1])
        return
    if geom_type == "MultiLineString" and isinstance(coords, list):
        for line in coords:
            if not isinstance(line, list):
                continue
            for point in line:
                if isinstance(point, (list, tuple)) and len(point) >= 2:
                    yield float(point[0]), float(point[1])
        return
    if geom_type == "Polygon" and isinstance(coords, list):
        for ring in coords:
            if not isinstance(ring, list):
                continue
            for point in ring:
                if isinstance(point, (list, tuple)) and len(point) >= 2:
                    yield float(point[0]), float(point[1])
        return
    if geom_type == "MultiPolygon" and isinstance(coords, list):
        for polygon in coords:
            if not isinstance(polygon, list):
                continue
            for ring in polygon:
                if not isinstance(ring, list):
                    continue
                for point in ring:
                    if isinstance(point, (list, tuple)) and len(point) >= 2:
                        yield float(point[0]), float(point[1])


def _iter_rings(geometry: Optional[dict[str, Any]]):
    if not geometry:
        return
    geom_type = geometry.get("type")
    coords = geometry.get("coordinates")
    if geom_type == "Polygon" and isinstance(coords, list):
        for ring in coords:
            if isinstance(ring, list):
                yield ring
        return
    if geom_type == "MultiPolygon" and isinstance(coords, list):
        for polygon in coords:
            if not isinstance(polygon, list):
                continue
            for ring in polygon:
                if isinstance(ring, list):
                    yield ring


def render_map_preview_png(
    map_preview: dict[str, Any],
    *,
    width: int = 900,
    height: int = 420,
) -> Optional[bytes]:
    """GeoJSON katmanlarından basit PNG harita önizlemesi üretir."""
    layers = map_preview.get("layers") or []
    draw_items: list[dict[str, Any]] = []
    min_x = min_y = math.inf
    max_x = max_y = -math.inf

    for layer in layers:
        style_key = str(layer.get("style") or "results")
        default_color = DEFAULT_LAYER_COLORS.get(style_key, "#2a6aab")
        features = (layer.get("geojson") or {}).get("features") or []
        for feature in features:
            geometry = feature.get("geometry")
            props = feature.get("properties") or {}
            color = str(props.get("_theme_color") or default_color)
            for lon, lat in _iter_positions(geometry):
                min_x = min(min_x, lon)
                max_x = max(max_x, lon)
                min_y = min(min_y, lat)
                max_y = max(max_y, lat)
            draw_items.append(
                {
                    "geometry": geometry,
                    "color": color,
                    "geom_type": geometry.get("type") if geometry else None,
                }
            )

    if not draw_items or not math.isfinite(min_x):
        return None

    pad_lon = max((max_x - min_x) * 0.08, 0.0005)
    pad_lat = max((max_y - min_y) * 0.08, 0.0005)
    min_x -= pad_lon
    max_x += pad_lon
    min_y -= pad_lat
    max_y += pad_lat
    span_x = max(max_x - min_x, 1e-9)
    span_y = max(max_y - min_y, 1e-9)

    margin = 24
    plot_w = width - margin * 2
    plot_h = height - margin * 2

    def project(lon: float, lat: float) -> tuple[float, float]:
        x = margin + ((lon - min_x) / span_x) * plot_w
        y = margin + (1 - ((lat - min_y) / span_y)) * plot_h
        return x, y

    image = Image.new("RGB", (width, height), "#e8eef6")
    draw = ImageDraw.Draw(image, "RGBA")

    for item in draw_items:
        geometry = item["geometry"]
        if not geometry:
            continue
        fill_rgb = _hex_to_rgb(item["color"])
        outline_rgb = _hex_to_rgb(item["color"])
        fill = fill_rgb + (110,)
        outline = outline_rgb + (220,)
        geom_type = item["geom_type"]

        if geom_type in {"Polygon", "MultiPolygon"}:
            for ring in _iter_rings(geometry):
                points = [
                    project(float(point[0]), float(point[1]))
                    for point in ring
                    if isinstance(point, (list, tuple)) and len(point) >= 2
                ]
                if len(points) >= 3:
                    draw.polygon(points, fill=fill, outline=outline)
            continue

        if geom_type in {"LineString", "MultiLineString"}:
            line_groups = (
                geometry.get("coordinates") or []
                if geom_type == "LineString"
                else geometry.get("coordinates") or []
            )
            sequences = [line_groups] if geom_type == "LineString" else line_groups
            for sequence in sequences:
                if not isinstance(sequence, list):
                    continue
                points = [
                    project(float(point[0]), float(point[1]))
                    for point in sequence
                    if isinstance(point, (list, tuple)) and len(point) >= 2
                ]
                if len(points) >= 2:
                    draw.line(points, fill=outline, width=2)
            continue

        for lon, lat in _iter_positions(geometry):
            x, y = project(lon, lat)
            radius = 4
            draw.ellipse(
                (x - radius, y - radius, x + radius, y + radius),
                fill=fill,
                outline=outline,
            )

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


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
    map_preview: Optional[dict[str, Any]] = None,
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

    map_png = render_map_preview_png(map_preview) if map_preview else None
    if map_png:
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, _safe_text("Harita onizlemesi"), ln=True)
        pdf.ln(1)
        page_width = pdf.w - pdf.l_margin - pdf.r_margin
        image_height = page_width * 0.42
        pdf.image(io.BytesIO(map_png), w=page_width, h=image_height)
        pdf.ln(3)
    elif map_note:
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
