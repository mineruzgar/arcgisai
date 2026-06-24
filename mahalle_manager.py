"""Melikgazi mahalle sınırları — yerel GeoJSON öncelikli."""

import json
import re
from pathlib import Path
from typing import Any, Optional

from poi_manager import (
    MELIKGZI_MAHALLE_ALIASES,
    MELIKGZI_MAHALLELER,
    POIError,
    fetch_place_boundary,
    match_melikgazi_mahalle,
    resolve_mahalle_place,
)

DATA_DIR = Path(__file__).resolve().parent / "data"
LOCAL_MAHALLE_GEOJSON = DATA_DIR / "melikgazi_mahalleler.geojson"

_mahalle_index: Optional[dict[str, dict[str, Any]]] = None


def _normalize_key(name: str) -> str:
    text = str(name or "").strip().lower()
    text = (
        text.replace("ı", "i")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ş", "s")
        .replace("ç", "c")
    )
    return re.sub(r"[^a-z0-9]+", "", text)


def _build_alias_index() -> dict[str, str]:
    aliases: dict[str, str] = {}
    for mahalle in MELIKGZI_MAHALLELER:
        aliases[_normalize_key(mahalle)] = mahalle
    for alias, mahalle in MELIKGZI_MAHALLE_ALIASES.items():
        aliases[_normalize_key(alias)] = mahalle
    return aliases


_ALIAS_INDEX = _build_alias_index()


def resolve_mahalle_name(text: str) -> Optional[str]:
    """Metinden standart mahalle adını döner."""
    key = _normalize_key(text)
    canonical = _ALIAS_INDEX.get(key)
    if canonical:
        return canonical
    matched = match_melikgazi_mahalle(text)
    if matched:
        return matched.split(",")[0].replace(" Mahallesi", "").strip()
    return None


def _load_local_index() -> dict[str, dict[str, Any]]:
    global _mahalle_index
    if _mahalle_index is not None:
        return _mahalle_index

    _mahalle_index = {}
    if not LOCAL_MAHALLE_GEOJSON.exists():
        return _mahalle_index

    try:
        with LOCAL_MAHALLE_GEOJSON.open(encoding="utf-8") as handle:
            collection = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return _mahalle_index

    for feature in collection.get("features", []):
        props = feature.get("properties") or {}
        candidates = [
            props.get("mahalle"),
            props.get("name"),
            props.get("ad"),
            props.get("label"),
        ]
        for candidate in candidates:
            if not candidate:
                continue
            key = _normalize_key(str(candidate))
            if key:
                _mahalle_index[key] = feature

    return _mahalle_index


def get_local_mahalle_feature(mahalle: str) -> Optional[dict[str, Any]]:
    """Yerel GeoJSON dosyasından mahalle feature döner."""
    name = resolve_mahalle_name(mahalle) or mahalle.strip()
    index = _load_local_index()
    return index.get(_normalize_key(name))


def fetch_mahalle_boundary(mahalle: str) -> dict[str, Any]:
    """Mahalle sınırını önce yerel dosyadan, yoksa Nominatim'den alır."""
    local_feature = get_local_mahalle_feature(mahalle)
    short_name = resolve_mahalle_name(mahalle) or mahalle.strip()

    if local_feature:
        props = local_feature.get("properties") or {}
        label = props.get("label") or f"{short_name} Mahallesi, Melikgazi, Kayseri"
        return {
            "place": short_name,
            "label": label,
            "mahalle": short_name,
            "source": "local",
            "geojson": {
                "type": "FeatureCollection",
                "features": [local_feature],
            },
            "layer": {
                "id": "mahalle_boundary",
                "name": f"{short_name} Mahallesi",
                "style": "reference",
                "geojson": {
                    "type": "FeatureCollection",
                    "features": [local_feature],
                },
            },
        }

    place = resolve_mahalle_place(mahalle)
    boundary = fetch_place_boundary(place)
    short_name = resolve_mahalle_name(mahalle) or mahalle.strip()
    boundary["mahalle"] = short_name
    boundary["source"] = "nominatim"
    boundary["layer"] = {
        "id": "mahalle_boundary",
        "name": f"{short_name} Mahallesi",
        "style": "reference",
        "geojson": boundary["geojson"],
    }
    return boundary


def build_mahalle_boundary_layer(mahalle: str) -> Optional[dict[str, Any]]:
    """Harita önizlemesi için mahalle sınır katmanı."""
    try:
        return fetch_mahalle_boundary(mahalle)["layer"]
    except POIError:
        return None


def list_local_mahalle_names() -> list[str]:
    """Yerel dosyada kayıtlı mahalle adlarını döner."""
    index = _load_local_index()
    names: list[str] = []
    seen: set[str] = set()
    for feature in index.values():
        props = feature.get("properties") or {}
        name = props.get("mahalle") or props.get("name")
        if name and name not in seen:
            seen.add(str(name))
            names.append(str(name))
    return sorted(names)


def clear_local_index_cache() -> None:
    """GeoJSON dosyası güncellendiğinde önbelleği temizler."""
    global _mahalle_index
    _mahalle_index = None


def _feature_from_nominatim(mahalle: str, place: str, item: dict[str, Any]) -> dict[str, Any]:
    geom = item.get("geojson")
    if not geom:
        south, north, west, east = map(float, item["boundingbox"])
        geom = {
            "type": "Polygon",
            "coordinates": [
                [
                    [west, south],
                    [east, south],
                    [east, north],
                    [west, north],
                    [west, south],
                ]
            ],
        }
    return {
        "type": "Feature",
        "properties": {
            "mahalle": mahalle,
            "name": mahalle,
            "label": place,
            "source": "nominatim",
        },
        "geometry": geom,
    }


def build_local_geojson_file(
    *,
    delay_s: float = 1.1,
    only_missing: bool = True,
) -> dict[str, Any]:
    """Tüm Melikgazi mahallelerini Nominatim'den çekip yerel GeoJSON dosyasına yazar."""
    import time

    from poi_manager import _melikgazi_mahalle_label

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    existing: dict[str, dict[str, Any]] = {}
    if LOCAL_MAHALLE_GEOJSON.exists():
        try:
            with LOCAL_MAHALLE_GEOJSON.open(encoding="utf-8") as handle:
                collection = json.load(handle)
            for feature in collection.get("features", []):
                props = feature.get("properties") or {}
                name = props.get("mahalle") or props.get("name")
                if name:
                    existing[_normalize_key(str(name))] = feature
        except (OSError, json.JSONDecodeError):
            existing = {}

    added = 0
    skipped = 0
    failed: list[str] = []

    for mahalle in MELIKGZI_MAHALLELER:
        key = _normalize_key(mahalle)
        if only_missing and key in existing:
            skipped += 1
            continue

        place = _melikgazi_mahalle_label(mahalle)
        try:
            time.sleep(delay_s)
            boundary = fetch_place_boundary(place)
            feature = boundary["geojson"]["features"][0]
            feature.setdefault("properties", {})
            feature["properties"].update(
                {
                    "mahalle": mahalle,
                    "name": mahalle,
                    "label": place,
                    "source": feature["properties"].get("source", "nominatim"),
                }
            )
            existing[key] = feature
            added += 1
        except POIError:
            failed.append(mahalle)

    features = list(existing.values())
    with LOCAL_MAHALLE_GEOJSON.open("w", encoding="utf-8") as handle:
        json.dump({"type": "FeatureCollection", "features": features}, handle, ensure_ascii=False)

    clear_local_index_cache()
    return {
        "path": str(LOCAL_MAHALLE_GEOJSON),
        "total": len(features),
        "added": added,
        "skipped": skipped,
        "failed": failed,
    }


def build_mahalle_map_preview(mahalle: str) -> dict[str, Any]:
    """Tek mahalle sınırı harita önizlemesi."""
    boundary = fetch_mahalle_boundary(mahalle)
    short_name = boundary.get("mahalle") or resolve_mahalle_name(mahalle) or mahalle
    source = boundary.get("source", "local")
    return {
        "title": f"{short_name} Mahallesi — sınır ({source})",
        "matched_count": 1,
        "map_feature_count": 1,
        "analysis": {"label": f"Mahalle sınırı · {short_name}"},
        "mahalle_hint": short_name,
        "layers": [boundary["layer"]],
    }


def load_local_mahalle_geojson() -> dict[str, Any]:
    """Yerel Melikgazi mahalle GeoJSON koleksiyonunu döner."""
    if not LOCAL_MAHALLE_GEOJSON.exists():
        return {"type": "FeatureCollection", "features": []}
    try:
        with LOCAL_MAHALLE_GEOJSON.open(encoding="utf-8") as handle:
            collection = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return {"type": "FeatureCollection", "features": []}
    if collection.get("type") != "FeatureCollection":
        return {"type": "FeatureCollection", "features": []}
    return collection


def build_all_mahalle_reference_layer() -> dict[str, Any]:
    """Tüm Melikgazi mahalle sınırları için harita referans katmanı."""
    collection = load_local_mahalle_geojson()
    feature_count = len(collection.get("features") or [])
    return {
        "id": "melikgazi_mahalleler",
        "name": f"Melikgazi mahalleleri ({feature_count})",
        "style": "reference",
        "geojson": collection,
        "reference": True,
        "persistent": True,
    }
