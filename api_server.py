"""FastAPI backend — Electron masaüstü uygulaması için REST API."""

import json
from typing import Any, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field, model_validator

from chat_manager import (
    answer_question,
    apply_session_context_defaults,
    confirm_schema,
    create_session,
    get_session,
    list_active_sessions,
    confirm_append_with_mapping,
    confirm_excel_columns,
    confirm_excel_coordinates,
    process_excel_upload,
    publish_session_schema,
    get_picker_options,
    remember_datastore_items_context,
    remember_portal_items_context,
    send_message,
    session_dialog_context_payload,
)
from commands_manager import list_saved_commands
from session_store import (
    build_conversation_transcript,
    list_saved_sessions,
    restore_latest_session,
    restore_session_from_disk,
    save_session_to_disk,
    session_resume_payload,
    session_title,
)
from excel_manager import ExcelImportError
from report_manager import ReportError, build_preview_report_pdf
from mahalle_manager import build_all_mahalle_reference_layer, build_local_geojson_file, list_local_mahalle_names
from db_manager import DatabaseError
from filter_manager import preview_min_length_filter, publish_min_length_filter
from gis_ops_manager import (
    GisOpsError,
    apply_layer_thematic_renderer,
    export_layer_geojson,
    get_field_breakdown,
    get_layer_operational_summary,
    list_gis_capabilities,
    run_data_quality_check,
)
from spatial_manager import SpatialError, execute_spatial_analysis, execute_spatial_map, list_spatial_capabilities
from gis_manager import (
    GISError,
    POPULATE_MODES,
    PORTAL_ITEM_TYPES,
    add_feature_layer_samples,
    get_portal_item_detail,
    publish_geodataframe_layer,
    query_feature_layer,
    search_portal_items,
    update_layer_field,
)
from config import get_registered_publish_config
from registered_publish_manager import (
    RegisteredPublishError,
    get_registered_publish_config_payload,
    get_registered_publish_status,
    list_server_datastores,
    update_registered_datastore,
)
from llm_manager import SchemaValidationError
from poi_manager import (
    POIError,
    buildings_to_geodataframe,
    fetch_osm_buildings,
    fetch_osm_pois,
    fetch_osm_roads,
    fetch_pois,
    list_osm_datasets,
    list_poi_categories,
    normalize_osm_dataset,
    pois_to_layer_features,
    roads_to_geodataframe,
    sanitize_service_name,
)
from speech_manager import SpeechError, speech_engine_status, synthesize_speech, transcribe_audio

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
    publish_mode: str = Field(..., pattern="^(arcgis|postgis|registered_db)$")


class RegisteredConfigUpdateRequest(BaseModel):
    datastore_name: str = Field(..., min_length=1)
    enable_mode: bool = True


class SessionDatastoreContextRequest(BaseModel):
    datastores: list[dict[str, Any]] = Field(default_factory=list)


class SessionLayerContextRequest(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)


class SessionContextDefaultsRequest(BaseModel):
    datastore_name: Optional[str] = None
    layer_id: Optional[str] = None
    layer_title: Optional[str] = None


class AppendConfirmRequest(BaseModel):
    item_id: str = Field(..., min_length=1)
    field_mapping: dict[str, str] = Field(default_factory=dict)
    layer_index: int = Field(default=0, ge=0)


class ExcelCoordinateRequest(BaseModel):
    lat_column: str = Field(..., min_length=1)
    lon_column: str = Field(..., min_length=1)
    source_epsg: Optional[int] = None


class ExcelColumnMappingItem(BaseModel):
    source: str = Field(..., min_length=1)
    field_name: str = Field(..., min_length=1)
    alias: str = ""
    include: bool = True
    role: str = "attribute"


class ExcelColumnRequest(BaseModel):
    columns: list[ExcelColumnMappingItem] = Field(..., min_length=1)
    label_column: Optional[str] = None
    lat_column: Optional[str] = None
    lon_column: Optional[str] = None
    source_epsg: Optional[int] = None


class ReportPreviewRequest(BaseModel):
    title: str = Field(..., min_length=1)
    subtitle: Optional[str] = None
    analysis_label: Optional[str] = None
    columns: list[str] = Field(default_factory=list)
    rows: list[dict] = Field(default_factory=list)
    stats: Optional[dict] = None
    map_note: Optional[str] = None
    map_preview: Optional[dict[str, Any]] = None


class LayerQueryRequest(BaseModel):
    where: str = "1=1"
    layer: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=100)
    count_only: bool = False


class ThematicRendererRequest(BaseModel):
    field: str = Field(..., min_length=1)
    layer: int = Field(default=0, ge=0)
    where: str = "1=1"


class LayerSeedRequest(BaseModel):
    count: int = Field(default=5, ge=1, le=50)
    layer: int = Field(default=0, ge=0)
    features: Optional[list[dict]] = None


class LayerFieldPopulateRequest(BaseModel):
    mode: str = Field(default="streetview_url")
    source_field: Optional[str] = None
    value: Optional[str] = None


class LayerFieldUpdateRequest(BaseModel):
    field: dict
    populate: Optional[LayerFieldPopulateRequest] = None
    layer: int = Field(default=0, ge=0)
    where: str = "1=1"
    limit: int = Field(default=1000, ge=1, le=5000)
    add_field: bool = True


class PoiFetchRequest(BaseModel):
    place: str = Field(..., min_length=2)
    category: str = Field(default="eczane")


class PoiImportRequest(BaseModel):
    place: str = Field(..., min_length=2)
    category: str = Field(default="eczane")
    layer: int = Field(default=0, ge=0)
    source: str = Field(default="osm")


class OsmLayerRequest(BaseModel):
    place: str = Field(..., min_length=2)
    dataset: str = Field(default="roads")
    layer_title: Optional[str] = None
    source: str = Field(default="osm")


class FilterPreviewRequest(BaseModel):
    filter_type: str = Field(default="min_length", pattern="^min_length$")
    min_length_m: float = Field(default=30, gt=0)
    layer: int = Field(default=0, ge=0)
    preview_limit: int = Field(default=25, ge=1, le=50)


class FilterPublishRequest(BaseModel):
    filter_type: str = Field(default="min_length", pattern="^min_length$")
    min_length_m: float = Field(default=30, gt=0)
    layer: int = Field(default=0, ge=0)
    layer_title: Optional[str] = None


class TtsRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=600)


class SpatialAnalysisRequest(BaseModel):
    reference: Optional[dict] = None
    reference_steps: Optional[list[dict]] = None
    target_filters: Optional[list[dict]] = None
    relation: str = Field(default="all")
    nearest_count: int = Field(default=10, ge=1, le=100)
    layer: int = Field(default=0, ge=0)
    preview_limit: int = Field(default=25, ge=1, le=50)
    min_length_m: Optional[float] = Field(default=None, gt=0)
    map_limit: int = Field(default=500, ge=1, le=2000)

    @model_validator(mode="before")
    @classmethod
    def drop_null_fields(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        return {key: value for key, value in data.items() if value is not None}


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/speech/status")
def speech_status():
    return speech_engine_status()


@app.post("/api/speech/transcribe")
async def speech_transcribe(audio: UploadFile = File(...), live: bool = False):
    try:
        data = await audio.read()
        filename = audio.filename or "speech.webm"
        return transcribe_audio(data, filename=filename, live=live)
    except SpeechError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/speech/synthesize")
def speech_synthesize(body: TtsRequest):
    try:
        audio, engine = synthesize_speech(body.text)
        return Response(
            content=audio,
            media_type="audio/mpeg",
            headers={"X-TTS-Engine": engine},
        )
    except SpeechError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sessions")
def new_session():
    session = create_session()
    return {
        "session_id": session.id,
        "phase": session.phase.value,
        "title": session_title(session),
        "updated_at": session.updated_at,
        "message": (
            "Merhaba. Ben coğrafi veri asistanınız, "
            "Size nasıl yardımcı olabilirim?"
        ),
    }


@app.get("/api/sessions")
def list_sessions():
    active = {item["session_id"]: item for item in list_active_sessions()}
    for item in list_saved_sessions():
        session_id = item.get("session_id")
        if not session_id or session_id in active:
            continue
        active[session_id] = {
            "session_id": session_id,
            "title": item.get("title"),
            "phase": item.get("phase"),
            "message_count": item.get("message_count", 0),
            "updated_at": item.get("saved_at"),
            "created_at": item.get("saved_at"),
            "persisted": True,
        }
    sessions = sorted(
        active.values(),
        key=lambda item: item.get("updated_at") or "",
        reverse=True,
    )
    return {"sessions": sessions}


@app.get("/api/sessions/saved")
def saved_sessions():
    return {"sessions": list_saved_sessions()}


@app.post("/api/sessions/{session_id}/persist")
def persist_session(session_id: str):
    try:
        return save_session_to_disk(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/sessions/resume/latest")
def resume_latest_saved_session():
    try:
        session = restore_latest_session()
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    payload = session_resume_payload(session)
    payload["dialog_context"] = session_dialog_context_payload(session)
    return payload


@app.post("/api/sessions/resume/{session_id}")
def resume_saved_session(session_id: str):
    try:
        session = restore_session_from_disk(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    payload = session_resume_payload(session)
    payload["dialog_context"] = session_dialog_context_payload(session)
    return payload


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
        "title": session_title(session),
        "transcript": build_conversation_transcript(session),
        "dialog_context": session_dialog_context_payload(session),
    }


@app.get("/api/portal/item-types")
def portal_item_types():
    return {"types": PORTAL_ITEM_TYPES}


@app.get("/api/portal/search")
def portal_search(
    q: str = "*",
    item_type: Optional[str] = None,
    max_items: int = 20,
    mine: bool = False,
):
    try:
        items = search_portal_items(
            query=q,
            item_type=item_type,
            max_items=max_items,
            owner_only=mine,
        )
        return {
            "query": q,
            "item_type": item_type,
            "mine": mine,
            "count": len(items),
            "items": items,
        }
    except GISError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/portal/items/{item_id}")
def portal_item_detail(item_id: str, layer: Optional[int] = None):
    try:
        return get_portal_item_detail(item_id, layer_index=layer)
    except GISError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/portal/items/{item_id}/query")
def portal_layer_query(item_id: str, body: LayerQueryRequest):
    try:
        return query_feature_layer(
            item_id=item_id,
            where=body.where,
            layer_index=body.layer,
            limit=body.limit,
            count_only=body.count_only,
        )
    except GISError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/portal/items/{item_id}/samples")
def portal_layer_seed(item_id: str, body: LayerSeedRequest):
    try:
        return add_feature_layer_samples(
            item_id=item_id,
            features=body.features,
            count=body.count,
            layer_index=body.layer,
        )
    except GISError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/portal/field-modes")
def portal_field_modes():
    return {"modes": POPULATE_MODES}


@app.post("/api/portal/items/{item_id}/fields")
def portal_layer_field_update(item_id: str, body: LayerFieldUpdateRequest):
    populate = body.populate.model_dump() if body.populate else None
    try:
        return update_layer_field(
            item_id=item_id,
            field=body.field,
            populate=populate,
            layer_index=body.layer,
            where=body.where,
            limit=body.limit,
            add_field=body.add_field,
        )
    except GISError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/mahalleler")
def get_mahalleler():
    return {
        "local_count": len(list_local_mahalle_names()),
        "mahalleler": list_local_mahalle_names(),
        "geojson_path": "data/melikgazi_mahalleler.geojson",
    }


@app.get("/api/mahalleler/reference-layer")
def get_mahalle_reference_layer():
    layer = build_all_mahalle_reference_layer()
    return {
        "layer": layer,
        "mahalleler": list_local_mahalle_names(),
        "feature_count": len(layer.get("geojson", {}).get("features") or []),
    }


@app.post("/api/mahalleler/build")
def post_build_mahalleler(only_missing: bool = True):
    try:
        return build_local_geojson_file(only_missing=only_missing)
    except POIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/poi/categories")
def poi_categories():
    return {"categories": list_poi_categories(), "datasets": list_osm_datasets()}


@app.post("/api/poi/fetch")
def poi_fetch(body: PoiFetchRequest):
    try:
        pois = fetch_pois(place=body.place, category=body.category, source=body.source)
        return {
            "place": body.place,
            "category": body.category,
            "count": len(pois),
            "pois": [
                {
                    "name": poi.name,
                    "latitude": poi.latitude,
                    "longitude": poi.longitude,
                    "address": poi.address,
                    "osm_id": poi.osm_id,
                }
                for poi in pois
            ],
        }
    except POIError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/portal/items/{item_id}/poi-import")
def portal_poi_import(item_id: str, body: PoiImportRequest):
    if body.source.lower() != "osm":
        raise HTTPException(status_code=400, detail="Şimdilik yalnızca source=osm destekleniyor.")

    try:
        pois = fetch_pois(place=body.place, category=body.category, source=body.source)
        if not pois:
            raise POIError(f"{body.place} bölgesinde POI bulunamadı.")

        features = pois_to_layer_features(pois)
        result = add_feature_layer_samples(
            item_id=item_id,
            features=features,
            count=len(features),
            layer_index=body.layer,
        )
        return {
            **result,
            "place": body.place,
            "category": body.category,
            "source": body.source,
            "found_count": len(pois),
        }
    except POIError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GISError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/osm/layers")
def create_osm_layer(body: OsmLayerRequest):
    if body.source.lower() != "osm":
        raise HTTPException(status_code=400, detail="Şimdilik yalnızca source=osm destekleniyor.")

    dataset = normalize_osm_dataset(body.dataset)
    if dataset not in ("roads", "buildings"):
        raise HTTPException(
            status_code=400,
            detail="Desteklenen dataset değerleri: roads, buildings.",
        )

    title = body.layer_title or sanitize_service_name(f"{body.place}_{dataset}")
    try:
        if dataset == "buildings":
            features = fetch_osm_buildings(body.place)
            gdf = buildings_to_geodataframe(features)
        else:
            features = fetch_osm_roads(body.place)
            gdf = roads_to_geodataframe(features)

        result = publish_geodataframe_layer(gdf, title=title)
        return {
            **result,
            "place": body.place,
            "dataset": dataset,
            "source": body.source,
            "found_count": len(features),
        }
    except POIError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GISError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/portal/items/{item_id}/filter-preview")
def portal_filter_preview(item_id: str, body: FilterPreviewRequest):
    if body.filter_type != "min_length":
        raise HTTPException(status_code=400, detail="Şimdilik yalnızca min_length filtresi destekleniyor.")
    try:
        return preview_min_length_filter(
            item_id=item_id,
            min_length_m=body.min_length_m,
            layer_index=body.layer,
            preview_limit=body.preview_limit,
        )
    except GISError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/portal/items/{item_id}/filter-publish")
def portal_filter_publish(item_id: str, body: FilterPublishRequest):
    if body.filter_type != "min_length":
        raise HTTPException(status_code=400, detail="Şimdilik yalnızca min_length filtresi destekleniyor.")
    title = body.layer_title or f"filtered_{item_id[:8]}_{int(body.min_length_m)}m"
    try:
        return publish_min_length_filter(
            item_id=item_id,
            min_length_m=body.min_length_m,
            layer_title=title,
            layer_index=body.layer,
        )
    except GISError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/spatial/capabilities")
def spatial_capabilities():
    return list_spatial_capabilities()


@app.get("/api/gis/capabilities")
def gis_capabilities():
    return list_gis_capabilities()


@app.get("/api/commands/saved")
def saved_commands():
    return {"commands": list_saved_commands()}


@app.post("/api/reports/preview-pdf")
def preview_report_pdf(body: ReportPreviewRequest):
    try:
        pdf_bytes = build_preview_report_pdf(
            title=body.title,
            subtitle=body.subtitle,
            analysis_label=body.analysis_label,
            columns=body.columns,
            rows=body.rows,
            stats=body.stats,
            map_note=body.map_note,
            map_preview=body.map_preview,
        )
    except ReportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    safe_name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in body.title[:40])
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name or "rapor"}.pdf"'},
    )


@app.get("/api/portal/items/{item_id}/summary")
def portal_layer_summary(item_id: str, layer: int = 0):
    try:
        return get_layer_operational_summary(item_id, layer)
    except GisOpsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GISError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/portal/items/{item_id}/quality")
def portal_data_quality(item_id: str, layer: int = 0):
    try:
        return run_data_quality_check(item_id, layer)
    except GisOpsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GISError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/portal/items/{item_id}/fields/{field_name}/breakdown")
def portal_field_breakdown(item_id: str, field_name: str, layer: int = 0, limit: int = 20):
    try:
        return get_field_breakdown(item_id, field_name, layer, limit=limit)
    except GisOpsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GISError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/portal/items/{item_id}/export")
def portal_layer_export(item_id: str, layer: int = 0, where: str = "1=1"):
    try:
        return export_layer_geojson(item_id, layer, where=where)
    except GisOpsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GISError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/portal/items/{item_id}/thematic-renderer")
def portal_thematic_renderer(item_id: str, body: ThematicRendererRequest):
    try:
        return apply_layer_thematic_renderer(
            item_id,
            body.field,
            body.layer,
            where=body.where,
        )
    except GisOpsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GISError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/portal/items/{item_id}/spatial-analyze")
def portal_spatial_analyze(item_id: str, body: SpatialAnalysisRequest):
    spatial_params = body.model_dump(exclude_none=True)
    spatial_params["layer_index"] = spatial_params.pop("layer", 0)
    try:
        return execute_spatial_analysis(spatial_params, item_id=item_id)
    except SpatialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GISError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/portal/items/{item_id}/spatial-map")
def portal_spatial_map(item_id: str, body: SpatialAnalysisRequest):
    spatial_params = body.model_dump(exclude_none=True)
    spatial_params["layer_index"] = spatial_params.pop("layer", 0)
    map_limit = spatial_params.pop("map_limit", 500)
    try:
        return execute_spatial_map(spatial_params, item_id=item_id, map_limit=map_limit)
    except SpatialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GISError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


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
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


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
            if body.publish_mode in ("arcgis", "postgis", "registered_db", "append"):
                return confirm_schema(session_id, "approve", publish_mode=body.publish_mode)
            selected = body.revision_note or ""
            if selected in ("arcgis", "postgis", "registered_db", "append"):
                return confirm_schema(session_id, "approve", publish_mode=selected)
            raise HTTPException(status_code=400, detail="approve için publish_mode gerekli")

        if body.action == "revise":
            return confirm_schema(session_id, "revise", revision_note=body.revision_note)

        return confirm_schema(session_id, "cancel")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/excel/coordinates")
def post_excel_coordinates(session_id: str, body: ExcelCoordinateRequest):
    try:
        return confirm_excel_coordinates(
            session_id,
            body.lat_column,
            body.lon_column,
            source_epsg=body.source_epsg,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ExcelImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/excel/columns")
def post_excel_columns(session_id: str, body: ExcelColumnRequest):
    try:
        return confirm_excel_columns(
            session_id,
            [item.model_dump() for item in body.columns],
            label_column=body.label_column,
            lat_column=body.lat_column,
            lon_column=body.lon_column,
            source_epsg=body.source_epsg,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ExcelImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/excel")
async def post_excel_upload(
    session_id: str,
    file: UploadFile = File(...),
    lat_column: Optional[str] = Form(None),
    lon_column: Optional[str] = Form(None),
    source_epsg: Optional[int] = Form(None),
):
    try:
        data = await file.read()
        name = file.filename or "veri.xlsx"
        return process_excel_upload(
            session_id,
            data,
            name,
            lat_column=lat_column,
            lon_column=lon_column,
            source_epsg=source_epsg,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ExcelImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/append/confirm")
def post_append_confirm(session_id: str, body: AppendConfirmRequest):
    try:
        return confirm_append_with_mapping(
            session_id,
            body.item_id,
            body.field_mapping,
            layer_index=body.layer_index,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ExcelImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GISError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/publish/registered/config")
def publish_registered_config():
    return get_registered_publish_config_payload()


@app.put("/api/publish/registered/config")
def put_publish_registered_config(body: RegisteredConfigUpdateRequest):
    try:
        return update_registered_datastore(
            body.datastore_name,
            enable_mode=body.enable_mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RegisteredPublishError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/sessions/{session_id}/picker")
def get_session_picker(session_id: str, kind: str, q: str = "", refresh: bool = False):
    try:
        return get_picker_options(session_id, kind, q, refresh=refresh)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GISError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/context/datastores")
def set_session_datastore_context(session_id: str, body: SessionDatastoreContextRequest):
    try:
        session = get_session(session_id)
        numbered = remember_datastore_items_context(session, body.datastores)
        return {
            "success": True,
            "count": len(numbered),
            "datastores": numbered,
            "dialog_context": {
                "last_context_type": session.last_context_type,
                "datastore_count": len(numbered),
                "active_datastore_name": session.active_datastore_name,
            },
        }
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/context/layers")
def set_session_layer_context(session_id: str, body: SessionLayerContextRequest):
    try:
        session = get_session(session_id)
        numbered = remember_portal_items_context(session, body.items)
        return {
            "success": True,
            "count": len(numbered),
            "items": numbered,
            "dialog_context": {
                "last_context_type": session.last_context_type,
                "portal_count": len(numbered),
                "active_layer_title": session.last_layer_item_title,
                "active_layer_id": session.last_layer_item_id,
            },
        }
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/context/apply-defaults")
def apply_session_context_defaults_endpoint(session_id: str, body: SessionContextDefaultsRequest):
    try:
        session = get_session(session_id)
        return apply_session_context_defaults(
            session,
            datastore_name=body.datastore_name,
            layer_id=body.layer_id,
            layer_title=body.layer_title,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/publish/registered/status")
def publish_registered_status(datastore: str = ""):
    try:
        ref = (datastore or "").strip() or None
        return get_registered_publish_status(datastore_ref=ref)
    except GISError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except RegisteredPublishError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except DatabaseError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/publish/registered/layers")
def publish_registered_layers(datastore: str = ""):
    try:
        from db_manager import list_layer_registry_by_datastore

        ref = (datastore or "").strip()
        if not ref:
            config = get_registered_publish_config()
            ref = config.datastore_name or ""
        if not ref:
            return {"datastore": "", "layers": [], "count": 0}
        layers = list_layer_registry_by_datastore(ref)
        return {"datastore": ref, "layers": layers, "count": len(layers)}
    except DatabaseError as exc:
        return {
            "datastore": (datastore or "").strip(),
            "layers": [],
            "count": 0,
            "error": str(exc),
        }
    except Exception as exc:
        return {
            "datastore": (datastore or "").strip(),
            "layers": [],
            "count": 0,
            "error": str(exc),
        }


@app.get("/api/publish/registered/datastores")
def publish_registered_datastores(
    types: Optional[str] = None,
    server_role: Optional[str] = None,
    include_portal_items: bool = True,
):
    """
    Federasyonlu ArcGIS Server üzerindeki kayıtlı datastore'ları listeler.

    types örnekleri: egdb, folder, fileShare, cloudStore
    """
    try:
        return list_server_datastores(
            server_role=server_role,
            types=types,
            include_portal_items=include_portal_items,
        )
    except GISError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except RegisteredPublishError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/publish")
def post_publish(session_id: str, body: PublishRequest):
    try:
        return publish_session_schema(session_id, body.publish_mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ExcelImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except DatabaseError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except GISError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except RegisteredPublishError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ImportError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


def run(host: str = "127.0.0.1", port: int = 8765):
    import uvicorn

    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    import os

    host = os.getenv("ARCGIS_API_HOST", "127.0.0.1")
    port = int(os.getenv("ARCGIS_API_PORT", "8765"))
    run(host=host, port=port)
