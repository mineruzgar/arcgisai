"""ArcGIS Enterprise bağlantısı, portal keşfi ve Feature Layer yayınlama modülü."""

import re
from datetime import datetime
from typing import Any, Optional

import geopandas as gpd
import pandas as pd
from arcgis.features import FeatureLayerCollection
from arcgis.features.geo._accessor import GeoAccessor
from arcgis.gis import GIS
from shapely.geometry import shape
from sqlalchemy.engine import Engine

from config import get_arcgis_config
from db_manager import _validate_table_name, get_engine

OBJECTID_FIELD: dict[str, Any] = {
    "name": "OBJECTID",
    "type": "esriFieldTypeOID",
    "actualType": "int",
    "alias": "OBJECTID",
    "sqlType": "sqlTypeInteger",
    "nullable": False,
    "editable": False,
}

FIELD_TYPE_DEFAULTS: dict[str, dict[str, Any]] = {
    "esriFieldTypeString": {
        "actualType": "nvarchar",
        "sqlType": "sqlTypeNVarchar",
        "length": 255,
    },
    "esriFieldTypeInteger": {
        "actualType": "int",
        "sqlType": "sqlTypeInteger",
    },
    "esriFieldTypeDouble": {
        "actualType": "float",
        "sqlType": "sqlTypeFloat",
    },
    "esriFieldTypeDate": {
        "sqlType": "sqlTypeOther",
    },
}


PORTAL_ITEM_TYPES: dict[str, str] = {
    "feature_layer": "Feature Layer",
    "feature_service": "Feature Service",
    "web_map": "Web Map",
    "web_app": "Web Mapping Application",
    "dashboard": "Dashboard",
    "scene_layer": "Scene Layer",
}

# Portalda yayınlanan katmanlar çoğu zaman Feature Service olarak görünür.
ITEM_TYPE_SEARCH_ALIASES: dict[str, list[str]] = {
    "Feature Layer": ["Feature Layer", "Feature Service"],
}

OWNER_PLACEHOLDER_PATTERN = re.compile(
    r"owner:(?:\$\{)?(?:kullanici|username|user|me|current_user)(?:\})?",
    re.IGNORECASE,
)


class GISError(Exception):
    """ArcGIS portal işlemi hatası."""


def connect_gis() -> GIS:
    """ArcGIS Enterprise / Portal bağlantısı kurar."""
    config = get_arcgis_config()
    try:
        gis = GIS(config.portal_url, config.username, config.password)
    except Exception as exc:
        raise GISError(f"Portal bağlantısı kurulamadı: {exc}") from exc
    return gis


def _format_timestamp(ts: Any) -> Optional[str]:
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(int(ts) / 1000).strftime("%Y-%m-%d %H:%M")
    except (OSError, ValueError, TypeError):
        return None


def _item_to_summary(item: Any, portal_url: str) -> dict[str, Any]:
    item_id = getattr(item, "id", None) or getattr(item, "itemid", "")
    homepage = getattr(item, "homepage", None)
    if not homepage and item_id:
        homepage = f"{portal_url.rstrip('/')}/home/item.html?id={item_id}"

    return {
        "id": item_id,
        "title": getattr(item, "title", "") or "(İsimsiz)",
        "type": getattr(item, "type", ""),
        "owner": getattr(item, "owner", ""),
        "created": _format_timestamp(getattr(item, "created", None)),
        "modified": _format_timestamp(getattr(item, "modified", None)),
        "tags": list(getattr(item, "tags", []) or []),
        "url": homepage,
    }


def _portal_username(gis: GIS) -> str:
    try:
        return gis.users.me.username
    except Exception:
        return get_arcgis_config().username


def _normalize_search_query(query: str, username: str, owner_only: bool) -> str:
    normalized = query.strip() if query and query.strip() else "*"
    if normalized in ("", "*"):
        normalized = "*"

    if OWNER_PLACEHOLDER_PATTERN.search(normalized):
        normalized = OWNER_PLACEHOLDER_PATTERN.sub(f"owner:{username}", normalized)

    if owner_only:
        if normalized == "*":
            return f"owner:{username}"
        if "owner:" not in normalized.lower():
            return f"owner:{username} {normalized}"

    return normalized


def _item_types_for_search(item_type: Optional[str]) -> list[Optional[str]]:
    if not item_type:
        return [None]
    return ITEM_TYPE_SEARCH_ALIASES.get(item_type, [item_type])


FEATURE_ITEM_TYPES = frozenset({"Feature Layer", "Feature Service"})


def _format_layer_field(field: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": field.get("name"),
        "type": field.get("type"),
        "alias": field.get("alias", field.get("name")),
        "nullable": field.get("nullable", True),
        "length": field.get("length"),
    }


def _extract_feature_layers(item: Any, layer_index: Optional[int] = None) -> list[dict[str, Any]]:
    flc = FeatureLayerCollection.fromitem(item)
    layers: list[dict[str, Any]] = []

    for idx, layer in enumerate(flc.layers):
        if layer_index is not None and idx != layer_index:
            continue

        props = layer.properties
        feature_count: Optional[int] = None
        try:
            feature_count = layer.query(where="1=1", return_count_only=True)
        except Exception:
            pass

        fields = [
            _format_layer_field(field)
            for field in props.get("fields", [])
            if field.get("type") != "esriFieldTypeGeometry"
            and field.get("name") not in ("Shape", "SHAPE")
        ]

        layers.append(
            {
                "index": idx,
                "name": props.get("name"),
                "geometry_type": props.get("geometryType"),
                "feature_count": feature_count,
                "fields": fields,
                "url": getattr(layer, "url", None),
            }
        )

    return layers


def get_portal_item_detail(
    item_id: str,
    layer_index: Optional[int] = None,
    gis: Optional[GIS] = None,
) -> dict[str, Any]:
    """Portal item detayını döner (katmanlar, alanlar, kayıt sayısı)."""
    gis = gis or connect_gis()
    portal_url = gis.url or get_arcgis_config().portal_url

    try:
        item = gis.content.get(item_id)
    except Exception as exc:
        raise GISError(f"İçerik bulunamadı: {item_id}") from exc

    if not item:
        raise GISError(f"İçerik bulunamadı: {item_id}")

    detail: dict[str, Any] = {
        **_item_to_summary(item, portal_url),
        "description": getattr(item, "snippet", None) or getattr(item, "description", None) or "",
        "service_url": getattr(item, "url", None),
        "layers": [],
    }

    if item.type in FEATURE_ITEM_TYPES:
        detail["layers"] = _extract_feature_layers(item, layer_index)

    return detail


def find_portal_item_by_title(
    title: str,
    item_type: Optional[str] = None,
    owner_only: bool = False,
    gis: Optional[GIS] = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Başlığa göre portal item arar.
    (tam_eşleşmeler, kısmi_eşleşmeler) döner.
    """
    items = search_portal_items(
        query=title,
        item_type=item_type,
        max_items=20,
        owner_only=owner_only,
        gis=gis,
    )
    title_lower = title.lower().strip()
    exact = [item for item in items if item["title"].lower() == title_lower]
    partial = [item for item in items if title_lower in item["title"].lower()]
    return exact, partial


def _get_feature_layer(item: Any, layer_index: int = 0) -> Any:
    if item.type not in FEATURE_ITEM_TYPES:
        raise GISError(f"'{item.type}' tipinde veri sorgusu yapılamaz.")

    flc = FeatureLayerCollection.fromitem(item)
    if not flc.layers:
        raise GISError("Feature layer bulunamadı.")

    if layer_index < 0 or layer_index >= len(flc.layers):
        raise GISError(f"Katman indeksi geçersiz: {layer_index}")

    return flc.layers[layer_index]


def query_feature_layer(
    item_id: str,
    where: str = "1=1",
    layer_index: int = 0,
    limit: int = 50,
    out_fields: Optional[list[str]] = None,
    count_only: bool = False,
    gis: Optional[GIS] = None,
) -> dict[str, Any]:
    """
    Feature layer üzerinde SQL WHERE sorgusu çalıştırır.

    where: ArcGIS SQL ifadesi (ör. "alan_m2 > 500", "ad LIKE '%park%'")
    """
    gis = gis or connect_gis()
    limit = max(1, min(limit, 100))
    where_clause = where.strip() or "1=1"

    try:
        item = gis.content.get(item_id)
    except Exception as exc:
        raise GISError(f"İçerik bulunamadı: {item_id}") from exc

    if not item:
        raise GISError(f"İçerik bulunamadı: {item_id}")

    layer = _get_feature_layer(item, layer_index)
    layer_name = layer.properties.get("name", f"layer_{layer_index}")
    out_fields_str = ",".join(out_fields) if out_fields else "*"

    try:
        total_matched = layer.query(where=where_clause, return_count_only=True)
    except Exception as exc:
        raise GISError(f"Sorgu çalıştırılamadı: {exc}") from exc

    if count_only:
        return {
            "item_id": item_id,
            "item_title": item.title,
            "layer_index": layer_index,
            "layer_name": layer_name,
            "where": where_clause,
            "total_matched": total_matched,
            "returned": 0,
            "fields": [],
            "features": [],
        }

    try:
        result = layer.query(
            where=where_clause,
            out_fields=out_fields_str,
            return_geometry=False,
            result_record_count=limit,
        )
    except Exception as exc:
        raise GISError(f"Sorgu çalıştırılamadı: {exc}") from exc

    features: list[dict[str, Any]] = []
    if result.features:
        for feature in result.features:
            features.append(dict(feature.attributes))

    fields = list(features[0].keys()) if features else []

    return {
        "item_id": item_id,
        "item_title": item.title,
        "layer_index": layer_index,
        "layer_name": layer_name,
        "where": where_clause,
        "total_matched": total_matched,
        "returned": len(features),
        "limit": limit,
        "fields": fields,
        "features": features,
    }


SKIP_SEED_FIELDS = frozenset(
    {
        "objectid",
        "globalid",
        "shape",
        "shape_length",
        "shape_area",
        "shape__length",
        "shape__area",
    }
)

SPATIAL_REFERENCE = {"wkid": 4326}

SAMPLE_VALUE_BUILDERS: dict[str, Any] = {
    "esriFieldTypeString": lambda index, field_name: f"Ornek {field_name} {index}",
    "esriFieldTypeInteger": lambda index, _field_name: index * 10,
    "esriFieldTypeDouble": lambda index, _field_name: round(index * 12.5, 2),
    "esriFieldTypeDate": lambda index, _field_name: datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
}


def _editable_layer_fields(layer: Any) -> list[dict[str, Any]]:
    fields: list[dict[str, Any]] = []
    for field in layer.properties.get("fields", []):
        name = (field.get("name") or "").lower()
        field_type = field.get("type", "")
        if name in SKIP_SEED_FIELDS or field_type == "esriFieldTypeOID":
            continue
        if field_type == "esriFieldTypeGeometry":
            continue
        fields.append(field)
    return fields


def _normalize_attributes(
    attributes: dict[str, Any],
    layer_fields: list[dict[str, Any]],
) -> dict[str, Any]:
    field_map = {(field.get("name") or "").lower(): field.get("name") for field in layer_fields}
    normalized: dict[str, Any] = {}

    for key, value in attributes.items():
        actual_name = field_map.get(key.lower())
        if actual_name and actual_name.lower() not in SKIP_SEED_FIELDS:
            normalized[actual_name] = value

    return normalized


def _sample_attributes(index: int, layer_fields: list[dict[str, Any]]) -> dict[str, Any]:
    attributes: dict[str, Any] = {}
    for field in layer_fields:
        name = field.get("name")
        field_type = field.get("type", "esriFieldTypeString")
        builder = SAMPLE_VALUE_BUILDERS.get(field_type, SAMPLE_VALUE_BUILDERS["esriFieldTypeString"])
        attributes[name] = builder(index, name)
    return attributes


def _sample_geometry(geometry_type: str, index: int, base_x: float = 29.0, base_y: float = 41.0) -> dict[str, Any]:
    offset = index * 0.01

    if geometry_type == "esriGeometryPoint":
        return {
            "x": base_x + offset,
            "y": base_y + offset,
            "spatialReference": SPATIAL_REFERENCE,
        }

    if geometry_type == "esriGeometryPolyline":
        x1, y1 = base_x + offset, base_y + offset
        return {
            "paths": [[[x1, y1], [x1 + 0.02, y1 + 0.01]]],
            "spatialReference": SPATIAL_REFERENCE,
        }

    if geometry_type == "esriGeometryPolygon":
        x0, y0 = base_x + offset, base_y + offset
        return {
            "rings": [[[x0, y0], [x0 + 0.02, y0], [x0 + 0.02, y0 + 0.02], [x0, y0 + 0.02], [x0, y0]]],
            "spatialReference": SPATIAL_REFERENCE,
        }

    raise GISError(f"Desteklenmeyen geometri tipi: {geometry_type}")


def _generate_auto_samples(layer: Any, count: int) -> list[dict[str, Any]]:
    geometry_type = layer.properties.get("geometryType", "esriGeometryPoint")
    editable_fields = _editable_layer_fields(layer)
    samples: list[dict[str, Any]] = []

    for index in range(1, count + 1):
        samples.append(
            {
                "attributes": _sample_attributes(index, editable_fields),
                "geometry": _sample_geometry(geometry_type, index),
            }
        )

    return samples


def _prepare_seed_features(
    layer: Any,
    features: Optional[list[dict[str, Any]]],
    count: int,
) -> list[dict[str, Any]]:
    geometry_type = layer.properties.get("geometryType", "esriGeometryPoint")
    editable_fields = _editable_layer_fields(layer)
    layer_field_names = layer.properties.get("fields", [])

    if not features:
        return _generate_auto_samples(layer, count)

    prepared: list[dict[str, Any]] = []
    for index, feature in enumerate(features, start=1):
        geometry = feature.get("geometry")
        if not geometry:
            geometry = _sample_geometry(geometry_type, index)

        if "spatialReference" not in geometry:
            geometry = {**geometry, "spatialReference": SPATIAL_REFERENCE}

        attributes = _normalize_attributes(feature.get("attributes") or {}, layer_field_names)
        if not attributes:
            attributes = _sample_attributes(index, editable_fields)

        prepared.append({"geometry": geometry, "attributes": attributes})

    return prepared[:50]


FIELD_NAME_TRANSLATION = str.maketrans("ıİüÜöÖşŞçÇğĞ", "iiuuoossccgg")

POPULATE_MODES: dict[str, str] = {
    "streetview_url": "Google Street View bağlantısı",
    "google_maps_url": "Google Maps konum bağlantısı",
    "geometry_area_m2": "Geometri alanı (m²)",
    "geometry_length_m": "Geometri uzunluğu (m)",
    "copy_field": "Başka alandan kopyala",
    "constant": "Sabit değer",
}

METRIC_CRS = "EPSG:32636"


def sanitize_field_name(name: str) -> str:
    """ArcGIS alan adı için güvenli snake_case üretir."""
    normalized = (name or "yeni_alan").translate(FIELD_NAME_TRANSLATION).lower()
    normalized = re.sub(r"[^a-z0-9]+", "_", normalized)
    normalized = re.sub(r"_+", "_", normalized).strip("_")
    return (normalized[:64] or "yeni_alan")


def _layer_field_map(layer: Any) -> dict[str, str]:
    return {
        (field.get("name") or "").lower(): field.get("name")
        for field in layer.properties.get("fields", [])
        if field.get("name")
    }


def _resolve_layer_field_name(layer: Any, field_name: str) -> Optional[str]:
    return _layer_field_map(layer).get((field_name or "").lower())


def _geometry_metrics(geometry: Any) -> tuple[Optional[float], Optional[float]]:
    """Geometriden alan (m²) ve uzunluk (m) hesaplar."""
    import geopandas as gpd
    from shapely.geometry import shape

    if geometry is None:
        return None, None

    try:
        if isinstance(geometry, dict):
            shapely_geom = shape(geometry)
        elif hasattr(geometry, "as_dict"):
            shapely_geom = shape(geometry.as_dict)
        else:
            shapely_geom = shape(dict(geometry))
    except Exception:
        return None, None

    if shapely_geom.is_empty:
        return None, None

    gdf = gpd.GeoDataFrame(geometry=[shapely_geom], crs="EPSG:4326")
    metric_geom = gdf.to_crs(METRIC_CRS).geometry.iloc[0]
    geom_type = metric_geom.geom_type

    area_m2: Optional[float] = None
    length_m: Optional[float] = None
    if geom_type in {"Polygon", "MultiPolygon"}:
        area_m2 = float(metric_geom.area)
        length_m = float(metric_geom.length)
    elif geom_type in {"LineString", "MultiLineString"}:
        length_m = float(metric_geom.length)
    elif geom_type == "Point":
        length_m = 0.0

    return area_m2, length_m


def _geometry_to_lat_lon(geometry: Any) -> Optional[tuple[float, float]]:
    if geometry is None:
        return None

    if isinstance(geometry, dict):
        if "x" in geometry and "y" in geometry:
            return float(geometry["y"]), float(geometry["x"])
        try:
            centroid = shape(geometry).centroid
            return float(centroid.y), float(centroid.x)
        except Exception:
            return None

    if hasattr(geometry, "get"):
        x = geometry.get("x")
        y = geometry.get("y")
        if x is not None and y is not None:
            return float(y), float(x)

    return None


def _build_populate_value(
    mode: str,
    lat: float,
    lon: float,
    attributes: dict[str, Any],
    populate: dict[str, Any],
    field_map: dict[str, str],
) -> Optional[str]:
    if mode == "streetview_url":
        return f"https://www.google.com/maps/@?api=1&map_action=pano&viewpoint={lat:.6f},{lon:.6f}"
    if mode == "google_maps_url":
        return f"https://www.google.com/maps?q={lat:.6f},{lon:.6f}"
    if mode == "copy_field":
        source = populate.get("source_field") or populate.get("from_field")
        if not source:
            return None
        actual = field_map.get(str(source).lower())
        if not actual:
            return None
        value = attributes.get(actual)
        return None if value is None else str(value)
    if mode == "constant":
        value = populate.get("value")
        return None if value is None else str(value)
    return None


def add_field_to_layer(
    item_id: str,
    field: dict[str, Any],
    layer_index: int = 0,
    gis: Optional[GIS] = None,
) -> dict[str, Any]:
    """Mevcut feature layer şemasına yeni alan ekler."""
    gis = gis or connect_gis()

    try:
        item = gis.content.get(item_id)
    except Exception as exc:
        raise GISError(f"İçerik bulunamadı: {item_id}") from exc

    if not item:
        raise GISError(f"İçerik bulunamadı: {item_id}")

    layer = _get_feature_layer(item, layer_index)
    field_name = sanitize_field_name(field.get("name") or field.get("alias") or "yeni_alan")
    existing = _layer_field_map(layer)

    if field_name.lower() in existing:
        return {
            "item_id": item_id,
            "item_title": item.title,
            "layer_index": layer_index,
            "layer_name": layer.properties.get("name", f"layer_{layer_index}"),
            "field_name": existing[field_name.lower()],
            "field_added": False,
            "message": "Alan zaten mevcut.",
        }

    field_def = _build_field_definition(
        {
            "name": field_name,
            "type": field.get("type") or "esriFieldTypeString",
            "alias": field.get("alias") or field_name,
        }
    )
    if field.get("length") and field_def.get("type") == "esriFieldTypeString":
        field_def["length"] = int(field["length"])

    try:
        result = layer.manager.add_to_definition({"fields": [field_def]})
    except Exception as exc:
        raise GISError(f"Alan eklenemedi: {exc}") from exc

    if not result.get("success", False):
        error = result.get("error") or {}
        message = error.get("message") or error.get("description") or "Bilinmeyen hata"
        raise GISError(f"Alan eklenemedi: {message}")

    return {
        "item_id": item_id,
        "item_title": item.title,
        "layer_index": layer_index,
        "layer_name": layer.properties.get("name", f"layer_{layer_index}"),
        "field_name": field_name,
        "field_alias": field_def.get("alias"),
        "field_type": field_def.get("type"),
        "field_added": True,
    }


def populate_layer_field_values(
    item_id: str,
    field_name: str,
    populate: dict[str, Any],
    layer_index: int = 0,
    where: str = "1=1",
    limit: int = 1000,
    batch_size: int = 100,
    gis: Optional[GIS] = None,
) -> dict[str, Any]:
    """Katmandaki kayıtların belirtilen alanını mevcut verilerle günceller."""
    gis = gis or connect_gis()
    limit = max(1, min(int(limit), 5000))
    batch_size = max(1, min(int(batch_size), 200))
    where_clause = (where or "1=1").strip() or "1=1"
    mode = (populate.get("mode") or "streetview_url").strip().lower()

    if mode not in POPULATE_MODES:
        known = ", ".join(sorted(POPULATE_MODES))
        raise GISError(f"Desteklenmeyen populate modu: {mode}. Desteklenenler: {known}")

    try:
        item = gis.content.get(item_id)
    except Exception as exc:
        raise GISError(f"İçerik bulunamadı: {item_id}") from exc

    if not item:
        raise GISError(f"İçerik bulunamadı: {item_id}")

    layer = _get_feature_layer(item, layer_index)
    field_map = _layer_field_map(layer)
    actual_field = _resolve_layer_field_name(layer, field_name)
    if not actual_field:
        raise GISError(f"Katmanda '{field_name}' alanı bulunamadı.")

    oid_field = layer.properties.get("objectIdField", "OBJECTID")

    try:
        result = layer.query(
            where=where_clause,
            out_fields=oid_field,
            return_geometry=True,
            result_record_count=limit,
        )
    except Exception as exc:
        raise GISError(f"Kayıtlar okunamadı: {exc}") from exc

    updates: list[dict[str, Any]] = []
    preview: list[dict[str, Any]] = []

    for feature in result.features or []:
        attributes = dict(feature.attributes or {})
        oid = attributes.get(oid_field) or attributes.get("OBJECTID") or attributes.get("objectid")
        if oid is None:
            continue

        lat_lon = _geometry_to_lat_lon(feature.geometry)
        if mode in {"streetview_url", "google_maps_url"} and not lat_lon:
            continue

        if mode in {"streetview_url", "google_maps_url"}:
            lat, lon = lat_lon
            value = _build_populate_value(mode, lat, lon, attributes, populate, field_map)
        elif mode == "geometry_area_m2":
            area_m2, _length_m = _geometry_metrics(feature.geometry)
            value = None if area_m2 is None else str(round(area_m2, 2))
        elif mode == "geometry_length_m":
            _area_m2, length_m = _geometry_metrics(feature.geometry)
            value = None if length_m is None else str(round(length_m, 2))
        else:
            value = _build_populate_value(mode, 0.0, 0.0, attributes, populate, field_map)

        if value is None:
            continue

        updates.append({"attributes": {oid_field: oid, actual_field: value}})
        if len(preview) < 5:
            preview.append({oid_field: oid, actual_field: value})

    if not updates:
        raise GISError("Güncellenecek kayıt bulunamadı (geometri veya kaynak alan eksik olabilir).")

    updated_count = 0
    failed_count = 0

    for start in range(0, len(updates), batch_size):
        batch = updates[start : start + batch_size]
        try:
            edit_result = layer.edit_features(updates=batch)
        except Exception as exc:
            raise GISError(f"Kayıtlar güncellenemedi: {exc}") from exc

        for entry in edit_result.get("updateResults") or []:
            if entry.get("success"):
                updated_count += 1
            else:
                failed_count += 1

    return {
        "item_id": item_id,
        "item_title": item.title,
        "layer_index": layer_index,
        "layer_name": layer.properties.get("name", f"layer_{layer_index}"),
        "field_name": actual_field,
        "populate_mode": mode,
        "where": where_clause,
        "matched_count": len(updates),
        "updated_count": updated_count,
        "failed_count": failed_count,
        "preview": preview,
    }


def update_layer_field(
    item_id: str,
    field: dict[str, Any],
    populate: Optional[dict[str, Any]] = None,
    layer_index: int = 0,
    where: str = "1=1",
    limit: int = 1000,
    add_field: bool = True,
    gis: Optional[GIS] = None,
) -> dict[str, Any]:
    """Katmana alan ekler ve istenirse mevcut geometri/verilerle doldurur."""
    add_result: dict[str, Any] = {}
    if add_field:
        add_result = add_field_to_layer(item_id, field, layer_index=layer_index, gis=gis)
        field_name = add_result["field_name"]
    else:
        field_name = sanitize_field_name(field.get("name") or "")

    populate_result: Optional[dict[str, Any]] = None
    if populate:
        populate_result = populate_layer_field_values(
            item_id=item_id,
            field_name=field_name,
            populate=populate,
            layer_index=layer_index,
            where=where,
            limit=limit,
            gis=gis,
        )

    return {
        "item_id": item_id,
        "item_title": add_result.get("item_title") or (populate_result or {}).get("item_title", ""),
        "layer_index": layer_index,
        "layer_name": add_result.get("layer_name") or (populate_result or {}).get("layer_name"),
        "field_name": field_name,
        "field_added": add_result.get("field_added", False),
        "field_alias": add_result.get("field_alias") or field.get("alias"),
        "populate_mode": (populate or {}).get("mode"),
        "updated_count": (populate_result or {}).get("updated_count", 0),
        "failed_count": (populate_result or {}).get("failed_count", 0),
        "matched_count": (populate_result or {}).get("matched_count", 0),
        "where": where,
        "preview": (populate_result or {}).get("preview", []),
    }


def list_layer_mapping_fields(
    item_id: str,
    layer_index: int = 0,
    gis: Optional[GIS] = None,
) -> list[dict[str, Any]]:
    """Katmandaki düzenlenebilir alanları eşleştirme UI'si için döner."""
    gis = gis or connect_gis()
    item = gis.content.get(item_id)
    if not item:
        raise GISError(f"İçerik bulunamadı: {item_id}")

    layer = _get_feature_layer(item, layer_index)
    return [
        {
            "name": field.get("name"),
            "alias": field.get("alias") or field.get("name"),
            "type": field.get("type", ""),
        }
        for field in _editable_layer_fields(layer)
        if field.get("name")
    ]


def geodataframe_to_edit_features(
    gdf: gpd.GeoDataFrame,
    layer: Any,
    column_mapping: Optional[dict[str, str]] = None,
) -> list[dict[str, Any]]:
    """GeoDataFrame satırlarını katman edit_features formatına çevirir."""
    geometry_type = layer.properties.get("geometryType", "esriGeometryPoint")
    field_map = _layer_field_map(layer)
    features: list[dict[str, Any]] = []

    for _, row in gdf.iterrows():
        geom = row.geometry
        if geom is None or geom.is_empty:
            continue

        attributes: dict[str, Any] = {}
        for col in gdf.columns:
            if col == "geometry":
                continue
            resolved: Optional[str] = None
            if column_mapping and col in column_mapping:
                mapped = (column_mapping.get(col) or "").strip()
                if mapped:
                    resolved = field_map.get(mapped.lower(), mapped)
            if not resolved:
                resolved = field_map.get(str(col).lower())
            if not resolved:
                continue
            value = row[col]
            if pd.isna(value):
                attributes[resolved] = None
            elif isinstance(value, (int, float)):
                attributes[resolved] = value
            else:
                attributes[resolved] = str(value)[:255]

        if geometry_type == "esriGeometryPoint":
            geometry = {
                "x": float(geom.x),
                "y": float(geom.y),
                "spatialReference": SPATIAL_REFERENCE,
            }
        elif geometry_type == "esriGeometryPolyline":
            geometry = {
                "paths": [[list(coord) for coord in geom.coords]],
                "spatialReference": SPATIAL_REFERENCE,
            }
        elif geometry_type == "esriGeometryPolygon":
            if geom.geom_type == "Polygon":
                rings = [[list(coord) for coord in geom.exterior.coords]]
            else:
                rings = [[list(coord) for coord in geom.geoms[0].exterior.coords]]
            geometry = {"rings": rings, "spatialReference": SPATIAL_REFERENCE}
        else:
            continue

        features.append({"attributes": attributes, "geometry": geometry})

    return features


def append_geodataframe_to_layer(
    item_id: str,
    gdf: gpd.GeoDataFrame,
    layer_index: int = 0,
    *,
    column_mapping: Optional[dict[str, str]] = None,
    batch_size: int = 200,
    gis: Optional[GIS] = None,
) -> dict[str, Any]:
    """GeoDataFrame kayıtlarını mevcut portal katmanına ekler."""
    gis = gis or connect_gis()
    if gdf.empty:
        raise GISError("Eklenecek veri boş.")

    try:
        item = gis.content.get(item_id)
    except Exception as exc:
        raise GISError(f"İçerik bulunamadı: {item_id}") from exc

    if not item:
        raise GISError(f"İçerik bulunamadı: {item_id}")

    layer = _get_feature_layer(item, layer_index)
    features = geodataframe_to_edit_features(gdf, layer, column_mapping=column_mapping)
    if not features:
        raise GISError(
            "Katman alanlarıyla eşleşen kayıt bulunamadı. Alan eşleştirmesini kontrol edin."
        )

    batch_size = max(1, min(batch_size, 500))
    object_ids: list[int] = []
    failed: list[dict[str, Any]] = []

    for offset in range(0, len(features), batch_size):
        batch = features[offset : offset + batch_size]
        try:
            result = layer.edit_features(adds=batch)
        except Exception as exc:
            raise GISError(f"Veri eklenemedi: {exc}") from exc

        for entry in result.get("addResults") or []:
            if entry.get("success"):
                object_ids.append(entry["objectId"])
            else:
                failed.append(entry)

    if not object_ids and failed:
        error = failed[0].get("error") or {}
        message = error.get("description") or error.get("message") or "Bilinmeyen hata"
        raise GISError(f"Veri eklenemedi: {message}")

    total_count = layer.query(where="1=1", return_count_only=True)
    return {
        "item_id": item_id,
        "item_title": item.title,
        "layer_index": layer_index,
        "layer_name": layer.properties.get("name", f"layer_{layer_index}"),
        "added_count": len(object_ids),
        "failed_count": len(failed),
        "object_ids": object_ids[:20],
        "total_count": total_count,
        "preview": [feature.get("attributes", {}) for feature in features[:5]],
    }


def add_feature_layer_samples(
    item_id: str,
    features: Optional[list[dict[str, Any]]] = None,
    count: int = 5,
    layer_index: int = 0,
    gis: Optional[GIS] = None,
) -> dict[str, Any]:
    """Feature layer'a örnek kayıtlar ekler."""
    gis = gis or connect_gis()
    count = max(1, min(count, 50))

    try:
        item = gis.content.get(item_id)
    except Exception as exc:
        raise GISError(f"İçerik bulunamadı: {item_id}") from exc

    if not item:
        raise GISError(f"İçerik bulunamadı: {item_id}")

    layer = _get_feature_layer(item, layer_index)
    seed_features = _prepare_seed_features(layer, features, count)

    try:
        result = layer.edit_features(adds=seed_features)
    except Exception as exc:
        raise GISError(f"Örnek veri eklenemedi: {exc}") from exc

    add_results = result.get("addResults") or []
    object_ids = [entry["objectId"] for entry in add_results if entry.get("success")]
    failed = [entry for entry in add_results if not entry.get("success")]

    if not object_ids and failed:
        error = failed[0].get("error") or {}
        message = error.get("description") or error.get("message") or "Bilinmeyen hata"
        raise GISError(f"Örnek veri eklenemedi: {message}")

    total_count = layer.query(where="1=1", return_count_only=True)

    return {
        "item_id": item_id,
        "item_title": item.title,
        "layer_index": layer_index,
        "layer_name": layer.properties.get("name", f"layer_{layer_index}"),
        "added_count": len(object_ids),
        "object_ids": object_ids,
        "total_count": total_count,
        "samples_preview": [feature.get("attributes", {}) for feature in seed_features[:5]],
    }


def delete_portal_item(item_id: str, *, gis: Optional[GIS] = None) -> dict[str, Any]:
    """Portal içeriğini siler (yalnızca sahip olduğunuz içerikler)."""
    gis = gis or connect_gis()
    portal_url = gis.url or get_arcgis_config().portal_url

    try:
        item = gis.content.get(item_id)
    except Exception as exc:
        raise GISError(f"İçerik bulunamadı: {item_id}") from exc

    if not item:
        raise GISError(f"İçerik bulunamadı: {item_id}")

    title = item.title
    item_type = item.type
    try:
        deleted = item.delete(permanent=False)
    except Exception as exc:
        raise GISError(f"İçerik silinemedi: {exc}") from exc

    if deleted is False:
        raise GISError(f"'{title}' silinemedi. Yetki veya bağımlılık kontrol edin.")

    return {
        "item_id": item_id,
        "item_title": title,
        "item_type": item_type,
        "deleted": True,
        "portal_url": portal_url,
    }


def rename_portal_item(
    item_id: str,
    new_title: str,
    *,
    gis: Optional[GIS] = None,
) -> dict[str, Any]:
    """Portal içeriğinin başlığını günceller."""
    gis = gis or connect_gis()
    cleaned = (new_title or "").strip()
    if not cleaned:
        raise GISError("Yeni başlık boş olamaz.")
    if len(cleaned) > 128:
        raise GISError("Yeni başlık en fazla 128 karakter olabilir.")

    try:
        item = gis.content.get(item_id)
    except Exception as exc:
        raise GISError(f"İçerik bulunamadı: {item_id}") from exc

    if not item:
        raise GISError(f"İçerik bulunamadı: {item_id}")

    old_title = item.title
    try:
        updated = item.update(item_properties={"title": cleaned})
    except Exception as exc:
        raise GISError(f"Başlık güncellenemedi: {exc}") from exc

    if updated is False:
        raise GISError(f"'{old_title}' yeniden adlandırılamadı.")

    return {
        "item_id": item_id,
        "old_title": old_title,
        "new_title": cleaned,
        "item_type": item.type,
    }


def search_portal_items(
    query: str = "*",
    item_type: Optional[str] = None,
    max_items: int = 20,
    owner_only: bool = False,
    gis: Optional[GIS] = None,
) -> list[dict[str, Any]]:
    """
    Portal içeriğinde arama yapar.

    query: ArcGIS arama ifadesi (ör. 'su', 'title:envanter', 'owner:admin')
    item_type: Feature Layer, Web Map, Web Mapping Application vb.
    owner_only: True ise giriş yapan kullanıcının içeriği aranır.
    """
    gis = gis or connect_gis()
    max_items = max(1, min(max_items, 50))
    username = _portal_username(gis)
    search_query = _normalize_search_query(query, username, owner_only)
    portal_url = gis.url or get_arcgis_config().portal_url
    item_types = _item_types_for_search(item_type)

    seen_ids: set[str] = set()
    summaries: list[dict[str, Any]] = []

    try:
        for search_item_type in item_types:
            remaining = max_items - len(summaries)
            if remaining <= 0:
                break

            results = gis.content.search(
                query=search_query,
                item_type=search_item_type,
                max_items=remaining,
                sort_field="modified",
                sort_order="desc",
            )
            for item in results:
                summary = _item_to_summary(item, portal_url)
                if summary["id"] in seen_ids:
                    continue
                seen_ids.add(summary["id"])
                summaries.append(summary)
    except Exception as exc:
        raise GISError(f"Portal araması başarısız: {exc}") from exc

    return summaries[:max_items]


def publish_geodataframe_layer(
    gdf: gpd.GeoDataFrame,
    title: str,
    gis: Optional[GIS] = None,
) -> dict[str, Any]:
    """GeoDataFrame'i hosted Feature Layer olarak yayınlar."""
    gis = gis or connect_gis()
    portal_url = gis.url or get_arcgis_config().portal_url

    if gdf.empty:
        raise GISError("Yayınlanacak veri boş.")

    if gdf.crs is None:
        gdf = gdf.set_crs(epsg=4326)

    sdf = GeoAccessor.from_geodataframe(gdf, column_name="SHAPE")
    item = gis.content.import_data(sdf, title=title)

    return {
        "item_id": item.id,
        "item_title": item.title,
        "service_url": item.url,
        "portal_url": f"{portal_url.rstrip('/')}/home/item.html?id={item.id}",
        "feature_count": len(gdf),
        "type": item.type,
    }


def _build_field_definition(field: dict[str, Any]) -> dict[str, Any]:
    field_type = field["type"]
    defaults = FIELD_TYPE_DEFAULTS.get(field_type, {})

    definition: dict[str, Any] = {
        "name": field["name"],
        "type": field_type,
        "alias": field.get("alias", field["name"]),
        "nullable": True,
        "editable": True,
        **defaults,
    }
    return definition


def build_layer_definition(schema: dict[str, Any]) -> dict[str, Any]:
    """LLM şemasından ArcGIS katman tanımı oluşturur."""
    user_fields = [_build_field_definition(field) for field in schema["fields"]]
    layer_name = schema.get("layer_name", schema["service_name"])

    return {
        "type": "Feature Layer",
        "name": layer_name,
        "geometryType": schema["geometry_type"],
        "fields": [OBJECTID_FIELD, *user_fields],
        "indexes": [
            {
                "name": "PK_IDX",
                "fields": "OBJECTID",
                "isAscending": True,
                "isUnique": True,
                "description": "clustered, unique, primary key",
            }
        ],
        "objectIdField": "OBJECTID",
        "uniqueField": {
            "name": "OBJECTID",
            "isSystemMaintained": True,
        },
    }


def publish_feature_layer(schema: dict[str, Any], gis: Optional[GIS] = None) -> str:
    """
    Boş bir Feature Service oluşturur, şemayı enjekte eder ve servis URL'sini döner.
    """
    gis = gis or connect_gis()
    service_name = schema["service_name"]

    service_item = gis.content.create_service(
        name=service_name,
        service_type="featureService",
    )

    layer_definition = build_layer_definition(schema)
    flc = FeatureLayerCollection.fromitem(service_item)
    result = flc.manager.add_to_definition({"layers": [layer_definition]})

    if not result.get("success", False):
        error = result.get("error", {})
        message = error.get("message", "Bilinmeyen hata")
        raise RuntimeError(f"Katman şeması eklenemedi: {message}")

    return service_item.url


def publish_from_database(
    schema: dict[str, Any],
    gis: Optional[GIS] = None,
    engine: Optional[Engine] = None,
) -> str:
    """
    PostGIS tablosunu okuyup hosted Feature Layer olarak yayınlar.
    Tablo boş olsa bile şema korunarak servis oluşturulur.
    """
    gis = gis or connect_gis()
    engine = engine or get_engine()
    table_name = _validate_table_name(schema["service_name"])

    gdf = gpd.read_postgis(
        f"SELECT * FROM {table_name}",
        engine,
        geom_col="geom",
    )

    if "id" in gdf.columns:
        gdf = gdf.drop(columns=["id"])

    if gdf.crs is None:
        gdf = gdf.set_crs(epsg=4326)

    sdf = GeoAccessor.from_geodataframe(gdf, column_name="SHAPE")

    if sdf.empty:
        return publish_feature_layer(schema, gis=gis)

    item = gis.content.import_data(
        sdf,
        title=schema["service_name"],
    )
    return item.url


def publish_from_registered_database(
    schema: dict[str, Any],
    gdf: Optional[gpd.GeoDataFrame] = None,
    gis: Optional[GIS] = None,
) -> dict[str, Any]:
    """Kayıtlı PostGIS datastore üzerinden referanslı yayın."""
    from registered_publish_manager import publish_registered_layer

    return publish_registered_layer(schema, gdf, gis=gis)
