from chat_manager import ChatMessage, ChatSession, SessionPhase
from session_store import (
    deserialize_session,
    parse_session_store_intent,
    serialize_session,
)


def test_parse_session_save_intent():
    assert parse_session_store_intent("oturumu kaydet") == {"op": "save"}


def test_parse_session_list_intent():
    assert parse_session_store_intent("kayıtlı oturumları göster") == {"op": "list"}


def test_parse_session_resume_latest_intent():
    assert parse_session_store_intent("dünkü oturuma devam et") == {"op": "resume_latest"}


def test_serialize_deserialize_roundtrip():
    session = ChatSession(
        id="test-session-001",
        messages=[
            ChatMessage(role="user", content="Hunat eczaneleri"),
            ChatMessage(role="assistant", content='{"type":"message"}'),
        ],
        phase=SessionPhase.CHATTING,
        excel_filename="ornek.xlsx",
        last_layer_item_title="test_katman",
    )
    payload = serialize_session(session)
    restored = deserialize_session(payload)
    assert restored.id == session.id
    assert restored.excel_filename == "ornek.xlsx"
    assert len(restored.messages) == 2
    assert restored.last_layer_item_title == "test_katman"
