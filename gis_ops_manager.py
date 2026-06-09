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
