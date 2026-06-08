"""Katman verisi filtreleme ve önizleme."""

import math
from typing import Any, Optional

import geopandas as gpd
from pyproj import Geod
from shapely.geometry import LineString

from gis_manager import GISError, _get_feature_layer, connect_gis, publish_geodataframe_layer
from poi_manager import sanitize_service_name

_GEOD = Geod(ellps="WGS84")
_WEB_MERCATOR_WKIDS = {102100, 3857, "102100", "3857"}


def _is_web_mercator(spatial_reference: Optional[dict[str, Any]]) -> bool:
    if not spatial_reference:
        return False
    wkid = spatial_reference.get("latestWkid") or spatial_reference.get("wkid")
    return wkid in _WEB_MERCATOR_WKIDS


def _extract_paths_from_geometry(geometry: Any) -> tuple[list[list[list[float]]], Optional[dict[str, Any]]]:
    if geometry is None:
        return [], None

    if hasattr(geometry, "as_dict"):
        geometry = geometry.as_dict
    elif not isinstance(geometry, dict):
        geometry = dict(geometry) if hasattr(geometry, "__iter__") else {}

    paths = geometry.get("paths") or []
    spatial_reference = geometry.get("spatialReference")
    return paths, spatial_reference


def polyline_length_meters(
    paths: list[list[list[float]]],
    spatial_reference: Optional[dict[str, Any]] = None,
) -> float:
    """Polyline uzunluğunu metre cinsinden hesaplar."""
    total = 0.0
    web_mercator = _is_web_mercator(spatial_reference)

    for path in paths:
        if len(path) < 2:
            continue
        for index in range(len(path) - 1):
            x1, y1 = path[index]
            x2, y2 = path[index + 1]
            if web_mercator:
                total += math.hypot(x2 - x1, y2 - y1)
            else:
                _, _, distance = _GEOD.inv(x1, y1, x2, y2)
                total += abs(distance)
    return total


def _paths_to_linestring(
    paths: list[list[list[float]]],
    spatial_reference: Optional[dict[str, Any]] = None,
) -> Optional[LineString]:
    if not paths or len(paths[0]) < 2:
        return None

    line = LineString([(point[0], point[1]) for point in paths[0]])
    if _is_web_mercator(spatial_reference):
        gdf = gpd.GeoDataFrame(geometry=[line], crs="EPSG:3857")
        gdf = gdf.to_crs("EPSG:4326")
        return gdf.geometry.iloc[0]
    return line


def _fetch_polyline_features(
    item_id: str,
    layer_index: int = 0,
) -> tuple[Any, Any, list[dict[str, Any]]]:
    gis = connect_gis()
    item = gis.content.get(item_id)
    if not item:
        raise GISError(f"İçerik bulunamadı: {item_id}")

    layer = _get_feature_layer(item, layer_index)
    geometry_type = layer.properties.get("geometryType")
    if geometry_type != "esriGeometryPolyline":
        raise GISError("Uzunluk filtresi yalnızca çizgi (polyline) katmanlarında kullanılabilir.")

    result = layer.query(where="1=1", out_fields="*", return_geometry=True)
    features: list[dict[str, Any]] = []

    if not result.features:
        return item, layer, features

    for feature in result.features:
        paths, spatial_reference = _extract_paths_from_geometry(feature.geometry)
        features.append(
            {
                "attributes": dict(feature.attributes),
                "paths": paths,
                "spatial_reference": spatial_reference,
                "length_m": polyline_length_meters(paths, spatial_reference),
            }
        )

    return item, layer, features


def preview_min_length_filter(
    item_id: str,
    min_length_m: float = 30,
    layer_index: int = 0,
    preview_limit: int = 25,
) -> dict[str, Any]:
    """Minimum uzunluğa göre filtrelenmiş verinin önizlemesini döner."""
    from spatial_manager import execute_spatial_analysis

    result = execute_spatial_analysis(
        {
            "target_filters": [{"op": "min_length", "distance_m": min_length_m}],
            "relation": "all",
            "preview_limit": preview_limit,
            "layer_index": layer_index,
        },
        item_id=item_id,
    )
    # Geriye uyumluluk
    result["filter"] = {
        "type": "min_length",
        "value": min_length_m,
        "unit": "m",
        "label": f"{min_length_m:g} m'den uzun",
    }
    return result


def publish_min_length_filter(
    item_id: str,
    min_length_m: float,
    layer_title: str,
    layer_index: int = 0,
) -> dict[str, Any]:
    """Filtrelenmiş çizgileri yeni hosted katman olarak yayınlar."""
    item, _layer, all_features = _fetch_polyline_features(item_id, layer_index)
    matched = [feature for feature in all_features if feature["length_m"] >= min_length_m]

    if not matched:
        raise GISError(f"{min_length_m:g} m filtresine uyan kayıt bulunamadı.")

    rows: list[dict[str, Any]] = []
    for feature in matched:
        line = _paths_to_linestring(feature["paths"], feature.get("spatial_reference"))
        if line is None:
            continue
        attrs = feature["attributes"]
        rows.append(
            {
                "ad": (attrs.get("ad") or attrs.get("name") or "")[:255],
                "yol_tipi": (attrs.get("yol_tipi") or attrs.get("highway") or "")[:64],
                "yuzey": (attrs.get("yuzey") or attrs.get("surface") or "")[:64],
                "tek_yon": (attrs.get("tek_yon") or attrs.get("oneway") or "")[:16],
                "osm_id": (attrs.get("osm_id") or "")[:64],
                "uzunluk_m": round(feature["length_m"], 1),
                "geometry": line,
            }
        )

    gdf = gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")
    publish_result = publish_geodataframe_layer(gdf, title=layer_title)

    return {
        **publish_result,
        "source_item_id": item_id,
        "source_item_title": item.title,
        "filter": {
            "type": "min_length",
            "value": min_length_m,
            "unit": "m",
        },
        "matched_count": len(rows),
    }
