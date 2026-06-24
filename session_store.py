"""Oturum kalıcılığı — JSON dosyasında saklama ve devam etme."""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from chat_manager import ChatSession

DATA_DIR = Path(__file__).resolve().parent / "data"
SAVED_SESSIONS_DIR = DATA_DIR / "saved_sessions"


def _session_title(session: "ChatSession") -> str:
    if session.excel_filename:
        return f"Excel: {session.excel_filename}"
    if session.last_layer_item_title:
        return f"Katman: {session.last_layer_item_title}"
    for msg in reversed(session.messages):
        if msg.role == "user" and msg.content.strip():
            return msg.content.strip()[:72]
    return f"Oturum {session.id[:8]}"


def _assistant_transcript_text(content: str) -> str:
    content = content.strip()
    if not content:
        return ""
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        return content
    if not isinstance(data, dict):
        return content

    message = (data.get("message") or "").strip()
    if message:
        return message

    msg_type = data.get("type") or ""
    if msg_type == "search_results":
        count = len(data.get("items") or [])
        return f"{count} sonuç listelendi."
    if msg_type == "question":
        return (data.get("question") or data.get("text") or "Bir seçim gerekiyor.").strip()
    if msg_type == "schema_proposal":
        schema = data.get("schema") or {}
        title = schema.get("title") or schema.get("name")
        return f"Şema önerisi: {title}" if title else "Şema önerisi hazırlandı."
    return "Yanıt verildi."


def session_title(session: "ChatSession") -> str:
    return _session_title(session)


def build_conversation_transcript(session: "ChatSession") -> list[dict[str, str]]:
    """Sohbet arayüzü için kullanıcı/asistan mesaj geçmişi."""
    items: list[dict[str, str]] = []
    for msg in session.messages:
        if msg.role == "user":
            text = msg.content.strip()
            if not text or text.startswith("[Soru:"):
                continue
            items.append({"role": "user", "text": text})
        elif msg.role == "assistant":
            text = _assistant_transcript_text(msg.content)
            if text:
                items.append({"role": "assistant", "text": text})
    return items


def serialize_session(session: "ChatSession") -> dict[str, Any]:
    return {
        "id": session.id,
        "title": _session_title(session),
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "phase": session.phase.value,
        "messages": [{"role": m.role, "content": m.content} for m in session.messages],
        "schema": session.schema,
        "publish_mode": session.publish_mode,
        "excel_filename": session.excel_filename,
        "excel_b64": (
            base64.b64encode(session.excel_bytes).decode("ascii") if session.excel_bytes else None
        ),
        "excel_full_schema": session.excel_full_schema,
        "last_excel_preview": session.last_excel_preview,
        "last_layer_item_id": session.last_layer_item_id,
        "last_layer_item_title": session.last_layer_item_title,
        "last_portal_items": session.last_portal_items,
        "last_datastore_items": session.last_datastore_items,
        "last_context_type": session.last_context_type,
        "active_datastore_name": session.active_datastore_name,
        "append_target_item_id": session.append_target_item_id,
        "pending_append": session.pending_append,
        "append_layer_index": session.append_layer_index,
        "import_lat_column": session.import_lat_column,
        "import_lon_column": session.import_lon_column,
        "import_source_epsg": session.import_source_epsg,
    }


def deserialize_session(data: dict[str, Any]) -> "ChatSession":
    from chat_manager import ChatMessage, ChatSession, SessionPhase

    excel_bytes = None
    if data.get("excel_b64"):
        excel_bytes = base64.b64decode(data["excel_b64"])

    messages = [
        ChatMessage(role=str(m.get("role", "user")), content=str(m.get("content", "")))
        for m in data.get("messages", [])
    ]
    phase_raw = data.get("phase", SessionPhase.CHATTING.value)
    try:
        phase = SessionPhase(phase_raw)
    except ValueError:
        phase = SessionPhase.CHATTING

    return ChatSession(
        id=str(data["id"]),
        messages=messages,
        phase=phase,
        schema=data.get("schema"),
        publish_mode=data.get("publish_mode"),
        excel_bytes=excel_bytes,
        excel_filename=data.get("excel_filename"),
        excel_full_schema=data.get("excel_full_schema"),
        last_excel_preview=data.get("last_excel_preview"),
        last_layer_item_id=data.get("last_layer_item_id"),
        last_layer_item_title=data.get("last_layer_item_title"),
        last_portal_items=list(data.get("last_portal_items") or []),
        last_datastore_items=list(data.get("last_datastore_items") or []),
        last_context_type=data.get("last_context_type"),
        active_datastore_name=data.get("active_datastore_name"),
        append_target_item_id=data.get("append_target_item_id"),
        pending_append=bool(data.get("pending_append")),
        append_layer_index=int(data.get("append_layer_index") or 0),
        import_lat_column=data.get("import_lat_column"),
        import_lon_column=data.get("import_lon_column"),
        import_source_epsg=data.get("import_source_epsg"),
        updated_at=data.get("saved_at") or data.get("updated_at") or datetime.now(timezone.utc).isoformat(),
        created_at=data.get("created_at") or data.get("saved_at") or datetime.now(timezone.utc).isoformat(),
    )


def register_session(session: "ChatSession") -> None:
    """Bellekteki oturum tablosuna kayıt ekler."""
    from chat_manager import _sessions

    _sessions[session.id] = session


def save_session_to_disk(session_id: str) -> dict[str, Any]:
    from chat_manager import get_session

    session = get_session(session_id)
    payload = serialize_session(session)
    SAVED_SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    path = SAVED_SESSIONS_DIR / f"{session.id}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "session_id": session.id,
        "title": payload["title"],
        "saved_at": payload["saved_at"],
        "path": str(path),
    }


def list_saved_sessions() -> list[dict[str, Any]]:
    if not SAVED_SESSIONS_DIR.exists():
        return []

    items: list[dict[str, Any]] = []
    for path in sorted(
        SAVED_SESSIONS_DIR.glob("*.json"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    ):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        items.append(
            {
                "session_id": data.get("id"),
                "title": data.get("title"),
                "saved_at": data.get("saved_at"),
                "phase": data.get("phase"),
                "message_count": len(data.get("messages", [])),
                "excel_filename": data.get("excel_filename"),
                "last_layer_item_title": data.get("last_layer_item_title"),
            }
        )
    return items


def restore_session_from_disk(session_id: str) -> "ChatSession":
    path = SAVED_SESSIONS_DIR / f"{session_id}.json"
    if not path.exists():
        raise ValueError(f"Kayıtlı oturum bulunamadı: {session_id}")
    data = json.loads(path.read_text(encoding="utf-8"))
    session = deserialize_session(data)
    register_session(session)
    return session


def restore_latest_session() -> "ChatSession":
    saved = list_saved_sessions()
    if not saved:
        raise ValueError("Kayıtlı oturum yok")
    session_id = saved[0].get("session_id")
    if not session_id:
        raise ValueError("Kayıtlı oturum kaydı geçersiz")
    return restore_session_from_disk(str(session_id))


def session_resume_payload(session: "ChatSession") -> dict[str, Any]:
    user_messages = [m.content for m in session.messages if m.role == "user"][-8:]
    return {
        "session_id": session.id,
        "phase": session.phase.value,
        "title": _session_title(session),
        "message_count": len(session.messages),
        "excel_filename": session.excel_filename,
        "last_layer_item_title": session.last_layer_item_title,
        "recent_user_messages": user_messages,
        "transcript": build_conversation_transcript(session),
        "resumed": True,
    }


def parse_session_store_intent(text: str) -> Optional[dict[str, Any]]:
    """Oturum kaydetme / listeleme / devam etme niyetini ayrıştırır."""
    norm = (
        text.lower()
        .replace("ı", "i")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ş", "s")
        .replace("ç", "c")
    )

    if any(
        phrase in norm
        for phrase in (
            "oturumu kaydet",
            "oturum kaydet",
            "oturumu sakla",
            "oturumu diske kaydet",
            "session kaydet",
        )
    ):
        return {"op": "save"}

    if any(
        phrase in norm
        for phrase in (
            "kayitli oturum",
            "kayıtlı oturum",
            "oturumlari goster",
            "oturumları göster",
            "oturum listesi",
            "kayitli oturumlari",
            "kayıtlı oturumları",
        )
    ):
        return {"op": "list"}

    if any(
        phrase in norm
        for phrase in (
            "oturuma devam",
            "son oturum",
            "dunku oturum",
            "dünkü oturum",
            "kaldigim yerden",
            "kaldığım yerden",
            "onceki oturum",
            "önceki oturum",
        )
    ):
        return {"op": "resume_latest"}

    uuid_match = re.search(
        r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
        text,
        flags=re.IGNORECASE,
    )
    if uuid_match and any(word in norm for word in ("devam", "yukle", "yükle", "ac", "aç")):
        return {"op": "resume_id", "session_id": uuid_match.group(1)}

    return None
