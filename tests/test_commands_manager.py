from commands_manager import (
    SHAPEFILE_UPLOAD_ACTION,
    build_shapefile_upload_response,
    find_saved_command,
    list_saved_commands,
    parse_saved_commands_intent,
    parse_shapefile_import_intent,
)


def test_list_saved_commands_has_defaults():
    commands = list_saved_commands()
    assert len(commands) >= 3
    assert any("Hunat" in cmd["text"] for cmd in commands)


def test_list_saved_commands_includes_shapefile_action():
    commands = list_saved_commands()
    shape_cmd = next((cmd for cmd in commands if cmd["id"] == "shapefile_ekle"), None)
    assert shape_cmd is not None
    assert shape_cmd["action"] == SHAPEFILE_UPLOAD_ACTION


def test_parse_shapefile_import_intent():
    assert parse_shapefile_import_intent("shapefile ekle")
    assert parse_shapefile_import_intent("SHP yükle lütfen")
    assert not parse_shapefile_import_intent("hunat eczaneleri")


def test_build_shapefile_upload_response():
    payload = build_shapefile_upload_response()
    assert payload["type"] == "file_upload_requested"
    assert payload["import_kind"] == "shapefile"
    assert ".zip" in payload["accept"]
    assert ".rar" in payload["accept"]


def test_parse_saved_commands_list_intent():
    intent = parse_saved_commands_intent("kayıtlı komutları göster")
    assert intent == {"op": "list"}


def test_parse_saved_commands_run_intent():
    intent = parse_saved_commands_intent("komut çalıştır hunat eczane")
    assert intent == {"op": "run", "query": "hunat eczane"}


def test_find_saved_command_by_label():
    cmd = find_saved_command("hunat eczane")
    assert cmd is not None
    assert "Hunat" in cmd["label"]


def test_find_saved_command_shapefile():
    cmd = find_saved_command("shapefile")
    assert cmd is not None
    assert cmd.get("action") == SHAPEFILE_UPLOAD_ACTION
