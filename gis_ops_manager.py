"""GIS uzmanı ve operatör iş akışları — kalite kontrol, özet, dışa aktarma."""

from __future__ import annotations

import re
from typing import Any, Optional

import geopandas as gpd
import pandas as pd
from shapely.geometry import mapping

from gis_manager import GISError, _get_feature_layer, connect_gis, query_feature_layer
from poi_manager import sanitize_service_name
from spatial_manager import load_layer_geodataframe

# Türkiye yaklaşık sınırları (WGS84)
TURKEY_BBOX = (25.5, 35.5, 45.5, 42.5)
MAX_QC_FEATURES = 8000
MAX_EXPORT_FEATURES = 2000

THEME_PALETTE = [
    "#2563eb",
    "#dc2626",
    "#16a34a",
    "#ca8a04",
    "#9333ea",
    "#0891b2",
    "#ea580c",
    "#4f46e5",
    "#be185d",
    "#0d9488",
    "#7c3aed",
    "#b45309",
]

GRADIENT_LOW = "#2563eb"
GRADIENT_HIGH = "#dc2626"


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.lstrip("#")
    return int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)


def _rgb_to_hex(red: int, green: int, blue: int) -> str:
    return f"#{red:02x}{green:02x}{blue:02x}"


def _gradient_color(value: float, vmin: float, vmax: float) -> str:
    if vmax <= vmin:
        t = 0.5
    else:
        t = max(0.0, min(1.0, (value - vmin) / (vmax - vmin)))
    r1, g1, b1 = _hex_to_rgb(GRADIENT_LOW)
    r2, g2, b2 = _hex_to_rgb(GRADIENT_HIGH)
    return _rgb_to_hex(
        int(r1 + (r2 - r1) * t),
        int(g1 + (g2 - g1) * t),
        int(b1 + (b2 - b1) * t),
    )


def _resolve_field_name(gdf: gpd.GeoDataFrame, field_name: str) -> str:
    field_map = {col.lower(): col for col in gdf.columns if col != "geometry"}
    actual = field_map.get(field_name.lower())
    if not actual:
        raise GisOpsError(f"Alan bulunamadı: {field_name}")
    return actual


def _should_use_gradient(series: pd.Series) -> bool:
    numeric = pd.to_numeric(series, errors="coerce")
    valid = numeric.notna().sum()
    if valid < max(3, int(len(series) * 0.6)):
        return False
    return int(numeric.nunique(dropna=True)) > 8


def parse_thematic_where_clause(text: str) -> Optional[str]:
    """Tematik harita isteğinden ArcGIS WHERE ifadesi çıkarır."""
    where_match = re.search(
        r"(?:where|kosul|koşul|filtre)\s+(.+?)(?:\s+(?:ile|ve)\s+)?(?:tematik|harita|haritayi|haritayı)|$",
        text.strip(),
        flags=re.IGNORECASE,
    )
    if where_match:
        clause = where_match.group(1).strip().rstrip(".,;")
        if clause:
            return clause

    eq_match = re.search(
        r"([\w][\w\d_]{1,60})\s*=\s*['\"]?([^'\";\n]+?)['\"]?(?:\s+(?:olan|olanlari|olanları|kayit|kayıt)|\s+ile|\s+ve|\s+tematik|$)",
        text,
        flags=re.IGNORECASE,
    )
    if eq_match:
        field = eq_match.group(1).strip()
        value = eq_match.group(2).strip().rstrip(".,;")
        if value.replace(".", "", 1).isdigit():
            return f"{field} = {value}"
        return f"{field} = '{value}'"
    return None


class GisOpsError(RuntimeError):
    """GIS operasyon hatası."""


def list_gis_capabilities() -> dict[str, Any]:
    """Uzman ve operatör yetenek listesi (LLM + API)."""
    return {
        "roles": {
            "gis_expert": [
                "Katman şeması ve metadata inceleme",
                "Veri kalitesi (QC) analizi",
                "Mekansal analiz (tampon, kesişim, içinde/dışında)",
                "Koordinat sistemi ve projeksiyon yorumlama",
                "Katman tasarımı ve yayınlama",
                "Alan hesaplama ve türetilmiş alan ekleme",
            ],
            "gis_operator": [
                "Katman arama ve kayıt sayımı",
                "SQL WHERE sorguları",
                "Kayıt ekleme / güncelleme / alan doldurma",
                "Excel/CSV içe aktarma ve mevcut katmana ekleme",
                "Filtre önizleme ve raporlama",
                "Harita önizleme ve dışa aktarma",
                "POI/OSM veri çekme",
            ],
        },
        "intents": [
            "portal_layer_summary",
            "portal_data_quality",
            "portal_field_breakdown",
            "portal_layer_export",
            "portal_layer_query",
            "portal_spatial_analysis",
            "portal_layer_field_update",
            "portal_thematic_renderer",
        ],
        "quality_checks": [
            "duplicate_coordinates",
            "null_geometry",
            "outside_turkey",
            "empty_label_field",
        ],
    }


def _layer_field_defs(layer: Any) -> list[dict[str, Any]]:
    return [
        {
            "name": field.get("name"),
            "alias": field.get("alias") or field.get("name"),
            "type": field.get("type", ""),
        }
        for field in layer.properties.get("fields", [])
        if field.get("name")
    ]


def get_layer_operational_summary(
    item_id: str,
    layer_index: int = 0,
) -> dict[str, Any]:
    """GIS operatörü için katman özet kartı."""
    gis = connect_gis()
    item = gis.content.get(item_id)
    if not item:
        raise GisOpsError(f"İçerik bulunamadı: {item_id}")

    layer = _get_feature_layer(item, layer_index)
    props = layer.properties
    total = layer.query(where="1=1", return_count_only=True)

    extent = None
    try:
        ext = layer.properties.get("extent") or {}
        if ext:
            extent = {
                "xmin": ext.get("xmin"),
                "ymin": ext.get("ymin"),
                "xmax": ext.get("xmax"),
                "ymax": ext.get("ymax"),
            }
    except Exception:
        extent = None

    return {
        "item_id": item_id,
        "item_title": item.title,
        "layer_index": layer_index,
        "layer_name": props.get("name", ""),
        "geometry_type": props.get("geometryType", ""),
        "total_count": total,
        "extent": extent,
        "fields": _layer_field_defs(layer),
        "field_count": len(_layer_field_defs(layer)),
        "capabilities": props.get("capabilities", ""),
    }


def _guess_label_column(gdf: gpd.GeoDataFrame) -> Optional[str]:
    for candidate in ("ad", "name", "isim", "baslik", "title", "aciklama"):
        if candidate in gdf.columns:
            return candidate
    for col in gdf.columns:
        if col not in ("geometry", "_length_m", "_distance_m") and not col.lower().startswith("object"):
            return col
    return None


def run_data_quality_check(
    item_id: str,
    layer_index: int = 0,
    *,
    max_features: int = MAX_QC_FEATURES,
) -> dict[str, Any]:
    """GIS uzmanı veri kalitesi kontrolü."""
    item, layer, gdf = load_layer_geodataframe(item_id, layer_index)
    total_in_layer = layer.query(where="1=1", return_count_only=True)
    sampled = len(gdf) < total_in_layer

    issues: list[dict[str, Any]] = []
    null_geom = 0
    outside_turkey = 0
    empty_labels = 0
    label_col = _guess_label_column(gdf)

    min_lon, min_lat, max_lon, max_lat = TURKEY_BBOX
    coord_buckets: dict[str, list[Any]] = {}

    for idx, row in gdf.iterrows():
        geom = row.geometry
        oid = row.get("OBJECTID") or row.get("objectid") or idx

        if geom is None or geom.is_empty:
            null_geom += 1
            issues.append({"type": "null_geometry", "objectid": oid})
            continue

        if not (min_lon <= geom.x <= max_lon and min_lat <= geom.y <= max_lat):
            outside_turkey += 1
            issues.append(
                {
                    "type": "outside_turkey",
                    "objectid": oid,
                    "lon": round(geom.x, 6),
                    "lat": round(geom.y, 6),
                }
            )

        if label_col:
            value = row.get(label_col)
            if value is None or str(value).strip() == "":
                empty_labels += 1

        bucket = f"{round(geom.x, 5)}:{round(geom.y, 5)}"
        coord_buckets.setdefault(bucket, []).append(oid)

    duplicate_groups = [
        {"coordinate": key, "objectids": ids, "count": len(ids)}
        for key, ids in coord_buckets.items()
        if len(ids) > 1
    ]
    duplicate_count = sum(group["count"] - 1 for group in duplicate_groups)

    score = 100
    if total_in_layer:
        penalty = (
            null_geom * 5
            + outside_turkey * 3
            + duplicate_count * 2
            + empty_labels
        ) / max(len(gdf), 1) * 100
        score = max(0, min(100, round(100 - penalty)))

    return {
        "item_id": item_id,
        "item_title": item.title,
        "layer_name": layer.properties.get("name", ""),
        "total_count": total_in_layer,
        "analyzed_count": len(gdf),
        "sampled": sampled,
        "quality_score": score,
        "checks": {
            "null_geometry": null_geom,
            "outside_turkey": outside_turkey,
            "duplicate_coordinates": duplicate_count,
            "duplicate_groups": len(duplicate_groups),
            "empty_labels": empty_labels,
            "label_field": label_col,
        },
        "duplicate_preview": duplicate_groups[:10],
        "issue_preview": issues[:20],
        "recommendations": _quality_recommendations(
            null_geom=null_geom,
            outside_turkey=outside_turkey,
            duplicate_count=duplicate_count,
            empty_labels=empty_labels,
            sampled=sampled,
        ),
    }


def _quality_recommendations(**flags: Any) -> list[str]:
    tips: list[str] = []
    if flags.get("null_geom"):
        tips.append("Geometrisi boş kayıtları silin veya koordinatlarını düzeltin.")
    if flags.get("outside_turkey"):
        tips.append("Türkiye dışı koordinatlar projeksiyon hatası olabilir; EPSG kontrolü yapın.")
    if flags.get("duplicate_count"):
        tips.append("Aynı koordinata düşen kayıtları birleştirin veya silin.")
    if flags.get("empty_labels"):
        tips.append("Ad/isim alanı boş kayıtları doldurun.")
    if flags.get("sampled"):
        tips.append("Katman büyük; tam QC için alt küme yerine sunucu tarafı sorgu kullanın.")
    if not tips:
        tips.append("Kritik veri kalitesi sorunu görünmüyor.")
    return tips


def get_field_breakdown(
    item_id: str,
    field_name: str,
    layer_index: int = 0,
    *,
    limit: int = 20,
) -> dict[str, Any]:
    """Alan değer dağılımı (operatör raporu)."""
    item, layer, gdf = load_layer_geodataframe(item_id, layer_index)
    field_map = {col.lower(): col for col in gdf.columns if col != "geometry"}
    actual = field_map.get(field_name.lower())
    if not actual:
        raise GisOpsError(f"Alan bulunamadı: {field_name}")

    series = gdf[actual].fillna("(boş)").astype(str)
    counts = series.value_counts().head(max(1, min(limit, 50)))
    breakdown = [
        {"value": str(value), "count": int(count)}
        for value, count in counts.items()
    ]

    return {
        "item_id": item_id,
        "item_title": item.title,
        "layer_name": layer.properties.get("name", ""),
        "field": actual,
        "total_count": len(gdf),
        "unique_count": int(series.nunique()),
        "breakdown": breakdown,
    }


def _gdf_to_feature_collection(
    gdf: gpd.GeoDataFrame,
    *,
    max_features: int = MAX_EXPORT_FEATURES,
) -> tuple[dict[str, Any], int]:
    """GeoDataFrame'i GeoJSON FeatureCollection'a çevirir."""
    export = gdf.head(max(1, min(max_features, MAX_EXPORT_FEATURES)))
    features: list[dict[str, Any]] = []
    skip_cols = {"geometry", "_length_m", "_distance_m"}

    for _, row in export.iterrows():
        geom = row.geometry
        if geom is None or geom.is_empty:
            continue
        props = {
            str(col): "" if pd.isna(row[col]) else row[col]
            for col in export.columns
            if col not in skip_cols
        }
        features.append(
            {
                "type": "Feature",
                "geometry": mapping(geom),
                "properties": props,
            }
        )

    return {"type": "FeatureCollection", "features": features}, len(features)


def build_map_preview_from_gdf(
    gdf: gpd.GeoDataFrame,
    *,
    title: str,
    layer_name: str = "Sonuçlar",
    analysis_label: str = "Katman önizleme",
    max_features: int = 500,
) -> dict[str, Any]:
    """GeoDataFrame'den harita önizleme paketi üretir."""
    collection, shown = _gdf_to_feature_collection(gdf, max_features=max_features)
    return {
        "title": title,
        "matched_count": len(gdf),
        "map_feature_count": shown,
        "analysis": {"label": analysis_label},
        "layers": [
            {
                "id": "results",
                "name": layer_name,
                "style": "results",
                "geojson": collection,
            }
        ],
    }


def build_thematic_map_preview(
    gdf: gpd.GeoDataFrame,
    field_name: str,
    *,
    title: str,
    layer_name: str = "Sonuçlar",
    max_features: int = 500,
    where_label: Optional[str] = None,
) -> dict[str, Any]:
    """Alan değerine göre kategorik veya sayısal gradyan tematik harita üretir."""
    actual = _resolve_field_name(gdf, field_name)
    raw_series = gdf[actual]
    use_gradient = _should_use_gradient(raw_series)

    export = gdf.head(max(1, min(max_features, MAX_EXPORT_FEATURES)))
    features: list[dict[str, Any]] = []
    skip_cols = {"geometry", "_length_m", "_distance_m"}

    if use_gradient:
        numeric = pd.to_numeric(raw_series, errors="coerce")
        vmin = float(numeric.min(skipna=True))
        vmax = float(numeric.max(skipna=True))
        legend = [
            {"value": f"{vmin:g}", "color": GRADIENT_LOW, "count": None},
            {"value": f"{vmax:g}", "color": GRADIENT_HIGH, "count": None},
        ]
        thematic_meta = {
            "field": actual,
            "mode": "gradient",
            "legend": legend,
            "min": vmin,
            "max": vmax,
        }
        analysis_label = f"Tematik gradyan · {actual}"
    else:
        series = raw_series.fillna("(boş)").astype(str)
        counts = series.value_counts()
        color_map = {
            str(value): THEME_PALETTE[index % len(THEME_PALETTE)]
            for index, value in enumerate(counts.index)
        }
        legend = [
            {
                "value": str(value),
                "color": color_map[str(value)],
                "count": int(counts[value]),
            }
            for value in counts.index[:24]
        ]
        thematic_meta = {
            "field": actual,
            "mode": "categorical",
            "legend": legend,
        }
        analysis_label = f"Tematik kategorik · {actual}"

    if where_label:
        analysis_label = f"{analysis_label} · {where_label}"

    for _, row in export.iterrows():
        geom = row.geometry
        if geom is None or geom.is_empty:
            continue
        props = {
            str(col): "" if pd.isna(row[col]) else row[col]
            for col in export.columns
            if col not in skip_cols
        }
        if use_gradient:
            num_val = pd.to_numeric(row[actual], errors="coerce")
            if pd.isna(num_val):
                theme_value = "(boş)"
                color = "#94a3b8"
            else:
                theme_value = f"{float(num_val):g}"
                color = _gradient_color(float(num_val), vmin, vmax)
        else:
            theme_value = "(boş)" if pd.isna(row[actual]) else str(row[actual])
            color = color_map.get(theme_value, "#94a3b8")
        props["_theme_color"] = color
        props["_theme_value"] = theme_value
        features.append(
            {
                "type": "Feature",
                "geometry": mapping(geom),
                "properties": props,
            }
        )

    collection = {"type": "FeatureCollection", "features": features}
    return {
        "title": title,
        "matched_count": len(gdf),
        "map_feature_count": len(features),
        "analysis": {"label": analysis_label},
        "layers": [
            {
                "id": "thematic",
                "name": layer_name,
                "style": "thematic",
                "thematic": thematic_meta,
                "geojson": collection,
            }
        ],
    }


def export_layer_thematic_map(
    item_id: str,
    field_name: str,
    layer_index: int = 0,
    *,
    where: str = "1=1",
    max_features: int = MAX_EXPORT_FEATURES,
) -> dict[str, Any]:
    """Katmanı alan değerine göre tematik renklendirilmiş harita olarak dışa aktarır."""
    where_clause = (where or "1=1").strip() or "1=1"
    item, layer, gdf = load_layer_geodataframe(
        item_id,
        layer_index,
        where=where_clause,
        max_features=max_features,
    )
    if gdf.empty:
        raise GisOpsError("Tematik harita için kayıt bulunamadı.")

    actual = _resolve_field_name(gdf, field_name)
    layer_label = layer.properties.get("name", "katman")
    where_label = None if where_clause in ("", "1=1") else f"WHERE {where_clause}"
    preview = build_thematic_map_preview(
        gdf,
        actual,
        title=f"{item.title} — {actual} tematik",
        layer_name=layer_label,
        max_features=max_features,
        where_label=where_label,
    )
    unique_count = int(gdf[actual].fillna("(boş)").astype(str).nunique())
    mode = (preview["layers"][0].get("thematic") or {}).get("mode", "categorical")
    return {
        "item_id": item_id,
        "item_title": item.title,
        "layer_name": layer_label,
        "field": actual,
        "mode": mode,
        "where": where_clause if where_clause not in ("", "1=1") else None,
        "unique_count": unique_count,
        "exported_count": preview["map_feature_count"],
        "total_count": len(gdf),
        "truncated": len(gdf) > preview["map_feature_count"],
        "map_preview": preview,
    }


def _arcgis_color(hex_color: str, alpha: int = 180) -> list[int]:
    red, green, blue = _hex_to_rgb(hex_color)
    return [red, green, blue, alpha]


def _arcgis_symbol(geometry_type: str, hex_color: str, *, alpha: int = 180) -> dict[str, Any]:
    fill = _arcgis_color(hex_color, alpha)
    edge = _arcgis_color(hex_color, 255)
    geom = geometry_type or "esriGeometryPolygon"
    if "Point" in geom:
        return {
            "type": "esriSMS",
            "style": "esriSMSCircle",
            "color": fill,
            "size": 7,
            "outline": {"type": "esriSLS", "style": "esriSLSSolid", "color": edge, "width": 1},
        }
    if "Line" in geom or "Polyline" in geom:
        return {"type": "esriSLS", "style": "esriSLSSolid", "color": edge, "width": 2}
    return {
        "type": "esriSFS",
        "style": "esriSFSSolid",
        "color": fill,
        "outline": {"type": "esriSLS", "style": "esriSLSSolid", "color": edge, "width": 1.2},
    }


def build_thematic_renderer(
    gdf: gpd.GeoDataFrame,
    field_name: str,
    geometry_type: str,
) -> tuple[dict[str, Any], str]:
    """GeoDataFrame alanından ArcGIS renderer tanımı üretir."""
    actual = _resolve_field_name(gdf, field_name)
    series = gdf[actual]
    if _should_use_gradient(series):
        numeric = pd.to_numeric(series, errors="coerce")
        vmin = float(numeric.min(skipna=True))
        vmax = float(numeric.max(skipna=True))
        if vmax <= vmin:
            vmax = vmin + 1.0
        class_count = 6
        span = vmax - vmin
        breaks: list[dict[str, Any]] = []
        for index in range(class_count):
            class_min = vmin + (span * index / class_count)
            class_max = vmin + (span * (index + 1) / class_count)
            if index == class_count - 1:
                class_max = vmax
            color = _gradient_color((class_min + class_max) / 2, vmin, vmax)
            breaks.append(
                {
                    "classMinValue": class_min,
                    "classMaxValue": class_max,
                    "label": f"{class_min:g} – {class_max:g}",
                    "symbol": _arcgis_symbol(geometry_type, color),
                }
            )
        renderer = {
            "type": "classBreaks",
            "field": actual,
            "classificationMethod": "esriClassifyEqualInterval",
            "minValue": vmin,
            "classBreakInfos": breaks,
        }
        return renderer, "gradient"

    value_series = series.fillna("(boş)").astype(str)
    counts = value_series.value_counts()
    unique_infos: list[dict[str, Any]] = []
    for index, value in enumerate(counts.index[:24]):
        color = THEME_PALETTE[index % len(THEME_PALETTE)]
        unique_infos.append(
            {
                "value": value,
                "label": str(value),
                "symbol": _arcgis_symbol(geometry_type, color),
            }
        )
    renderer = {
        "type": "uniqueValue",
        "field1": actual,
        "defaultSymbol": _arcgis_symbol(geometry_type, "#94a3b8"),
        "uniqueValueInfos": unique_infos,
    }
    return renderer, "categorical"


def apply_layer_thematic_renderer(
    item_id: str,
    field_name: str,
    layer_index: int = 0,
    *,
    where: str = "1=1",
    max_features: int = MAX_EXPORT_FEATURES,
) -> dict[str, Any]:
    """Tematik renklendirmeyi portal katmanının renderer'ına yazar."""
    where_clause = (where or "1=1").strip() or "1=1"
    item, layer, gdf = load_layer_geodataframe(
        item_id,
        layer_index,
        where=where_clause,
        max_features=max_features,
    )
    if gdf.empty:
        raise GisOpsError("Tematik renderer için kayıt bulunamadı.")

    geometry_type = str(layer.properties.get("geometryType") or "esriGeometryPolygon")
    renderer, mode = build_thematic_renderer(gdf, field_name, geometry_type)
    actual = _resolve_field_name(gdf, field_name)
    update_result = layer.manager.update_definition({"drawingInfo": {"renderer": renderer}})
    if isinstance(update_result, dict) and update_result.get("success") is False:
        error = update_result.get("error") or update_result
        raise GisOpsError(f"Renderer güncellenemedi: {error}")

    unique_count = int(gdf[actual].fillna("(boş)").astype(str).nunique())
    layer_label = layer.properties.get("name", "katman")
    return {
        "item_id": item_id,
        "item_title": item.title,
        "layer_name": layer_label,
        "layer_index": layer_index,
        "field": actual,
        "mode": mode,
        "where": where_clause if where_clause not in ("", "1=1") else None,
        "unique_count": unique_count,
        "sample_count": len(gdf),
        "renderer": renderer,
        "updated": True,
    }


def export_layer_geojson(
    item_id: str,
    layer_index: int = 0,
    *,
    where: str = "1=1",
    max_features: int = MAX_EXPORT_FEATURES,
) -> dict[str, Any]:
    """Katmanı GeoJSON olarak dışa aktarır (önizleme/indirme)."""
    where_clause = (where or "1=1").strip() or "1=1"
    item, layer, gdf = load_layer_geodataframe(
        item_id,
        layer_index,
        where=where_clause,
        max_features=max_features,
    )
    if gdf.empty:
        if where_clause not in ("", "1=1"):
            raise GisOpsError(f"'{where_clause}' koşuluna uyan kayıt bulunamadı.")
        raise GisOpsError("Dışa aktarılacak kayıt yok.")

    collection, exported_count = _gdf_to_feature_collection(gdf, max_features=max_features)
    layer_label = layer.properties.get("name", "katman")
    analysis_label = (
        f"Katman dışa aktarım · WHERE {where_clause}"
        if where_clause not in ("", "1=1")
        else "Katman dışa aktarım"
    )
    return {
        "item_id": item_id,
        "item_title": item.title,
        "layer_name": layer_label,
        "exported_count": exported_count,
        "total_count": len(gdf),
        "truncated": len(gdf) > exported_count,
        "geojson": collection,
        "map_preview": build_map_preview_from_gdf(
            gdf,
            title=f"{item.title} — dışa aktarım",
            layer_name=layer_label,
            analysis_label=analysis_label,
            max_features=max_features,
        ),
    }


def parse_thematic_map_intent(text: str) -> Optional[dict[str, Any]]:
    """Alan değerine göre tematik harita açma niyetini ayrıştırır."""
    norm = (
        text.lower()
        .replace("ı", "i")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ş", "s")
        .replace("ç", "c")
    )

    has_thematic = any(
        token in norm
        for token in ("tematik", "thematic", "renklendir", "renklerle", "kategorik")
    )
    has_map = any(
        token in norm
        for token in ("harita", "haritada", "haritayi", "haritayı", "haritayi ac", "haritayı aç")
    )
    has_field_rule = bool(
        re.search(r"(kolon|sutun|alan).{0,24}(gore|göre)", norm)
        or re.search(r"(gore|göre).{0,24}(kolon|sutun|alan)", norm)
    )

    if not ((has_thematic and has_map) or (has_thematic and has_field_rule)):
        return None

    field: Optional[str] = None
    field_patterns = (
        r"([\w][\w\d_]{1,60})\s+(?:kolonu?na?|sutunu?na?|alan[iı]na?)\s+(?:gore|göre)",
        r"(?:kolon|sutun|alan)\s+([\w][\w\d_]{1,60})\s+(?:gore|göre)",
        r"([\w][\w\d_]{1,60})\s+(?:kolon|sutun|alan)(?:u|una)?\s+.*tematik",
    )
    for pattern in field_patterns:
        match = re.search(pattern, norm)
        if match:
            field = match.group(1)
            break

    if not field:
        loose = re.search(r"([\w][\w\d_]{1,60})\s+(?:kolon|sutun|alan)", norm)
        if loose:
            field = loose.group(1)

    where = parse_thematic_where_clause(text)
    return {"op": "thematic_map", "field": field, "where": where}


def parse_thematic_apply_intent(text: str) -> Optional[dict[str, Any]]:
    """Tematik renderer'ı portal katmanına uygulama niyeti."""
    norm = (
        text.lower()
        .replace("ı", "i")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ş", "s")
        .replace("ç", "c")
    )
    apply_markers = (
        "uygula",
        "portalda",
        "arcgis",
        "servise",
        "renderer",
        "katmana yaz",
        "katmanina yaz",
        "yayinla",
        "yayınla",
        "sembol",
    )
    if not any(marker in norm for marker in apply_markers):
        return None

    base = parse_thematic_map_intent(text)
    if not base or not base.get("field"):
        return None
    return {**base, "op": "thematic_apply"}


def parse_gis_ops_intent(text: str) -> Optional[dict[str, Any]]:
    """Türkçe operatör/uzman komutlarını ayrıştırır."""
    norm = (
        text.lower()
        .replace("ı", "i")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ş", "s")
        .replace("ç", "c")
    )

    if any(
        phrase in norm
        for phrase in (
            "veri kalitesi",
            "kalite kontrol",
            "quality check",
            "qc ",
            " qc",
            "veri kalite",
        )
    ):
        return {"op": "data_quality"}

    if any(phrase in norm for phrase in ("disa aktar", "dışa aktar", "export", "geojson")):
        where_match = re.search(
            r"(?:where|kosul|koşul|filtre)\s+(.+)$",
            text.strip(),
            flags=re.IGNORECASE,
        )
        return {"op": "export", "where": where_match.group(1).strip() if where_match else None}

    if re.search(r"alan\s*(?:hesapla|ekle|olustur|oluştur|türet|uret)", norm):
        return {"op": "geometry_field", "mode": "geometry_area_m2", "field": "alan_m2"}

    if re.search(r"uzunluk\s*(?:hesapla|ekle|olustur|oluştur|türet|uret)", norm):
        return {"op": "geometry_field", "mode": "geometry_length_m", "field": "uzunluk_m"}

    if any(
        phrase in norm
        for phrase in (
            "katman ozeti",
            "katman özeti",
            "layer summary",
            "metadata",
            "meta veri",
            "kac kayit",
            "kaç kayıt",
            "kayit say",
            "kayıt say",
        )
    ):
        return {"op": "summary"}

    match = re.search(
        r"(?:(\w+)\s+alani?nda?|(\w+)\s+sutununda?|alan[iı]\s+(\w+))\s+(?:benzersiz|dagilim|dağılım|distinct|frekans)",
        norm,
    )
    if match:
        field = next(g for g in match.groups() if g)
        return {"op": "field_breakdown", "field": field}

    thematic_apply = parse_thematic_apply_intent(text)
    if thematic_apply:
        return thematic_apply

    thematic = parse_thematic_map_intent(text)
    if thematic:
        return thematic

    if re.search(r"\b(\w+)\s+alan[iı]nda?\s+kac\b", norm):
        field = re.search(r"\b(\w+)\s+alan[iı]nda?\s+kac\b", norm).group(1)
        return {"op": "field_breakdown", "field": field}

    if re.search(r"\b(sil|delete|kaldir|kaldır)\b", norm) and re.search(
        r"\b(katman|layer|icerik|içerik|servis)\b", norm
    ):
        return {"op": "delete"}

    rename_match = re.search(
        r"(?:adini|adını|isimini|basligini|başlığını)\s+([a-zA-Z0-9_\-\s]{2,80}?)\s+"
        r"(?:olarak\s+)?(?:yap|degistir|değiştir|yeniden\s+adlandir|adlandir)",
        text,
        flags=re.IGNORECASE,
    )
    if rename_match:
        new_title = sanitize_service_name(rename_match.group(1).strip())
        return {"op": "rename", "new_title": new_title}

    if re.search(r"yeniden\s+adlandir|yeniden\s+adlandır|adini\s+degistir|adını\s+değiştir", norm):
        return {"op": "rename", "new_title": None}

    return None


def parse_portal_list_intent(text: str) -> Optional[dict[str, Any]]:
    """Portal katman/içerik listeleme niyetini çıkarır."""
    norm = (
        text.lower()
        .replace("ı", "i")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ş", "s")
        .replace("ç", "c")
    )
    stripped = norm.strip()
    if not stripped:
        return None

    list_verbs = ("getir", "listele", "goster", "bul", "listesi", "goreyim", "gorelim")
    has_list = any(verb in stripped for verb in list_verbs)

    # Belirli bir katman adı araması (ör. hunat yollarını portalda ara)
    if re.search(r"portalda\s+ara\b", stripped) and not re.search(
        r"katmanlar|katmanlari|icerikler|icerikleri|layerlar|servisler",
        stripped,
    ):
        return None

    portal_layer_phrases = (
        "portaldaki katman",
        "portal katman",
        "katmanlarimi",
        "katmanlarim",
        "yayinladigim katman",
        "benim katman",
        "portal icerik",
        "layerlarim",
        "servislerimi",
        "feature layer",
    )
    if any(phrase in stripped for phrase in portal_layer_phrases):
        item_type = "Feature Layer"
        if "harita" in stripped and "katman" not in stripped:
            item_type = "Web Map"
        return {
            "query": "*",
            "item_type": item_type,
            "mine": True,
            "max_items": 30,
        }

    if has_list and re.search(
        r"(?:katmanlar?(?:i|imi|lari)?|layerlar?|servisler?)\b",
        stripped,
    ):
        mine = any(token in stripped for token in ("benim", "yayinlad", "portaldaki", "portal"))
        return {
            "query": "*",
            "item_type": "Feature Layer",
            "mine": mine or "portaldaki" in stripped or "portal" in stripped,
            "max_items": 30,
        }

    if has_list and re.search(r"(?:yayinlad|benim).{0,24}katman", stripped):
        return {
            "query": "*",
            "item_type": "Feature Layer",
            "mine": True,
            "max_items": 30,
        }

    return None
