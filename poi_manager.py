"""Harici kaynaklardan (OSM) POI ve vektör verisi çekme."""

import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Optional

import geopandas as gpd
from shapely.geometry import LineString, Point, Polygon

from config import get_poi_config

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"

# Türkçe / İngilizce kategori → OSM Overpass filtreleri
POI_CATEGORY_FILTERS: dict[str, list[str]] = {
    "eczane": ['node["amenity"="pharmacy"]', 'way["amenity"="pharmacy"]'],
    "pharmacy": ['node["amenity"="pharmacy"]', 'way["amenity"="pharmacy"]'],
    "büfe": [
        'node["shop"="kiosk"]',
        'node["shop"="convenience"]',
        'node["amenity"="fast_food"]',
    ],
    "bufe": [
        'node["shop"="kiosk"]',
        'node["shop"="convenience"]',
        'node["amenity"="fast_food"]',
    ],
    "kafe": ['node["amenity"="cafe"]', 'way["amenity"="cafe"]'],
    "cafe": ['node["amenity"="cafe"]', 'way["amenity"="cafe"]'],
    "market": ['node["shop"="supermarket"]', 'node["shop"="convenience"]'],
    "restoran": ['node["amenity"="restaurant"]', 'way["amenity"="restaurant"]'],
    "restaurant": ['node["amenity"="restaurant"]', 'way["amenity"="restaurant"]'],
}

CATEGORY_LABELS: dict[str, str] = {
    "eczane": "Eczane",
    "pharmacy": "Eczane",
    "büfe": "Büfe",
    "bufe": "Büfe",
    "kafe": "Kafe",
    "cafe": "Kafe",
    "market": "Market",
    "restoran": "Restoran",
    "restaurant": "Restoran",
}

OSM_DATASETS: dict[str, str] = {
    "roads": "Yol ağı",
    "yol": "Yol ağı",
    "yollar": "Yol ağı",
    "buildings": "Bina katmanı",
    "building": "Bina katmanı",
    "bina": "Bina katmanı",
    "binalar": "Bina katmanı",
}

OSM_DATASET_ALIASES: dict[str, str] = {
    "roads": "roads",
    "road": "roads",
    "yol": "roads",
    "yollar": "roads",
    "yolagi": "roads",
    "buildings": "buildings",
    "building": "buildings",
    "bina": "buildings",
    "binalar": "buildings",
    "yapi": "buildings",
}


@dataclass
class RoadRecord:
    name: str
    highway_type: str
    osm_id: str
    coordinates: list[tuple[float, float]]  # (lon, lat)
    surface: str = ""
    oneway: str = ""


@dataclass
class BuildingRecord:
    name: str
    building_type: str
    osm_id: str
    coordinates: list[tuple[float, float]]  # (lon, lat) kapalı halka
    levels: str = ""
    address: str = ""


class POIError(Exception):
    """POI veri kaynağı hatası."""


@dataclass
class PoiRecord:
    name: str
    latitude: float
    longitude: float
    category: str
    address: str = ""
    source: str = "osm"
    osm_id: str = ""


def _http_get_json(url: str, params: Optional[dict[str, Any]] = None) -> Any:
    config = get_poi_config()
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"

    request = urllib.request.Request(url, headers={"User-Agent": config.user_agent})
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise POIError(f"HTTP hatası ({exc.code}): {url}") from exc
    except urllib.error.URLError as exc:
        raise POIError(f"Bağlantı hatası: {exc.reason}") from exc


def _http_post_json(url: str, body: str) -> Any:
    config = get_poi_config()
    request = urllib.request.Request(
        url,
        data=body.encode("utf-8"),
        headers={"User-Agent": config.user_agent},
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise POIError(f"Overpass HTTP hatası ({exc.code})") from exc
    except urllib.error.URLError as exc:
        raise POIError(f"Overpass bağlantı hatası: {exc.reason}") from exc


def _normalize_category(category: str) -> str:
    normalized = category.strip().lower()
    normalized = normalized.replace("ı", "i").replace("ü", "u").replace("ö", "o")
    return normalized


def geocode_place(place: str) -> dict[str, Any]:
    """Yer adını bbox'a çevirir (Nominatim)."""
    if not place.strip():
        raise POIError("Konum belirtilmedi.")

    # Nominatim rate limit
    time.sleep(1)

    results = _http_get_json(
        NOMINATIM_URL,
        {"q": place, "format": "json", "limit": 1},
    )
    if not results:
        raise POIError(f"Konum bulunamadı: {place}")

    item = results[0]
    south, north, west, east = map(float, item["boundingbox"])
    return {
        "place": place,
        "display_name": item.get("display_name", place),
        "lat": float(item["lat"]),
        "lon": float(item["lon"]),
        "south": south,
        "north": north,
        "west": west,
        "east": east,
    }


def fetch_place_boundary(place: str) -> dict[str, Any]:
    """Yer adı için sınır poligonu döner (Nominatim polygon_geojson)."""
    if not place.strip():
        raise POIError("Konum belirtilmedi.")

    time.sleep(1)
    results = _http_get_json(
        NOMINATIM_URL,
        {"q": place, "format": "json", "limit": 1, "polygon_geojson": 1},
    )
    if not results:
        raise POIError(f"Sınır bulunamadı: {place}")

    item = results[0]
    geojson = item.get("geojson")
    if not geojson:
        bbox = geocode_place(place)
        geojson = {
            "type": "Polygon",
            "coordinates": [
                [
                    [bbox["west"], bbox["south"]],
                    [bbox["east"], bbox["south"]],
                    [bbox["east"], bbox["north"]],
                    [bbox["west"], bbox["north"]],
                    [bbox["west"], bbox["south"]],
                ]
            ],
        }

    label = item.get("display_name", place)
    return {
        "place": place,
        "label": label,
        "lat": float(item["lat"]),
        "lon": float(item["lon"]),
        "geojson": {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": geojson,
                    "properties": {"ad": label.split(",")[0], "label": label},
                }
            ],
        },
    }


def resolve_mahalle_place(mahalle: str) -> str:
    """Mahalle adını Nominatim sorgusu için tam yere çevirir."""
    matched = match_melikgazi_mahalle(mahalle)
    if matched:
        return matched
    cleaned = mahalle.strip()
    if "mahalle" not in cleaned.lower():
        return _melikgazi_mahalle_label(cleaned)
    return f"{cleaned}, Melikgazi, Kayseri"


def _build_overpass_query(filters: list[str], bbox: dict[str, Any], out_format: str = "center") -> str:
    south, west, north, east = bbox["south"], bbox["west"], bbox["north"], bbox["east"]
    bbox_str = f"{south},{west},{north},{east}"
    union_parts = "\n  ".join(f"{flt}({bbox_str});" for flt in filters)
    return f"""
[out:json][timeout:90];
(
  {union_parts}
);
out {out_format};
"""


def _build_roads_overpass_query(bbox: dict[str, Any]) -> str:
    south, west, north, east = bbox["south"], bbox["west"], bbox["north"], bbox["east"]
    bbox_str = f"{south},{west},{north},{east}"
    return f"""
[out:json][timeout:90];
(
  way["highway"]({bbox_str});
);
out geom;
"""


def _build_buildings_overpass_query(bbox: dict[str, Any]) -> str:
    south, west, north, east = bbox["south"], bbox["west"], bbox["north"], bbox["east"]
    bbox_str = f"{south},{west},{north},{east}"
    return f"""
[out:json][timeout:90];
(
  way["building"]({bbox_str});
);
out geom;
"""


def normalize_osm_dataset(dataset: str) -> str:
    """OSM dataset adını kanonik tipe çevirir (roads | buildings)."""
    normalized = (
        dataset.strip()
        .lower()
        .replace("ı", "i")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ş", "s")
        .replace("ç", "c")
    )
    return OSM_DATASET_ALIASES.get(normalized, normalized)


def sanitize_service_name(title: str) -> str:
    """ArcGIS servis adı için güvenli snake_case üretir."""
    mapping = str.maketrans("ıİüÜöÖşŞçÇğĞ", "iiuuoossccgg")
    normalized = title.translate(mapping).lower()
    normalized = re.sub(r"[^a-z0-9]+", "_", normalized)
    normalized = re.sub(r"_+", "_", normalized).strip("_")
    return (normalized[:80] or "osm_katman").strip("_")


def _element_to_poi(element: dict[str, Any], category: str) -> Optional[PoiRecord]:
    tags = element.get("tags") or {}
    lat = element.get("lat") or (element.get("center") or {}).get("lat")
    lon = element.get("lon") or (element.get("center") or {}).get("lon")
    if lat is None or lon is None:
        return None

    name = tags.get("name") or tags.get("brand") or CATEGORY_LABELS.get(category, category)
    address_parts = [
        tags.get("addr:street"),
        tags.get("addr:housenumber"),
        tags.get("addr:suburb") or tags.get("addr:neighbourhood"),
        tags.get("addr:district"),
        tags.get("addr:city"),
    ]
    address = ", ".join(part for part in address_parts if part)

    return PoiRecord(
        name=name,
        latitude=float(lat),
        longitude=float(lon),
        category=category,
        address=address,
        source="osm",
        osm_id=f"{element.get('type', 'node')}/{element.get('id', '')}",
    )


def fetch_pois(place: str, category: str, source: Optional[str] = None) -> list[PoiRecord]:
    """POI_DEFAULT_SOURCE veya verilen kaynaktan POI getirir."""
    config = get_poi_config()
    src = (source or config.default_source).strip().lower()
    if src == "osm":
        return fetch_osm_pois(place=place, category=category)
    raise POIError(f"Desteklenmeyen POI kaynağı: {src}. Şimdilik POI_DEFAULT_SOURCE=osm kullanın.")


def _fetch_osm_pois_in_bbox(category_key: str, bbox: dict[str, Any]) -> list[PoiRecord]:
    """Verilen bbox içinde OSM POI kayıtlarını getirir."""
    filters = POI_CATEGORY_FILTERS.get(category_key)
    if not filters:
        known = ", ".join(sorted(set(POI_CATEGORY_FILTERS.keys())))
        raise POIError(f"Desteklenmeyen kategori: {category_key}. Desteklenenler: {known}")

    query = _build_overpass_query(filters, bbox)
    data = _http_post_json(OVERPASS_URL, query)

    seen: set[tuple[float, float, str]] = set()
    pois: list[PoiRecord] = []

    for element in data.get("elements", []):
        poi = _element_to_poi(element, category_key)
        if not poi:
            continue
        key = (round(poi.latitude, 6), round(poi.longitude, 6), poi.name.lower())
        if key in seen:
            continue
        seen.add(key)
        pois.append(poi)

    pois.sort(key=lambda record: record.name.lower())
    return pois


def fetch_osm_pois(place: str, category: str) -> list[PoiRecord]:
    """Belirtilen konumda OSM POI kayıtlarını getirir."""
    category_key = _normalize_category(category)
    bbox = geocode_place(place)
    return _fetch_osm_pois_in_bbox(category_key, bbox)


def fetch_pois_within_mahalle(
    mahalle: str,
    category: str,
    source: Optional[str] = None,
) -> tuple[list[PoiRecord], dict[str, Any]]:
    """Mahalle sınırı içinde kalan POI kayıtlarını getirir."""
    from shapely.geometry import Point, shape

    from mahalle_manager import fetch_mahalle_boundary

    config = get_poi_config()
    src = (source or config.default_source).strip().lower()
    if src != "osm":
        raise POIError(f"Mahalle POI araması şimdilik yalnızca OSM kaynağını destekler (verilen: {src}).")

    category_key = _normalize_category(category)
    boundary = fetch_mahalle_boundary(mahalle)
    feature = boundary["geojson"]["features"][0]
    polygon = shape(feature["geometry"])
    minx, miny, maxx, maxy = polygon.bounds
    bbox = {
        "place": boundary.get("mahalle") or mahalle,
        "display_name": boundary.get("label") or mahalle,
        "lat": polygon.centroid.y,
        "lon": polygon.centroid.x,
        "south": miny,
        "north": maxy,
        "west": minx,
        "east": maxx,
    }

    candidates = _fetch_osm_pois_in_bbox(category_key, bbox)
    filtered: list[PoiRecord] = []
    for poi in candidates:
        point = Point(poi.longitude, poi.latitude)
        if polygon.contains(point) or polygon.touches(point):
            filtered.append(poi)

    return filtered, boundary


def _way_to_road(element: dict[str, Any]) -> Optional[RoadRecord]:
    geometry = element.get("geometry") or []
    if len(geometry) < 2:
        return None

    coordinates = [(float(point["lon"]), float(point["lat"])) for point in geometry]
    tags = element.get("tags") or {}
    name = tags.get("name") or tags.get("ref") or f"yol_{element.get('id', '')}"

    return RoadRecord(
        name=name[:255],
        highway_type=tags.get("highway", "unknown")[:64],
        osm_id=f"way/{element.get('id', '')}",
        coordinates=coordinates,
        surface=(tags.get("surface") or "")[:64],
        oneway=(tags.get("oneway") or "")[:16],
    )


def fetch_osm_roads(place: str) -> list[RoadRecord]:
    """Belirtilen konumda OSM yol ağını getirir."""
    bbox = geocode_place(place)
    query = _build_roads_overpass_query(bbox)
    data = _http_post_json(OVERPASS_URL, query)

    seen: set[str] = set()
    roads: list[RoadRecord] = []

    for element in data.get("elements", []):
        if element.get("type") != "way":
            continue
        road = _way_to_road(element)
        if not road or road.osm_id in seen:
            continue
        seen.add(road.osm_id)
        roads.append(road)

    roads.sort(key=lambda record: record.name.lower())
    return roads


def roads_to_geodataframe(roads: list[RoadRecord]) -> gpd.GeoDataFrame:
    """Yol kayıtlarını GeoDataFrame'e dönüştürür."""
    if not roads:
        raise POIError("Aktarılacak yol bulunamadı.")

    rows: list[dict[str, Any]] = []
    for road in roads:
        rows.append(
            {
                "ad": road.name,
                "yol_tipi": road.highway_type,
                "yuzey": road.surface,
                "tek_yon": road.oneway,
                "osm_id": road.osm_id,
                "geometry": LineString(road.coordinates),
            }
        )

    gdf = gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")
    return gdf


def _way_to_building(element: dict[str, Any]) -> Optional[BuildingRecord]:
    geometry = element.get("geometry") or []
    if len(geometry) < 3:
        return None

    coordinates = [(float(point["lon"]), float(point["lat"])) for point in geometry]
    if coordinates[0] != coordinates[-1]:
        coordinates.append(coordinates[0])
    if len(coordinates) < 4:
        return None

    tags = element.get("tags") or {}
    building_type = (tags.get("building") or "yes")[:64]
    name = tags.get("name") or tags.get("addr:housename") or f"bina_{element.get('id', '')}"
    address_parts = [
        tags.get("addr:street"),
        tags.get("addr:housenumber"),
        tags.get("addr:suburb") or tags.get("addr:neighbourhood"),
    ]
    address = ", ".join(part for part in address_parts if part)

    return BuildingRecord(
        name=name[:255],
        building_type=building_type,
        osm_id=f"way/{element.get('id', '')}",
        coordinates=coordinates,
        levels=(tags.get("building:levels") or tags.get("levels") or "")[:16],
        address=address[:255],
    )


def fetch_osm_buildings(place: str) -> list[BuildingRecord]:
    """Belirtilen konumda OSM bina poligonlarını getirir."""
    bbox = geocode_place(place)
    query = _build_buildings_overpass_query(bbox)
    data = _http_post_json(OVERPASS_URL, query)

    seen: set[str] = set()
    buildings: list[BuildingRecord] = []

    for element in data.get("elements", []):
        if element.get("type") != "way":
            continue
        building = _way_to_building(element)
        if not building or building.osm_id in seen:
            continue
        seen.add(building.osm_id)
        buildings.append(building)

    buildings.sort(key=lambda record: record.name.lower())
    return buildings


def buildings_to_geodataframe(buildings: list[BuildingRecord]) -> gpd.GeoDataFrame:
    """Bina kayıtlarını GeoDataFrame'e dönüştürür."""
    if not buildings:
        raise POIError("Aktarılacak bina bulunamadı.")

    rows: list[dict[str, Any]] = []
    for building in buildings:
        polygon = Polygon(building.coordinates)
        if not polygon.is_valid:
            polygon = polygon.buffer(0)
        rows.append(
            {
                "ad": building.name,
                "bina_tipi": building.building_type,
                "kat": building.levels,
                "adres": building.address,
                "osm_id": building.osm_id,
                "geometry": polygon,
            }
        )

    return gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")


def default_road_layer_schema(service_name: str) -> dict[str, Any]:
    """OSM yol katmanı için varsayılan şema."""
    return {
        "service_name": service_name,
        "layer_name": service_name,
        "geometry_type": "esriGeometryPolyline",
        "fields": [
            {"name": "ad", "type": "esriFieldTypeString", "alias": "Yol Adı"},
            {"name": "yol_tipi", "type": "esriFieldTypeString", "alias": "Yol Tipi"},
            {"name": "yuzey", "type": "esriFieldTypeString", "alias": "Yüzey"},
            {"name": "tek_yon", "type": "esriFieldTypeString", "alias": "Tek Yön"},
            {"name": "osm_id", "type": "esriFieldTypeString", "alias": "OSM ID"},
        ],
    }


def default_building_layer_schema(service_name: str) -> dict[str, Any]:
    """OSM bina katmanı için varsayılan şema."""
    return {
        "service_name": service_name,
        "layer_name": service_name,
        "geometry_type": "esriGeometryPolygon",
        "fields": [
            {"name": "ad", "type": "esriFieldTypeString", "alias": "Ad"},
            {"name": "bina_tipi", "type": "esriFieldTypeString", "alias": "Bina Tipi"},
            {"name": "kat", "type": "esriFieldTypeString", "alias": "Kat"},
            {"name": "adres", "type": "esriFieldTypeString", "alias": "Adres"},
            {"name": "osm_id", "type": "esriFieldTypeString", "alias": "OSM ID"},
        ],
    }


def pois_to_layer_features(pois: list[PoiRecord]) -> list[dict[str, Any]]:
    """POI kayıtlarını ArcGIS edit_features formatına dönüştürür."""
    features: list[dict[str, Any]] = []

    for poi in pois:
        description_parts = [CATEGORY_LABELS.get(poi.category, poi.category)]
        if poi.address:
            description_parts.append(poi.address)
        if poi.osm_id:
            description_parts.append(f"OSM:{poi.osm_id}")

        features.append(
            {
                "geometry": {
                    "x": poi.longitude,
                    "y": poi.latitude,
                    "spatialReference": {"wkid": 4326},
                },
                "attributes": {
                    "ad": poi.name[:255],
                    "aciklama": " | ".join(description_parts)[:255],
                },
            }
        )

    return features


def list_poi_categories() -> dict[str, str]:
    """Desteklenen POI kategorilerini döner."""
    seen: set[str] = set()
    result: dict[str, str] = {}
    for key in POI_CATEGORY_FILTERS:
        if key in seen:
            continue
        seen.add(key)
        result[key] = CATEGORY_LABELS.get(key, key)
    return result


def pois_to_map_preview(
    pois: list[PoiRecord],
    place: str,
    category: str,
    source: str,
    limit: int = 500,
    *,
    extra_layers: Optional[list[dict[str, Any]]] = None,
    analysis_label: Optional[str] = None,
) -> dict[str, Any]:
    """POI listesini harita önizlemesi formatına dönüştürür."""
    limit = min(max(1, limit), 2000)
    shown = pois[:limit]
    features: list[dict[str, Any]] = []
    cat_label = CATEGORY_LABELS.get(category, category)

    for poi in shown:
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [poi.longitude, poi.latitude],
                },
                "properties": {
                    "ad": poi.name,
                    "label": poi.address or cat_label,
                    "kategori": cat_label,
                    "adres": poi.address or "",
                },
            }
        )

    layers: list[dict[str, Any]] = []
    if extra_layers:
        layers.extend(extra_layers)

    layers.append(
        {
            "id": "poi_results",
            "name": cat_label,
            "style": "results",
            "geojson": {"type": "FeatureCollection", "features": features},
            "cluster": len(shown) >= 15,
        }
    )

    return {
        "title": f"{place} — {cat_label} ({source.upper()})",
        "matched_count": len(pois),
        "map_feature_count": len(shown),
        "analysis": {"label": analysis_label or f"{source.upper()} POI araması · {cat_label}"},
        "layers": layers,
    }


POI_IMPORT_KEYWORDS = (
    "aktar",
    "import",
    "ekle",
    "katmana",
    "yukle",
    "yükle",
    "kaydet",
    "sisteme",
    "yaz",
)

POI_SKIP_KEYWORDS = (
    "katman",
    "layer",
    "portal",
    "servis",
    "where",
    "sql",
    "sorgu",
    "filtre",
    "tasarla",
    "tasarlayalim",
    "olustur",
    "oluştur",
    "datastore",
    "alanlari olsun",
    "alanları olsun",
    "sema",
    "şema",
    "schema",
)

# Kayseri / Melikgazi ilçesi mahalleleri — sabit referans listesi
MELIKGZI_MAHALLELER: tuple[str, ...] = (
    "19 Mayıs",
    "30 Ağustos",
    "Ağırnas",
    "Alpaslan",
    "Altınoluk",
    "Anafartalar",
    "Anbar",
    "Aydınlıkevler",
    "Bağpınar",
    "Bahçelievler",
    "Battalgazi",
    "Becen",
    "Büyük Bürüngüz",
    "Cumhuriyet",
    "Danişmentgazi",
    "Demokrasi",
    "Eğribucak",
    "Erenköy",
    "Esentepe",
    "Esenyurt",
    "Fatih",
    "Germir",
    "Gesi",
    "Gesi Fatih",
    "Gökkent",
    "Gültepe",
    "Gülük",
    "Gürpınar",
    "Güzelköy",
    "Hisarcık",
    "Hunat",
    "Hürriyet",
    "İldem Cumhuriyet",
    "Kayabağ",
    "Kazımkarabekir",
    "Keykubat",
    "Kılıçaslan",
    "Kıranardı",
    "Kocatepe",
    "Köşk",
    "Küçük Bürüngüz",
    "Mimarsinan",
    "Osman Kavuncu",
    "Osmanlı",
    "Sakarya",
    "Sarımsaklı",
    "Selçuklu",
    "Selimiye",
    "Şirintepe",
    "Subaşı",
    "Tacettinveli",
    "Tavlusun",
    "Tınaztepe",
    "Turan",
    "Vekse",
    "Yeniköy",
    "Yeşilyurt",
    "Yıldırım Beyazıt",
)

# Mahalle adı için yaygın yazım varyantları (boşluksuz / eski adlar)
MELIKGZI_MAHALLE_ALIASES: dict[str, str] = {
    "buyukburunguz": "Büyük Bürüngüz",
    "kucukburunguz": "Küçük Bürüngüz",
    "gesifatih": "Gesi Fatih",
    "ildemcumhuriyet": "İldem Cumhuriyet",
    "osmankavuncu": "Osman Kavuncu",
    "yildirimbeyazit": "Yıldırım Beyazıt",
    "19mayis": "19 Mayıs",
    "30agustos": "30 Ağustos",
    "hunat": "Hunat",
    "hunat mahallesi": "Hunat",
    "hunat mah": "Hunat",
    "kazimkarabekir": "Kazımkarabekir",
    "kazim karabekir": "Kazımkarabekir",
}

# Nominatim'de farklı yazılan mahalle adları
MAHALLE_NOMINATIM_LABELS: dict[str, str] = {
    "Kazımkarabekir": "Kazım Karabekir Mahallesi, Melikgazi, Kayseri",
}

MAP_POINT_KEYWORDS = (
    "nokta koy",
    "nokta ekle",
    "nokta at",
    "isaretle",
    "işaretle",
    "merkeze nokta",
    "pin koy",
    "marker koy",
    "haritada goster",
    "haritada göster",
)

PLACE_GARBAGE_WORDS = (
    "nokta",
    "koy",
    "koyman",
    "harita",
    "haritada",
    "istiyorum",
    "yada",
    "veya",
    "bir tane",
    "tane",
    "listede",
    "listedeki",
    "bilmiyorum",
    "bulamiyorum",
    "bulamıyorum",
    "tam olarak",
    "nerede",
)


def _normalize_lookup(text: str) -> str:
    return (
        text.lower()
        .replace("ı", "i")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ş", "s")
        .replace("ç", "c")
    )


def _melikgazi_mahalle_label(mahalle: str) -> str:
    if mahalle in MAHALLE_NOMINATIM_LABELS:
        return MAHALLE_NOMINATIM_LABELS[mahalle]
    return f"{mahalle} Mahallesi, Melikgazi, Kayseri"


def _build_known_places() -> dict[str, str]:
    places: dict[str, str] = {
        "melikgazi": "Melikgazi, Kayseri",
        "talas": "Talas, Kayseri",
        "kocasinan": "Kocasinan, Kayseri",
        "kayseri": "Kayseri, Turkey",
    }
    for mahalle in MELIKGZI_MAHALLELER:
        label = _melikgazi_mahalle_label(mahalle)
        norm = _normalize_lookup(mahalle)
        places[norm] = label
        compact = norm.replace(" ", "")
        if compact != norm:
            places[compact] = label
    for alias, mahalle in MELIKGZI_MAHALLE_ALIASES.items():
        places[_normalize_lookup(alias)] = _melikgazi_mahalle_label(mahalle)
    return places


KNOWN_PLACES: dict[str, str] = _build_known_places()


def match_melikgazi_mahalle(text: str) -> Optional[str]:
    """Metinden Melikgazi mahalle adını sabit listeden eşleştirir."""
    normalized = _normalize_lookup(text)
    for key, label in sorted(KNOWN_PLACES.items(), key=lambda item: -len(item[0])):
        if key in {"melikgazi", "talas", "kocasinan", "kayseri"}:
            continue
        if key in normalized:
            return label
    return None


def match_known_place(text: str) -> Optional[str]:
    """Bilinen ilçe/mahalle adlarını metinden çıkarır."""
    mahalle = match_melikgazi_mahalle(text)
    if mahalle:
        return mahalle

    normalized = _normalize_lookup(text)
    for key, label in sorted(KNOWN_PLACES.items(), key=lambda item: -len(item[0])):
        if key in normalized:
            return label
    return None


def _place_looks_invalid(place: str) -> bool:
    lowered = place.lower()
    if len(place) > 48:
        return True
    return any(word in lowered for word in PLACE_GARBAGE_WORDS)


def build_map_point_preview(
    place: str,
    label: str = "Nokta",
    *,
    focus_zoom: Optional[int] = None,
) -> dict[str, Any]:
    """Tek noktalı harita önizlemesi üretir."""
    geo = geocode_place(place)
    lat, lon = geo["lat"], geo["lon"]
    display = geo.get("display_name") or place
    title_label = label or display.split(",")[0]

    preview: dict[str, Any] = {
        "title": f"{title_label} — {display}",
        "matched_count": 1,
        "map_feature_count": 1,
        "analysis": {"label": title_label},
        "layers": [
            {
                "id": "map_point",
                "name": title_label,
                "style": "reference",
                "geojson": {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "geometry": {"type": "Point", "coordinates": [lon, lat]},
                            "properties": {"ad": title_label, "label": display},
                        }
                    ],
                },
            }
        ],
    }
    if focus_zoom:
        preview["focus"] = {"lat": lat, "lon": lon, "zoom": focus_zoom}
    return preview


PLACE_NAV_KEYWORDS = (
    "yaklas",
    "yaklaş",
    " git",
    "zoom",
    "odaklan",
    "konumuna git",
    "uzerine git",
    "üzerine git",
    "haritada bul",
    "haritaya git",
    "haritada ac",
    "haritada aç",
    "haritada goster",
    "haritada göster",
    "haritada yaklas",
    "haritada yaklaş",
)


def _normalize_nav_text(text: str) -> str:
    return (
        text.lower()
        .replace("ı", "i")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ş", "s")
        .replace("ç", "c")
    )


def _clean_place_nav_name(raw: str) -> Optional[str]:
    name = raw.strip(" ,.;'\"-")
    name = re.sub(r"^(?:haritada|haritaya)\s+", "", name, flags=re.IGNORECASE).strip()
    if len(name) < 3 or _place_looks_invalid(name):
        return None
    if "," not in name and "kayseri" not in _normalize_nav_text(name):
        return f"{name}, Kayseri"
    return name


def extract_place_from_nav_text(text: str) -> Optional[str]:
    """Yaklaş/git/zoom komutlarından yer adını çıkarır."""
    cleaned = text.strip()
    patterns = [
        r"haritada\s+(.+?)\s*(?:'?(?:ne|na|yi|yi|nu|nü)\s+)?(?:yaklas|yaklaş|git|goster|göster|bul|ac|aç|zoom|odaklan)",
        r"^(.+?)\s*(?:'?(?:ne|na|yi|yi|nu|nü)\s+)?(?:yaklas|yaklaş|git|zoom|odaklan|konumuna\s+git|uzerine\s+git|üzerine\s+git)",
        r"(?:yaklas|yaklaş|git|zoom|odaklan|odaklanma)\s+(?:haritada\s+)?(.+)$",
        r"haritada\s+(.+?)\s*(?:'?(?:yi|yı|nu|nü)\s+)?(?:goster|göster|isaretle|işaretle|bul)",
    ]
    for pattern in patterns:
        match = re.search(pattern, cleaned, flags=re.IGNORECASE)
        if not match:
            continue
        place = _clean_place_nav_name(match.group(1))
        if place:
            return place
    return None


def parse_place_nav_intent(text: str) -> Optional[dict[str, Any]]:
    """Haritada bir yere yaklaşma/odaklanma niyetini çıkarır."""
    norm = _normalize_nav_text(text)
    if not any(keyword in norm for keyword in PLACE_NAV_KEYWORDS):
        return None

    place = extract_place_from_nav_text(text)
    if not place:
        return None

    short_label = place.split(",")[0].strip()
    return {"place": place, "label": short_label}


def parse_map_point_intent(text: str) -> Optional[dict[str, Any]]:
    """Metinden haritaya tek nokta koyma niyetini çıkarır."""
    from dialog_context_manager import parse_layer_design_intent

    if parse_layer_design_intent(text):
        return None

    lowered = text.lower()
    if "katman" in lowered and any(
        marker in lowered for marker in ("tasarla", "olustur", "oluştur", "datastore", "alanlari", "alanları")
    ):
        return None

    has_point = bool(re.search(r"\bnokta\w*\b", lowered)) or "merkez" in lowered or "pin" in lowered
    point_action_words = ("koy", "ekle", "goster", "göster", "isaretle", "işaretle")
    has_point_action = any(re.search(rf"\b{re.escape(word)}\b", lowered) for word in point_action_words)
    has_at_action = bool(re.search(r"\bat\b", lowered))
    has_action = any(keyword in lowered for keyword in MAP_POINT_KEYWORDS) or (
        has_point and (has_point_action or has_at_action)
    )
    if not has_action:
        return None

    map_part = re.split(
        r"\b(?:yada|veya|and)\b.+?(?:market|eczane|kafe|bufe|büfe|restoran|pharmacy)",
        text,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0].strip() or text
    map_lower = map_part.lower()
    map_norm = _normalize_lookup(map_part)

    if "kayseri" in map_norm and "merkez" in map_lower:
        return {"place": "Kayseri, Turkey", "label": "Kayseri merkezi"}

    known = match_known_place(map_part)
    if known:
        short = known.split(",")[0]
        label = f"{short} merkezi" if "merkez" in map_lower else f"{short} noktası"
        return {"place": known, "label": label}

    center_match = re.search(
        r"([\w\s\-'.]+?)(?:'?(?:nin|nın|nun|nün|merkez))",
        map_part,
        flags=re.IGNORECASE,
    )
    if center_match:
        raw = center_match.group(1).strip(" ,.;'\"-")
        if raw and not _place_looks_invalid(raw):
            place = raw if "," in raw else f"{raw}, Kayseri"
            return {"place": place, "label": f"{raw} merkezi"}

    fallback = parse_place_from_text(map_part)
    if fallback and not _place_looks_invalid(fallback):
        return {"place": fallback, "label": f"{fallback.split(',')[0]} noktası"}

    if "kayseri" in map_norm:
        return {"place": "Kayseri, Turkey", "label": "Kayseri merkezi"}

    return None


def parse_place_from_text(text: str, category: Optional[str] = None) -> Optional[str]:
    """Metinden konum/yer adı tahmin eder."""
    cleaned = text.strip()
    if not cleaned or looks_like_question_answer(cleaned):
        return None

    if category:
        cat_label = CATEGORY_LABELS.get(category, category)
        for token in {category, cat_label}:
            cleaned = re.sub(rf"\b{re.escape(token)}\w*", " ", cleaned, flags=re.IGNORECASE)

    noise = (
        r"\b(poi|osm|openstreetmap|konum|nokta|getir|bul|listele|goster|göster|ara|"
        r"aktar|import|ekle|kac|kaç|tane|var mi|var mı|nerede|lutfen|lütfen|"
        r"bana|bölgesinde|bolgesinde|içinde|icinde|yakınında|yakininda)\b"
    )
    cleaned = re.sub(noise, " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.;'\"-")

    comma_match = re.search(r"([\w\s\-'.]+,\s*[\w\s\-'.]+)", cleaned)
    if comma_match:
        return comma_match.group(1).strip(" ,.;'\"")

    suffix_match = re.search(
        r"([\w\s\-'.]+?)\s*(?:'?(?:deki|daki|dek|dak|teki|taki|de|da|te|ta))\b",
        cleaned,
        flags=re.IGNORECASE,
    )
    if suffix_match:
        place = suffix_match.group(1).strip(" ,.;'\"-")
        if len(place) >= 3:
            return place

    area_match = re.search(
        r"([\w\s\-'.]+?\s+(?:mahallesi|mahalle|ilçesi|ilce|ilçe|belediyesi|beldesi))",
        cleaned,
        flags=re.IGNORECASE,
    )
    if area_match:
        return area_match.group(1).strip(" ,.;'\"")

    if len(cleaned) >= 3 and not re.search(r"\?", cleaned):
        return cleaned.strip(" ,.;'\"")

    return None


NEAREST_POI_PATTERN = re.compile(
    r"en\s+yak[iı]n(?:\s+(\d+))?",
    flags=re.IGNORECASE,
)

NEAREST_POI_ACTIONS = (
    "goster",
    "göster",
    "bul",
    "getir",
    "listele",
    "gosterir",
    "gösterir",
    "yaz",
    "soyle",
    "söyle",
)


def _bbox_around_point(lat: float, lon: float, radius_m: float) -> dict[str, Any]:
    lat_delta = radius_m / 111_320.0
    lon_delta = radius_m / (111_320.0 * max(math.cos(math.radians(lat)), 0.2))
    return {
        "lat": lat,
        "lon": lon,
        "south": lat - lat_delta,
        "north": lat + lat_delta,
        "west": lon - lon_delta,
        "east": lon + lon_delta,
    }


def _poi_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    ref = gpd.GeoDataFrame(geometry=[Point(lon1, lat1)], crs="EPSG:4326").to_crs("EPSG:32636")
    tgt = gpd.GeoDataFrame(geometry=[Point(lon2, lat2)], crs="EPSG:4326").to_crs("EPSG:32636")
    return float(ref.geometry.iloc[0].distance(tgt.geometry.iloc[0]))


def _clean_reference_place(raw: str) -> str:
    name = raw.strip(" ,.;'\"-")
    if len(name) < 3:
        return ""
    if "kayseri" not in _normalize_nav_text(name):
        return f"{name}, Kayseri"
    return name


def _extract_nearest_poi_parts(text: str) -> Optional[tuple[str, str, int]]:
    """Referans yer, kategori ve adet çıkarır."""
    cleaned = text.strip()
    count = 1
    count_match = NEAREST_POI_PATTERN.search(cleaned)
    if count_match and count_match.group(1):
        count = max(1, min(int(count_match.group(1)), 20))

    patterns = [
        r"^(.+?)\s*(?:'?(?:ye|ya|e|a|ne|na)\s+)?en\s+yak[iı]n(?:\s+\d+)?\s+(.+?)(?:'?(?:yi|yı|yu|yü|nu|nü)\s+)?(?:"
        + "|".join(NEAREST_POI_ACTIONS)
        + r")?\s*$",
        r"^en\s+yak[iı]n(?:\s+(\d+))?\s+(.+?)\s+(.+?)(?:'?(?:yi|yı|yu|yü|nu|nü)\s+)?(?:"
        + "|".join(NEAREST_POI_ACTIONS)
        + r")?\s*$",
        r"^(.+?)\s+yakin(?:indaki|ında|inda)?\s+(.+?)(?:'?(?:yi|yı|yu|yü|nu|nü)\s+)?(?:"
        + "|".join(NEAREST_POI_ACTIONS)
        + r")?\s*$",
    ]

    for index, pattern in enumerate(patterns):
        match = re.search(pattern, cleaned, flags=re.IGNORECASE)
        if not match:
            continue
        if index == 1:
            category_raw = match.group(2).strip(" ,.;'\"-")
            reference_raw = match.group(3).strip(" ,.;'\"-")
        else:
            reference_raw = match.group(1).strip(" ,.;'\"-")
            category_raw = match.group(2).strip(" ,.;'\"-")

        category = parse_category_from_text(category_raw)
        reference = _clean_reference_place(reference_raw)
        if category and reference:
            return reference, category, count

    return None


def parse_nearest_poi_intent(text: str) -> Optional[dict[str, Any]]:
    """'X'e en yakın Y' POI arama niyetini çıkarır."""
    norm = _normalize_nav_text(text)
    if "en yakin" not in norm and "yakinindaki" not in norm and "yakininda" not in norm:
        return None

    parts = _extract_nearest_poi_parts(text)
    if not parts:
        return None

    reference_place, category, count = parts
    config = get_poi_config()
    return {
        "reference_place": reference_place,
        "category": category,
        "count": count,
        "source": config.default_source,
    }


def fetch_nearest_pois(
    reference_place: str,
    category: str,
    *,
    count: int = 1,
    radius_m: float = 2500,
    source: Optional[str] = None,
) -> tuple[dict[str, Any], list[tuple[PoiRecord, float]]]:
    """Referans noktaya en yakın POI kayıtlarını döner."""
    config = get_poi_config()
    src = (source or config.default_source).strip().lower()
    if src != "osm":
        raise POIError(f"En yakın POI araması şimdilik yalnızca OSM kaynağını destekler (verilen: {src}).")

    geo = geocode_place(reference_place)
    bbox = _bbox_around_point(geo["lat"], geo["lon"], radius_m)
    category_key = _normalize_category(category)
    pois = _fetch_osm_pois_in_bbox(category_key, bbox)
    if not pois:
        cat_label = CATEGORY_LABELS.get(category_key, category_key)
        raise POIError(
            f"{reference_place} çevresinde ({int(radius_m)} m) '{cat_label}' bulunamadı."
        )

    ref_lat, ref_lon = geo["lat"], geo["lon"]
    ranked = [
        (poi, _poi_distance_m(ref_lat, ref_lon, poi.latitude, poi.longitude))
        for poi in pois
    ]
    ranked.sort(key=lambda item: item[1])
    return geo, ranked[: max(1, min(count, 20))]


def build_nearest_poi_map_preview(
    reference_geo: dict[str, Any],
    reference_label: str,
    ranked: list[tuple[PoiRecord, float]],
    category: str,
    source: str,
) -> dict[str, Any]:
    """Referans + en yakın POI harita önizlemesi."""
    cat_label = CATEGORY_LABELS.get(category, category)
    ref_lon, ref_lat = reference_geo["lon"], reference_geo["lat"]
    ref_layer = {
        "id": "reference",
        "name": reference_label,
        "style": "reference",
        "geojson": {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [ref_lon, ref_lat]},
                    "properties": {
                        "ad": reference_label,
                        "label": reference_geo.get("display_name") or reference_label,
                    },
                }
            ],
        },
    }

    pois = [poi for poi, _distance in ranked]
    nearest = ranked[0]
    preview = pois_to_map_preview(
        pois,
        reference_label,
        category,
        source,
        limit=max(len(pois), 1),
        extra_layers=[ref_layer],
        analysis_label=f"En yakın {cat_label} · {reference_label}",
    )
    preview["focus"] = {
        "lat": nearest[0].latitude,
        "lon": nearest[0].longitude,
        "zoom": 17,
    }
    return preview


def parse_mahalle_poi_intent(text: str) -> Optional[dict[str, Any]]:
    """Mahalle sınırı + POI kategorisi birleşik arama niyetini çıkarır."""
    if parse_poi_lookup_intent(text):
        return None
    if parse_nearest_poi_intent(text):
        return None

    mahalle_label = match_melikgazi_mahalle(text)
    if not mahalle_label:
        return None

    category = parse_category_from_text(text)
    if not category:
        return None

    lowered = text.lower()
    config = get_poi_config()
    wants_import = any(keyword in lowered for keyword in POI_IMPORT_KEYWORDS)
    short_name = mahalle_label.split(",")[0].replace(" Mahallesi", "").strip()

    return {
        "mahalle": short_name,
        "category": category,
        "import": wants_import,
        "source": config.default_source,
    }


def looks_like_question_answer(text: str) -> bool:
    lowered = text.lower()
    return "[soru:" in lowered or "seçilen:" in lowered or "secilen:" in lowered


def parse_poi_intent(text: str) -> Optional[dict[str, Any]]:
    """Metinden POI arama/aktarma niyetini çıkarır."""
    if looks_like_question_answer(text):
        return None

    if parse_poi_lookup_intent(text):
        return None

    if parse_nearest_poi_intent(text):
        return None

    if parse_mahalle_poi_intent(text):
        return None

    lowered = text.lower()
    if any(keyword in lowered for keyword in POI_SKIP_KEYWORDS):
        return None

    category = parse_category_from_text(text)
    if not category:
        return None

    config = get_poi_config()
    wants_import = any(keyword in lowered for keyword in POI_IMPORT_KEYWORDS)
    place = match_known_place(text) or parse_place_from_text(text, category)

    if place and _place_looks_invalid(place):
        place = match_known_place(text)

    if not place:
        return {
            "needs_place": True,
            "category": category,
            "import": wants_import,
            "source": config.default_source,
        }

    return {
        "place": place,
        "category": category,
        "import": wants_import,
        "source": config.default_source,
    }


def list_osm_datasets() -> dict[str, str]:
    """Desteklenen OSM vektör dataset tiplerini döner."""
    return dict(OSM_DATASETS)


def parse_category_from_text(text: str) -> Optional[str]:
    """Metinden kategori tahmin eder (kelime sınırı ile — Kilomarket ≠ market)."""
    lowered = text.lower()
    for key in POI_CATEGORY_FILTERS:
        label = CATEGORY_LABELS.get(key, key).lower()
        if re.search(rf"\b{re.escape(key)}\w*\b", lowered, flags=re.IGNORECASE):
            return key
        if re.search(rf"\b{re.escape(label)}\w*\b", lowered, flags=re.IGNORECASE):
            return key
    return None


POI_LOOKUP_KEYWORDS = (
    "nerede",
    "konumu",
    "tam olarak",
    "listedeki",
    "bu listede",
    "listede gör",
    "haritada nerede",
    "haritada bulam",
    "bilmiyorum nerede",
    "hangi nokta",
    "işaretle",
    "isaretle",
    "göster bana",
    "goster bana",
    "konumunu",
    "yaklaş",
    "yaklas",
    "odaklan",
)


def extract_poi_name_from_lookup(text: str) -> Optional[str]:
    """Takip sorusundan POI adını çıkarır (ör. Kilomarket nerede)."""
    cleaned = text.strip()
    patterns = [
        r"^[\"']([^\"']+)[\"']",
        r"^(.+?)\s+(?:nerede|konumu|konumunu|yaklas|yaklaş|odaklan|tam\s+olarak|listedeki|bu\s+listede|haritada)",
        r"^(?:bu|şu|listedeki)\s+(.{3,80})",
    ]
    skip = {"bu", "su", "listedeki", "haritada", "market", "eczane", "kafe", "bufe", "büfe", "restoran"}

    for pattern in patterns:
        match = re.search(pattern, cleaned, flags=re.IGNORECASE)
        if not match:
            continue
        name = match.group(1).strip(" ,.;'\"-")
        if len(name) >= 3 and name.lower() not in skip:
            return name

    return None


def parse_poi_lookup_intent(text: str) -> Optional[dict[str, Any]]:
    """Önceki arama listesinden POI konumu sorma niyetini çıkarır."""
    lowered = text.lower()
    if not any(keyword in lowered for keyword in POI_LOOKUP_KEYWORDS):
        return None

    name = extract_poi_name_from_lookup(text)
    if not name:
        return {"needs_name": True}

    return {"name": name}


def pois_cache_from_records(pois: list[PoiRecord]) -> list[dict[str, Any]]:
    return [
        {
            "name": poi.name,
            "latitude": poi.latitude,
            "longitude": poi.longitude,
            "address": poi.address,
            "category": poi.category,
        }
        for poi in pois
    ]


def find_poi_by_name(cached: list[dict[str, Any]], name: str) -> Optional[dict[str, Any]]:
    """Önbellekteki POI listesinde ada göre arama yapar."""
    if not cached or not name.strip():
        return None

    query = _normalize_lookup(name.strip())
    if not query:
        return None

    exact = [poi for poi in cached if _normalize_lookup(poi.get("name", "")) == query]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        return exact[0]

    partial = [poi for poi in cached if query in _normalize_lookup(poi.get("name", ""))]
    if len(partial) == 1:
        return partial[0]
    if partial:
        return partial[0]

    reverse = [poi for poi in cached if _normalize_lookup(poi.get("name", "")) in query]
    return reverse[0] if len(reverse) == 1 else None


def suggest_poi_names(cached: list[dict[str, Any]], name: str, limit: int = 5) -> list[str]:
    query = _normalize_lookup(name)
    scored: list[tuple[int, str]] = []
    for poi in cached:
        norm = _normalize_lookup(poi.get("name", ""))
        if not norm:
            continue
        score = 0
        if query in norm or norm in query:
            score += 10
        if norm.startswith(query[:4]) if len(query) >= 4 else False:
            score += 5
        if score:
            scored.append((score, poi["name"]))
    scored.sort(key=lambda item: (-item[0], item[1]))
    seen: set[str] = set()
    result: list[str] = []
    for _, label in scored:
        if label in seen:
            continue
        seen.add(label)
        result.append(label)
        if len(result) >= limit:
            break
    return result


def build_poi_highlight_preview(
    selected: dict[str, Any],
    context_pois: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Seçili POI'yi vurgulayan harita önizlemesi."""
    name = selected.get("name", "POI")
    address = selected.get("address", "")
    lat = float(selected["latitude"])
    lon = float(selected["longitude"])
    layers: list[dict[str, Any]] = []

    if context_pois and len(context_pois) > 1:
        others = [
            poi
            for poi in context_pois
            if _normalize_lookup(poi.get("name", "")) != _normalize_lookup(name)
        ]
        if others:
            features = [
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Point",
                        "coordinates": [float(p["longitude"]), float(p["latitude"])],
                    },
                    "properties": {"ad": p.get("name", ""), "label": p.get("address") or "Diğer"},
                }
                for p in others[:200]
            ]
            layers.append(
                {
                    "id": "poi_context",
                    "name": "Diğer sonuçlar",
                    "style": "results",
                    "geojson": {"type": "FeatureCollection", "features": features},
                }
            )

    layers.append(
        {
            "id": "poi_selected",
            "name": name,
            "style": "reference",
            "geojson": {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [lon, lat]},
                        "properties": {"ad": name, "label": address or name},
                    }
                ],
            },
        }
    )

    return {
        "title": f"{name} — konum",
        "matched_count": 1,
        "map_feature_count": 1,
        "analysis": {"label": address or "Seçili POI"},
        "layers": layers,
    }
