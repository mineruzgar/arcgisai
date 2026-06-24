"""Esnek coğrafi analiz motoru — tampon, kesişim, içinde/dışında, en yakın."""

from typing import Any, Optional

import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString, Point, Polygon, base, mapping, shape

from filter_manager import polyline_length_meters, _extract_paths_from_geometry, _is_web_mercator
from gis_manager import GISError, _get_feature_layer, connect_gis
from mahalle_manager import fetch_mahalle_boundary
from poi_manager import POIError, geocode_place, match_melikgazi_mahalle, resolve_mahalle_place

# Kayseri / Melikgazi bölgesi için metrik CRS
METRIC_CRS = "EPSG:32636"

SUPPORTED_RELATIONS = {
    "intersects": "Kesişen / çakışan",
    "within": "Tamamen içinde kalan",
    "contains": "Referansı kapsayan",
    "disjoint": "Dışında kalan (kesişmeyen)",
    "nearest": "En yakın",
    "all": "Tüm kayıtlar (yalnızca filtre)",
}


class SpatialError(Exception):
    """Coğrafi analiz hatası."""


def _as_int(value: Any, default: int) -> int:
    if value is None or value == "":
        return default
    return int(value)


def _as_float(value: Any, default: float) -> float:
    if value is None or value == "":
        return default
    return float(value)


def _sanitize_spatial_params(spatial_params: dict[str, Any]) -> dict[str, Any]:
    """LLM'den gelen null/boş alanları güvenli varsayılanlara çevirir."""
    params = dict(spatial_params or {})
    params["layer_index"] = _as_int(params.get("layer_index"), 0)
    params["nearest_count"] = _as_int(params.get("nearest_count"), 10)
    params["preview_limit"] = _as_int(params.get("preview_limit"), 25)

    relation = params.get("relation")
    params["relation"] = relation if relation else "all"

    cleaned_filters: list[dict[str, Any]] = []
    for filt in params.get("target_filters") or []:
        if not filt or not filt.get("op"):
            continue
        if filt.get("op") == "min_length":
            distance_m = filt.get("distance_m", filt.get("value"))
            if distance_m is None:
                continue
            cleaned_filters.append({"op": "min_length", "distance_m": float(distance_m)})
        elif filt.get("op") == "attribute_equals":
            field = filt.get("field")
            value = filt.get("value")
            if field is None or value is None:
                continue
            cleaned_filters.append({"op": "attribute_equals", "field": field, "value": value})
        else:
            cleaned_filters.append(filt)
    params["target_filters"] = cleaned_filters

    min_length_m = params.get("min_length_m")
    if min_length_m is not None:
        params["min_length_m"] = float(min_length_m)

    reference = params.get("reference")
    if isinstance(reference, dict):
        params["reference"] = {k: v for k, v in reference.items() if v is not None} or None

    cleaned_steps: list[dict[str, Any]] = []
    for step in params.get("reference_steps") or params.get("steps") or []:
        if not step or step.get("op") != "buffer":
            continue
        distance_m = step.get("distance_m")
        if distance_m is None:
            continue
        cleaned_steps.append({"op": "buffer", "distance_m": float(distance_m)})
    params["reference_steps"] = cleaned_steps

    return params


def _geometry_dict_to_shapely(
    geometry: Any,
) -> tuple[Optional[base.BaseGeometry], Optional[dict[str, Any]]]:
    if geometry is None:
        return None, None

    if hasattr(geometry, "as_dict"):
        geometry = geometry.as_dict
    elif not isinstance(geometry, dict):
        geometry = dict(geometry) if hasattr(geometry, "__iter__") else {}

    spatial_reference = geometry.get("spatialReference")

    if "x" in geometry and "y" in geometry:
        shapely_geom: base.BaseGeometry = Point(geometry["x"], geometry["y"])
    elif geometry.get("paths"):
        paths = geometry["paths"]
        if not paths or len(paths[0]) < 2:
            return None, spatial_reference
        shapely_geom = LineString([(point[0], point[1]) for point in paths[0]])
    elif geometry.get("rings"):
        rings = geometry["rings"]
        if not rings or len(rings[0]) < 3:
            return None, spatial_reference
        shapely_geom = Polygon([(point[0], point[1]) for point in rings[0]])
    else:
        return None, spatial_reference

    if _is_web_mercator(spatial_reference):
        gdf = gpd.GeoDataFrame(geometry=[shapely_geom], crs="EPSG:3857")
        shapely_geom = gdf.to_crs("EPSG:4326").geometry.iloc[0]

    return shapely_geom, spatial_reference


def geocode_to_point(place: str) -> Point:
    """Yer adını nokta geometrisine çevirir."""
    import json
    import time
    import urllib.parse
    import urllib.request

    from config import get_poi_config

    time.sleep(1)
    config = get_poi_config()
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
        {"q": place, "format": "json", "limit": 1}
    )
    request = urllib.request.Request(url, headers={"User-Agent": config.user_agent})
    with urllib.request.urlopen(request, timeout=45) as response:
        results = json.loads(response.read())

    if not results:
        raise SpatialError(f"Konum bulunamadı: {place}")

    item = results[0]
    return Point(float(item["lon"]), float(item["lat"]))


def build_reference_geometry(
    reference: dict[str, Any],
    steps: Optional[list[dict[str, Any]]] = None,
) -> tuple[base.BaseGeometry, str]:
    """Referans geometri oluşturur (geocode + buffer vb.)."""
    ref_type = reference.get("type", "place")
    steps = steps or []

    if ref_type in ("place", "geocode"):
        place = reference.get("place") or reference.get("name")
        if not place:
            raise SpatialError("Referans konumu belirtilmedi.")
        geom: base.BaseGeometry = geocode_to_point(place)
        label = place
    elif ref_type == "mahalle":
        mahalle = reference.get("mahalle") or reference.get("place") or reference.get("name")
        if not mahalle:
            raise SpatialError("Mahalle adı belirtilmedi.")
        matched = match_melikgazi_mahalle(mahalle) or mahalle
        boundary = fetch_mahalle_boundary(matched.split(",")[0] if "," in matched else mahalle)
        feature = boundary["geojson"]["features"][0]
        geom = shape(feature["geometry"])
        label = boundary.get("label") or resolve_mahalle_place(mahalle)
    elif ref_type == "bbox":
        bbox = geocode_place(reference.get("place", ""))
        geom = Polygon(
            [
                (bbox["west"], bbox["south"]),
                (bbox["east"], bbox["south"]),
                (bbox["east"], bbox["north"]),
                (bbox["west"], bbox["north"]),
                (bbox["west"], bbox["south"]),
            ]
        )
        label = bbox.get("display_name", reference.get("place", "bbox"))
    else:
        raise SpatialError(f"Desteklenmeyen referans tipi: {ref_type}")

    for step in steps:
        if step.get("op") == "buffer":
            distance_m = float(step.get("distance_m", 100))
            geom = _buffer_geometry(geom, distance_m)
            label = f"{label} + {distance_m:g}m tampon"

    return geom, label


def _buffer_geometry(geometry: base.BaseGeometry, distance_m: float) -> base.BaseGeometry:
    gdf = gpd.GeoDataFrame(geometry=[geometry], crs="EPSG:4326")
    metric = gdf.to_crs(METRIC_CRS)
    buffered = metric.buffer(distance_m)
    return gpd.GeoDataFrame(geometry=buffered, crs=METRIC_CRS).to_crs("EPSG:4326").geometry.iloc[0]


def _features_to_geodataframe(features: list[Any]) -> gpd.GeoDataFrame:
    rows: list[dict[str, Any]] = []
    for feature in features or []:
        paths, spatial_reference = _extract_paths_from_geometry(feature.geometry)
        shapely_geom, _ = _geometry_dict_to_shapely(feature.geometry)
        if shapely_geom is None:
            continue

        attrs = dict(feature.attributes)
        length_m = None
        if paths:
            length_m = polyline_length_meters(paths, spatial_reference)

        rows.append(
            {
                **attrs,
                "geometry": shapely_geom,
                "_length_m": length_m,
            }
        )

    if not rows:
        return gpd.GeoDataFrame(columns=["geometry"], geometry="geometry", crs="EPSG:4326")
    return gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")


def query_layer_geodataframe(
    layer: Any,
    *,
    where: str = "1=1",
    max_features: int = 8000,
) -> gpd.GeoDataFrame:
    """Katmandan WHERE ile GeoDataFrame yükler."""
    where_clause = (where or "1=1").strip() or "1=1"
    limit = max(1, min(int(max_features), 8000))
    try:
        result = layer.query(
            where=where_clause,
            out_fields="*",
            return_geometry=True,
            result_record_count=limit,
        )
    except Exception as exc:
        raise GISError(f"Katman sorgusu başarısız: {exc}") from exc
    return _features_to_geodataframe(result.features)


def load_layer_geodataframe(
    item_id: str,
    layer_index: int = 0,
    *,
    where: str = "1=1",
    max_features: int = 8000,
) -> tuple[Any, Any, gpd.GeoDataFrame]:
    """Portal katmanını GeoDataFrame olarak yükler."""
    gis = connect_gis()
    item = gis.content.get(item_id)
    if not item:
        raise GISError(f"İçerik bulunamadı: {item_id}")

    layer = _get_feature_layer(item, layer_index)
    where_clause = (where or "1=1").strip() or "1=1"
    if where_clause in ("", "1=1"):
        result = layer.query(where="1=1", out_fields="*", return_geometry=True)
        gdf = _features_to_geodataframe(result.features)
    else:
        gdf = query_layer_geodataframe(layer, where=where_clause, max_features=max_features)

    return item, layer, gdf


def _apply_target_filters(gdf: gpd.GeoDataFrame, filters: list[dict[str, Any]]) -> gpd.GeoDataFrame:
    if gdf.empty or not filters:
        return gdf

    result = gdf.copy()
    for filt in filters:
        op = filt.get("op")
        if op == "min_length":
            min_length = float(filt.get("distance_m", filt.get("value", 0)))
            if "_length_m" in result.columns:
                result = result[result["_length_m"].fillna(0) >= min_length]
        elif op == "attribute_equals":
            field = filt.get("field")
            value = filt.get("value")
            if field and field in result.columns:
                result = result[result[field].astype(str).str.lower() == str(value).lower()]
    return result


def _apply_spatial_relation(
    gdf: gpd.GeoDataFrame,
    reference: base.BaseGeometry,
    relation: str,
    nearest_count: int = 10,
) -> gpd.GeoDataFrame:
    if gdf.empty or relation == "all":
        return gdf

    if relation not in SUPPORTED_RELATIONS:
        raise SpatialError(
            f"Desteklenmeyen ilişki: {relation}. "
            f"Desteklenenler: {', '.join(k for k in SUPPORTED_RELATIONS if k != 'all')}"
        )

    target_metric = gdf.to_crs(METRIC_CRS)
    ref_metric = gpd.GeoDataFrame(geometry=[reference], crs="EPSG:4326").to_crs(METRIC_CRS)
    ref_geom = ref_metric.geometry.iloc[0]

    if relation == "intersects":
        mask = target_metric.intersects(ref_geom)
        return gdf[mask]

    if relation == "within":
        mask = target_metric.within(ref_geom)
        return gdf[mask]

    if relation == "contains":
        mask = target_metric.contains(ref_geom)
        return gdf[mask]

    if relation == "disjoint":
        mask = target_metric.disjoint(ref_geom)
        return gdf[mask]

    if relation == "nearest":
        distances = target_metric.distance(ref_geom)
        ranked = gdf.copy()
        ranked["_distance_m"] = distances
        return ranked.sort_values("_distance_m").head(max(1, nearest_count))

    return gdf


def _row_to_preview(row: pd.Series) -> dict[str, Any]:
    preview: dict[str, Any] = {
        "objectid": row.get("objectid") or row.get("OBJECTID"),
        "ad": row.get("ad") or row.get("name") or "(İsimsiz)",
        "yol_tipi": row.get("yol_tipi") or row.get("highway") or "",
    }
    if row.get("_length_m") is not None and pd.notna(row.get("_length_m")):
        preview["uzunluk_m"] = round(float(row["_length_m"]), 1)
    if row.get("_distance_m") is not None and pd.notna(row.get("_distance_m")):
        preview["mesafe_m"] = round(float(row["_distance_m"]), 1)
    return preview


def _compute_spatial_context(
    spatial_params: dict[str, Any],
    item_id: str,
) -> dict[str, Any]:
    """Ortak coğrafi analiz pipeline'ı."""
    spatial_params = _sanitize_spatial_params(spatial_params)
    layer_index = spatial_params["layer_index"]
    relation = spatial_params["relation"]
    nearest_count = spatial_params["nearest_count"]

    reference = spatial_params.get("reference")
    reference_steps = spatial_params.get("reference_steps") or spatial_params.get("steps") or []
    target_filters = list(spatial_params.get("target_filters") or [])

    if spatial_params.get("min_length_m"):
        target_filters = [
            {"op": "min_length", "distance_m": spatial_params["min_length_m"]},
            *target_filters,
        ]

    item, layer, gdf = load_layer_geodataframe(item_id, layer_index)

    ref_label = None
    ref_geom = None
    if reference:
        try:
            ref_geom, ref_label = build_reference_geometry(reference, reference_steps)
        except POIError as exc:
            raise SpatialError(str(exc)) from exc

    working = _apply_target_filters(gdf, target_filters)
    if ref_geom is not None:
        working = _apply_spatial_relation(working, ref_geom, relation, nearest_count=nearest_count)

    relation_label = SUPPORTED_RELATIONS.get(relation, relation)
    analysis_label_parts: list[str] = []
    if ref_label:
        analysis_label_parts.append(f"Referans: {ref_label}")
    if target_filters:
        analysis_label_parts.append("Hedef filtreleri uygulandı")
    analysis_label_parts.append(f"İlişki: {relation_label}")

    return {
        "item": item,
        "layer": layer,
        "gdf": gdf,
        "working": working,
        "ref_geom": ref_geom,
        "ref_label": ref_label,
        "reference": reference,
        "reference_steps": reference_steps,
        "target_filters": target_filters,
        "relation": relation,
        "relation_label": relation_label,
        "analysis_label": " · ".join(analysis_label_parts),
    }


def _gdf_to_geojson(gdf: gpd.GeoDataFrame) -> dict[str, Any]:
    features: list[dict[str, Any]] = []
    for _, row in gdf.iterrows():
        geom = row.geometry
        if geom is None or geom.is_empty:
            continue
        props = _row_to_preview(row)
        features.append(
            {
                "type": "Feature",
                "geometry": mapping(geom),
                "properties": {k: v for k, v in props.items() if v not in (None, "")},
            }
        )
    return {"type": "FeatureCollection", "features": features}


def _geometry_to_geojson(geometry: base.BaseGeometry, label: str) -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": mapping(geometry),
                "properties": {"label": label},
            }
        ],
    }


def execute_spatial_map(
    spatial_params: dict[str, Any],
    item_id: str,
    map_limit: int = 500,
) -> dict[str, Any]:
    """Analiz sonuçlarını harita önizlemesi için GeoJSON olarak döner."""
    spatial_params = _sanitize_spatial_params(spatial_params)
    ctx = _compute_spatial_context(spatial_params, item_id)
    item = ctx["item"]
    layer = ctx["layer"]
    working = ctx["working"]
    map_limit = min(max(1, _as_int(map_limit, 500)), 2000)
    map_gdf = working.head(map_limit)

    layers: list[dict[str, Any]] = []
    if ctx["ref_geom"] is not None:
        layers.append(
            {
                "id": "reference",
                "name": ctx["ref_label"] or "Referans",
                "style": "reference",
                "geojson": _geometry_to_geojson(ctx["ref_geom"], ctx["ref_label"] or "Referans"),
            }
        )

    layers.append(
        {
            "id": "results",
            "name": "Sonuçlar",
            "style": "results",
            "geojson": _gdf_to_geojson(map_gdf),
        }
    )

    return {
        "item_id": item_id,
        "item_title": item.title,
        "layer_name": layer.properties.get("name", ""),
        "title": f"{item.title} — {ctx['analysis_label']}",
        "analysis": {
            "reference": ctx["reference"],
            "reference_label": ctx["ref_label"],
            "reference_steps": ctx["reference_steps"],
            "target_filters": ctx["target_filters"],
            "relation": ctx["relation"],
            "relation_label": ctx["relation_label"],
            "label": ctx["analysis_label"],
        },
        "mahalle_hint": (
            ctx["reference"].get("mahalle")
            if isinstance(ctx.get("reference"), dict) and ctx["reference"].get("type") == "mahalle"
            else None
        ),
        "total_features": len(ctx["gdf"]),
        "matched_count": len(working),
        "map_feature_count": len(map_gdf),
        "map_limit": map_limit,
        "layers": layers,
    }


def execute_spatial_analysis(
    spatial_params: dict[str, Any],
    item_id: str,
) -> dict[str, Any]:
    """
    Esnek coğrafi analiz çalıştırır.

    spatial_params örneği:
    {
      "reference": {"type": "place", "place": "Melikgazi Belediyesi, Kayseri"},
      "reference_steps": [{"op": "buffer", "distance_m": 100}],
      "target_filters": [{"op": "min_length", "distance_m": 30}],
      "relation": "intersects",
      "nearest_count": 10,
      "preview_limit": 25,
      "layer_index": 0
    }
    """
    spatial_params = _sanitize_spatial_params(spatial_params)
    preview_limit = min(spatial_params["preview_limit"], 50)

    ctx = _compute_spatial_context(spatial_params, item_id)
    item = ctx["item"]
    layer = ctx["layer"]
    gdf = ctx["gdf"]
    working = ctx["working"]

    matched_count = len(working)
    preview_rows = [_row_to_preview(row) for _, row in working.head(preview_limit).iterrows()]

    return {
        "item_id": item_id,
        "item_title": item.title,
        "layer_name": layer.properties.get("name", ""),
        "analysis": {
            "reference": ctx["reference"],
            "reference_label": ctx["ref_label"],
            "reference_steps": ctx["reference_steps"],
            "target_filters": ctx["target_filters"],
            "relation": ctx["relation"],
            "relation_label": ctx["relation_label"],
            "label": ctx["analysis_label"],
        },
        "total_features": len(gdf),
        "matched_count": matched_count,
        "excluded_count": len(gdf) - matched_count,
        "preview_limit": preview_limit,
        "preview": preview_rows,
    }


def list_spatial_capabilities() -> dict[str, Any]:
    """Agent ve API için desteklenen coğrafi işlemleri döner."""
    return {
        "relations": SUPPORTED_RELATIONS,
        "reference_types": ["place", "geocode", "bbox", "mahalle"],
        "reference_steps": ["buffer"],
        "target_filters": ["min_length", "attribute_equals"],
        "examples": [
            "Melikgazi Belediyesi konumuna 100m tampon at ve kesişen yolları getir",
            "Hunat mahallesi sınırları içinde kalan yollar",
            "Erciyesevler mahallesine 500 metre tampon çiz ve kesişen noktaları getir",
            "Belediye binasına en yakın 5 yol",
            "30 metreden uzun yollar",
            "Sonuçları haritada göster",
        ],
        "map_preview": True,
    }
