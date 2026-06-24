"""POI / harita noktası niyet ayrıştırma testleri."""

from dialog_context_manager import parse_layer_design_intent
from poi_manager import parse_map_point_intent, parse_poi_intent


def test_layer_design_not_map_point_intent():
    message = (
        "Aktif datastore ile ağaç noktaları katmanı tasarla: "
        "tür, yükseklik_m, cap_cm alanları olsun"
    )
    assert parse_layer_design_intent(message)
    assert parse_map_point_intent(message) is None
    assert parse_poi_intent(message) is None


def test_aktif_does_not_trigger_map_point_at_action():
    message = "aktif datastore kullanarak nokta katmani tasarla"
    assert parse_map_point_intent(message) is None
