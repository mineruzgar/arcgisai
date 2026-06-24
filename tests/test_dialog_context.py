"""Diyalog bağlamı ayrıştırma testleri."""

from dialog_context_manager import (
    filter_picker_items,
    is_explicit_datastore_list_pick,
    parse_active_datastore_reference,
    parse_context_pick_intent,
    parse_datastore_detail_intent,
    parse_datastore_list_intent,
    parse_datastore_published_layers_intent,
    parse_layer_design_intent,
    parse_picker_command,
    resolve_indexed_item,
)


def test_parse_datastore_list_intent():
    assert parse_datastore_list_intent("datastore'ları getir")
    assert parse_datastore_list_intent("kayıtlı veritabanlarını listele")
    assert not parse_datastore_list_intent("portaldaki katmanları getir")
    assert not parse_datastore_published_layers_intent("datastore'ları getir")


def test_parse_datastore_published_layers_intent():
    assert parse_datastore_published_layers_intent("hangi katmanlar bu datastore ile yayınlandı")
    assert parse_datastore_published_layers_intent(
        "vanegitim datastore'u ile yayınlanan servisler neler"
    )
    assert not parse_datastore_published_layers_intent("datastore'ları getir")
    assert not parse_datastore_published_layers_intent("portaldaki katmanları getir")


def test_parse_datastore_detail_intent():
    assert parse_datastore_detail_intent("aktif datastore un db bağlantı detayları var mı")
    assert parse_datastore_detail_intent("seçili datastore bağlantı bilgilerini göster")
    assert not parse_datastore_detail_intent("datastore'ları getir")
    assert not parse_datastore_detail_intent("portaldaki katmanları getir")


def test_parse_context_pick_index_for_layer():
    intent = parse_context_pick_intent("2. katmanı seç")
    assert intent is not None
    assert intent["index"] == 2
    assert intent["context"] in ("portal_layer", "auto")


def test_parse_context_pick_datastore_use():
    intent = parse_context_pick_intent("test datastore'u kullan")
    assert intent is not None
    assert intent["context"] == "datastore"
    assert intent["action"] == "use"


def test_layer_design_not_treated_as_datastore_pick():
    message = (
        "aktif datastore kullanarak bir nokta katmanı tasarlamanı istiyorum "
        "ağaçları veri olarak saklayacağım"
    )
    assert parse_layer_design_intent(message)
    assert parse_context_pick_intent(message) is None


def test_kullanarak_does_not_trigger_datastore_use_action():
    intent = parse_context_pick_intent("aktif datastore kullanarak nokta katmani")
    assert intent is None


def test_resolve_indexed_item_by_index():
    items = [
        {"index": 1, "title": "A", "id": "1"},
        {"index": 2, "title": "B", "id": "2"},
    ]
    picked = resolve_indexed_item(items, index=2)
    assert picked["id"] == "2"


def test_resolve_indexed_item_by_name():
    items = [
        {"index": 1, "name": "test_ds_abc", "display_name": "test"},
        {"index": 2, "name": "tbb_ds_xyz", "display_name": "tbb"},
    ]
    picked = resolve_indexed_item(items, name_query="test")
    assert picked["name"] == "test_ds_abc"


def test_parse_picker_command_layer():
    cmd = parse_picker_command("l:2")
    assert cmd is not None
    assert cmd["kind"] == "layer"
    assert cmd["query"] == "2"


def test_parse_picker_command_datastore():
    cmd = parse_picker_command("d:test")
    assert cmd is not None
    assert cmd["kind"] == "datastore"
    assert cmd["query"] == "test"


def test_active_datastore_reference_not_list_pick():
    message = "aktif datastore ile agac noktalari katmani tasarla"
    assert parse_active_datastore_reference(message)
    assert parse_context_pick_intent(message) is None


def test_explicit_datastore_list_pick_still_works():
    intent = parse_context_pick_intent("2. datastore'u kullan")
    assert intent is not None
    assert intent["index"] == 2
    assert is_explicit_datastore_list_pick(intent)


def test_extract_context_name_reference():
    from dialog_context_manager import extract_context_name_reference

    assert extract_context_name_reference("@hunat_binalari_osm verileri göster") == "hunat_binalari_osm"
    assert (
        extract_context_name_reference("«hunat_binalari_osm» katmanı verileri göster")
        == "hunat_binalari_osm"
    )


def test_parse_context_pick_from_mention_show_data():
    intent = parse_context_pick_intent("@hunat_binalari_osm verileri göster")
    assert intent is not None
    assert intent["action"] == "query"
    assert intent["name_query"] == "hunat_binalari_osm"


def test_expand_mentions_in_message():
    from dialog_context_manager import expand_mentions_in_message

    active_ds = {"name": "vanegitim_ds_abc", "display_name": "vanegitim"}
    text = expand_mentions_in_message(
        "@vanegitim ile katman tasarla",
        active_datastore=active_ds,
        active_layer=None,
        datastore_items=[active_ds],
        layer_items=[],
    )
    assert "vanegitim datastore'u" in text
    assert "@vanegitim" not in text


def test_resolve_mention_token_prefers_active():
    from dialog_context_manager import resolve_mention_token

    active_ds = {"name": "vanegitim_ds_abc", "display_name": "vanegitim"}
    resolved = resolve_mention_token(
        "vanegitim",
        active_datastore=active_ds,
        active_layer=None,
        datastore_items=[],
        layer_items=[],
    )
    assert resolved is not None
    assert resolved[0] == "datastore"


def test_filter_picker_items_by_query():
    items = [
        {"index": 1, "title": "hunat_binalari", "id": "a"},
        {"index": 2, "title": "eczaneler", "id": "b"},
    ]
    filtered = filter_picker_items(items, "hunat", search_keys=("title", "id"))
    assert len(filtered) == 1
    assert filtered[0]["id"] == "a"
