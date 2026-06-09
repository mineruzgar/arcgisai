"""Excel dosyalarından katman şeması ve coğrafi veri üretimi."""

import io
import re
from typing import Any, Optional

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point

from gis_manager import sanitize_field_name
from poi_manager import sanitize_service_name

LAT_COLUMN_KEYS = frozenset(
    {
        "y",
        "lat",
        "latitude",
        "enlem",
        "north",
        "northing",
        "koordinat_y",
        "y_koordinat",
        "y_koordinati",
        "ykoordinat",
        "ykoordinati",
        "coord_y",
        "y_coord",
        "n",
    }
)

LON_COLUMN_KEYS = frozenset(
    {
        "x",
        "lon",
        "lng",
        "long",
        "longitude",
        "boylam",
        "east",
        "easting",
        "koordinat_x",
        "x_koordinat",
        "x_koordinati",
        "xkoordinat",
        "xkoordinati",
        "coord_x",
        "x_coord",
        "e",
    }
)

FIELD_NAME_TRANSLATION = str.maketrans("ıİüÜöÖşŞçÇğĞ", "iiuuoossccgg")


class ExcelImportError(ValueError):
    """Excel içe aktarma hatası."""


def _normalize_column_key(name: str) -> str:
    key = str(name or "").strip().translate(FIELD_NAME_TRANSLATION).lower()
    key = re.sub(r"[^a-z0-9]+", "_", key)
    return key.strip("_")


def _infer_coord_axis(key: str) -> Optional[str]:
    """Normalize edilmiş sütun adından 'lat' veya 'lon' eksenini çıkarır."""
    if key in LAT_COLUMN_KEYS:
        return "lat"
    if key in LON_COLUMN_KEYS:
        return "lon"

    if "enlem" in key or "latitude" in key:
        return "lat"
    if "boylam" in key or "longitude" in key:
        return "lon"

    if "koordinat" in key or key.startswith("coord"):
        if key.startswith("y_") or key.endswith("_y") or key == "y":
            return "lat"
        if key.startswith("x_") or key.endswith("_x") or key == "x":
            return "lon"

    if key.startswith("y") and len(key) <= 2:
        return "lat"
    if key.startswith("x") and len(key) <= 2:
        return "lon"

    return None


def detect_coordinate_columns(columns: list[str]) -> tuple[Optional[str], Optional[str]]:
    """Sütun listesinden enlem/boylam (veya X/Y) sütunlarını bulur."""
    lat_col: Optional[str] = None
    lon_col: Optional[str] = None

    for col in columns:
        key = _normalize_column_key(col)
        axis = _infer_coord_axis(key)
        if axis == "lat" and lat_col is None:
            lat_col = col
        elif axis == "lon" and lon_col is None:
            lon_col = col

    return lat_col, lon_col


def _service_name_from_filename(filename: str) -> str:
    base = re.sub(r"\.(xlsx|xlsm|xls)$", "", filename or "excel_katman", flags=re.IGNORECASE)
    return sanitize_service_name(base)


def _unique_field_names(columns: list[str]) -> list[tuple[str, str]]:
    """(orijinal_sütun, arcgis_alan_adi) listesi üretir."""
    seen: dict[str, int] = {}
    result: list[tuple[str, str]] = []

    for col in columns:
        base = sanitize_field_name(str(col))
        count = seen.get(base, 0) + 1
        seen[base] = count
        field_name = base if count == 1 else f"{base}_{count}"
        result.append((str(col), field_name))

    return result


def build_schema_from_dataframe(
    df: pd.DataFrame,
    lat_col: str,
    lon_col: str,
    service_name: Optional[str] = None,
) -> dict[str, Any]:
    """Excel DataFrame'inden ArcGIS katman şeması üretir."""
    exclude = {lat_col, lon_col}
    attribute_columns = [col for col in df.columns if col not in exclude]
    field_pairs = _unique_field_names(attribute_columns)

    fields = [
        {
            "name": field_name,
            "type": "esriFieldTypeString",
            "alias": str(original)[:128],
            "excel_column": str(original),
        }
        for original, field_name in field_pairs
    ]

    return {
        "service_name": sanitize_service_name(service_name or "excel_katman"),
        "geometry_type": "esriGeometryPoint",
        "fields": fields,
        "source": "excel",
        "lat_column": lat_col,
        "lon_column": lon_col,
    }


def _parse_coordinate_value(value: Any) -> Optional[float]:
    """Sayı, metin veya Türkçe ondalık (virgül) formatındaki koordinatı float'a çevirir."""
    if value is None:
        return None
    if isinstance(value, float) and pd.isna(value):
        return None
    if isinstance(value, (int, float)):
        return float(value)

    text = str(value).strip()
    if not text:
        return None

    text = text.replace("\u00a0", "").replace(" ", "")

    if "," in text and "." in text:
        # 1.234,56 veya 1,234.56 biçimleri
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")

    try:
        return float(text)
    except ValueError:
        return None


def _read_excel_bytes(data: bytes, filename: str) -> pd.DataFrame:
    if not data:
        raise ExcelImportError("Excel dosyası boş.")

    buffer = io.BytesIO(data)
    name = (filename or "").lower()
    try:
        if name.endswith(".xls"):
            df = pd.read_excel(buffer, engine="xlrd")
        else:
            df = pd.read_excel(buffer, engine="openpyxl")
    except Exception as exc:
        raise ExcelImportError(f"Excel okunamadı: {exc}") from exc

    if df.empty:
        raise ExcelImportError("Excel dosyasında satır bulunamadı.")

    df.columns = [str(col).strip() for col in df.columns]
    return df


def dataframe_to_geodataframe(
    df: pd.DataFrame,
    schema: dict[str, Any],
) -> tuple[gpd.GeoDataFrame, int]:
    """Şema ve koordinat sütunlarına göre GeoDataFrame üretir."""
    lat_col = schema.get("lat_column")
    lon_col = schema.get("lon_column")
    if not lat_col or not lon_col:
        raise ExcelImportError("Koordinat sütunları tanımlı değil.")

    if lat_col not in df.columns or lon_col not in df.columns:
        raise ExcelImportError("Koordinat sütunları Excel'de bulunamadı.")

    rows: list[dict[str, Any]] = []
    geometries: list[Point] = []
    skipped = 0

    for _, row in df.iterrows():
        lat = _parse_coordinate_value(row[lat_col])
        lon = _parse_coordinate_value(row[lon_col])
        if lat is None or lon is None:
            skipped += 1
            continue

        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            skipped += 1
            continue

        if lat == 0 and lon == 0:
            skipped += 1
            continue

        attributes: dict[str, Any] = {}
        for field in schema.get("fields", []):
            source_col = field.get("excel_column") or field.get("alias") or field["name"]
            value = row[source_col] if source_col in df.columns else ""
            if pd.isna(value):
                attributes[field["name"]] = ""
            else:
                attributes[field["name"]] = str(value)[:255]

        rows.append(attributes)
        geometries.append(Point(lon, lat))

    if not rows:
        raise ExcelImportError(
            "Geçerli koordinatlı kayıt bulunamadı. Enlem/boylam sütunlarını kontrol edin."
        )

    gdf = gpd.GeoDataFrame(rows, geometry=geometries, crs="EPSG:4326")
    return gdf, skipped


def _guess_label_field(schema: dict[str, Any]) -> Optional[str]:
    preferred = ("ad", "name", "isim", "baslik", "title", "aciklama")
    names = {field["name"] for field in schema.get("fields", [])}
    for candidate in preferred:
        if candidate in names:
            return candidate
    fields = schema.get("fields") or []
    return fields[0]["name"] if fields else None


def build_excel_map_preview(
    gdf: gpd.GeoDataFrame,
    schema: dict[str, Any],
    filename: str,
    *,
    max_features: int = 500,
) -> dict[str, Any]:
    """Excel GeoDataFrame'inden harita önizleme paketi üretir."""
    label_field = _guess_label_field(schema)
    limit = min(max(1, max_features), len(gdf))
    features: list[dict[str, Any]] = []

    for idx in range(limit):
        row = gdf.iloc[idx]
        geom = row.geometry
        if geom is None or geom.is_empty:
            continue

        properties: dict[str, Any] = {}
        for field in schema.get("fields", []):
            value = row.get(field["name"], "")
            properties[field["name"]] = "" if pd.isna(value) else str(value)[:120]

        label = ""
        if label_field:
            label = str(row.get(label_field, "") or "").strip()
        if not label:
            label = f"Kayıt {idx + 1}"
        properties["ad"] = label
        properties["label"] = label

        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [geom.x, geom.y]},
                "properties": properties,
            }
        )

    service_name = schema.get("service_name", "excel_katman")
    return {
        "title": f"{filename} — Excel önizleme",
        "matched_count": len(gdf),
        "map_feature_count": len(features),
        "analysis": {"label": f"Excel içe aktarım · {service_name}"},
        "layers": [
            {
                "id": "excel_preview",
                "name": service_name,
                "style": "results",
                "geojson": {"type": "FeatureCollection", "features": features},
            }
        ],
    }


def parse_excel_preview(
    data: bytes,
    filename: str,
    service_name: Optional[str] = None,
) -> dict[str, Any]:
    """Excel dosyasını analiz eder; şema ve önizleme döner."""
    df = _read_excel_bytes(data, filename)
    lat_col, lon_col = detect_coordinate_columns(list(df.columns))

    if not lat_col or not lon_col:
        raise ExcelImportError(
            "Koordinat sütunu bulunamadı. X/Y, enlem/boylam veya lat/lon benzeri sütun adları kullanın."
        )

    resolved_service = service_name or _service_name_from_filename(filename)
    schema = build_schema_from_dataframe(df, lat_col, lon_col, resolved_service)
    gdf, skipped = dataframe_to_geodataframe(df, schema)

    preview_rows: list[dict[str, Any]] = []
    for idx in range(min(25, len(gdf))):
        row = gdf.iloc[idx]
        item = {field["name"]: row.get(field["name"], "") for field in schema["fields"]}
        geom = row.geometry
        item["_lat"] = round(geom.y, 6) if geom else None
        item["_lon"] = round(geom.x, 6) if geom else None
        preview_rows.append(item)

    schema_for_ui = {
        key: value for key, value in schema.items() if key not in {"lat_column", "lon_column"}
    }

    map_preview = build_excel_map_preview(gdf, schema_for_ui, filename)

    return {
        "filename": filename,
        "schema": schema_for_ui,
        "full_schema": schema,
        "row_count": len(df),
        "imported_count": len(gdf),
        "skipped_count": skipped,
        "lat_column": lat_col,
        "lon_column": lon_col,
        "columns": list(df.columns),
        "preview_rows": preview_rows,
        "map_preview": map_preview,
    }


def excel_bytes_to_geodataframe(
    data: bytes,
    schema: dict[str, Any],
    filename: str,
    *,
    full_schema: Optional[dict[str, Any]] = None,
) -> gpd.GeoDataFrame:
    """Kayıtlı Excel baytlarından GeoDataFrame üretir."""
    df = _read_excel_bytes(data, filename)
    working_schema = full_schema or schema
    gdf, _skipped = dataframe_to_geodataframe(df, working_schema)
    return gdf
