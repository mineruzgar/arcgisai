from gis_ops_manager import parse_gis_ops_intent


def test_parse_data_quality_intent():
    assert parse_gis_ops_intent("veri kalitesi kontrol et") == {"op": "data_quality"}


def test_parse_export_intent():
    intent = parse_gis_ops_intent("geojson dışa aktar")
    assert intent == {"op": "export", "where": None}


def test_parse_geometry_area_intent():
    intent = parse_gis_ops_intent("alan hesapla ekle")
    assert intent == {
        "op": "geometry_field",
        "mode": "geometry_area_m2",
        "field": "alan_m2",
    }
