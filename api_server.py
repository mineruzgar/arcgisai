"""FastAPI backend — Electron masaüstü uygulaması için REST API."""

import json
from typing import Optional

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field, model_validator

from chat_manager import (
    answer_question,
    confirm_schema,
    create_session,
    get_session,
    process_excel_upload,
    publish_session_schema,
    send_message,
)
from excel_manager import ExcelImportError
from db_manager import DatabaseError
from filter_manager import preview_min_length_filter, publish_min_length_filter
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
    publish_mode: str = Field(..., pattern="^(arcgis|postgis)$")


class LayerQueryRequest(BaseModel):
    where: str = "1=1"
    layer: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=100)
    count_only: bool = False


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
        "message": (
            "Merhaba. Ben coğrafi veri asistanınız, "
            "Size nasıl yardımcı olabilirim?"
        ),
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


@app.post("/api/sessions/{session_id}/excel")
async def post_excel_upload(session_id: str, file: UploadFile = File(...)):
    try:
        data = await file.read()
        return process_excel_upload(session_id, data, file.filename or "veri.xlsx")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ExcelImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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
    except ImportError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


def run(host: str = "127.0.0.1", port: int = 8765):
    import uvicorn

    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    run()
