"""Çok turlu sohbet ve çoktan seçmeli onay mekanizması."""

import json
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from openai import OpenAI

from config import get_deepseek_config
from llm_manager import SchemaValidationError, _validate_schema

CHAT_SYSTEM_PROMPT = """Sen bir CBS (Coğrafi Bilgi Sistemleri) asistanısın.
Kullanıcıyla doğal dilde konuşarak ArcGIS Feature Layer şemasını netleştirirsin.

Yanıtın YALNIZCA geçerli bir JSON nesnesi olmalıdır.

YANIT TİPLERİ (type alanı):

1. "question" — Eksik bilgi varsa çoktan seçmeli soru sor:
{
  "type": "question",
  "message": "Kullanıcıya gösterilecek açıklama metni",
  "question": {
    "id": "benzersiz_soru_id",
    "text": "Soru metni",
    "options": [
      {"id": "opt1", "label": "Seçenek 1"},
      {"id": "opt2", "label": "Seçenek 2"}
    ],
    "allow_multiple": false
  }
}

2. "schema_proposal" — Yeterli bilgi toplandığında şema öner:
{
  "type": "schema_proposal",
  "message": "Şema özeti açıklaması",
  "schema": {
    "service_name": "snake_case_ingilizce",
    "geometry_type": "esriGeometryPoint|Polyline|Polygon",
    "fields": [{"name": "...", "type": "esriFieldType...", "alias": "..."}]
  }
}

3. "message" — Bilgi ver veya kullanıcıyı yönlendir:
{
  "type": "message",
  "message": "Metin içeriği"
}

KURALLAR:
- geometry_type: esriGeometryPoint, esriGeometryPolyline, esriGeometryPolygon
- field types: esriFieldTypeString, esriFieldTypeInteger, esriFieldTypeDouble, esriFieldTypeDate
- Alan name: Türkçe karakter ve boşluk YOK, snake_case
- Alan alias: Türkçe okunabilir isim
- OBJECTID EKLEME
- Belirsizlik varsa "question" tipi kullan, en az 2 seçenek sun
- Geometri tipi, alan listesi ve servis adı netleşince "schema_proposal" döndür
- Kullanıcı şemayı onaylamak istediğinde veya düzeltme istediğinde buna göre yanıt ver
"""


class SessionPhase(str, Enum):
    CHATTING = "chatting"
    SCHEMA_REVIEW = "schema_review"
    PUBLISHING = "publishing"
    DONE = "done"


@dataclass
class ChatMessage:
    role: str
    content: str


@dataclass
class ChatSession:
    id: str
    messages: list[ChatMessage] = field(default_factory=list)
    phase: SessionPhase = SessionPhase.CHATTING
    schema: Optional[dict[str, Any]] = None
    publish_mode: Optional[str] = None


_sessions: dict[str, ChatSession] = {}


def create_session() -> ChatSession:
    session = ChatSession(id=str(uuid.uuid4()))
    _sessions[session.id] = session
    return session


def get_session(session_id: str) -> ChatSession:
    session = _sessions.get(session_id)
    if not session:
        raise ValueError(f"Oturum bulunamadı: {session_id}")
    return session


def _call_llm(messages: list[dict[str, str]]) -> dict[str, Any]:
    config = get_deepseek_config()
    client = OpenAI(api_key=config.api_key, base_url=config.base_url)

    response = client.chat.completions.create(
        model="deepseek-chat",
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": CHAT_SYSTEM_PROMPT}, *messages],
        temperature=0.3,
    )

    content = response.choices[0].message.content
    if not content:
        raise RuntimeError("DeepSeek API boş yanıt döndürdü.")

    return json.loads(content)


def _session_to_api_messages(session: ChatSession) -> list[dict[str, str]]:
    return [{"role": m.role, "content": m.content} for m in session.messages]


def send_message(session_id: str, user_text: str) -> dict[str, Any]:
    """Kullanıcı mesajını işler ve asistan yanıtını döner."""
    session = get_session(session_id)
    session.messages.append(ChatMessage(role="user", content=user_text))

    llm_response = _call_llm(_session_to_api_messages(session))
    response_type = llm_response.get("type", "message")

    if response_type == "schema_proposal":
        schema = llm_response.get("schema")
        if schema:
            try:
                validated = _validate_schema(schema)
                session.schema = validated
                session.phase = SessionPhase.SCHEMA_REVIEW
                llm_response["schema"] = validated
            except SchemaValidationError as exc:
                llm_response = {
                    "type": "message",
                    "message": f"Şema doğrulama hatası: {exc}. Lütfen düzeltme yapın.",
                }

    assistant_content = json.dumps(llm_response, ensure_ascii=False)
    session.messages.append(ChatMessage(role="assistant", content=assistant_content))

    return _format_response(session, llm_response)


def answer_question(session_id: str, question_id: str, selected_ids: list[str]) -> dict[str, Any]:
    """Çoktan seçmeli soruya cevap verir."""
    session = get_session(session_id)

    labels = ", ".join(selected_ids)
    answer_text = f"[Soru: {question_id}] Seçilen: {labels}"
    return send_message(session_id, answer_text)


def confirm_schema(
    session_id: str,
    action: str,
    publish_mode: Optional[str] = None,
    revision_note: Optional[str] = None,
) -> dict[str, Any]:
    """
    Şema onay adımı.
    action: 'approve' | 'revise' | 'cancel'
    publish_mode: 'arcgis' | 'postgis' (approve için)
    """
    session = get_session(session_id)

    if action == "cancel":
        session.phase = SessionPhase.DONE
        return {
            "type": "cancelled",
            "message": "İşlem iptal edildi.",
            "phase": session.phase.value,
        }

    if action == "revise":
        note = revision_note or "Şemayı düzeltmek istiyorum."
        session.phase = SessionPhase.CHATTING
        session.schema = None
        return send_message(session_id, note)

    if action == "approve":
        if not session.schema:
            raise ValueError("Onaylanacak şema bulunamadı.")
        if publish_mode not in ("arcgis", "postgis"):
            raise ValueError("Geçersiz yayın modu. 'arcgis' veya 'postgis' olmalı.")

        session.publish_mode = publish_mode
        session.phase = SessionPhase.PUBLISHING
        return {
            "type": "ready_to_publish",
            "message": "Şema onaylandı, yayınlanmaya hazır.",
            "schema": session.schema,
            "publish_mode": publish_mode,
            "phase": session.phase.value,
        }

    raise ValueError(f"Geçersiz action: {action}")


def get_confirmation_options() -> dict[str, Any]:
    """Şema onay ekranı için sabit çoktan seçmeli seçenekler."""
    return {
        "type": "confirmation",
        "message": "Şema hazır. Ne yapmak istersiniz?",
        "question": {
            "id": "publish_action",
            "text": "Yayınlama seçeneğini belirleyin",
            "options": [
                {"id": "arcgis", "label": "Sadece ArcGIS'e yayınla"},
                {"id": "postgis", "label": "PostGIS tablosu oluştur + ArcGIS'e yayınla"},
                {"id": "revise", "label": "Şemayı düzelt"},
                {"id": "cancel", "label": "İptal et"},
            ],
            "allow_multiple": False,
        },
    }


def _format_response(session: ChatSession, llm_response: dict[str, Any]) -> dict[str, Any]:
    result = {
        **llm_response,
        "session_id": session.id,
        "phase": session.phase.value,
    }

    if session.phase == SessionPhase.SCHEMA_REVIEW and session.schema:
        result["confirmation"] = get_confirmation_options()

    return result
