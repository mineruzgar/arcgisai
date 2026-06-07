"""FastAPI backend — Electron masaüstü uygulaması için REST API."""

import json
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from chat_manager import (
    SessionPhase,
    answer_question,
    confirm_schema,
    create_session,
    get_session,
    send_message,
)
from db_manager import DatabaseError, create_table_from_schema, test_connection
from gis_manager import publish_feature_layer, publish_from_database
from llm_manager import SchemaValidationError

app = FastAPI(title="ArcGIS AI API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class MessageRequest(BaseModel):
    text: str = Field(..., min_length=1)


class AnswerRequest(BaseModel):
    question_id: str
    selected_ids: list[str] = Field(..., min_length=1)


class ConfirmRequest(BaseModel):
    action: str = Field(..., pattern="^(approve|revise|cancel)$")
    publish_mode: Optional[str] = None
    revision_note: Optional[str] = None


class PublishRequest(BaseModel):
    publish_mode: str = Field(..., pattern="^(arcgis|postgis)$")


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/sessions")
def new_session():
    session = create_session()
    return {
        "session_id": session.id,
        "phase": session.phase.value,
        "message": "Merhaba! ArcGIS Feature Layer tasarlamak için ihtiyacınızı anlatın.",
    }


@app.get("/api/sessions/{session_id}")
def session_info(session_id: str):
    try:
        session = get_session(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return {
        "session_id": session.id,
        "phase": session.phase.value,
        "schema": session.schema,
        "publish_mode": session.publish_mode,
        "message_count": len(session.messages),
    }


@app.post("/api/sessions/{session_id}/message")
def post_message(session_id: str, body: MessageRequest):
    try:
        return send_message(session_id, body.text)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SchemaValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/answer")
def post_answer(session_id: str, body: AnswerRequest):
    try:
        return answer_question(session_id, body.question_id, body.selected_ids)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/confirm")
def post_confirm(session_id: str, body: ConfirmRequest):
    try:
        if body.action == "approve":
            if body.publish_mode in ("arcgis", "postgis"):
                return confirm_schema(session_id, "approve", publish_mode=body.publish_mode)
            selected = body.revision_note or ""
            if selected in ("arcgis", "postgis"):
                return confirm_schema(session_id, "approve", publish_mode=selected)
            raise HTTPException(status_code=400, detail="approve için publish_mode gerekli")

        if body.action == "revise":
            return confirm_schema(session_id, "revise", revision_note=body.revision_note)

        return confirm_schema(session_id, "cancel")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/publish")
def post_publish(session_id: str, body: PublishRequest):
    try:
        session = get_session(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if session.phase != SessionPhase.PUBLISHING or not session.schema:
        raise HTTPException(status_code=400, detail="Oturum yayınlamaya hazır değil.")

    schema = session.schema
    try:
        if body.publish_mode == "postgis":
            db_info = test_connection()
            create_table_from_schema(schema)
            service_url = publish_from_database(schema)
            session.phase = SessionPhase.DONE
            return {
                "success": True,
                "service_url": service_url,
                "publish_mode": "postgis",
                "postgis_version": db_info["postgis_version"],
                "phase": session.phase.value,
            }

        service_url = publish_feature_layer(schema)
        session.phase = SessionPhase.DONE
        return {
            "success": True,
            "service_url": service_url,
            "publish_mode": "arcgis",
            "phase": session.phase.value,
        }
    except DatabaseError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


def run(host: str = "127.0.0.1", port: int = 8765):
    import uvicorn

    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    run()
