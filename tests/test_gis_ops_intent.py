from gis_ops_manager import (
    parse_gis_ops_intent,
    parse_portal_list_intent,
    parse_thematic_apply_intent,
    parse_thematic_map_intent,
    parse_thematic_where_clause,
)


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


def test_parse_thematic_map_intent():
    intent = parse_thematic_map_intent(
        "@hunat_binalari_osm bina_tipi kolonuna göre tematik yapıp haritayı açmanı istiyorum"
    )
    assert intent is not None
    assert intent["op"] == "thematic_map"
    assert intent["field"] == "bina_tipi"


def test_parse_thematic_apply_intent():
    intent = parse_thematic_apply_intent(
        "@hunat_binalari_osm bina_tipi kolonuna göre tematik renderer'ı portalda uygula"
    )
    assert intent is not None
    assert intent["op"] == "thematic_apply"
    assert intent["field"] == "bina_tipi"


def test_parse_thematic_where_clause():
    assert parse_thematic_where_clause("koşul bina_tipi = 'okul' ile tematik harita") == "bina_tipi = 'okul'"
    intent = parse_thematic_map_intent(
        "@hunat bina_tipi kolonuna göre tematik harita koşul alan_m2 > 100"
    )
    assert intent and intent.get("where")


def test_should_use_gradient_numeric():
    import pandas as pd
    from gis_ops_manager import _should_use_gradient

    series = pd.Series(list(range(20)))
    assert _should_use_gradient(series) is True
    assert _should_use_gradient(pd.Series(["a", "b", "c"])) is False


def test_parse_thematic_apply_via_gis_ops():
    intent = parse_gis_ops_intent(
        "@hunat_binalari_osm bina_tipi kolonuna göre tematik renderer'ı portalda uygula"
    )
    assert intent is not None
    assert intent["op"] == "thematic_apply"
    assert intent["field"] == "bina_tipi"


def test_parse_portal_layer_list_intent():
    intent = parse_portal_list_intent("portaldaki katmanları getir")
    assert intent is not None
    assert intent["query"] == "*"
    assert intent["item_type"] == "Feature Layer"
    assert intent["mine"] is True


def test_parse_portal_layer_list_does_not_match_specific_search():
    assert parse_portal_list_intent("hunat yollarını portalda ara") is None
