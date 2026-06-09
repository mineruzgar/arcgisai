from commands_manager import find_saved_command, list_saved_commands, parse_saved_commands_intent


def test_list_saved_commands_has_defaults():
    commands = list_saved_commands()
    assert len(commands) >= 3
    assert any("Hunat" in cmd["text"] for cmd in commands)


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
