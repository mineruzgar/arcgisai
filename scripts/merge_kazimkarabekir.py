#!/usr/bin/env python3
"""Kazımkarabekir mahalle sınırını Nominatim'den çekip yerel GeoJSON'a ekler."""

import json
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GEOJSON_PATH = ROOT / "data" / "melikgazi_mahalleler.geojson"
QUERY = "Kazım Karabekir Mahallesi, Melikgazi, Kayseri"


def fetch_feature() -> dict:
    params = urllib.parse.urlencode(
        {
            "q": QUERY,
            "format": "json",
            "polygon_geojson": "1",
            "limit": "1",
        }
    )
    req = urllib.request.Request(
        f"https://nominatim.openstreetmap.org/search?{params}",
        headers={"User-Agent": "arcgisai-mahalle/1.0 (local build script)"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        results = json.load(resp)
    if not results:
        raise RuntimeError("Nominatim sonuç döndürmedi")
    hit = results[0]
    return {
        "type": "Feature",
        "properties": {
            "mahalle": "Kazımkarabekir",
            "name": "Kazımkarabekir",
            "label": QUERY,
            "source": "nominatim",
            "osm_id": hit.get("osm_id"),
            "osm_type": hit.get("osm_type"),
        },
        "geometry": hit["geojson"],
    }


def main() -> None:
    feature = fetch_feature()
    collection = {"type": "FeatureCollection", "features": []}
    if GEOJSON_PATH.exists():
        collection = json.loads(GEOJSON_PATH.read_text(encoding="utf-8"))
    features = [
        f
        for f in collection.get("features", [])
        if (f.get("properties") or {}).get("mahalle") != "Kazımkarabekir"
    ]
    features.append(feature)
    collection["features"] = features
    GEOJSON_PATH.write_text(json.dumps(collection, ensure_ascii=False), encoding="utf-8")
    print(f"Yazıldı: {GEOJSON_PATH} ({len(features)} mahalle)")


if __name__ == "__main__":
    main()
