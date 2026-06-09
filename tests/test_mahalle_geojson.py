import json
from pathlib import Path

from mahalle_manager import get_local_mahalle_feature, resolve_mahalle_name
from poi_manager import MELIKGZI_MAHALLELER


def test_all_mahalleler_present_in_local_geojson():
    path = Path(__file__).resolve().parent.parent / "data" / "melikgazi_mahalleler.geojson"
    collection = json.loads(path.read_text(encoding="utf-8"))
    names = {
        (feature.get("properties") or {}).get("mahalle")
        for feature in collection.get("features", [])
    }
    missing = [name for name in MELIKGZI_MAHALLELER if name not in names]
    assert missing == [], f"Eksik mahalleler: {missing}"


def test_kazimkarabekir_feature_loads():
    assert resolve_mahalle_name("kazim karabekir") == "Kazımkarabekir"
    feature = get_local_mahalle_feature("Kazımkarabekir")
    assert feature is not None
    assert feature["geometry"]["type"] in {"Polygon", "MultiPolygon"}
