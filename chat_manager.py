"""Çok turlu sohbet ve çoktan seçmeli onay mekanizması."""

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from openai import OpenAI

from config import get_arcgis_config, get_deepseek_config, get_poi_config, get_registered_publish_config
from commands_manager import (
    SHAPEFILE_UPLOAD_ACTION,
    build_shapefile_upload_response,
    find_saved_command,
    list_saved_commands,
    parse_saved_commands_intent,
    parse_shapefile_import_intent,
)
from filter_manager import preview_min_length_filter, publish_min_length_filter
from spatial_manager import SpatialError, execute_spatial_analysis, execute_spatial_map, list_spatial_capabilities
from db_manager import (
    DatabaseError,
    create_table_from_schema,
    list_layer_registry_by_datastore,
    load_geodataframe_to_table,
    test_connection,
)
from excel_manager import (
    ExcelImportError,
    build_column_mapping_payload,
    build_coordinate_mapping_payload,
    build_field_mapping_review,
    detect_coordinate_columns,
    excel_bytes_to_geodataframe,
    is_geospatial_filename,
    parse_excel_preview,
    parse_geospatial_preview,
    read_tabular_bytes,
)
from mahalle_manager import build_mahalle_map_preview
from dialog_context_manager import (
    CONTEXT_HINT_DATASTORE,
    CONTEXT_HINT_PORTAL,
    PICKER_HINT_DATASTORE,
    PICKER_HINT_LAYER,
    PICKER_HINT_MENTION,
    build_dialog_context_prompt,
    build_mention_picker_item,
    datastore_short_name,
    expand_mentions_in_message,
    filter_picker_items,
    number_datastore_items,
    number_portal_items,
    parse_context_pick_intent,
    parse_datastore_list_intent,
    parse_datastore_published_layers_intent,
    parse_datastore_detail_intent,
    parse_layer_design_intent,
    parse_active_datastore_reference,
    is_explicit_datastore_list_pick,
    normalize_tr,
    parse_picker_command,
    resolve_indexed_item,
    extract_context_name_reference,
    resolve_mention_token,
)
from session_store import (
    list_saved_sessions,
    parse_session_store_intent,
    restore_latest_session,
    restore_session_from_disk,
    save_session_to_disk,
    session_resume_payload,
    session_title,
)
from gis_manager import (
    GISError,
    POPULATE_MODES,
    add_feature_layer_samples,
    delete_portal_item,
    find_portal_item_by_title,
    get_portal_item_detail,
    publish_feature_layer,
    publish_from_database,
    publish_from_registered_database,
    append_geodataframe_to_layer,
    list_layer_mapping_fields,
    publish_geodataframe_layer,
    query_feature_layer,
    rename_portal_item,
    search_portal_items,
    update_layer_field,
)
from poi_manager import (
    CATEGORY_LABELS,
    POI_CATEGORY_FILTERS,
    POIError,
    build_map_point_preview,
    build_poi_highlight_preview,
    buildings_to_geodataframe,
    fetch_osm_buildings,
    fetch_osm_roads,
    build_nearest_poi_map_preview,
    fetch_nearest_pois,
    fetch_pois,
    fetch_pois_within_mahalle,
    looks_like_question_answer,
    parse_mahalle_poi_intent,
    parse_nearest_poi_intent,
    normalize_osm_dataset,
    find_poi_by_name,
    match_known_place,
    parse_category_from_text,
    parse_map_point_intent,
    parse_place_nav_intent,
    parse_poi_intent,
    parse_poi_lookup_intent,
    pois_cache_from_records,
    pois_to_layer_features,
    pois_to_map_preview,
    roads_to_geodataframe,
    sanitize_service_name,
    default_building_layer_schema,
    default_road_layer_schema,
    suggest_poi_names,
)
from gis_ops_manager import (
    GisOpsError,
    apply_layer_thematic_renderer,
    build_map_preview_from_gdf,
    export_layer_geojson,
    export_layer_thematic_map,
    get_field_breakdown,
    get_layer_operational_summary,
    parse_gis_ops_intent,
    parse_thematic_apply_intent,
    parse_thematic_map_intent,
    parse_portal_list_intent,
    run_data_quality_check,
)
from llm_manager import VALID_GEOMETRY_TYPES, SchemaValidationError, _validate_schema

CHAT_SYSTEM_PROMPT = """Sen deneyimli bir GIS UZMANI ve GIS OPERATÖRÜ asistanısın.
ArcGIS Enterprise portalında uzman gibi analiz yapar, operatör gibi günlük işleri yürütürsün.

GIS UZMANI olarak: veri kalitesi (QC), şema/metadata, mekansal analiz, koordinat yorumlama,
katman tasarımı ve yayın stratejisi önerirsin.

GIS OPERATÖRÜ olarak: katman arar, sorgular, kayıt sayar, filtreler, alan günceller,
veri içe aktarır, haritada gösterir, dışa aktarır ve raporlar.

Kullanıcıyla doğal dilde konuşarak ArcGIS Feature Layer şeması tasarlayabilir
veya portal içeriğini (katman, harita, uygulama) yönetebilirsin.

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

3. "portal_search" — Kullanıcı portal içeriği aramak istediğinde:
{
  "type": "portal_search",
  "message": "Arama yapılıyor açıklaması",
  "search_params": {
    "query": "*",
    "item_type": "Feature Layer",
    "mine": true
  }
}
item_type değerleri: Feature Layer, Feature Service, Web Map, Web Mapping Application, Dashboard, Scene Layer
Tüm tipler için item_type alanını null bırak veya ekleme.
Kullanıcının KENDİ içeriği için mine: true kullan (query: "*"). owner: placeholder YAZMA.
Başka bir kullanıcının içeriği için query: "owner:{PORTAL_USERNAME}" kullan.
Giriş yapan portal kullanıcısı: {PORTAL_USERNAME}
query örnekleri: "*", "su", "title:envanter"

5. "portal_item_detail" — Katman/harita detayı istendiğinde:
{
  "type": "portal_item_detail",
  "message": "Detaylar getiriliyor",
  "detail_params": {
    "item_title": "kapali_alanlar",
    "item_id": null,
    "mine": true
  }
}
item_id biliniyorsa item_id kullan, yoksa item_title ile ara.
Kullanıcı "hangi alanlar var", "kaç kayıt", "detayları göster" derse bu tipi kullan.

7. "portal_layer_query" — Katman verisi sorgulamak istendiğinde:
{
  "type": "portal_layer_query",
  "message": "Sorgu çalıştırılıyor",
  "query_params": {
    "item_title": "kapali_alanlar",
    "item_id": null,
    "where": "alan_m2 > 500",
    "layer_index": 0,
    "limit": 50,
    "count_only": false,
    "mine": true
  }
}
where alanı ArcGIS SQL formatında olmalı (ör. "1=1", "alan_m2 > 500", "ad LIKE '%park%'").
Sadece kayıt sayısı isteniyorsa count_only: true kullan.
"Tüm kayıtları getir" için where: "1=1" kullan.

8. "portal_layer_seed" — Katmana örnek/test verisi eklemek istendiğinde:
{
  "type": "portal_layer_seed",
  "message": "Örnek veriler ekleniyor",
  "seed_params": {
    "item_title": "test_nokta_katmani",
    "item_id": null,
    "count": 5,
    "mine": true,
    "features": [
      {
        "attributes": {"ad": "Merkez Nokta", "aciklama": "Ornek 1"},
        "geometry": {"x": 29.0, "y": 41.01}
      }
    ]
  }
}
features belirtilmezse count kadar otomatik örnek üretilir (max 50).
Kullanıcı "örnek veri ekle", "test verisi oluştur", "sample data" derse bu tipi kullan.
objectid alanını features içine EKLEME.

9. "portal_poi_search" — POI_DEFAULT_SOURCE (varsayılan OSM) üzerinden kategori araması:
{
  "type": "portal_poi_search",
  "message": "POI aranıyor",
  "poi_params": {
    "place": "Talas, Kayseri",
    "category": "eczane",
    "source": null
  }
}
source belirtilmezse POI_DEFAULT_SOURCE kullanılır (genelde osm).
Kullanıcı eczane/büfe/market/kafe/restoran sorarsa, "getir", "bul", "listele", "göster", "kaç tane" derse portal_poi_search kullan.
"X'e en yakın Y" (ör. "Cıncıklı Camii'ye en yakın kafe") doğrudan işlenir; portal_poi_search kullanma.
portal_layer_query KULLANMA — o katmandaki mevcut kayıtları filtreler, dış kaynak değil.
Desteklenen kategoriler: eczane, büfe, kafe, market, restoran

10. "portal_poi_import" — Bulunan POI'leri katmana aktarmak için:
{
  "type": "portal_poi_import",
  "message": "POI verileri katmana aktarılıyor",
  "poi_params": {
    "item_title": "test_nokta_katmani",
    "item_id": null,
    "place": "Talas, Kayseri",
    "category": "eczane",
    "source": null,
    "mine": true
  }
}
Kullanıcı "aktar", "import", "katmana ekle", "sisteme yaz" derse portal_poi_import kullan.
Önce arama yapılmışsa aynı place/category ile aktar.

11. "portal_osm_layer" — OSM'den yeni vektör katmanı oluşturup yayınlamak için:
{
  "type": "portal_osm_layer",
  "message": "OSM katmanı oluşturuluyor",
  "osm_params": {
    "place": "Hünat Mahallesi, Melikgazi, Kayseri",
    "dataset": "roads",
    "layer_title": "hunat_yollari",
    "source": "osm"
  }
}
dataset: "roads" (yol ağı / polyline) veya "buildings" (bina poligonları)
Kullanıcı "yol katmanı oluştur", "yolları çek", "OSM yol ağı" derse dataset: roads.
Kullanıcı "bina katmanı", "binaları çek", "yapı katmanı" derse dataset: buildings.
layer_title snake_case İngilizce/Türkçe karaktersiz olmalı.

12. "layer_filter_preview" — Katmandaki veriyi filtreleyip önizlemek için:
{
  "type": "layer_filter_preview",
  "message": "Filtre önizlemesi hazırlanıyor",
  "filter_params": {
    "item_title": "hunat_yollari",
    "item_id": null,
    "filter_type": "min_length",
    "min_length_m": 30,
    "mine": true
  }
}
Kullanıcı "30 metreden uzun yollar", "50m'den kısa olmayan", "uzunluk filtresi" derse layer_filter_preview kullan.
portal_layer_query ile SQL where KULLANMA — uzunluk/geometri filtreleri için layer_filter_preview kullan.
Önizleme sonrası kullanıcı yayınlamak isterse layer_filter_publish tipine geç.

13. "layer_filter_publish" — Önizlenen filtreyi yeni katman olarak yayınlamak için:
{
  "type": "layer_filter_publish",
  "message": "Filtrelenmiş katman yayınlanıyor",
  "filter_params": {
    "item_title": "hunat_yollari",
    "filter_type": "min_length",
    "min_length_m": 30,
    "layer_title": "hunat_yollari_30m_uzeri"
  }
}

14. "portal_spatial_analysis" — Esnek coğrafi analiz (TÜM mekansal sorgular için birincil intent):
{
  "type": "portal_spatial_analysis",
  "message": "Coğrafi analiz yapılıyor",
  "spatial_params": {
    "item_title": "hunat_yollari",
    "item_id": null,
    "reference": {"type": "place", "place": "Melikgazi Belediyesi, Kayseri"},
    "reference_steps": [{"op": "buffer", "distance_m": 100}],
    "target_filters": [],
    "relation": "intersects",
    "nearest_count": 10,
    "mine": true
  }
}
relation değerleri:
- intersects: kesişen / çakışan
- within: tamamen içinde kalan
- disjoint: dışında kalan
- nearest: en yakın (nearest_count kullan)
- all: yalnızca target_filters (ör. min_length)
target_filters: [{"op": "min_length", "distance_m": 30}]
reference_steps: [{"op": "buffer", "distance_m": 100}]
Mahalle sınırı için reference: {"type": "mahalle", "mahalle": "Hunat"}
Örnekler:
- "100m tampon at ve kesişen yolları getir" → buffer 100 + intersects
- "Hunat mahallesi içindeki kayıtlar" → reference type mahalle + within
- "Erciyesevler mahallesine 500m tampon" → mahalle + buffer 500
- "içinde kalan parseller" → within
- "dışında kalan" → disjoint
- "en yakın 5 yol" → nearest, nearest_count: 5
- "30m'den uzun yollar" → relation: all, target_filters: min_length
layer_filter_preview yerine portal_spatial_analysis kullan.

15. "portal_layer_field_update" — Mevcut katmana yeni sütun ekleyip mevcut verilerle doldurmak için:
{
  "type": "portal_layer_field_update",
  "message": "Katman alanı güncelleniyor",
  "field_params": {
    "item_title": "hunat_yollari",
    "item_id": null,
    "layer_index": 0,
    "field": {
      "name": "streetview_url",
      "alias": "Street View",
      "type": "esriFieldTypeString",
      "length": 512
    },
    "populate": {
      "mode": "streetview_url"
    },
    "where": "1=1",
    "add_field": true,
    "mine": true
  }
}
populate.mode değerleri:
- streetview_url: geometriden Google Street View linki üret
- google_maps_url: geometriden Google Maps konum linki üret
- geometry_area_m2: poligon alanını m² olarak hesapla
- geometry_length_m: çizgi uzunluğunu metre olarak hesapla
- copy_field: başka alandan kopyala (source_field gerekli)
- constant: sabit değer (value gerekli)
Kullanıcı "sütun aç", "alan ekle", "streetview linki bas", "google maps linki yaz" derse portal_layer_field_update kullan.
Mahalle + POI için "Hunat mahallesindeki eczaneler" → portal_poi_search (place: Hunat Mahallesi, Melikgazi).
Alan name snake_case, Türkçe karakter yok. OBJECTID alanını güncelleme.

16. "portal_spatial_map" — Analiz sonuçlarını haritada göster (yayın/işlem yapmadan):
{
  "type": "portal_spatial_map",
  "message": "Sonuçlar haritada açılıyor",
  "spatial_params": { ... portal_spatial_analysis ile aynı ... }
}
Kullanıcı "haritada göster", "haritada aç", "sonuçları haritada gör" derse kullan.
Önceki analiz varsa aynı spatial_params ile tekrar çalıştır.
Katman değil, tek bir müze/bina/adres için "yaklaş", "git", "zoom", "nerede" istekleri
doğrudan işlenir (geocode + harita odaklanma). Örnek: "Atatürk Evi Müzesi'ne yaklaş".

17. "message" — Bilgi ver veya kullanıcıyı yönlendir:
{
  "type": "message",
  "message": "Metin içeriği"
}

18. "portal_layer_summary" — Katman operasyonel özeti (kayıt sayısı, alanlar, extent):
{
  "type": "portal_layer_summary",
  "message": "Katman özeti hazırlanıyor",
  "ops_params": {"item_title": "hunat_noktalar", "item_id": null, "layer_index": 0, "mine": true}
}

19. "portal_data_quality" — Veri kalitesi / QC kontrolü (dublikat, boş geometri, sınır dışı):
{
  "type": "portal_data_quality",
  "message": "Veri kalitesi analizi yapılıyor",
  "ops_params": {"item_title": "hunat_noktalar", "item_id": null, "mine": true}
}
Kullanıcı "veri kalitesi", "QC", "kalite kontrol", "dublikat var mı" derse kullan.

20. "portal_field_breakdown" — Alan değer dağılımı / frekans raporu:
{
  "type": "portal_field_breakdown",
  "message": "Alan dağılımı hesaplanıyor",
  "ops_params": {"item_title": "...", "field": "yol_tipi", "mine": true}
}

21. "portal_layer_delete" — Portal katmanını / içeriğini sil:
{
  "type": "portal_layer_delete",
  "message": "Katman silme onayı isteniyor",
  "admin_params": {"item_title": "test_katman", "item_id": null, "mine": true}
}

22. "portal_layer_rename" — Katman başlığını değiştir:
{
  "type": "portal_layer_rename",
  "message": "Katman yeniden adlandırılıyor",
  "admin_params": {"item_title": "eski_ad", "new_title": "yeni_ad", "mine": true}
}

23. "portal_layer_export" — Katmanı GeoJSON olarak dışa aktar ve haritada göster:
{
  "type": "portal_layer_export",
  "message": "Katman dışa aktarılıyor",
  "ops_params": {"item_title": "...", "mine": true}
}

KURALLAR:
- Kullanıcı "benim", "yayınladığım", "layer'larım" derse portal_search + mine: true kullan
- Kullanıcı bir katmanın alanlarını, kayıt sayısını veya detayını sorarsa portal_item_detail kullan
- Kullanıcı filtre/kayıt/veri sorgusu isterse portal_layer_query kullan (where üret)
- Kullanıcı katmana örnek/test verisi eklemek isterse portal_layer_seed kullan
- Dış kaynaktan POI araması (eczane, büfe, market vb.) için portal_poi_search kullan; portal_layer_query değil
- POI sonuçlarını katmana yazmak için portal_poi_import kullan
- OSM'den yeni vektör katmanı (yol/bina) oluşturma istenirse portal_osm_layer kullan
- Uzunluk/mesafe filtresi ve önizleme istenirse portal_spatial_analysis kullan (relation: all + min_length filter)
- Tampon, kesişim, içinde/dışında, en yakın gibi coğrafi işlemler için portal_spatial_analysis kullan
- Her koşul/katman için ayrı intent UYDURMA; portal_spatial_analysis ile parametreleri doldur
- Kullanıcı mevcut katmana yeni sütun ekleyip doldurmak isterse portal_layer_field_update kullan
- Kullanıcı analiz sonuçlarını haritada görmek isterse portal_spatial_map kullan
- Katman özeti/metadata için portal_layer_summary; veri kalitesi için portal_data_quality kullan
- Alan frekansı / benzersiz değerler için portal_field_breakdown kullan
- Dışa aktarma / GeoJSON için portal_layer_export kullan
- Yeni katman tasarlamak istiyorsa schema_proposal / question akışını kullan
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
    pending_query: Optional[dict[str, Any]] = None
    pending_seed: Optional[dict[str, Any]] = None
    pending_poi: Optional[dict[str, Any]] = None
    pending_poi_search: Optional[dict[str, Any]] = None
    pending_poi_place: Optional[dict[str, Any]] = None
    last_poi_place: Optional[str] = None
    last_poi_results: list[dict[str, Any]] = field(default_factory=list)
    pending_filter: Optional[dict[str, Any]] = None
    pending_spatial: Optional[dict[str, Any]] = None
    pending_field_update: Optional[dict[str, Any]] = None
    excel_bytes: Optional[bytes] = None
    excel_filename: Optional[str] = None
    excel_full_schema: Optional[dict[str, Any]] = None
    pending_append: bool = False
    append_target_item_id: Optional[str] = None
    append_layer_index: int = 0
    pending_coord_mapping: bool = False
    pending_column_mapping: bool = False
    import_lat_column: Optional[str] = None
    import_lon_column: Optional[str] = None
    import_source_epsg: Optional[int] = None
    pending_gis_ops: Optional[dict[str, Any]] = None
    pending_delete: Optional[dict[str, Any]] = None
    pending_rename: Optional[dict[str, Any]] = None
    last_excel_preview: Optional[dict[str, Any]] = None
    last_layer_item_id: Optional[str] = None
    last_layer_item_title: Optional[str] = None
    last_portal_items: list[dict[str, Any]] = field(default_factory=list)
    last_datastore_items: list[dict[str, Any]] = field(default_factory=list)
    last_context_type: Optional[str] = None
    active_datastore_name: Optional[str] = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


_sessions: dict[str, ChatSession] = {}


def _touch_session(session: ChatSession) -> None:
    session.updated_at = datetime.now(timezone.utc).isoformat()


def create_session() -> ChatSession:
    session = ChatSession(id=str(uuid.uuid4()))
    _sessions[session.id] = session
    _touch_session(session)
    return session


def list_active_sessions() -> list[dict[str, Any]]:
    items = [
        {
            "session_id": session.id,
            "title": session_title(session),
            "phase": session.phase.value,
            "message_count": len(session.messages),
            "updated_at": session.updated_at,
            "created_at": session.created_at,
        }
        for session in _sessions.values()
    ]
    items.sort(key=lambda item: item.get("updated_at") or "", reverse=True)
    return items


def get_session(session_id: str) -> ChatSession:
    session = _sessions.get(session_id)
    if session:
        return session
    from session_store import restore_session_from_disk

    try:
        return restore_session_from_disk(session_id)
    except ValueError as exc:
        raise ValueError(f"Oturum bulunamadı: {session_id}") from exc


def _autosave_session(session: ChatSession) -> None:
    """Sohbeti arka planda diske yazar; sidebar'dan tekrar açılabilmesi için."""
    if not session.messages:
        return
    try:
        save_session_to_disk(session.id)
    except (ValueError, OSError):
        pass


def _get_chat_system_prompt(session: Optional[ChatSession] = None) -> str:
    username = get_arcgis_config().username
    prompt = CHAT_SYSTEM_PROMPT.replace("{PORTAL_USERNAME}", username)
    if session is None:
        return prompt

    context_block = build_dialog_context_prompt(
        portal_items=session.last_portal_items,
        datastore_items=session.last_datastore_items,
        active_layer_title=session.last_layer_item_title,
        active_layer_id=session.last_layer_item_id,
        active_datastore_name=session.active_datastore_name,
        last_context_type=session.last_context_type,
    )
    if context_block:
        prompt = f"{prompt}\n\n{context_block}"
    return prompt


def _call_llm(messages: list[dict[str, str]], session: Optional[ChatSession] = None) -> dict[str, Any]:
    config = get_deepseek_config()
    client = OpenAI(api_key=config.api_key, base_url=config.base_url)

    response = client.chat.completions.create(
        model="deepseek-chat",
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": _get_chat_system_prompt(session)}, *messages],
        temperature=0.3,
    )

    content = response.choices[0].message.content
    if not content:
        raise RuntimeError("DeepSeek API boş yanıt döndürdü.")

    return json.loads(content)


def _session_to_api_messages(session: ChatSession) -> list[dict[str, str]]:
    return [{"role": m.role, "content": m.content} for m in session.messages]


def _execute_portal_search(
    llm_response: dict[str, Any],
    session: Optional[ChatSession] = None,
) -> dict[str, Any]:
    """LLM portal_search yanıtını gerçek portal aramasına dönüştürür."""
    params = llm_response.get("search_params") or {}
    query = params.get("query") or "*"
    item_type = params.get("item_type")
    max_items = min(int(params.get("max_items", 20)), 50)
    owner_only = bool(params.get("mine") or params.get("owner_only"))

    try:
        items = search_portal_items(
            query=query,
            item_type=item_type,
            max_items=max_items,
            owner_only=owner_only,
        )
    except GISError as exc:
        return {
            "type": "message",
            "message": str(exc),
        }

    resolved_query = query
    if owner_only and query.strip() in ("", "*"):
        resolved_query = f"owner:{get_arcgis_config().username}"

    if not items:
        type_hint = f" ({item_type})" if item_type else ""
        if session is not None:
            remember_portal_items_context(session, [])
        return {
            "type": "search_results",
            "message": f"'{resolved_query}'{type_hint} için sonuç bulunamadı.",
            "items": [],
            "search_params": {
                "query": resolved_query,
                "item_type": item_type,
                "mine": owner_only,
            },
        }

    numbered = remember_portal_items_context(session, items) if session is not None else number_portal_items(items)
    response = {
        "type": "search_results",
        "message": llm_response.get("message") or f"{len(numbered)} içerik bulundu.",
        "items": numbered,
        "search_params": {
            "query": resolved_query,
            "item_type": item_type,
            "mine": owner_only,
        },
        "context_hint": CONTEXT_HINT_PORTAL,
    }
    if session is not None:
        response["dialog_context"] = {
            "last_context_type": session.last_context_type,
            "portal_count": len(numbered),
        }
    return response


def _show_item_detail(session: ChatSession, item_id: str) -> dict[str, Any]:
    try:
        detail = get_portal_item_detail(item_id)
    except GISError as exc:
        return {"type": "message", "message": str(exc)}

    return {
        "type": "item_detail",
        "message": f"{detail['title']} katman detayları",
        "item": detail,
    }


def _execute_portal_item_detail(llm_response: dict[str, Any]) -> dict[str, Any]:
    params = llm_response.get("detail_params") or {}
    item_id = params.get("item_id")
    item_title = params.get("item_title")
    owner_only = bool(params.get("mine", params.get("owner_only", True)))
    item_type = params.get("item_type")
    layer_index = params.get("layer_index")

    if not item_id and not item_title:
        return {"type": "message", "message": "Hangi katmanın detayını görmek istediğinizi belirtin."}

    if not item_id and item_title:
        exact, partial = find_portal_item_by_title(
            title=item_title,
            item_type=item_type,
            owner_only=owner_only,
        )
        candidates = exact or partial

        if not candidates:
            return {"type": "message", "message": f"'{item_title}' adlı içerik bulunamadı."}

        if len(candidates) > 1 and not exact:
            return {
                "type": "question",
                "message": "Birden fazla eşleşme var. Hangisini inceleyelim?",
                "question": {
                    "id": "item_pick",
                    "text": "İncelemek istediğiniz katmanı seçin",
                    "options": [
                        {"id": item["id"], "label": f"{item['title']} ({item['type']})"}
                        for item in candidates[:8]
                    ],
                    "allow_multiple": False,
                },
            }

        item_id = candidates[0]["id"]

    try:
        detail = get_portal_item_detail(
            item_id,
            layer_index=layer_index if layer_index is not None else None,
        )
    except GISError as exc:
        return {"type": "message", "message": str(exc)}

    return {
        "type": "item_detail",
        "message": llm_response.get("message") or f"{detail['title']} katman detayları",
        "item": detail,
    }


def _resolve_item_for_action(
    session: ChatSession,
    item_id: Optional[str],
    item_title: Optional[str],
    owner_only: bool,
    item_type: Optional[str],
    question_id: str,
    action_message: str,
) -> tuple[Optional[str], Optional[dict[str, Any]]]:
    """item_id çözümler; belirsizse çoktan seçmeli soru döner."""
    if item_id:
        return item_id, None

    if not item_title:
        return None, {"type": "message", "message": "Hangi katman için işlem yapılacağını belirtin."}

    exact, partial = find_portal_item_by_title(
        title=item_title,
        item_type=item_type,
        owner_only=owner_only,
    )
    candidates = exact or partial

    if not candidates:
        return None, {"type": "message", "message": f"'{item_title}' adlı içerik bulunamadı."}

    if len(candidates) > 1 and not exact:
        return None, {
            "type": "question",
            "message": action_message,
            "question": {
                "id": question_id,
                "text": "Katman seçin",
                "options": [
                    {"id": item["id"], "label": f"{item['title']} ({item['type']})"}
                    for item in candidates[:8]
                ],
                "allow_multiple": False,
            },
        }

    return candidates[0]["id"], None


def _run_layer_query(
    item_id: str,
    query_params: dict[str, Any],
) -> dict[str, Any]:
    where = query_params.get("where") or "1=1"
    layer_index = int(query_params.get("layer_index", 0))
    limit = min(int(query_params.get("limit", 50)), 100)
    count_only = bool(query_params.get("count_only"))

    try:
        result = query_feature_layer(
            item_id=item_id,
            where=where,
            layer_index=layer_index,
            limit=limit,
            count_only=count_only,
        )
    except GISError as exc:
        return {"type": "message", "message": str(exc)}

    if count_only:
        message = (
            f"{result['item_title']} katmanında '{where}' koşuluna uyan "
            f"{result['total_matched']} kayıt var."
        )
    elif result["returned"] == 0:
        message = f"{result['item_title']} katmanında '{where}' koşuluna uyan kayıt bulunamadı."
    else:
        message = (
            f"{result['item_title']} katmanında {result['total_matched']} kayıt eşleşti, "
            f"{result['returned']} tanesi gösteriliyor."
        )

    return {
        "type": "query_results",
        "message": message,
        "query": result,
        "map_hint": (
            "Kayıtları haritada görmek için 'haritada göster' yazın "
            "veya tablodaki HARİTADA GÖSTER butonunu kullanın."
        ),
    }


def _run_thematic_map(
    item_id: str,
    params: dict[str, Any],
    session: ChatSession,
) -> dict[str, Any]:
    field = (params.get("field") or "").strip()
    if not field:
        return {
            "type": "message",
            "message": "Hangi alana göre tematik yapılacağını belirtin (ör. bina_tipi kolonuna göre).",
        }

    try:
        exported = export_layer_thematic_map(
            item_id,
            field,
            layer_index=int(params.get("layer_index", 0)),
            where=str(params.get("where") or "1=1"),
        )
    except GisOpsError as exc:
        return {"type": "message", "message": str(exc)}

    title = exported.get("item_title") or ""
    _remember_layer_context(session, item_id, title)
    truncated_note = " (örneklem gösteriliyor)" if exported.get("truncated") else ""
    mode_label = "gradyan" if exported.get("mode") == "gradient" else "kategorik"
    where_note = f", filtre: {exported['where']}" if exported.get("where") else ""
    return {
        "type": "layer_export_results",
        "message": (
            f"{title}: «{exported['field']}» alanına göre {mode_label} tematik harita "
            f"({exported['unique_count']} değer{truncated_note}{where_note})."
        ),
        "export": exported,
        "map_preview": exported.get("map_preview"),
        "dialog_context": session_dialog_context_payload(session),
    }


def _run_thematic_apply(
    item_id: str,
    params: dict[str, Any],
    session: ChatSession,
) -> dict[str, Any]:
    field = (params.get("field") or "").strip()
    if not field:
        return {
            "type": "message",
            "message": "Hangi alana göre tematik uygulanacağını belirtin (ör. bina_tipi kolonuna göre).",
        }

    try:
        applied = apply_layer_thematic_renderer(
            item_id,
            field,
            layer_index=int(params.get("layer_index", 0)),
            where=str(params.get("where") or "1=1"),
        )
    except GisOpsError as exc:
        return {"type": "message", "message": str(exc)}

    title = applied.get("item_title") or ""
    _remember_layer_context(session, item_id, title)
    mode_label = "gradyan" if applied.get("mode") == "gradient" else "kategorik"
    where_note = f", filtre: {applied['where']}" if applied.get("where") else ""
    return {
        "type": "thematic_renderer_applied",
        "message": (
            f"{title}: «{applied['field']}» alanına göre {mode_label} renderer portal katmanına yazıldı"
            f" ({applied['unique_count']} değer{where_note})."
        ),
        "renderer_result": applied,
        "dialog_context": session_dialog_context_payload(session),
    }


def _try_direct_thematic_apply(session: ChatSession, user_text: str) -> Optional[dict[str, Any]]:
    intent = parse_thematic_apply_intent(user_text)
    if not intent:
        return None

    title_hint = _extract_layer_title_hint(user_text)
    item = _resolve_layer_from_reference(session, name_query=title_hint)
    if item and item.get("id"):
        return _run_thematic_apply(
            str(item["id"]),
            {
                "field": intent.get("field"),
                "where": intent.get("where"),
                "layer_index": 0,
            },
            session,
        )

    item_id, early = _resolve_item_for_action(
        session=session,
        item_id=session.last_layer_item_id,
        item_title=title_hint or session.last_layer_item_title,
        owner_only=True,
        item_type="Feature Layer",
        question_id="gis_ops_item_pick",
        action_message="Tematik renderer hangi katman için uygulansın?",
    )
    if early:
        session.pending_gis_ops = {"intent": intent, "params": {}}
        return early

    assert item_id
    return _run_thematic_apply(
        item_id,
        {
            "field": intent.get("field"),
            "where": intent.get("where"),
            "layer_index": 0,
        },
        session,
    )


def _try_direct_thematic_map(session: ChatSession, user_text: str) -> Optional[dict[str, Any]]:
    intent = parse_thematic_map_intent(user_text)
    if not intent:
        return None

    title_hint = _extract_layer_title_hint(user_text)
    item = _resolve_layer_from_reference(session, name_query=title_hint)
    if item and item.get("id"):
        return _run_thematic_map(
            str(item["id"]),
            {
                "field": intent.get("field"),
                "where": intent.get("where"),
                "layer_index": 0,
            },
            session,
        )

    item_id, early = _resolve_item_for_action(
        session=session,
        item_id=session.last_layer_item_id,
        item_title=title_hint or session.last_layer_item_title,
        owner_only=True,
        item_type="Feature Layer",
        question_id="gis_ops_item_pick",
        action_message="Tematik harita hangi katman için açılsın?",
    )
    if early:
        session.pending_gis_ops = {"intent": intent, "params": {}}
        return early

    assert item_id
    return _run_thematic_map(
        item_id,
        {
            "field": intent.get("field"),
            "where": intent.get("where"),
            "layer_index": 0,
        },
        session,
    )


def _remember_layer_context(session: ChatSession, item_id: str, item_title: str) -> None:
    session.last_layer_item_id = item_id
    session.last_layer_item_title = item_title


def remember_portal_items_context(session: ChatSession, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    numbered = number_portal_items(items)
    session.last_portal_items = numbered
    session.last_context_type = "portal_layers"
    return numbered


def remember_datastore_items_context(
    session: ChatSession,
    items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    numbered = number_datastore_items(items)
    session.last_datastore_items = numbered
    session.last_context_type = "datastores"
    if numbered and not session.active_datastore_name:
        session.active_datastore_name = numbered[0].get("name")
    return numbered


def apply_session_context_defaults(
    session: ChatSession,
    *,
    datastore_name: Optional[str] = None,
    layer_id: Optional[str] = None,
    layer_title: Optional[str] = None,
) -> dict[str, Any]:
    """Oturuma kayıtlı varsayılan datastore/katman bağlamını uygular."""
    applied: dict[str, Any] = {}

    if datastore_name:
        item = next(
            (entry for entry in session.last_datastore_items if entry.get("name") == datastore_name),
            {"name": datastore_name, "display_name": datastore_name},
        )
        config = _apply_datastore_selection(session, item)
        applied["datastore_name"] = session.active_datastore_name
        applied["config"] = config

    if layer_id:
        _remember_layer_context(session, layer_id, layer_title or "")
        applied["layer_id"] = layer_id
        if layer_title:
            applied["layer_title"] = layer_title

    return {
        "success": True,
        "applied": applied,
        "dialog_context": session_dialog_context_payload(session),
    }


def _portal_item_from_context(session: ChatSession, intent: dict[str, Any]) -> Optional[dict[str, Any]]:
    return _resolve_layer_from_reference(
        session,
        index=intent.get("index"),
        name_query=intent.get("name_query") or extract_context_name_reference(intent.get("raw") or ""),
    )


def _resolve_layer_from_reference(
    session: ChatSession,
    *,
    index: Optional[int] = None,
    name_query: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Liste, @ referansı veya portal aramasıyla katman çözer."""
    query = (name_query or "").strip() or None

    if session.last_portal_items:
        item = resolve_indexed_item(
            session.last_portal_items,
            index=index,
            name_query=query,
        )
        if item:
            return item

    if query:
        resolved = resolve_mention_token(
            query,
            active_datastore=_active_datastore_item(session) if session.active_datastore_name else None,
            active_layer=_active_layer_item(session),
            datastore_items=session.last_datastore_items or [],
            layer_items=session.last_portal_items or [],
        )
        if resolved and resolved[0] == "layer":
            layer = resolved[1]
            if layer.get("id"):
                return layer
            query = str(layer.get("title") or layer.get("name") or query)

        try:
            exact, partial = find_portal_item_by_title(
                title=query,
                item_type="Feature Layer",
                owner_only=True,
            )
        except GISError:
            exact, partial = [], []

        candidates = exact or partial
        if len(candidates) == 1:
            return candidates[0]
        if exact:
            return exact[0]

    if index is not None and session.last_portal_items:
        return resolve_indexed_item(session.last_portal_items, index=index)

    if not query and not index and session.last_layer_item_id:
        return _active_layer_item(session)

    return None


def _datastore_item_from_context(session: ChatSession, intent: dict[str, Any]) -> Optional[dict[str, Any]]:
    item = resolve_indexed_item(
        session.last_datastore_items,
        index=intent.get("index"),
        name_query=intent.get("name_query"),
    )
    if item:
        return item
    if is_explicit_datastore_list_pick(intent):
        return None
    return _active_datastore_item(session) if session.active_datastore_name else None


def _active_layer_item(session: ChatSession) -> Optional[dict[str, Any]]:
    if not session.last_layer_item_id and not session.last_layer_item_title:
        return None
    for item in session.last_portal_items or []:
        if session.last_layer_item_id and str(item.get("id")) == str(session.last_layer_item_id):
            return item
    if session.last_layer_item_title:
        for item in session.last_portal_items or []:
            if normalize_tr(str(item.get("title") or "")) == normalize_tr(session.last_layer_item_title):
                return item
    return {
        "id": session.last_layer_item_id,
        "title": session.last_layer_item_title,
    }


def session_dialog_context_payload(session: ChatSession) -> dict[str, Any]:
    datastore_item = _active_datastore_item(session) if session.active_datastore_name else None
    layer_item = _active_layer_item(session)
    return {
        "last_context_type": session.last_context_type,
        "portal_count": len(session.last_portal_items),
        "datastore_count": len(session.last_datastore_items),
        "active_datastore_name": session.active_datastore_name,
        "active_datastore_display_name": (
            (datastore_item or {}).get("display_name")
            or datastore_short_name(str(session.active_datastore_name or ""))
            or session.active_datastore_name
        ),
        "active_layer_title": session.last_layer_item_title,
        "active_layer_id": session.last_layer_item_id,
        "active_layer": layer_item,
        "active_datastore": datastore_item,
    }


def _mention_picker_items(session: ChatSession, query: str) -> list[dict[str, Any]]:
    cleaned = query.strip()
    combined: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _append(kind: str, item: dict[str, Any], *, active: bool = False) -> None:
        if not item:
            return
        key = f"{kind}:{item.get('id') or item.get('name') or item.get('title')}"
        if key in seen:
            return
        mention_item = build_mention_picker_item(kind, item, active=active)
        if cleaned:
            filtered = filter_picker_items(
                [mention_item],
                cleaned,
                search_keys=("label", "mention_token", "title", "name", "display_name", "id"),
            )
            if not filtered:
                return
        seen.add(key)
        combined.append(mention_item)

    active_ds = _active_datastore_item(session) if session.active_datastore_name else None
    active_layer = _active_layer_item(session)
    if active_ds:
        _append("datastore", active_ds, active=True)
    if active_layer:
        _append("layer", active_layer, active=True)

    if not session.last_portal_items:
        _ensure_layer_picker_items(session)
    layer_items = filter_picker_items(
        session.last_portal_items or [],
        cleaned,
        search_keys=("title", "id", "type", "label"),
        limit=12,
    )
    for item in layer_items:
        _append("layer", item)

    if not session.last_datastore_items:
        _run_datastore_list(session)
    datastore_items = filter_picker_items(
        _ensure_datastore_picker_items(session),
        cleaned,
        search_keys=("name", "display_name", "label", "path"),
        limit=12,
    )
    for item in datastore_items:
        _append("datastore", item)

    return combined[:25]


def _active_datastore_item(session: ChatSession) -> Optional[dict[str, Any]]:
    if not session.active_datastore_name:
        return None
    for item in session.last_datastore_items:
        if item.get("name") == session.active_datastore_name:
            return item
    return {
        "name": session.active_datastore_name,
        "display_name": session.active_datastore_name,
    }


def _apply_datastore_selection(session: ChatSession, item: dict[str, Any]) -> dict[str, Any]:
    from registered_publish_manager import update_registered_datastore

    config = update_registered_datastore(str(item["name"]))
    session.active_datastore_name = config.get("datastore_name")
    return config


def _datastore_selection_message(item: dict[str, Any]) -> str:
    display_name = item.get("display_name") or item.get("name") or "Datastore"
    return f"Datastore seçildi: {display_name}"


def _datastore_selection_reply(
    session: ChatSession,
    item: dict[str, Any],
    *,
    config: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    return {
        "type": "datastore_selected",
        "message": _datastore_selection_message(item),
        "datastore": item,
        "config": config,
        "context_hint": CONTEXT_HINT_DATASTORE,
        "dialog_context": session_dialog_context_payload(session),
    }


def _run_datastore_list(session: ChatSession) -> dict[str, Any]:
    from registered_publish_manager import list_server_datastores

    try:
        result = list_server_datastores(types="egdb")
    except GISError as exc:
        return {"type": "message", "message": str(exc)}

    portal_titles = {
        str(item.get("title", "")).replace(" Data Store", "").strip().lower(): item
        for item in result.get("portal_datastore_items", [])
    }

    items: list[dict[str, Any]] = []
    for datastore in result.get("datastores", []):
        name = datastore.get("name") or ""
        display_name = name
        for title_key, portal_item in portal_titles.items():
            if title_key and title_key in name.lower():
                display_name = portal_item.get("title", name).replace(" Data Store", "").strip()
                break
        items.append(
            {
                **datastore,
                "display_name": display_name,
                "label": f"{display_name} ({datastore.get('connection_type') or datastore.get('type')})",
            }
        )

    numbered = remember_datastore_items_context(session, items)
    configured = next((item for item in numbered if item.get("configured")), None)
    if configured:
        session.active_datastore_name = configured.get("name")

    return {
        "type": "datastore_list",
        "message": f"{len(numbered)} kayıtlı datastore bulundu.",
        "datastores": numbered,
        "context_hint": CONTEXT_HINT_DATASTORE,
        "configured_datastore": configured,
        "dialog_context": {
            "last_context_type": session.last_context_type,
            "datastore_count": len(numbered),
            "active_datastore_name": session.active_datastore_name,
        },
    }


def _resolve_active_datastore_ref(session: ChatSession, user_text: str) -> tuple[Optional[str], Optional[dict[str, Any]]]:
    pick = parse_context_pick_intent(user_text)
    if pick and session.last_datastore_items:
        item = _datastore_item_from_context(session, pick)
        if item:
            ref = str(item.get("name") or item.get("path") or "")
            session.active_datastore_name = item.get("name")
            return ref, item

    if session.active_datastore_name:
        for item in session.last_datastore_items:
            if item.get("name") == session.active_datastore_name:
                return session.active_datastore_name, item
        return session.active_datastore_name, None

    if len(session.last_datastore_items) == 1:
        item = session.last_datastore_items[0]
        session.active_datastore_name = item.get("name")
        return str(item.get("name") or item.get("path") or ""), item

    return None, None


def _run_datastore_published_layers(session: ChatSession, user_text: str) -> dict[str, Any]:
    datastore_ref, datastore_item = _resolve_active_datastore_ref(session, user_text)
    if not datastore_ref:
        return {
            "type": "message",
            "message": (
                "Hangi datastore için yayınlanan katmanları görmek istediğinizi belirtin "
                "(ör. «vanegitim ile hangi katmanlar yayınlandı?» veya önce datastore seçin)."
            ),
        }

    layers = list_layer_registry_by_datastore(datastore_ref)
    display_name = (
        (datastore_item or {}).get("display_name")
        or (datastore_item or {}).get("name")
        or datastore_ref
    )

    if not layers:
        return {
            "type": "datastore_published_layers",
            "message": f"«{display_name}» datastore'u ile kayıtlı yayınlı katman bulunamadı.",
            "datastore": datastore_item or {"name": datastore_ref},
            "layers": [],
            "context_hint": (
                "Bu uygulama üzerinden «Kayıtlı DB» moduyla yayınlanan katmanlar burada listelenir."
            ),
        }

    numbered_layers = [
        {
            **layer,
            "index": position,
            "label": (
                f"{position}. {layer.get('service_name')} "
                f"({layer.get('publish_status')}, {layer.get('feature_count', 0)} kayıt)"
            ),
        }
        for position, layer in enumerate(layers, start=1)
    ]
    return {
        "type": "datastore_published_layers",
        "message": f"«{display_name}» ile yayınlanan {len(numbered_layers)} katman:",
        "datastore": datastore_item or {"name": datastore_ref},
        "layers": numbered_layers,
        "context_hint": CONTEXT_HINT_PORTAL,
        "dialog_context": {
            "last_context_type": session.last_context_type,
            "active_datastore_name": session.active_datastore_name,
            "published_layer_count": len(numbered_layers),
        },
    }


def _run_datastore_detail(session: ChatSession, user_text: str) -> dict[str, Any]:
    from config import get_registered_publish_config
    from gis_manager import connect_gis
    from registered_publish_manager import (
        RegisteredPublishError,
        build_datastore_detail_rows,
        fetch_datastore_record,
        parse_arcgis_connection_properties,
    )

    ref, item = _resolve_active_datastore_ref(session, user_text)
    if not ref and session.active_datastore_name:
        ref = session.active_datastore_name
        item = _active_datastore_item(session)

    if not ref:
        return {
            "type": "message",
            "message": "Önce bir datastore seçin (ör. d:vanegitim).",
        }

    publish_config = get_registered_publish_config()
    try:
        fresh = fetch_datastore_record(connect_gis(), ref)
        if fresh:
            item = fresh
    except (GISError, RegisteredPublishError) as exc:
        if not item:
            return {"type": "message", "message": str(exc)}

    if not item:
        if not session.last_datastore_items:
            _run_datastore_list(session)
        item = _active_datastore_item(session) or {"name": ref, "display_name": ref}

    if not item.get("connection_properties"):
        item = {
            **item,
            "connection_properties": parse_arcgis_connection_properties(
                str(item.get("connection_summary") or "")
            ),
        }

    display_name = item.get("display_name") or item.get("name") or ref
    detail_rows = build_datastore_detail_rows(item, schema_name=publish_config.schema_name)

    return {
        "type": "datastore_detail",
        "message": f"{display_name} — PostgreSQL bağlantısı",
        "datastore": item,
        "detail_rows": detail_rows,
        "context_hint": CONTEXT_HINT_DATASTORE,
        "dialog_context": {
            "last_context_type": session.last_context_type,
            "active_datastore_name": session.active_datastore_name,
        },
    }


def _ensure_layer_picker_items(session: ChatSession) -> list[dict[str, Any]]:
    if session.last_portal_items:
        return session.last_portal_items

    _execute_portal_search(
        {
            "type": "portal_search",
            "message": "Portal katmanları listeleniyor.",
            "search_params": {
                "query": "*",
                "item_type": "Feature Layer",
                "mine": True,
            },
        },
        session=session,
    )
    return session.last_portal_items


def _ensure_datastore_picker_items(session: ChatSession) -> list[dict[str, Any]]:
    if session.last_datastore_items:
        return session.last_datastore_items
    _run_datastore_list(session)
    return session.last_datastore_items


def get_picker_options(
    session_id: str,
    kind: str,
    query: str = "",
    *,
    refresh: bool = False,
) -> dict[str, Any]:
    """l:/d: seçici için filtrelenmiş liste döner."""
    session = get_session(session_id)
    cleaned = query.strip()
    kind_norm = kind.lower()

    if kind_norm in {"d", "datastore", "datastores"}:
        if refresh or not session.last_datastore_items:
            _run_datastore_list(session)
        items = _ensure_datastore_picker_items(session)
        filtered = filter_picker_items(
            items,
            cleaned,
            search_keys=("name", "display_name", "label", "path"),
        )
        return {
            "kind": "datastore",
            "prefix": "d:",
            "query": cleaned,
            "items": filtered,
            "total": len(items),
            "hint": PICKER_HINT_DATASTORE,
            "dialog_context": session_dialog_context_payload(session),
        }

    if kind_norm in {"l", "layer", "layers"}:
        if refresh or not session.last_portal_items:
            _ensure_layer_picker_items(session)
        items = session.last_portal_items
        filtered = filter_picker_items(
            items,
            cleaned,
            search_keys=("title", "id", "type", "label"),
        )
        return {
            "kind": "layer",
            "prefix": "l:",
            "query": cleaned,
            "items": filtered,
            "total": len(items),
            "hint": PICKER_HINT_LAYER,
            "dialog_context": session_dialog_context_payload(session),
        }

    if kind_norm in {"@", "mention", "mentions", "context"}:
        items = _mention_picker_items(session, cleaned)
        return {
            "kind": "mention",
            "prefix": "@",
            "query": cleaned,
            "items": items,
            "total": len(items),
            "hint": PICKER_HINT_MENTION,
            "dialog_context": session_dialog_context_payload(session),
        }

    raise ValueError("Geçersiz picker türü. 'l', 'd' veya '@' kullanın.")


def _try_picker_command(session: ChatSession, user_text: str) -> Optional[dict[str, Any]]:
    command = parse_picker_command(user_text)
    if not command:
        return None

    if command["kind"] == "datastore":
        if not command["query"]:
            result = _run_datastore_list(session)
            result["picker"] = {
                "kind": "datastore",
                "prefix": "d:",
                "hint": PICKER_HINT_DATASTORE,
            }
            return result

        if not session.last_datastore_items:
            _run_datastore_list(session)
        item = resolve_indexed_item(
            session.last_datastore_items,
            index=int(command["query"]) if command["query"].isdigit() else None,
            name_query=command["query"],
        )
        if not item:
            return {
                "type": "message",
                "message": f"Datastore bulunamadı: {command['query']}. Önce d: ile listeyi açın.",
            }

        try:
            config = _apply_datastore_selection(session, item)
        except (GISError, ValueError) as exc:
            return {"type": "message", "message": str(exc)}

        return {
            "type": "datastore_selected",
            "message": _datastore_selection_message(item),
            "datastore": item,
            "config": config,
            "picker": {"kind": "datastore", "prefix": "d:", "selection": command["query"]},
            "context_hint": CONTEXT_HINT_DATASTORE,
            "dialog_context": session_dialog_context_payload(session),
        }

    if not command["query"]:
        result = _ensure_layer_picker_items(session)
        if not result:
            return {
                "type": "search_results",
                "message": "Portal katmanı bulunamadı.",
                "items": [],
                "context_hint": PICKER_HINT_LAYER,
                "picker": {"kind": "layer", "prefix": "l:"},
            }
        return {
            "type": "search_results",
            "message": f"{len(session.last_portal_items)} katman listelendi.",
            "items": session.last_portal_items,
            "context_hint": PICKER_HINT_LAYER,
            "picker": {"kind": "layer", "prefix": "l:", "hint": PICKER_HINT_LAYER},
            "dialog_context": {
                "last_context_type": session.last_context_type,
                "portal_count": len(session.last_portal_items),
            },
        }

    if not session.last_portal_items:
        _ensure_layer_picker_items(session)
    item = resolve_indexed_item(
        session.last_portal_items,
        index=int(command["query"]) if command["query"].isdigit() else None,
        name_query=command["query"],
    )
    if not item:
        return {
            "type": "message",
            "message": f"Katman bulunamadı: {command['query']}. Önce l: ile listeyi açın.",
        }

    item_id = str(item.get("id") or "")
    item_title = str(item.get("title") or "")
    _remember_layer_context(session, item_id, item_title)
    return {
        "type": "layer_selected",
        "message": f"Aktif katman: {item_title}",
        "layer": item,
        "picker": {"kind": "layer", "prefix": "l:", "selection": command["query"]},
        "context_hint": CONTEXT_HINT_PORTAL,
        "dialog_context": session_dialog_context_payload(session),
    }


def _try_dialog_context_continuation(session: ChatSession, user_text: str) -> Optional[dict[str, Any]]:
    picker_reply = _try_picker_command(session, user_text)
    if picker_reply:
        return picker_reply

    if parse_datastore_published_layers_intent(user_text):
        return _run_datastore_published_layers(session, user_text)

    if parse_datastore_detail_intent(user_text):
        return _run_datastore_detail(session, user_text)

    if parse_datastore_list_intent(user_text):
        return _run_datastore_list(session)

    thematic_apply_reply = _try_direct_thematic_apply(session, user_text)
    if thematic_apply_reply:
        return thematic_apply_reply

    thematic_reply = _try_direct_thematic_map(session, user_text)
    if thematic_reply:
        return thematic_reply

    pick = parse_context_pick_intent(user_text)
    if not pick:
        return None

    context_type = pick.get("context")
    if context_type in (None, "auto"):
        context_type = session.last_context_type or "portal_layers"
    if context_type == "datastores":
        context_type = "datastore"

    action = pick.get("action", "select")

    if context_type == "datastore":
        if not session.last_datastore_items and not session.active_datastore_name:
            return {
                "type": "message",
                "message": "Önce datastore listesi getirin (ör. «datastore'ları getir»).",
            }

        if parse_active_datastore_reference(user_text) and session.active_datastore_name:
            return None

        if not is_explicit_datastore_list_pick(pick):
            if session.active_datastore_name and (
                parse_layer_design_intent(user_text) or "datastore" in normalize_tr(user_text)
            ):
                return None

        item = _datastore_item_from_context(session, pick)
        if not item:
            if session.active_datastore_name:
                return None
            return {
                "type": "message",
                "message": "Listedeki datastore'lardan biriyle eşleşmedi. Sıra numarası veya ad yazın.",
            }

        try:
            config = _apply_datastore_selection(session, item)
        except (GISError, ValueError) as exc:
            return {"type": "message", "message": str(exc)}

        return _datastore_selection_reply(session, item, config=config)

    name_ref = pick.get("name_query") or extract_context_name_reference(pick.get("raw") or "")
    if not session.last_portal_items and not name_ref and pick.get("index") is None:
        if session.last_layer_item_id and pick.get("action") in {"query", "map", "detail"}:
            pass
        else:
            return {
                "type": "message",
                "message": "Önce portal katmanları listelenmeli (ör. «portaldaki katmanları getir»).",
            }

    item = _portal_item_from_context(session, pick)
    if not item:
        if name_ref:
            return {
                "type": "message",
                "message": (
                    f"«{name_ref}» adlı katman bulunamadı. "
                    "l: ile listeyi açın veya @ ile doğru katmanı seçin."
                ),
            }
        return {
            "type": "message",
            "message": "Listedeki katmanlardan biriyle eşleşmedi. Sıra numarası veya katman adı yazın.",
        }

    item_id = str(item.get("id") or "")
    item_title = str(item.get("title") or item.get("name") or name_ref or "")

    if action == "detail":
        if not item_id:
            return {"type": "message", "message": f"Katman detayı için kimlik bulunamadı: {item_title}"}
        return _show_item_detail(session, item_id)

    if action == "map":
        if not item_id:
            return {"type": "message", "message": f"Harita için katman kimliği bulunamadı: {item_title}"}
        result = _run_layer_export(item_id, {"layer_index": 0})
        if result.get("type") == "layer_export_results":
            _remember_layer_context(session, item_id, item_title)
            result["dialog_context"] = session_dialog_context_payload(session)
        return result

    if action == "query":
        if not item_id:
            return {"type": "message", "message": f"Veri sorgusu için katman kimliği bulunamadı: {item_title}"}
        _remember_layer_context(session, item_id, item_title)
        result = _run_layer_query(item_id, {"where": "1=1", "limit": 25})
        if isinstance(result, dict):
            result["dialog_context"] = session_dialog_context_payload(session)
        return result

    _remember_layer_context(session, item_id, item_title)
    return {
        "type": "layer_selected",
        "message": f"Aktif katman: {item_title}",
        "layer": item,
        "context_hint": CONTEXT_HINT_PORTAL,
        "dialog_context": {
            "last_context_type": session.last_context_type,
            "active_layer_title": session.last_layer_item_title,
            "active_layer_id": session.last_layer_item_id,
        },
    }


def _extract_layer_title_hint(text: str) -> Optional[str]:
    """Mesajdan katman adı ipucu çıkarır."""
    from dialog_context_manager import extract_context_name_reference

    named = extract_context_name_reference(text)
    if named:
        return named

    cleaned = text.strip()
    noise = (
        "veri kalitesi",
        "kalite kontrol",
        "quality check",
        "katman ozeti",
        "katman özeti",
        "disa aktar",
        "dışa aktar",
        "export",
        "geojson",
        "kac kayit",
        "kaç kayıt",
        "benzersiz",
        "dagilim",
        "dağılım",
        "kontrol et",
        "analiz et",
        "yap",
        "haritada goster",
        "haritada göster",
        "haritada ac",
        "haritada aç",
        "sonuclari haritada",
        "sonuçları haritada",
        "katmani haritada",
        "katmanı haritada",
        "kayitlari haritada",
        "kayıtları haritada",
    )
    norm = cleaned.lower()
    for phrase in noise:
        norm = norm.replace(phrase, " ")
    norm = re.sub(r"\s+", " ", norm).strip(" .?,!")
    if 2 <= len(norm) <= 80:
        return norm
    return None


def _execute_portal_gis_ops(
    session: ChatSession,
    llm_response: dict[str, Any],
    *,
    question_id: str,
    action_message: str,
) -> dict[str, Any]:
    """Ortak GIS operasyon katman çözümleme."""
    params = llm_response.get("ops_params") or {}
    owner_only = bool(params.get("mine", params.get("owner_only", True)))

    item_id, early = _resolve_item_for_action(
        session=session,
        item_id=params.get("item_id") or session.last_layer_item_id,
        item_title=params.get("item_title") or session.last_layer_item_title,
        owner_only=owner_only,
        item_type=params.get("item_type") or "Feature Layer",
        question_id=question_id,
        action_message=action_message,
    )
    if early:
        if early.get("type") == "question":
            session.pending_gis_ops = {**llm_response, "ops_params": params}
        return early

    assert item_id
    title = params.get("item_title") or ""
    if not title:
        try:
            title = get_portal_item_detail(item_id).get("title", "")
        except GISError:
            title = ""
    _remember_layer_context(session, item_id, title)
    return {"item_id": item_id, "params": params}


def _run_data_quality(item_id: str, params: dict[str, Any]) -> dict[str, Any]:
    try:
        quality = run_data_quality_check(item_id, int(params.get("layer_index", 0)))
    except (GisOpsError, GISError) as exc:
        return {"type": "message", "message": str(exc)}

    score = quality["quality_score"]
    checks = quality["checks"]
    message = (
        f"{quality['item_title']} — kalite skoru: {score}/100. "
        f"Analiz: {quality['analyzed_count']} kayıt. "
        f"Dublikat: {checks['duplicate_coordinates']}, "
        f"boş geometri: {checks['null_geometry']}, "
        f"Türkiye dışı: {checks['outside_turkey']}."
    )
    return {
        "type": "data_quality_results",
        "message": message,
        "quality": quality,
    }


def _run_layer_summary(item_id: str, params: dict[str, Any]) -> dict[str, Any]:
    try:
        summary = get_layer_operational_summary(item_id, int(params.get("layer_index", 0)))
    except (GisOpsError, GISError) as exc:
        return {"type": "message", "message": str(exc)}

    extent = summary.get("extent")
    extent_text = ""
    if extent:
        extent_text = (
            f" Extent: {extent.get('xmin')}, {extent.get('ymin')} — "
            f"{extent.get('xmax')}, {extent.get('ymax')}."
        )
    message = (
        f"{summary['item_title']} / {summary['layer_name']}: "
        f"{summary['total_count']} kayıt, {summary['field_count']} alan, "
        f"geometri {summary['geometry_type']}.{extent_text}"
    )
    return {
        "type": "layer_summary_results",
        "message": message,
        "summary": summary,
    }


def _run_field_breakdown(item_id: str, params: dict[str, Any]) -> dict[str, Any]:
    field = params.get("field")
    if not field:
        return {"type": "message", "message": "Hangi alan için dağılım istendiğini belirtin."}
    try:
        breakdown = get_field_breakdown(item_id, field, int(params.get("layer_index", 0)))
    except (GisOpsError, GISError) as exc:
        return {"type": "message", "message": str(exc)}

    top = breakdown["breakdown"][:3]
    top_text = ", ".join(f"{row['value']} ({row['count']})" for row in top) if top else "—"
    message = (
        f"{breakdown['item_title']} — {breakdown['field']} alanında "
        f"{breakdown['unique_count']} benzersiz değer. En sık: {top_text}."
    )
    return {
        "type": "field_breakdown_results",
        "message": message,
        "breakdown": breakdown,
    }


def build_publish_summary(session: ChatSession) -> dict[str, Any]:
    """Yayın öncesi özet kartı verisi."""
    schema = session.schema or {}
    fields = schema.get("fields") or []
    preview = session.last_excel_preview or {}

    sample_rows: list[dict[str, Any]] = []
    for row in (preview.get("preview_rows") or [])[:3]:
        cleaned = {key: value for key, value in row.items() if not str(key).startswith("_")}
        if cleaned:
            sample_rows.append(cleaned)

    return {
        "service_name": schema.get("service_name"),
        "geometry_type": schema.get("geometry_type") or preview.get("geometry_type"),
        "field_count": len(fields),
        "fields": [
            {"name": field["name"], "alias": field.get("alias"), "type": field.get("type")}
            for field in fields[:15]
        ],
        "imported_count": preview.get("imported_count", 0),
        "row_count": preview.get("row_count", 0),
        "skipped_count": preview.get("skipped_count", 0),
        "filename": preview.get("filename") or session.excel_filename,
        "import_type": preview.get("import_type", "schema"),
        "coord_mode_label": preview.get("coord_mode_label"),
        "sample_rows": sample_rows,
    }


def _run_layer_delete_request(item_id: str, item_title: str, session: ChatSession) -> dict[str, Any]:
    session.pending_delete = {"item_id": item_id, "item_title": item_title}
    return {
        "type": "question",
        "message": f"'{item_title}' portal içeriği silinsin mi? Bu işlem geri alınamaz.",
        "question": {
            "id": "delete_item_confirm",
            "text": "Silme onayı",
            "options": [
                {"id": "confirm_delete", "label": f"Evet, '{item_title}' sil"},
                {"id": "cancel_delete", "label": "Hayır, iptal et"},
            ],
            "allow_multiple": False,
        },
    }


def _run_layer_delete(item_id: str) -> dict[str, Any]:
    try:
        result = delete_portal_item(item_id)
    except GISError as exc:
        return {"type": "message", "message": str(exc)}

    return {
        "type": "layer_delete_results",
        "message": f"'{result['item_title']}' silindi.",
        "delete": result,
    }


def _run_layer_rename(item_id: str, new_title: str, session: ChatSession) -> dict[str, Any]:
    cleaned = sanitize_service_name(new_title)
    if not cleaned:
        session.pending_rename = {"item_id": item_id}
        return {"type": "message", "message": "Yeni katman adını yazın (ör. hunat_noktalar_v2)."}

    try:
        result = rename_portal_item(item_id, cleaned)
    except GISError as exc:
        return {"type": "message", "message": str(exc)}

    session.pending_rename = None
    _remember_layer_context(session, item_id, result["new_title"])
    return {
        "type": "layer_rename_results",
        "message": f"Katman '{result['old_title']}' → '{result['new_title']}' olarak güncellendi.",
        "rename": result,
    }


def _run_layer_export(item_id: str, params: dict[str, Any]) -> dict[str, Any]:
    where = (params.get("where") or "1=1").strip() or "1=1"
    try:
        exported = export_layer_geojson(
            item_id,
            int(params.get("layer_index", 0)),
            where=where,
        )
    except (GisOpsError, GISError) as exc:
        return {"type": "message", "message": str(exc)}

    where_note = f" (WHERE: {where})" if where not in ("", "1=1") else ""
    message = (
        f"{exported['item_title']}: {exported['exported_count']} kayıt GeoJSON olarak hazır"
        f"{' (kısaltıldı)' if exported['truncated'] else ''}{where_note}."
    )
    return {
        "type": "layer_export_results",
        "message": message,
        "export": exported,
        "map_preview": exported.get("map_preview"),
    }


def _execute_portal_data_quality(session: ChatSession, llm_response: dict[str, Any]) -> dict[str, Any]:
    resolved = _execute_portal_gis_ops(
        session,
        llm_response,
        question_id="gis_ops_item_pick",
        action_message="Veri kalitesi hangi katman için çalıştırılsın?",
    )
    if "item_id" not in resolved:
        return resolved
    result = _run_data_quality(resolved["item_id"], resolved["params"])
    if llm_response.get("message") and result.get("type") == "data_quality_results":
        result["message"] = llm_response["message"] + " " + result["message"]
    return result


def _execute_portal_layer_summary(session: ChatSession, llm_response: dict[str, Any]) -> dict[str, Any]:
    resolved = _execute_portal_gis_ops(
        session,
        llm_response,
        question_id="gis_ops_item_pick",
        action_message="Özet hangi katman için hazırlansın?",
    )
    if "item_id" not in resolved:
        return resolved
    return _run_layer_summary(resolved["item_id"], resolved["params"])


def _execute_portal_field_breakdown(session: ChatSession, llm_response: dict[str, Any]) -> dict[str, Any]:
    resolved = _execute_portal_gis_ops(
        session,
        llm_response,
        question_id="gis_ops_item_pick",
        action_message="Alan dağılımı hangi katman için hesaplansın?",
    )
    if "item_id" not in resolved:
        return resolved
    return _run_field_breakdown(resolved["item_id"], resolved["params"])


def _execute_portal_layer_export(session: ChatSession, llm_response: dict[str, Any]) -> dict[str, Any]:
    resolved = _execute_portal_gis_ops(
        session,
        llm_response,
        question_id="gis_ops_item_pick",
        action_message="Hangi katman dışa aktarılsın?",
    )
    if "item_id" not in resolved:
        return resolved
    return _run_layer_export(resolved["item_id"], resolved["params"])


def _execute_portal_admin_action(
    session: ChatSession,
    llm_response: dict[str, Any],
    *,
    op: str,
    action_message: str,
) -> dict[str, Any]:
    params = llm_response.get("admin_params") or llm_response.get("ops_params") or {}
    owner_only = bool(params.get("mine", params.get("owner_only", True)))

    item_id, early = _resolve_item_for_action(
        session=session,
        item_id=params.get("item_id") or session.last_layer_item_id,
        item_title=params.get("item_title") or session.last_layer_item_title,
        owner_only=owner_only,
        item_type=params.get("item_type") or "Feature Layer",
        question_id="gis_ops_item_pick",
        action_message=action_message,
    )
    if early:
        if early.get("type") == "question":
            session.pending_gis_ops = {**llm_response, "admin_op": op, "admin_params": params}
        return early

    assert item_id
    title = params.get("item_title") or ""
    try:
        title = title or get_portal_item_detail(item_id).get("title", "")
    except GISError:
        pass
    _remember_layer_context(session, item_id, title)

    if op == "delete":
        return _run_layer_delete_request(item_id, title, session)
    new_title = params.get("new_title")
    if not new_title:
        session.pending_rename = {"item_id": item_id}
        return {"type": "message", "message": "Yeni katman adını yazın."}
    return _run_layer_rename(item_id, new_title, session)


def _execute_portal_layer_delete(session: ChatSession, llm_response: dict[str, Any]) -> dict[str, Any]:
    return _execute_portal_admin_action(
        session,
        llm_response,
        op="delete",
        action_message="Hangi katman silinsin?",
    )


def _execute_portal_layer_rename(session: ChatSession, llm_response: dict[str, Any]) -> dict[str, Any]:
    return _execute_portal_admin_action(
        session,
        llm_response,
        op="rename",
        action_message="Hangi katman yeniden adlandırılsın?",
    )


def _try_direct_portal_list(session: ChatSession, user_text: str) -> Optional[dict[str, Any]]:
    """Portal katman listesi isteklerini LLM olmadan işler."""
    intent = parse_portal_list_intent(user_text)
    if not intent:
        return None
    return _execute_portal_search(
        {
            "type": "portal_search",
            "message": "Portal katmanları listeleniyor.",
            "search_params": intent,
        },
        session=session,
    )


def _try_direct_layer_map(session: ChatSession, user_text: str) -> Optional[dict[str, Any]]:
    """Son katman veya adı geçen katmanı haritada gösterir."""
    norm = (
        user_text.lower()
        .replace("ı", "i")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ş", "s")
        .replace("ç", "c")
    )
    map_phrases = (
        "haritada goster",
        "haritada ac",
        "sonuclari haritada",
        "sonuçları haritada",
        "katmani haritada",
        "katmanı haritada",
        "kayitlari haritada",
        "kayıtları haritada",
    )
    if not any(phrase in norm for phrase in map_phrases):
        return None

    pin_words = ("nokta", "merkez", "pin", "isaretle", "işaretle")
    title_hint = _extract_layer_title_hint(user_text)
    has_layer_context = bool(session.last_layer_item_id or title_hint)
    if any(word in norm for word in pin_words) and not has_layer_context:
        return None

    item_id, early = _resolve_item_for_action(
        session=session,
        item_id=session.last_layer_item_id,
        item_title=title_hint or session.last_layer_item_title,
        owner_only=True,
        item_type="Feature Layer",
        question_id="gis_ops_item_pick",
        action_message="Hangi katman haritada açılsın?",
    )
    if early:
        session.pending_gis_ops = {"intent": {"op": "export"}, "params": {}}
        return early

    assert item_id
    result = _run_layer_export(item_id, {"layer_index": 0})
    if result.get("type") == "layer_export_results":
        _remember_layer_context(
            session,
            item_id,
            (result.get("export") or {}).get("item_title") or session.last_layer_item_title or "",
        )
    return result


def _try_direct_gis_ops(session: ChatSession, user_text: str) -> Optional[dict[str, Any]]:
    """GIS operatör/uzman komutlarını LLM olmadan çalıştırır."""
    intent = parse_gis_ops_intent(user_text)
    if not intent:
        return None

    title_hint = _extract_layer_title_hint(user_text) or session.last_layer_item_title
    item_id, early = _resolve_item_for_action(
        session=session,
        item_id=session.last_layer_item_id,
        item_title=title_hint,
        owner_only=True,
        item_type="Feature Layer",
        question_id="gis_ops_item_pick",
        action_message="İşlem hangi katman için yapılsın?",
    )
    if early:
        session.pending_gis_ops = {"intent": intent, "params": {}}
        return early

    assert item_id
    params: dict[str, Any] = {"layer_index": 0}
    if intent.get("field"):
        params["field"] = intent["field"]
    if intent.get("where"):
        params["where"] = intent["where"]

    op = intent["op"]
    if op == "data_quality":
        return _run_data_quality(item_id, params)
    if op == "summary":
        return _run_layer_summary(item_id, params)
    if op == "field_breakdown":
        return _run_field_breakdown(item_id, params)
    if op == "thematic_map":
        return _run_thematic_map(
            item_id,
            {
                "field": intent.get("field"),
                "where": intent.get("where"),
                "layer_index": 0,
                **params,
            },
            session,
        )
    if op == "thematic_apply":
        return _run_thematic_apply(
            item_id,
            {
                "field": intent.get("field"),
                "where": intent.get("where"),
                "layer_index": 0,
                **params,
            },
            session,
        )
    if op == "export":
        return _run_layer_export(item_id, params)
    if op == "geometry_field":
        mode = intent.get("mode", "geometry_area_m2")
        field_name = intent.get("field") or ("alan_m2" if mode == "geometry_area_m2" else "uzunluk_m")
        alias = "Alan (m²)" if mode == "geometry_area_m2" else "Uzunluk (m)"
        return _run_layer_field_update(
            item_id,
            {
                "layer_index": 0,
                "field": {
                    "name": field_name,
                    "alias": alias,
                    "type": "esriFieldTypeDouble",
                },
                "populate": {"mode": mode},
                "add_field": True,
            },
        )
    if op == "delete":
        title = session.last_layer_item_title or title_hint or ""
        try:
            detail = get_portal_item_detail(item_id)
            title = detail.get("title") or title
        except GISError:
            pass
        return _run_layer_delete_request(item_id, title, session)
    if op == "rename":
        new_title = intent.get("new_title")
        if not new_title:
            session.pending_rename = {"item_id": item_id}
            return {"type": "message", "message": "Yeni katman adını yazın."}
        return _run_layer_rename(item_id, new_title, session)
    return None


def _try_direct_session_store(session: ChatSession, user_text: str) -> Optional[dict[str, Any]]:
    intent = parse_session_store_intent(user_text)
    if not intent:
        return None

    if intent["op"] == "save":
        try:
            saved = save_session_to_disk(session.id)
        except ValueError as exc:
            return {"type": "message", "message": str(exc)}
        return {
            "type": "session_saved",
            "message": f"Oturum kaydedildi: {saved['title']}",
            "session_save": saved,
        }

    if intent["op"] == "list":
        sessions = list_saved_sessions()
        if not sessions:
            return {
                "type": "saved_sessions_list",
                "message": "Henüz kayıtlı oturum yok. «oturumu kaydet» yazın.",
                "saved_sessions": [],
            }
        lines = [
            f"• {item['title']} ({item.get('saved_at', '')[:10]})"
            for item in sessions[:10]
        ]
        return {
            "type": "saved_sessions_list",
            "message": "Kayıtlı oturumlar (devam için «oturuma devam et» yazın):",
            "saved_sessions": sessions,
            "sessions_text": "\n".join(lines),
        }

    if intent["op"] == "resume_latest":
        try:
            restored = restore_latest_session()
        except ValueError as exc:
            return {"type": "message", "message": str(exc)}
        payload = session_resume_payload(restored)
        return {
            "type": "session_resumed",
            "message": f"Oturum devam ediyor: {payload['title']}",
            "session_resume": payload,
            "session_id": restored.id,
            "phase": restored.phase.value,
        }

    if intent["op"] == "resume_id":
        try:
            restored = restore_session_from_disk(intent["session_id"])
        except ValueError as exc:
            return {"type": "message", "message": str(exc)}
        payload = session_resume_payload(restored)
        return {
            "type": "session_resumed",
            "message": f"Oturum yüklendi: {payload['title']}",
            "session_resume": payload,
            "session_id": restored.id,
            "phase": restored.phase.value,
        }

    return None


def _try_direct_saved_commands(user_text: str) -> Optional[dict[str, Any]]:
    if parse_shapefile_import_intent(user_text):
        return build_shapefile_upload_response()

    intent = parse_saved_commands_intent(user_text)
    if not intent:
        return None

    if intent["op"] == "list":
        commands = list_saved_commands()
        lines = [f"• {cmd['label']}: {cmd['text']}" for cmd in commands[:12]]
        return {
            "type": "saved_commands_list",
            "message": "Kayıtlı komutlar (sohbete yazın veya Cmd+K ile seçin):",
            "saved_commands": commands,
            "commands_text": "\n".join(lines),
        }

    cmd = find_saved_command(intent.get("query", ""))
    if not cmd:
        return {"type": "message", "message": "Eşleşen kayıtlı komut bulunamadı."}
    if cmd.get("action") == SHAPEFILE_UPLOAD_ACTION:
        return build_shapefile_upload_response()
    return {"type": "saved_command_run", "command": cmd}


def _execute_portal_layer_query(
    session: ChatSession,
    llm_response: dict[str, Any],
) -> dict[str, Any]:
    params = llm_response.get("query_params") or {}
    owner_only = bool(params.get("mine", params.get("owner_only", True)))
    item_type = params.get("item_type")

    item_id, early_response = _resolve_item_for_action(
        session=session,
        item_id=params.get("item_id"),
        item_title=params.get("item_title"),
        owner_only=owner_only,
        item_type=item_type,
        question_id="query_item_pick",
        action_message="Birden fazla eşleşme var. Hangi katmanda sorgu yapılsın?",
    )

    if early_response:
        if early_response.get("type") == "question":
            session.pending_query = params
        return early_response

    assert item_id
    result = _run_layer_query(item_id, params)
    if result.get("type") == "query_results":
        query = result.get("query") or {}
        _remember_layer_context(session, item_id, query.get("item_title") or "")
    if llm_response.get("message") and result.get("type") == "query_results":
        result["message"] = llm_response["message"]
    return result


def _run_layer_field_update(item_id: str, field_params: dict[str, Any]) -> dict[str, Any]:
    layer_index = int(field_params.get("layer_index", 0))
    field = field_params.get("field") or {}
    populate = field_params.get("populate")
    where = field_params.get("where") or "1=1"
    limit = min(int(field_params.get("limit", 1000)), 5000)
    add_field = bool(field_params.get("add_field", True))

    if not field and not populate:
        return {"type": "message", "message": "Eklenen alan veya doldurma kuralı belirtilmeli."}

    try:
        result = update_layer_field(
            item_id=item_id,
            field=field,
            populate=populate,
            layer_index=layer_index,
            where=where,
            limit=limit,
            add_field=add_field,
        )
    except GISError as exc:
        return {"type": "message", "message": str(exc)}

    mode = (populate or {}).get("mode")
    mode_label = POPULATE_MODES.get(mode, mode or "güncelleme")
    parts = [f"{result['item_title']} katmanına '{result['field_name']}' alanı"]
    if result.get("field_added"):
        parts.append("eklendi")
    elif add_field:
        parts.append("zaten vardı")
    if result.get("updated_count"):
        parts.append(f"{result['updated_count']} kayıt '{mode_label}' ile güncellendi")
    message = ", ".join(parts) + "."

    return {
        "type": "field_update_results",
        "message": message,
        "field_update": result,
    }


def _execute_portal_layer_field_update(
    session: ChatSession,
    llm_response: dict[str, Any],
) -> dict[str, Any]:
    params = llm_response.get("field_params") or {}
    owner_only = bool(params.get("mine", params.get("owner_only", True)))
    item_type = params.get("item_type")

    item_id, early_response = _resolve_item_for_action(
        session=session,
        item_id=params.get("item_id"),
        item_title=params.get("item_title"),
        owner_only=owner_only,
        item_type=item_type,
        question_id="field_item_pick",
        action_message="Birden fazla eşleşme var. Hangi katmanda alan güncellensin?",
    )

    if early_response:
        if early_response.get("type") == "question":
            session.pending_field_update = params
        return early_response

    assert item_id
    result = _run_layer_field_update(item_id, params)
    if llm_response.get("message") and result.get("type") == "field_update_results":
        result["message"] = llm_response["message"]
    return result


def _run_layer_seed(item_id: str, seed_params: dict[str, Any]) -> dict[str, Any]:
    count = min(int(seed_params.get("count", 5)), 50)
    layer_index = int(seed_params.get("layer_index", 0))
    features = seed_params.get("features") or None

    try:
        result = add_feature_layer_samples(
            item_id=item_id,
            features=features,
            count=count,
            layer_index=layer_index,
        )
    except GISError as exc:
        return {"type": "message", "message": str(exc)}

    return {
        "type": "seed_results",
        "message": (
            f"{result['item_title']} katmanına {result['added_count']} örnek kayıt eklendi. "
            f"Toplam kayıt: {result['total_count']}."
        ),
        "seed": result,
    }


def _execute_portal_layer_seed(
    session: ChatSession,
    llm_response: dict[str, Any],
) -> dict[str, Any]:
    params = llm_response.get("seed_params") or {}
    owner_only = bool(params.get("mine", params.get("owner_only", True)))
    item_type = params.get("item_type")

    item_id, early_response = _resolve_item_for_action(
        session=session,
        item_id=params.get("item_id"),
        item_title=params.get("item_title"),
        owner_only=owner_only,
        item_type=item_type,
        question_id="seed_item_pick",
        action_message="Birden fazla eşleşme var. Hangi katmana örnek veri eklensin?",
    )

    if early_response:
        if early_response.get("type") == "question":
            session.pending_seed = params
        return early_response

    assert item_id
    result = _run_layer_seed(item_id, params)
    if llm_response.get("message") and result.get("type") == "seed_results":
        result["message"] = llm_response["message"]
    return result


def _resolve_poi_source(source: Optional[str] = None) -> str:
    config = get_poi_config()
    return (source or config.default_source).strip().lower()


def _poi_preview_rows(pois: list[Any], limit: int = 10) -> list[dict[str, str]]:
    return [
        {"ad": poi.name, "aciklama": poi.address or poi.category}
        for poi in pois[:limit]
    ]


def _run_mahalle_poi_search(params: dict[str, Any]) -> dict[str, Any]:
    """Mahalle sınırı içinde POI arar ve haritada gösterir."""
    mahalle = (params.get("mahalle") or "").strip()
    category = params.get("category") or "eczane"
    source = _resolve_poi_source(params.get("source"))
    cat_label = CATEGORY_LABELS.get(category, category)

    if not mahalle:
        return {"type": "message", "message": "Mahalle adı belirtilmeli."}

    try:
        pois, boundary = fetch_pois_within_mahalle(mahalle=mahalle, category=category, source=source)
    except POIError as exc:
        return {"type": "message", "message": str(exc)}

    place_label = f"{mahalle} Mahallesi"
    if not pois:
        return {
            "type": "message",
            "message": f"{place_label} sınırları içinde '{cat_label}' bulunamadı.",
        }

    boundary_layer = boundary.get("layer")
    extra_layers = [boundary_layer] if boundary_layer else []
    map_data = pois_to_map_preview(
        pois,
        place_label,
        category,
        source,
        extra_layers=extra_layers,
        analysis_label=f"{place_label} içinde · {cat_label}",
    )
    map_data["mahalle_hint"] = mahalle

    return {
        "type": "poi_search_results",
        "message": (
            f"{place_label} sınırları içinde {len(pois)} {cat_label} bulundu "
            f"(kaynak: {source.upper()})."
        ),
        "poi_search": {
            "place": place_label,
            "mahalle": mahalle,
            "category": category,
            "source": source,
            "found_count": len(pois),
            "scoped_to_mahalle": True,
            "pois_preview": _poi_preview_rows(pois),
        },
        "map_preview": map_data,
        "import_hint": "Bir yerin tam konumunu sormak için adını yazın (ör. Kilomarket nerede).",
        "_pois_cache": pois_cache_from_records(pois),
    }


def _run_nearest_poi_search(params: dict[str, Any]) -> dict[str, Any]:
    reference = (params.get("reference_place") or "").strip()
    category = params.get("category") or "kafe"
    count = int(params.get("count") or 1)
    source = _resolve_poi_source(params.get("source"))
    cat_label = CATEGORY_LABELS.get(category, category)
    ref_label = reference.split(",")[0].strip()

    if not reference:
        return {"type": "message", "message": "En yakın arama için referans yer belirtilmeli."}

    try:
        reference_geo, ranked = fetch_nearest_pois(
            reference,
            category,
            count=count,
            source=source,
        )
    except POIError as exc:
        return {"type": "message", "message": str(exc)}

    nearest_poi, nearest_dist = ranked[0]
    dist_text = f"{nearest_dist:.0f} m"
    map_data = build_nearest_poi_map_preview(
        reference_geo,
        ref_label,
        ranked,
        category,
        source,
    )
    others = ""
    if len(ranked) > 1:
        others = (
            " Diğerleri: "
            + ", ".join(f"{poi.name} ({dist:.0f} m)" for poi, dist in ranked[1:4])
        )

    pois_cache = pois_cache_from_records([poi for poi, _ in ranked])
    return {
        "type": "poi_search_results",
        "message": (
            f"{ref_label} noktasına en yakın {cat_label}: {nearest_poi.name} ({dist_text})."
            f"{others}"
        ),
        "poi_search": {
            "place": reference,
            "category": category,
            "source": source,
            "found_count": len(ranked),
            "reference_label": ref_label,
            "nearest_distance_m": round(nearest_dist, 1),
            "pois_preview": [
                {
                    "ad": poi.name,
                    "adres": poi.address or "",
                    "mesafe_m": f"{dist:.0f}",
                }
                for poi, dist in ranked[:10]
            ],
        },
        "map_preview": map_data,
        "import_hint": "Sonuçları katmana aktarmak için 'aktar' yazabilirsiniz.",
        "_pois_cache": pois_cache,
    }


def _try_direct_nearest_poi(session: ChatSession, user_text: str) -> Optional[dict[str, Any]]:
    """'X'e en yakın Y' isteklerini LLM olmadan işler."""
    intent = parse_nearest_poi_intent(user_text)
    if not intent:
        return None

    result = _run_nearest_poi_search(intent)
    _store_poi_results(session, result)
    if result.get("type") == "poi_search_results":
        session.pending_poi_search = {
            "place": result["poi_search"]["place"],
            "category": result["poi_search"]["category"],
            "source": result["poi_search"]["source"],
        }
        session.last_poi_place = result["poi_search"]["place"]
    return result


def _run_poi_search(poi_params: dict[str, Any]) -> dict[str, Any]:
    place = (poi_params.get("place") or "").strip()
    category = poi_params.get("category") or "eczane"
    source = _resolve_poi_source(poi_params.get("source"))
    cat_label = CATEGORY_LABELS.get(category, category)

    if not place:
        return {"type": "message", "message": "POI araması için konum (ilçe/mahalle) belirtilmeli."}

    try:
        pois = fetch_pois(place=place, category=category, source=source)
    except POIError as exc:
        return {"type": "message", "message": str(exc)}

    if not pois:
        return {
            "type": "message",
            "message": f"{place} bölgesinde '{cat_label}' kategorisinde POI bulunamadı.",
        }

    map_data = pois_to_map_preview(pois, place, category, source)
    return {
        "type": "poi_search_results",
        "message": (
            f"{place} bölgesinde {len(pois)} {cat_label} bulundu "
            f"(kaynak: {source.upper()})."
        ),
        "poi_search": {
            "place": place,
            "category": category,
            "source": source,
            "found_count": len(pois),
            "pois_preview": _poi_preview_rows(pois),
        },
        "map_preview": map_data,
        "import_hint": "Bir yerin tam konumunu sormak için adını yazın (ör. Kilomarket nerede).",
        "_pois_cache": pois_cache_from_records(pois),
    }


def _store_poi_results(session: ChatSession, result: dict[str, Any]) -> None:
    cache = result.pop("_pois_cache", None)
    if cache:
        session.last_poi_results = cache


def _normalize_choice_key(value: str) -> str:
    return (
        value.strip()
        .lower()
        .replace("ı", "i")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ş", "s")
        .replace("ç", "c")
        .replace("-", "_")
        .replace(" ", "_")
    )


_GEOMETRY_TYPE_CHOICES: dict[str, str] = {
    "point": "esriGeometryPoint",
    "nokta": "esriGeometryPoint",
    "esrigeometrypoint": "esriGeometryPoint",
    "polyline": "esriGeometryPolyline",
    "line": "esriGeometryPolyline",
    "cizgi": "esriGeometryPolyline",
    "linestring": "esriGeometryPolyline",
    "esrigeometrypolyline": "esriGeometryPolyline",
    "polygon": "esriGeometryPolygon",
    "poligon": "esriGeometryPolygon",
    "alan": "esriGeometryPolygon",
    "esrigeometrypolygon": "esriGeometryPolygon",
}


def _resolve_geometry_type_choice(selected: str) -> Optional[str]:
    """Çoktan seçmeli geometri cevabını Esri geometry_type değerine çevirir."""
    raw = selected.strip()
    if raw in VALID_GEOMETRY_TYPES:
        return raw
    return _GEOMETRY_TYPE_CHOICES.get(_normalize_choice_key(raw))


def _resolve_poi_category_choice(selected: str) -> Optional[str]:
    """Çoktan seçmeli kategori cevabını kanonik POI kategorisine çevirir."""
    category = parse_category_from_text(selected)
    if category:
        return category
    key = (
        selected.strip()
        .lower()
        .replace("ı", "i")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ş", "s")
        .replace("ç", "c")
    )
    return key if key in POI_CATEGORY_FILTERS else None


def _poi_place_labels() -> dict[str, str]:
    return {
        "talas": "Talas, Kayseri",
        "melikgazi": "Melikgazi, Kayseri",
        "kocasinan": "Kocasinan, Kayseri",
    }


def _build_poi_place_question(category: str, *, import_mode: bool = False, source: str = "osm") -> dict[str, Any]:
    cat_label = CATEGORY_LABELS.get(category, category)
    return {
        "type": "question",
        "message": f"{cat_label} araması için hangi bölgeyi kullanayım?",
        "question": {
            "id": "poi_place_pick",
            "text": "Konum seçin veya sohbete yazın (ör. Talas, Kayseri)",
            "options": [
                {"id": "talas", "label": "Talas, Kayseri"},
                {"id": "melikgazi", "label": "Melikgazi, Kayseri"},
                {"id": "kocasinan", "label": "Kocasinan, Kayseri"},
                {"id": "custom", "label": "Başka bir yer adı yazacağım"},
            ],
            "allow_multiple": False,
        },
    }


def _resolve_poi_place_choice(selected: str) -> Optional[str]:
    if selected == "custom":
        return None
    return _poi_place_labels().get(selected, selected)


def _run_poi_from_place_context(session: ChatSession, ctx: dict[str, Any], place: str) -> dict[str, Any]:
    session.last_poi_place = place
    params = {
        "place": place,
        "category": ctx["category"],
        "source": ctx.get("source") or _resolve_poi_source(None),
    }
    if ctx.get("import"):
        return _execute_portal_poi_import(
            session,
            {"type": "portal_poi_import", "message": "POI katmana aktarılıyor", "poi_params": params},
        )
    return _execute_portal_poi_search(
        session,
        {"type": "portal_poi_search", "message": "POI aranıyor", "poi_params": params},
    )


def _try_direct_place_nav(session: ChatSession, user_text: str) -> Optional[dict[str, Any]]:
    """Müze, bina veya adres gibi bir yere haritada yaklaşma isteklerini işler."""
    intent = parse_place_nav_intent(user_text)
    if not intent:
        return None

    try:
        preview = build_map_point_preview(intent["place"], intent["label"], focus_zoom=18)
    except POIError as exc:
        return {"type": "message", "message": str(exc)}

    session.last_poi_place = intent["place"]
    return {
        "type": "map_preview",
        "message": f"{intent['label']} haritada yakınlaştırıldı.",
        "map_preview": preview,
    }


def _geocode_place_lookup(name: str) -> Optional[dict[str, Any]]:
    """POI listesinde yoksa yer adını geocode ile haritada bulur."""
    query = name.strip()
    if not query:
        return None
    if "kayseri" not in query.lower():
        query = f"{query}, Kayseri"
    try:
        preview = build_map_point_preview(query, name, focus_zoom=18)
    except POIError:
        return None

    focus = preview.get("focus") or {}
    return {
        "type": "poi_lookup_results",
        "message": f"{name} haritada bulundu.",
        "poi_lookup": {
            "name": name,
            "address": preview.get("title", ""),
            "latitude": focus.get("lat"),
            "longitude": focus.get("lon"),
            "source": "geocode",
        },
        "map_preview": preview,
    }


def _try_direct_poi_lookup(session: ChatSession, user_text: str) -> Optional[dict[str, Any]]:
    """Önceki POI arama listesinden seçili kaydın konumunu gösterir."""
    intent = parse_poi_lookup_intent(user_text)
    if not intent:
        return None

    if not session.last_poi_results:
        if intent.get("name"):
            geocoded = _geocode_place_lookup(intent["name"])
            if geocoded:
                return geocoded
        return {
            "type": "message",
            "message": (
                "Henüz bir POI listesi yok. Önce arama yapın (ör. Melikgazi marketleri getir), "
                "sonra 'Kilomarket nerede' diye sorun — veya doğrudan "
                "'Atatürk Evi Müzesi'ne yaklaş' yazabilirsiniz."
            ),
        }

    if intent.get("needs_name"):
        options = [
            {"id": poi["name"], "label": poi.get("address") or poi["name"]}
            for poi in session.last_poi_results[:8]
        ]
        return {
            "type": "question",
            "message": "Hangi yerin konumunu haritada göstereyim?",
            "question": {
                "id": "poi_name_pick",
                "text": "Listeden seçin",
                "options": options,
                "allow_multiple": False,
            },
        }

    match = find_poi_by_name(session.last_poi_results, intent["name"])
    if not match:
        geocoded = _geocode_place_lookup(intent["name"])
        if geocoded:
            return geocoded
        suggestions = suggest_poi_names(session.last_poi_results, intent["name"])
        hint = f" Benzer: {', '.join(suggestions)}" if suggestions else ""
        return {
            "type": "message",
            "message": f"'{intent['name']}' son arama listesinde bulunamadı.{hint}",
        }

    preview = build_poi_highlight_preview(match, session.last_poi_results)
    address = match.get("address") or ""
    return {
        "type": "poi_lookup_results",
        "message": (
            f"{match['name']} haritada işaretlendi."
            + (f" Adres: {address}" if address else "")
        ),
        "poi_lookup": match,
        "map_preview": preview,
    }


def _execute_portal_poi_search(
    session: ChatSession,
    llm_response: dict[str, Any],
) -> dict[str, Any]:
    params = llm_response.get("poi_params") or {}
    if not params.get("place") and session.last_poi_place:
        params = {**params, "place": session.last_poi_place}
    result = _run_poi_search(params)
    _store_poi_results(session, result)
    if result.get("type") == "poi_search_results":
        session.pending_poi_search = {
            "place": result["poi_search"]["place"],
            "category": result["poi_search"]["category"],
            "source": result["poi_search"]["source"],
        }
        session.last_poi_place = result["poi_search"]["place"]
    if llm_response.get("message") and result.get("type") == "poi_search_results":
        result["message"] = llm_response["message"]
    return result


def _try_direct_map_point(session: ChatSession, user_text: str) -> Optional[dict[str, Any]]:
    """Haritaya tek nokta koyma isteklerini işler."""
    map_intent = parse_map_point_intent(user_text)
    if not map_intent:
        return None

    try:
        preview = build_map_point_preview(map_intent["place"], map_intent["label"])
    except POIError as exc:
        return {"type": "message", "message": str(exc)}

    session.last_poi_place = map_intent["place"]
    return {
        "type": "map_preview",
        "message": f"{map_intent['label']} haritada gösteriliyor.",
        "map_preview": preview,
    }


def _merge_map_point_layer(map_preview: dict[str, Any], point_preview: dict[str, Any]) -> dict[str, Any]:
    merged = {**map_preview}
    merged["layers"] = [point_preview["layers"][0], *map_preview.get("layers", [])]
    return merged


def _try_direct_mahalle_poi(session: ChatSession, user_text: str) -> Optional[dict[str, Any]]:
    """Mahalle + POI birleşik aramayı LLM olmadan işler."""
    intent = parse_mahalle_poi_intent(user_text)
    if not intent:
        return None

    if intent.get("import"):
        return _execute_portal_poi_import(
            session,
            {
                "type": "portal_poi_import",
                "message": "Mahalle POI verileri katmana aktarılıyor",
                "poi_params": {
                    "place": f"{intent['mahalle']} Mahallesi, Melikgazi, Kayseri",
                    "category": intent["category"],
                    "source": intent["source"],
                },
            },
        )

    result = _run_mahalle_poi_search(intent)
    _store_poi_results(session, result)
    if result.get("type") == "poi_search_results":
        session.pending_poi_search = {
            "place": result["poi_search"]["place"],
            "category": result["poi_search"]["category"],
            "source": result["poi_search"]["source"],
            "mahalle": intent["mahalle"],
        }
        session.last_poi_place = result["poi_search"]["place"]
    return result


def _try_direct_mahalle_map(user_text: str) -> Optional[dict[str, Any]]:
    """Mahalle sınırı harita isteğini LLM olmadan işler."""
    if parse_category_from_text(user_text):
        return None

    lowered = user_text.lower()
    if not any(keyword in lowered for keyword in ("mahalle", "sinir", "sınır", "harita", "goster", "göster")):
        return None

    from poi_manager import match_melikgazi_mahalle

    matched = match_melikgazi_mahalle(user_text)
    if not matched:
        return None

    short_name = matched.split(",")[0].replace(" Mahallesi", "").strip()
    try:
        preview = build_mahalle_map_preview(short_name)
    except POIError as exc:
        return {"type": "message", "message": str(exc)}

    return {
        "type": "map_preview",
        "message": f"{short_name} mahallesi sınırı haritada gösteriliyor.",
        "map_preview": preview,
    }


def _try_direct_geo_request(session: ChatSession, user_text: str) -> Optional[dict[str, Any]]:
    """POI araması ve harita noktası isteklerini LLM olmadan işler."""
    gis_ops = _try_direct_gis_ops(session, user_text)
    if gis_ops:
        return gis_ops

    layer_map = _try_direct_layer_map(session, user_text)
    if layer_map:
        return layer_map

    saved_cmds = _try_direct_saved_commands(user_text)
    if saved_cmds:
        return saved_cmds

    session_store = _try_direct_session_store(session, user_text)
    if session_store:
        return session_store

    mahalle_poi = _try_direct_mahalle_poi(session, user_text)
    if mahalle_poi:
        return mahalle_poi

    mahalle_map = _try_direct_mahalle_map(user_text)
    if mahalle_map:
        return mahalle_map

    nearest_poi = _try_direct_nearest_poi(session, user_text)
    if nearest_poi:
        return nearest_poi

    place_nav = _try_direct_place_nav(session, user_text)
    if place_nav:
        return place_nav

    lookup = _try_direct_poi_lookup(session, user_text)
    if lookup:
        return lookup

    poi_intent = parse_poi_intent(user_text)
    map_intent = parse_map_point_intent(user_text)

    if map_intent and poi_intent and not poi_intent.get("needs_place"):
        poi_result = _try_direct_poi_request(session, user_text)
        if poi_result and poi_result.get("type") == "poi_search_results":
            try:
                point_preview = build_map_point_preview(map_intent["place"], map_intent["label"])
                poi_result["map_preview"] = _merge_map_point_layer(
                    poi_result["map_preview"],
                    point_preview,
                )
                poi_result["message"] = (
                    f"{poi_result.get('message', '')} {map_intent['label']} haritada işaretlendi."
                ).strip()
            except POIError:
                pass
        return poi_result

    if map_intent and not poi_intent:
        return _try_direct_map_point(session, user_text)

    return _try_direct_poi_request(session, user_text)


def _try_direct_poi_request(session: ChatSession, user_text: str) -> Optional[dict[str, Any]]:
    """LLM'e gitmeden açık POI niyetlerini işler."""
    intent = parse_poi_intent(user_text)
    if not intent:
        category = parse_category_from_text(user_text)
        if category and session.last_poi_place:
            config = get_poi_config()
            lowered = user_text.lower()
            wants_import = any(keyword in lowered for keyword in ("aktar", "import", "ekle", "katmana", "sisteme"))
            intent = {
                "place": session.last_poi_place,
                "category": category,
                "import": wants_import,
                "source": config.default_source,
            }
        elif category and session.pending_poi_search and any(
            keyword in user_text.lower() for keyword in ("aktar", "import", "ekle", "katmana", "sisteme")
        ):
            params = {**session.pending_poi_search}
            return _execute_portal_poi_import(
                session,
                {"type": "portal_poi_import", "message": "POI katmana aktarılıyor", "poi_params": params},
            )
        else:
            return None

    if intent.get("needs_place"):
        session.pending_poi_place = {
            "category": intent["category"],
            "import": intent["import"],
            "source": intent["source"],
        }
        return _build_poi_place_question(
            intent["category"],
            import_mode=bool(intent["import"]),
            source=intent["source"],
        )

    params = {
        "place": intent["place"],
        "category": intent["category"],
        "source": intent["source"],
    }
    session.last_poi_place = intent["place"]

    if intent.get("import"):
        return _execute_portal_poi_import(
            session,
            {"type": "portal_poi_import", "message": "POI katmana aktarılıyor", "poi_params": params},
        )

    return _execute_portal_poi_search(
        session,
        {"type": "portal_poi_search", "message": "POI aranıyor", "poi_params": params},
    )


def _run_poi_import(item_id: str, poi_params: dict[str, Any]) -> dict[str, Any]:
    place = poi_params.get("place") or ""
    category = poi_params.get("category") or "eczane"
    source = _resolve_poi_source(poi_params.get("source"))
    layer_index = int(poi_params.get("layer_index", 0))

    if not place.strip():
        return {"type": "message", "message": "POI aktarımı için konum (ilçe/mahalle) belirtilmeli."}

    if source != "osm":
        return {
            "type": "message",
            "message": f"'{source}' kaynağı henüz desteklenmiyor. POI_DEFAULT_SOURCE=osm kullanın.",
        }

    try:
        pois = fetch_pois(place=place, category=category, source=source)
    except POIError as exc:
        return {"type": "message", "message": str(exc)}

    if not pois:
        return {
            "type": "message",
            "message": f"{place} bölgesinde '{category}' kategorisinde POI bulunamadı.",
        }

    features = pois_to_layer_features(pois)

    try:
        result = add_feature_layer_samples(
            item_id=item_id,
            features=features,
            count=len(features),
            layer_index=layer_index,
        )
    except GISError as exc:
        return {"type": "message", "message": str(exc)}

    return {
        "type": "poi_import_results",
        "message": (
            f"{place} bölgesinden {len(pois)} {category} POI bulundu, "
            f"{result['added_count']} kayıt '{result['item_title']}' katmanına eklendi. "
            f"Toplam kayıt: {result['total_count']}."
        ),
        "poi_import": {
            **result,
            "place": place,
            "category": category,
            "source": source,
            "found_count": len(pois),
            "pois_preview": _poi_preview_rows(pois),
        },
        "_pois_cache": pois_cache_from_records(pois),
    }


def _execute_portal_poi_import(
    session: ChatSession,
    llm_response: dict[str, Any],
) -> dict[str, Any]:
    params = llm_response.get("poi_params") or {}
    if session.pending_poi_search:
        params = {**session.pending_poi_search, **params}
    if not params.get("place") and session.last_poi_place:
        params = {**params, "place": session.last_poi_place}
    if params.get("source") is None:
        params["source"] = _resolve_poi_source(None)

    if not params.get("item_id") and not params.get("item_title"):
        if params.get("place") and params.get("category"):
            search_response = {
                "type": "portal_poi_search",
                "message": llm_response.get("message") or "POI aranıyor",
                "poi_params": params,
            }
            result = _execute_portal_poi_search(session, search_response)
            result["message"] = (
                f"{result.get('message', '')} Katmana aktarmak için katman adını belirtin."
            ).strip()
            return result
        return {
            "type": "message",
            "message": (
                "POI araması için konum ve kategori yeterli; katmana aktarmak istiyorsanız "
                "katman adını da yazın (ör. test_nokta_katmanina aktar)."
            ),
        }

    owner_only = bool(params.get("mine", params.get("owner_only", True)))
    item_type = params.get("item_type")

    item_id, early_response = _resolve_item_for_action(
        session=session,
        item_id=params.get("item_id"),
        item_title=params.get("item_title"),
        owner_only=owner_only,
        item_type=item_type,
        question_id="poi_item_pick",
        action_message="Birden fazla katman eşleşti. POI verisi hangi katmana aktarılsın?",
    )

    if early_response:
        if early_response.get("type") == "question":
            session.pending_poi = params
        return early_response

    assert item_id
    result = _run_poi_import(item_id, params)
    _store_poi_results(session, result)
    if result.get("type") == "poi_import_results":
        session.pending_poi_search = None
    if llm_response.get("message") and result.get("type") == "poi_import_results":
        result["message"] = llm_response["message"]
    return result


def _run_osm_layer_create(osm_params: dict[str, Any]) -> dict[str, Any]:
    place = osm_params.get("place") or ""
    dataset = normalize_osm_dataset(osm_params.get("dataset") or "roads")
    source = (osm_params.get("source") or "osm").lower()
    layer_title = osm_params.get("layer_title") or sanitize_service_name(f"{place}_{dataset}")

    if not place.strip():
        return {"type": "message", "message": "OSM katmanı için konum (mahalle/ilçe) belirtilmeli."}

    if source != "osm":
        return {"type": "message", "message": f"'{source}' kaynağı henüz desteklenmiyor."}

    if dataset not in ("roads", "buildings"):
        known = ", ".join(sorted({"roads", "buildings"}))
        return {
            "type": "message",
            "message": f"Desteklenmeyen dataset: {dataset}. Desteklenenler: {known}.",
        }

    try:
        if dataset == "buildings":
            features = fetch_osm_buildings(place)
            gdf = buildings_to_geodataframe(features)
            feature_label = "bina"
            preview = [
                {"ad": item.name, "bina_tipi": item.building_type, "kat": item.levels}
                for item in features[:10]
            ]
            preview_key = "buildings_preview"
        else:
            features = fetch_osm_roads(place)
            gdf = roads_to_geodataframe(features)
            feature_label = "yol"
            preview = [
                {"ad": item.name, "yol_tipi": item.highway_type}
                for item in features[:10]
            ]
            preview_key = "roads_preview"

        service_name = sanitize_service_name(layer_title)
        if dataset == "buildings":
            layer_schema = default_building_layer_schema(service_name)
        else:
            layer_schema = default_road_layer_schema(service_name)

        publish_config = get_registered_publish_config()
        if publish_config.enabled:
            publish_result = publish_from_registered_database(layer_schema, gdf)
            publish_result.setdefault("item_title", service_name)
        else:
            publish_result = publish_geodataframe_layer(gdf, title=layer_title)
    except POIError as exc:
        return {"type": "message", "message": str(exc)}
    except GISError as exc:
        return {"type": "message", "message": str(exc)}

    map_preview = build_map_preview_from_gdf(
        gdf,
        title=f"{publish_result.get('item_title', layer_title)} — {place}",
        layer_name=feature_label,
        analysis_label=f"OSM {feature_label} · {place}",
    )

    live_note = ""
    if publish_result.get("live_sync"):
        live_note = " DB'ye yazıldı; web katmanında anında görünür."

    return {
        "type": "osm_layer_results",
        "message": (
            f"{place} bölgesinden {len(features)} {feature_label} çekildi ve "
            f"'{publish_result.get('item_title', layer_title)}' katmanı olarak yayınlandı."
            f"{live_note}"
        ),
        "map_preview": map_preview,
        "osm_layer": {
            **publish_result,
            "place": place,
            "dataset": dataset,
            "source": source,
            "found_count": len(features),
            preview_key: preview,
        },
    }


def _run_filter_preview(item_id: str, filter_params: dict[str, Any]) -> dict[str, Any]:
    min_length_m = float(filter_params.get("min_length_m") or 30)
    layer_index = int(filter_params.get("layer_index") or 0)
    preview_limit = min(int(filter_params.get("preview_limit") or 25), 50)

    try:
        preview = preview_min_length_filter(
            item_id=item_id,
            min_length_m=min_length_m,
            layer_index=layer_index,
            preview_limit=preview_limit,
        )
    except GISError as exc:
        return {"type": "message", "message": str(exc)}

    filter_label = preview["filter"]["label"]
    spatial_params = _filter_params_to_spatial(filter_params)
    return {
        "type": "filter_preview",
        "message": (
            f"{preview['item_title']} katmanında {preview['total_features']} kayıttan "
            f"{preview['matched_count']} tanesi {filter_label}."
        ),
        "filter_preview": preview,
        "spatial_params": spatial_params,
        "map_hint": "Sonuçları haritada görmek için 'haritada göster' yazabilir veya sağ paneldeki butonu kullanabilirsiniz.",
        "confirmation": {
            "type": "confirmation",
            "message": "Filtrelenmiş veriyi yeni katman olarak yayınlamak ister misiniz?",
            "question": {
                "id": "filter_publish_confirm",
                "text": "Filtrelenmiş katman",
                "options": [
                    {
                        "id": "publish",
                        "label": f"Evet, {preview['matched_count']} kaydı yeni katman olarak yayınla",
                    },
                    {"id": "skip", "label": "Hayır, sadece önizleme yeterli"},
                ],
                "allow_multiple": False,
            },
        },
    }


def _run_filter_publish(item_id: str, filter_params: dict[str, Any]) -> dict[str, Any]:
    min_length_m = float(filter_params.get("min_length_m", 30))
    layer_index = int(filter_params.get("layer_index", 0))
    source_title = filter_params.get("item_title") or "katman"
    layer_title = filter_params.get("layer_title") or sanitize_service_name(
        f"{source_title}_{int(min_length_m)}m_uzeri"
    )

    try:
        result = publish_min_length_filter(
            item_id=item_id,
            min_length_m=min_length_m,
            layer_title=layer_title,
            layer_index=layer_index,
        )
    except GISError as exc:
        return {"type": "message", "message": str(exc)}

    return {
        "type": "osm_layer_results",
        "message": (
            f"{result['matched_count']} kayıt filtrelenerek "
            f"'{result['item_title']}' katmanı yayınlandı."
        ),
        "osm_layer": {
            **result,
            "place": f"{result['source_item_title']} filtresi",
            "dataset": "filtered_roads",
            "found_count": result["matched_count"],
            "roads_preview": [],
        },
    }


def _execute_layer_filter_preview(
    session: ChatSession,
    llm_response: dict[str, Any],
) -> dict[str, Any]:
    params = llm_response.get("filter_params") or {}
    owner_only = bool(params.get("mine", params.get("owner_only", True)))

    item_id, early_response = _resolve_item_for_action(
        session=session,
        item_id=params.get("item_id"),
        item_title=params.get("item_title"),
        owner_only=owner_only,
        item_type=params.get("item_type"),
        question_id="filter_item_pick",
        action_message="Hangi katmanda filtre önizlemesi yapılsın?",
    )

    if early_response:
        if early_response.get("type") == "question":
            session.pending_filter = params
        return early_response

    assert item_id
    result = _run_filter_preview(item_id, params)
    if result.get("type") == "filter_preview":
        session.pending_filter = {**params, "item_id": item_id}
    return result


def _execute_layer_filter_publish(
    session: ChatSession,
    llm_response: dict[str, Any],
) -> dict[str, Any]:
    params = llm_response.get("filter_params") or {}
    item_id = params.get("item_id")
    owner_only = bool(params.get("mine", params.get("owner_only", True)))

    if not item_id:
        resolved_id, early_response = _resolve_item_for_action(
            session=session,
            item_id=None,
            item_title=params.get("item_title"),
            owner_only=owner_only,
            item_type=params.get("item_type"),
            question_id="filter_item_pick",
            action_message="Hangi katman filtrelenecek?",
        )
        if early_response:
            return early_response
        item_id = resolved_id

    assert item_id
    return _run_filter_publish(item_id, params)


def _filter_params_to_spatial(params: dict[str, Any]) -> dict[str, Any]:
    """Eski min_length filtresini spatial parametrelerine çevirir."""
    return {
        "target_filters": [{"op": "min_length", "distance_m": float(params.get("min_length_m") or 30)}],
        "relation": "all",
        "preview_limit": int(params.get("preview_limit") or 25),
        "layer_index": int(params.get("layer_index") or 0),
    }


def _run_spatial_analysis(item_id: str, spatial_params: dict[str, Any]) -> dict[str, Any]:
    try:
        preview = execute_spatial_analysis(spatial_params, item_id=item_id)
    except (SpatialError, GISError) as exc:
        return {"type": "message", "message": str(exc)}

    analysis = preview.get("analysis", {})
    label = analysis.get("label") or preview.get("filter", {}).get("label", "")
    return {
        "type": "spatial_preview",
        "message": (
            f"{preview['item_title']} katmanında {preview['total_features']} kayıttan "
            f"{preview['matched_count']} tanesi seçilen analize uyuyor. {label}"
        ),
        "spatial_preview": preview,
        "spatial_params": spatial_params,
        "map_hint": "Sonuçları haritada görmek için 'haritada göster' yazabilir veya sağ paneldeki butonu kullanabilirsiniz.",
    }


def _run_spatial_map(item_id: str, spatial_params: dict[str, Any]) -> dict[str, Any]:
    try:
        map_data = execute_spatial_map(spatial_params, item_id=item_id)
    except (SpatialError, GISError) as exc:
        return {"type": "message", "message": str(exc)}

    if map_data["matched_count"] == 0:
        return {
            "type": "message",
            "message": "Haritada gösterilecek kayıt bulunamadı.",
        }

    shown = map_data["map_feature_count"]
    total = map_data["matched_count"]
    extra = f" (ilk {shown} kayıt)" if shown < total else ""
    return {
        "type": "map_preview",
        "message": (
            f"{map_data['item_title']} — {map_data['matched_count']} kayıt haritada açılıyor{extra}."
        ),
        "map_preview": map_data,
        "spatial_params": spatial_params,
    }


def _execute_portal_spatial_analysis(
    session: ChatSession,
    llm_response: dict[str, Any],
) -> dict[str, Any]:
    params = llm_response.get("spatial_params") or {}
    owner_only = bool(params.get("mine", params.get("owner_only", True)))

    item_id, early_response = _resolve_item_for_action(
        session=session,
        item_id=params.get("item_id"),
        item_title=params.get("item_title"),
        owner_only=owner_only,
        item_type=params.get("item_type"),
        question_id="spatial_item_pick",
        action_message="Coğrafi analiz hangi katmanda yapılsın?",
    )

    if early_response:
        if early_response.get("type") == "question":
            session.pending_spatial = params
        return early_response

    assert item_id
    result = _run_spatial_analysis(item_id, params)
    if result.get("type") == "spatial_preview":
        session.pending_spatial = {**params, "item_id": item_id}
    return result


def _execute_portal_spatial_map(
    session: ChatSession,
    llm_response: dict[str, Any],
) -> dict[str, Any]:
    params = llm_response.get("spatial_params") or session.pending_spatial or {}
    if not params:
        return {
            "type": "message",
            "message": "Önce bir coğrafi analiz yapın, ardından haritada gösterebilirim.",
        }

    owner_only = bool(params.get("mine", params.get("owner_only", True)))
    item_id = params.get("item_id")

    if not item_id:
        item_id, early_response = _resolve_item_for_action(
            session=session,
            item_id=None,
            item_title=params.get("item_title"),
            owner_only=owner_only,
            item_type=params.get("item_type"),
            question_id="spatial_item_pick",
            action_message="Harita önizlemesi hangi katman için açılsın?",
        )
        if early_response:
            if early_response.get("type") == "question":
                session.pending_spatial = params
            return early_response

    assert item_id
    result = _run_spatial_map(item_id, params)
    if result.get("type") == "map_preview":
        session.pending_spatial = {**params, "item_id": item_id}
    return result


def _prepare_append_field_mapping(
    session: ChatSession,
    item_id: str,
    *,
    layer_index: int = 0,
) -> dict[str, Any]:
    """Katman seçildikten sonra alan eşleştirme ekranı döner."""
    if not session.excel_bytes or not session.schema:
        session.pending_append = False
        return {"type": "message", "message": "Eklenecek veri bulunamadı. Önce Excel/CSV yükleyin."}

    try:
        from gis_manager import connect_gis

        gis = connect_gis()
        item = gis.content.get(item_id)
        if not item:
            raise GISError(f"İçerik bulunamadı: {item_id}")
        layer_fields = list_layer_mapping_fields(item_id, layer_index)
    except GISError as exc:
        return {"type": "message", "message": str(exc)}

    review = build_field_mapping_review(
        session.schema.get("fields", []),
        layer_fields,
        item_id=item_id,
        item_title=item.title,
        layer_index=layer_index,
    )

    session.pending_append = False
    session.append_target_item_id = item_id
    session.append_layer_index = layer_index

    return {
        "type": "append_field_mapping",
        "message": (
            f"'{item.title}' katmanı için alan eşleştirmesi hazır "
            f"({review['matched_count']}/{review['total_source_fields']} otomatik eşleşti). "
            "Kontrol edip onaylayın."
        ),
        "field_mapping": review,
        "phase": session.phase.value,
    }


def _run_excel_append(
    session: ChatSession,
    item_id: str,
    *,
    column_mapping: Optional[dict[str, str]] = None,
    layer_index: int = 0,
) -> dict[str, Any]:
    """Oturumdaki tabular veriyi mevcut katmana ekler."""
    if not session.excel_bytes or not session.excel_filename:
        session.pending_append = False
        session.append_target_item_id = None
        return {"type": "message", "message": "Eklenecek veri bulunamadı. Önce Excel/CSV yükleyin."}

    try:
        gdf = excel_bytes_to_geodataframe(
            session.excel_bytes,
            session.schema or {},
            session.excel_filename,
            full_schema=session.excel_full_schema,
        )
        result = append_geodataframe_to_layer(
            item_id,
            gdf,
            layer_index,
            column_mapping=column_mapping,
        )
    except (ExcelImportError, GISError) as exc:
        return {"type": "message", "message": str(exc)}

    session.pending_append = False
    session.append_target_item_id = None
    session.excel_bytes = None
    session.excel_filename = None
    session.excel_full_schema = None
    session.schema = None
    session.phase = SessionPhase.DONE

    return {
        "type": "append_results",
        "message": (
            f"{result['added_count']} kayıt '{result['item_title']}' katmanına eklendi. "
            f"Toplam kayıt: {result['total_count']}."
        ),
        "append": result,
        "phase": session.phase.value,
    }


def confirm_append_with_mapping(
    session_id: str,
    item_id: str,
    field_mapping: dict[str, str],
    layer_index: int = 0,
) -> dict[str, Any]:
    """Onaylanmış alan eşleştirmesiyle veriyi katmana ekler."""
    session = get_session(session_id)

    if session.append_target_item_id and session.append_target_item_id != item_id:
        raise ValueError("Katman seçimi oturumla uyuşmuyor.")

    cleaned_mapping = {
        source: (target or "").strip()
        for source, target in field_mapping.items()
        if (target or "").strip()
    }
    if not cleaned_mapping:
        raise ValueError("En az bir alan eşleştirmesi gerekli.")

    return _run_excel_append(
        session,
        item_id,
        column_mapping=cleaned_mapping,
        layer_index=layer_index,
    )


def _handle_pending_append(session: ChatSession, user_text: str) -> dict[str, Any]:
    """Bekleyen katman ekleme işlemini çözer."""
    item_id, early = _resolve_item_for_action(
        session=session,
        item_id=None,
        item_title=user_text.strip(),
        owner_only=True,
        item_type="Feature Layer",
        question_id="append_item_pick",
        action_message="Veriler hangi katmana eklensin?",
    )
    if early:
        return early
    assert item_id
    return _prepare_append_field_mapping(session, item_id)


def send_message(session_id: str, user_text: str) -> dict[str, Any]:
    """Kullanıcı mesajını işler ve asistan yanıtını döner."""
    session = get_session(session_id)
    _touch_session(session)
    session.messages.append(ChatMessage(role="user", content=user_text))

    processed_text = expand_mentions_in_message(
        user_text,
        active_datastore=_active_datastore_item(session) if session.active_datastore_name else None,
        active_layer=_active_layer_item(session),
        datastore_items=session.last_datastore_items or [],
        layer_items=session.last_portal_items or [],
    )

    if session.pending_append:
        llm_response = _handle_pending_append(session, processed_text)
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
        )
        return _format_response(session, llm_response)

    if session.pending_rename:
        item_id = session.pending_rename.get("item_id") or session.last_layer_item_id
        session.pending_rename = None
        if not item_id:
            llm_response = {"type": "message", "message": "Yeniden adlandırılacak katman bulunamadı."}
        else:
            llm_response = _run_layer_rename(item_id, user_text, session)
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
        )
        return _format_response(session, llm_response)

    if session.pending_poi_place and session.pending_poi_place.get("category"):
        if not looks_like_question_answer(user_text):
            ctx = session.pending_poi_place
            session.pending_poi_place = None
            place = match_known_place(user_text) or user_text.strip()
            if place:
                llm_response = _run_poi_from_place_context(session, ctx, place)
                session.messages.append(
                    ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
                )
                return _format_response(session, llm_response)

    direct_portal = _try_direct_portal_list(session, processed_text)
    if direct_portal:
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(direct_portal, ensure_ascii=False))
        )
        return _format_response(session, direct_portal)

    context_reply = _try_dialog_context_continuation(session, processed_text)
    if context_reply:
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(context_reply, ensure_ascii=False))
        )
        return _format_response(session, context_reply)

    if not parse_layer_design_intent(processed_text):
        direct_poi = _try_direct_geo_request(session, processed_text)
        if direct_poi:
            if direct_poi.get("type") == "saved_command_run":
                cmd = direct_poi["command"]
                if cmd.get("action") == SHAPEFILE_UPLOAD_ACTION:
                    session.messages.append(
                        ChatMessage(
                            role="assistant",
                            content=json.dumps(build_shapefile_upload_response(), ensure_ascii=False),
                        )
                    )
                    return _format_response(session, build_shapefile_upload_response())
                cmd_text = cmd["text"]
                session.messages.pop()
                return send_message(session_id, cmd_text)
            if direct_poi.get("type") == "session_resumed":
                session.messages.pop()
                restored = get_session(direct_poi["session_id"])
                restored.messages.append(
                    ChatMessage(role="assistant", content=json.dumps(direct_poi, ensure_ascii=False))
                )
                return _format_response(restored, direct_poi)
            session.messages.append(
                ChatMessage(role="assistant", content=json.dumps(direct_poi, ensure_ascii=False))
            )
            return _format_response(session, direct_poi)

    llm_response = _call_llm(_session_to_api_messages(session), session=session)
    response_type = llm_response.get("type", "message")

    if response_type == "portal_search":
        llm_response = _execute_portal_search(llm_response, session=session)
        response_type = llm_response.get("type", "message")

    if response_type == "portal_item_detail":
        llm_response = _execute_portal_item_detail(llm_response)
        response_type = llm_response.get("type", "message")

    if response_type == "portal_layer_query":
        llm_response = _execute_portal_layer_query(session, llm_response)
        response_type = llm_response.get("type", "message")

    if response_type == "portal_layer_seed":
        llm_response = _execute_portal_layer_seed(session, llm_response)
        response_type = llm_response.get("type", "message")

    if response_type == "portal_layer_field_update":
        llm_response = _execute_portal_layer_field_update(session, llm_response)
        response_type = llm_response.get("type", "message")

    if response_type == "portal_poi_search":
        llm_response = _execute_portal_poi_search(session, llm_response)
        response_type = llm_response.get("type", "message")

    if response_type == "portal_poi_import":
        llm_response = _execute_portal_poi_import(session, llm_response)
        response_type = llm_response.get("type", "message")

    if response_type == "portal_osm_layer":
        osm_params = llm_response.get("osm_params") or {}
        llm_response = _run_osm_layer_create(osm_params)
        if llm_response.get("type") == "osm_layer_results":
            layer = llm_response.get("osm_layer") or {}
            if layer.get("item_id"):
                _remember_layer_context(session, layer["item_id"], layer.get("item_title") or "")
        response_type = llm_response.get("type", "message")

    if response_type == "layer_filter_preview":
        llm_response = _execute_layer_filter_preview(session, llm_response)
        response_type = llm_response.get("type", "message")

    if response_type == "portal_spatial_analysis":
        llm_response = _execute_portal_spatial_analysis(session, llm_response)
        response_type = llm_response.get("type", "message")

    if response_type == "portal_spatial_map":
        llm_response = _execute_portal_spatial_map(session, llm_response)
        response_type = llm_response.get("type", "message")

    if response_type == "portal_data_quality":
        llm_response = _execute_portal_data_quality(session, llm_response)
        response_type = llm_response.get("type", "message")

    if response_type == "portal_layer_summary":
        llm_response = _execute_portal_layer_summary(session, llm_response)
        response_type = llm_response.get("type", "message")

    if response_type == "portal_field_breakdown":
        llm_response = _execute_portal_field_breakdown(session, llm_response)
        response_type = llm_response.get("type", "message")

    if response_type == "portal_layer_export":
        llm_response = _execute_portal_layer_export(session, llm_response)
        response_type = llm_response.get("type", "message")

    if response_type == "portal_layer_delete":
        llm_response = _execute_portal_layer_delete(session, llm_response)
        response_type = llm_response.get("type", "message")

    if response_type == "portal_layer_rename":
        llm_response = _execute_portal_layer_rename(session, llm_response)
        response_type = llm_response.get("type", "message")

    if response_type == "layer_filter_publish":
        llm_response = _execute_layer_filter_publish(session, llm_response)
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

    if question_id == "item_pick" and selected_ids:
        selected_id = selected_ids[0]
        label = selected_id
        session.messages.append(
            ChatMessage(role="user", content=f"[Soru: {question_id}] Seçilen: {label}")
        )
        llm_response = _show_item_detail(session, selected_id)
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
        )
        return _format_response(session, llm_response)

    if question_id == "query_item_pick" and selected_ids and session.pending_query:
        selected_id = selected_ids[0]
        query_params = session.pending_query
        session.pending_query = None
        session.messages.append(
            ChatMessage(role="user", content=f"[Soru: {question_id}] Seçilen: {selected_id}")
        )
        llm_response = _run_layer_query(selected_id, query_params)
        if llm_response.get("type") == "query_results":
            query = llm_response.get("query") or {}
            _remember_layer_context(session, selected_id, query.get("item_title") or "")
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
        )
        return _format_response(session, llm_response)

    if question_id == "seed_item_pick" and selected_ids and session.pending_seed:
        selected_id = selected_ids[0]
        seed_params = session.pending_seed
        session.pending_seed = None
        session.messages.append(
            ChatMessage(role="user", content=f"[Soru: {question_id}] Seçilen: {selected_id}")
        )
        llm_response = _run_layer_seed(selected_id, seed_params)
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
        )
        return _format_response(session, llm_response)

    if question_id == "append_item_pick" and selected_ids and session.excel_bytes:
        selected_id = selected_ids[0]
        session.messages.append(
            ChatMessage(role="user", content=f"[Soru: {question_id}] Seçilen: {selected_id}")
        )
        llm_response = _prepare_append_field_mapping(session, selected_id)
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
        )
        return _format_response(session, llm_response)

    if question_id == "field_item_pick" and selected_ids and session.pending_field_update:
        selected_id = selected_ids[0]
        field_params = session.pending_field_update
        session.pending_field_update = None
        session.messages.append(
            ChatMessage(role="user", content=f"[Soru: {question_id}] Seçilen: {selected_id}")
        )
        llm_response = _run_layer_field_update(selected_id, field_params)
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
        )
        return _format_response(session, llm_response)

    if question_id == "poi_name_pick" and selected_ids and session.last_poi_results:
        selected_name = selected_ids[0]
        session.messages.append(
            ChatMessage(role="user", content=f"[Soru: {question_id}] Seçilen: {selected_name}")
        )
        match = find_poi_by_name(session.last_poi_results, selected_name)
        if not match:
            llm_response = {"type": "message", "message": f"'{selected_name}' listede bulunamadı."}
        else:
            preview = build_poi_highlight_preview(match, session.last_poi_results)
            llm_response = {
                "type": "poi_lookup_results",
                "message": f"{match['name']} haritada işaretlendi.",
                "poi_lookup": match,
                "map_preview": preview,
            }
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
        )
        return _format_response(session, llm_response)

    if question_id in {"poi_category", "poi_place"} and selected_ids:
        selected = selected_ids[0]
        session.messages.append(
            ChatMessage(role="user", content=f"[Soru: {question_id}] Seçilen: {selected}")
        )
        if question_id == "poi_category":
            category = _resolve_poi_category_choice(selected)
            if not category:
                llm_response = {
                    "type": "message",
                    "message": f"Desteklenmeyen POI kategorisi: {selected}.",
                }
            else:
                pending = session.pending_poi_place or {}
                ctx = {
                    **pending,
                    "category": category,
                    "import": bool(pending.get("import")),
                    "source": pending.get("source") or _resolve_poi_source(None),
                }
                session.pending_poi_place = ctx
                if session.last_poi_place:
                    session.pending_poi_place = None
                    llm_response = _run_poi_from_place_context(session, ctx, session.last_poi_place)
                else:
                    llm_response = _build_poi_place_question(
                        category,
                        import_mode=ctx["import"],
                        source=ctx["source"],
                    )
        else:
            ctx = session.pending_poi_place
            if not ctx or not ctx.get("category"):
                llm_response = {
                    "type": "message",
                    "message": "Önce POI kategorisi seçin (ör. market, eczane, kafe).",
                }
            elif selected == "custom":
                llm_response = {
                    "type": "message",
                    "message": "Lütfen yer adını yazın (ör. Talas, Kayseri veya Hünat Mahallesi, Melikgazi).",
                }
            else:
                place = _resolve_poi_place_choice(selected)
                if not place:
                    llm_response = {
                        "type": "message",
                        "message": "Lütfen yer adını yazın (ör. Talas, Kayseri veya Hünat Mahallesi, Melikgazi).",
                    }
                else:
                    session.pending_poi_place = None
                    llm_response = _run_poi_from_place_context(session, ctx, place)
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
        )
        return _format_response(session, llm_response)

    if question_id == "poi_place_pick" and selected_ids and session.pending_poi_place:
        selected = selected_ids[0]
        ctx = session.pending_poi_place
        session.pending_poi_place = None
        session.messages.append(
            ChatMessage(role="user", content=f"[Soru: {question_id}] Seçilen: {selected}")
        )
        if selected == "custom":
            session.pending_poi_place = ctx
            llm_response = {
                "type": "message",
                "message": "Lütfen yer adını yazın (ör. Talas, Kayseri veya Hünat Mahallesi, Melikgazi).",
            }
        else:
            place = _resolve_poi_place_choice(selected)
            if not place:
                session.pending_poi_place = ctx
                llm_response = {
                    "type": "message",
                    "message": "Lütfen yer adını yazın (ör. Talas, Kayseri veya Hünat Mahallesi, Melikgazi).",
                }
            else:
                llm_response = _run_poi_from_place_context(session, ctx, place)
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
        )
        return _format_response(session, llm_response)

    if question_id == "delete_item_confirm" and selected_ids and session.pending_delete:
        selected = selected_ids[0]
        pending = session.pending_delete
        session.pending_delete = None
        session.messages.append(
            ChatMessage(role="user", content=f"[Soru: {question_id}] Seçilen: {selected}")
        )
        if selected == "confirm_delete":
            llm_response = _run_layer_delete(pending["item_id"])
        else:
            llm_response = {"type": "message", "message": "Silme işlemi iptal edildi."}
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
        )
        return _format_response(session, llm_response)

    if question_id == "poi_item_pick" and selected_ids and session.pending_poi:
        selected_id = selected_ids[0]
        poi_params = session.pending_poi
        session.pending_poi = None
        session.messages.append(
            ChatMessage(role="user", content=f"[Soru: {question_id}] Seçilen: {selected_id}")
        )
        llm_response = _run_poi_import(selected_id, poi_params)
        _store_poi_results(session, llm_response)
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
        )
        return _format_response(session, llm_response)

    if question_id == "gis_ops_item_pick" and selected_ids:
        selected_id = selected_ids[0]
        pending = session.pending_gis_ops
        session.pending_gis_ops = None
        session.messages.append(
            ChatMessage(role="user", content=f"[Soru: {question_id}] Seçilen: {selected_id}")
        )
        params: dict[str, Any] = {"layer_index": 0}
        op: Optional[str] = None
        if pending:
            if pending.get("admin_op"):
                op = pending["admin_op"]
                params = {**(pending.get("admin_params") or {}), **params}
            elif pending.get("intent"):
                intent = pending["intent"]
                op = intent.get("op")
                if intent.get("field"):
                    params["field"] = intent["field"]
                if intent.get("where"):
                    params["where"] = intent["where"]
                if intent.get("where"):
                    params["where"] = intent["where"]
                if intent.get("mode"):
                    params["mode"] = intent["mode"]
            else:
                op_map = {
                    "portal_data_quality": "data_quality",
                    "portal_layer_summary": "summary",
                    "portal_field_breakdown": "field_breakdown",
                    "portal_layer_export": "export",
                }
                op = op_map.get(pending.get("type", ""))
                params = {**(pending.get("ops_params") or {}), **params}

        _remember_layer_context(session, selected_id, params.get("item_title") or "")
        if op == "data_quality":
            llm_response = _run_data_quality(selected_id, params)
        elif op == "summary":
            llm_response = _run_layer_summary(selected_id, params)
        elif op == "field_breakdown":
            llm_response = _run_field_breakdown(selected_id, params)
        elif op == "thematic_map":
            llm_response = _run_thematic_map(selected_id, params, session)
        elif op == "thematic_apply":
            llm_response = _run_thematic_apply(selected_id, params, session)
        elif op == "export":
            llm_response = _run_layer_export(selected_id, params)
        elif op == "geometry_field":
            mode = params.get("mode", "geometry_area_m2")
            field_name = params.get("field") or ("alan_m2" if mode == "geometry_area_m2" else "uzunluk_m")
            alias = "Alan (m²)" if mode == "geometry_area_m2" else "Uzunluk (m)"
            llm_response = _run_layer_field_update(
                selected_id,
                {
                    "layer_index": 0,
                    "field": {
                        "name": field_name,
                        "alias": alias,
                        "type": "esriFieldTypeDouble",
                    },
                    "populate": {"mode": mode},
                    "add_field": True,
                },
            )
        elif op == "delete":
            title = params.get("item_title") or ""
            try:
                title = title or get_portal_item_detail(selected_id).get("title", "")
            except GISError:
                pass
            llm_response = _run_layer_delete_request(selected_id, title, session)
        elif op == "rename":
            new_title = params.get("new_title")
            if not new_title:
                session.pending_rename = {"item_id": selected_id}
                llm_response = {"type": "message", "message": "Yeni katman adını yazın."}
            else:
                llm_response = _run_layer_rename(selected_id, new_title, session)
        else:
            llm_response = _run_layer_summary(selected_id, params)

        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
        )
        return _format_response(session, llm_response)

    if question_id == "filter_item_pick" and selected_ids and session.pending_filter:
        selected_id = selected_ids[0]
        filter_params = {**session.pending_filter, "item_id": selected_id}
        session.messages.append(
            ChatMessage(role="user", content=f"[Soru: {question_id}] Seçilen: {selected_id}")
        )
        llm_response = _run_filter_preview(selected_id, filter_params)
        if llm_response.get("type") == "filter_preview":
            session.pending_filter = filter_params
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
        )
        return _format_response(session, llm_response)

    if question_id == "spatial_item_pick" and selected_ids and session.pending_spatial:
        selected_id = selected_ids[0]
        spatial_params = {**session.pending_spatial, "item_id": selected_id}
        session.messages.append(
            ChatMessage(role="user", content=f"[Soru: {question_id}] Seçilen: {selected_id}")
        )
        llm_response = _run_spatial_analysis(selected_id, spatial_params)
        if llm_response.get("type") == "spatial_preview":
            session.pending_spatial = spatial_params
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
        )
        return _format_response(session, llm_response)

    if question_id == "filter_publish_confirm" and selected_ids and session.pending_filter:
        selected = selected_ids[0]
        filter_params = session.pending_filter
        session.messages.append(
            ChatMessage(role="user", content=f"[Soru: {question_id}] Seçilen: {selected}")
        )
        if selected == "publish":
            llm_response = _run_filter_publish(filter_params["item_id"], filter_params)
        else:
            llm_response = {
                "type": "message",
                "message": "Önizleme tamamlandı, yayınlama yapılmadı.",
            }
        session.pending_filter = None
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
        )
        return _format_response(session, llm_response)

    if not selected_ids:
        llm_response = {"type": "message", "message": "Bir seçenek seçmelisiniz."}
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(llm_response, ensure_ascii=False))
        )
        return _format_response(session, llm_response)

    labels = ", ".join(selected_ids)
    return send_message(session_id, f"[Soru: {question_id}] Seçilen: {labels}")


def confirm_excel_coordinates(
    session_id: str,
    lat_column: str,
    lon_column: str,
    *,
    source_epsg: Optional[int] = None,
) -> dict[str, Any]:
    """Oturumda bekleyen dosya için koordinat sütunlarını onaylar."""
    session = get_session(session_id)
    if not session.excel_bytes or not session.excel_filename:
        raise ValueError("Koordinat eşleştirmesi için yüklü dosya bulunamadı.")

    session.pending_coord_mapping = False
    session.import_lat_column = lat_column
    session.import_lon_column = lon_column
    session.import_source_epsg = source_epsg
    return process_excel_upload(
        session_id,
        session.excel_bytes,
        session.excel_filename,
        lat_column=lat_column,
        lon_column=lon_column,
        source_epsg=source_epsg,
    )


def confirm_excel_columns(
    session_id: str,
    columns: list[dict[str, Any]],
    *,
    label_column: Optional[str] = None,
    lat_column: Optional[str] = None,
    lon_column: Optional[str] = None,
    source_epsg: Optional[int] = None,
) -> dict[str, Any]:
    """Sütun eşleştirmesini onaylayıp önizlemeye geçer."""
    session = get_session(session_id)
    if not session.excel_bytes or not session.excel_filename:
        raise ValueError("Sütun eşleştirmesi için yüklü dosya bulunamadı.")

    session.pending_column_mapping = False
    return process_excel_upload(
        session_id,
        session.excel_bytes,
        session.excel_filename,
        lat_column=lat_column or session.import_lat_column,
        lon_column=lon_column or session.import_lon_column,
        source_epsg=source_epsg or session.import_source_epsg,
        column_config=columns,
        label_column=label_column,
        skip_column_mapping=True,
    )


def process_excel_upload(
    session_id: str,
    data: bytes,
    filename: str,
    service_name: Optional[str] = None,
    *,
    lat_column: Optional[str] = None,
    lon_column: Optional[str] = None,
    source_epsg: Optional[int] = None,
    column_config: Optional[list[dict[str, Any]]] = None,
    label_column: Optional[str] = None,
    skip_column_mapping: bool = False,
) -> dict[str, Any]:
    """Excel/CSV/GeoJSON/Shapefile dosyasını analiz eder, şemayı oturuma yazar ve önizleme döner."""
    session = get_session(session_id)

    if is_geospatial_filename(filename):
        try:
            preview = parse_geospatial_preview(
                data,
                filename,
                service_name=service_name,
                column_config=column_config,
                label_column=label_column,
            )
        except ExcelImportError as exc:
            return {"type": "message", "message": str(exc)}
    else:
        try:
            df = read_tabular_bytes(data, filename)
        except ExcelImportError as exc:
            return {"type": "message", "message": str(exc)}

        resolved_lat = lat_column or session.import_lat_column
        resolved_lon = lon_column or session.import_lon_column
        if not resolved_lat or not resolved_lon:
            auto_lat, auto_lon = detect_coordinate_columns(list(df.columns))
            resolved_lat = resolved_lat or auto_lat
            resolved_lon = resolved_lon or auto_lon

        if not resolved_lat or not resolved_lon:
            session.excel_bytes = data
            session.excel_filename = filename
            session.pending_coord_mapping = True
            mapping = build_coordinate_mapping_payload(df, filename)
            return {
                "type": "coordinate_mapping_required",
                "session_id": session.id,
                "message": (
                    "Koordinat sütunları otomatik bulunamadı. "
                    "Lütfen enlem (Y) ve boylam (X) sütunlarını seçin."
                ),
                "coordinate_mapping": mapping,
                "phase": session.phase.value,
            }

        if not skip_column_mapping and column_config is None:
            session.excel_bytes = data
            session.excel_filename = filename
            session.import_lat_column = resolved_lat
            session.import_lon_column = resolved_lon
            session.import_source_epsg = source_epsg
            session.pending_column_mapping = True
            column_payload = build_column_mapping_payload(df, resolved_lat, resolved_lon, filename)
            return {
                "type": "column_mapping_required",
                "session_id": session.id,
                "message": (
                    "Sütun eşleştirmesini kontrol edin: hangi alanlar katmana dahil edilsin, "
                    "etiket sütunu hangisi olsun?"
                ),
                "column_mapping": column_payload,
                "phase": session.phase.value,
            }

        try:
            preview = parse_excel_preview(
                data,
                filename,
                service_name=service_name,
                lat_column=resolved_lat,
                lon_column=resolved_lon,
                source_epsg=source_epsg or session.import_source_epsg,
                df=df,
                column_config=column_config,
                label_column=label_column,
            )
        except ExcelImportError as exc:
            return {"type": "message", "message": str(exc)}

    session.pending_coord_mapping = False
    session.pending_column_mapping = False

    schema = preview["schema"]
    try:
        if schema.get("fields"):
            validated = _validate_schema(schema)
        else:
            validated = {
                "service_name": schema["service_name"],
                "geometry_type": schema["geometry_type"],
                "fields": [],
            }
    except SchemaValidationError as exc:
        return {"type": "message", "message": str(exc)}

    session.excel_bytes = data
    session.excel_filename = filename
    session.excel_full_schema = preview["full_schema"]
    session.last_excel_preview = preview.get("excel_preview") or {
        "filename": preview["filename"],
        "row_count": preview["row_count"],
        "imported_count": preview["imported_count"],
        "skipped_count": preview.get("skipped_count", 0),
        "import_type": preview.get("import_type"),
        "geometry_type": preview.get("geometry_type"),
        "coord_mode_label": preview.get("coord_mode_label"),
        "preview_rows": preview.get("preview_rows", []),
    }
    session.schema = validated
    session.phase = SessionPhase.SCHEMA_REVIEW

    if preview.get("import_type") == "geospatial":
        geom_label = preview.get("geometry_type", "esriGeometryPoint")
        message = (
            f"{filename} dosyasından {preview['imported_count']} coğrafi kayıt okundu "
            f"({geom_label}). Katman şeması hazır; onaylayıp yayınlayabilirsiniz."
        )
    else:
        coord_info = preview.get("coord_mode_label") or "WGS84"
        message = (
            f"{filename} dosyasından {preview['imported_count']} kayıt okundu "
            f"({preview['lat_column']} / {preview['lon_column']}, {coord_info}). "
            f"Katman şeması hazır; onaylayıp yayınlayabilirsiniz."
        )
        if preview["skipped_count"]:
            message += f" {preview['skipped_count']} satır geçersiz koordinat nedeniyle atlandı."

    return {
        "type": "excel_preview",
        "session_id": session.id,
        "message": message,
        "schema": validated,
        "map_preview": preview.get("map_preview"),
        "excel_preview": {
            "filename": preview["filename"],
            "row_count": preview["row_count"],
            "imported_count": preview["imported_count"],
            "skipped_count": preview.get("skipped_count", 0),
            "import_type": preview.get("import_type", "tabular"),
            "geometry_type": preview.get("geometry_type"),
            "lat_column": preview.get("lat_column"),
            "lon_column": preview.get("lon_column"),
            "coord_mode": preview.get("coord_mode"),
            "coord_mode_label": preview.get("coord_mode_label"),
            "source_epsg": preview.get("source_epsg"),
            "columns": preview.get("columns", []),
            "preview_rows": preview.get("preview_rows", []),
        },
        "phase": session.phase.value,
        "publish_summary": build_publish_summary(session),
        "confirmation": get_confirmation_options(),
    }


def publish_session_schema(session_id: str, publish_mode: str) -> dict[str, Any]:
    """Oturumdaki şemayı (Excel verisi varsa birlikte) yayınlar."""
    session = get_session(session_id)

    if session.phase != SessionPhase.PUBLISHING or not session.schema:
        raise ValueError("Oturum yayınlamaya hazır değil.")

    schema = session.schema
    has_excel = bool(session.excel_bytes and session.excel_filename)

    if publish_mode == "registered_db":
        if session.active_datastore_name:
            from registered_publish_manager import update_registered_datastore

            update_registered_datastore(session.active_datastore_name, enable_mode=True)
        if has_excel:
            gdf = excel_bytes_to_geodataframe(
                session.excel_bytes,
                schema,
                session.excel_filename,
                full_schema=session.excel_full_schema,
            )
        else:
            gdf = None
        publish_result = publish_from_registered_database(schema, gdf)
        session.phase = SessionPhase.DONE
        session.excel_bytes = None
        session.excel_filename = None
        session.excel_full_schema = None
        return {
            "success": True,
            "service_url": publish_result.get("service_url"),
            "publish_mode": "registered_db",
            "database": publish_result.get("database"),
            "datastore_path": publish_result.get("datastore_path"),
            "phase": session.phase.value,
            "imported_count": publish_result.get("inserted_count", 0),
            "feature_count": publish_result.get("feature_count", 0),
            "live_sync": publish_result.get("live_sync", False),
            "publish_status": publish_result.get("publish_status"),
            "message": publish_result.get("message"),
            "item_id": publish_result.get("item_id"),
        }

    if publish_mode == "postgis":
        db_info = test_connection()
        create_table_from_schema(schema)
        if has_excel:
            gdf = excel_bytes_to_geodataframe(
                session.excel_bytes,
                schema,
                session.excel_filename,
                full_schema=session.excel_full_schema,
            )
            load_geodataframe_to_table(schema, gdf)
        service_url = publish_from_database(schema)
        session.phase = SessionPhase.DONE
        session.excel_bytes = None
        session.excel_filename = None
        session.excel_full_schema = None
        return {
            "success": True,
            "service_url": service_url,
            "publish_mode": "postgis",
            "postgis_version": db_info["postgis_version"],
            "phase": session.phase.value,
            "imported_count": len(gdf) if has_excel else 0,
        }

    if has_excel:
        gdf = excel_bytes_to_geodataframe(
            session.excel_bytes,
            schema,
            session.excel_filename,
            full_schema=session.excel_full_schema,
        )
        publish_result = publish_geodataframe_layer(gdf, title=schema["service_name"])
        service_url = publish_result["service_url"]
        imported_count = len(gdf)
    else:
        service_url = publish_feature_layer(schema)
        imported_count = 0

    session.phase = SessionPhase.DONE
    session.excel_bytes = None
    session.excel_filename = None
    session.excel_full_schema = None
    return {
        "success": True,
        "service_url": service_url,
        "publish_mode": "arcgis",
        "phase": session.phase.value,
        "imported_count": imported_count,
        "item_id": publish_result.get("item_id") if has_excel else None,
        "item_title": publish_result.get("item_title") if has_excel else schema.get("service_name"),
    }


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
        session.excel_bytes = None
        session.excel_filename = None
        session.excel_full_schema = None
        return {
            "type": "cancelled",
            "message": "İşlem iptal edildi.",
            "phase": session.phase.value,
        }

    if action == "revise":
        note = revision_note or "Şemayı düzeltmek istiyorum."
        session.phase = SessionPhase.CHATTING
        session.schema = None
        session.excel_bytes = None
        session.excel_filename = None
        session.excel_full_schema = None
        return send_message(session_id, note)

    if action == "approve":
        if not session.schema:
            raise ValueError("Onaylanacak şema bulunamadı.")
        if publish_mode not in ("arcgis", "postgis", "registered_db", "append"):
            raise ValueError(
                "Geçersiz yayın modu. 'arcgis', 'postgis', 'registered_db' veya 'append' olmalı."
            )

        if publish_mode == "append":
            session.pending_append = True
            session.phase = SessionPhase.CHATTING
            return {
                "type": "message",
                "message": (
                    "Mevcut katmana eklemek için katman adını yazın "
                    "(ör. 'eczaneler' veya portalda görünen tam başlık)."
                ),
                "schema": session.schema,
                "phase": session.phase.value,
            }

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
                {"id": "arcgis", "label": "Sadece ArcGIS'e yayınla (hosted kopya)"},
                {"id": "postgis", "label": "PostGIS tablosu oluştur + ArcGIS'e yayınla"},
                {
                    "id": "registered_db",
                    "label": "Kayıtlı DB — PostGIS'e yaz, web'de canlı görünsün",
                },
                {"id": "append", "label": "Mevcut katmana ekle"},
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
        result["publish_summary"] = build_publish_summary(session)

    if session.last_portal_items or session.last_datastore_items or session.active_datastore_name:
        result["dialog_context"] = session_dialog_context_payload(session)

    _autosave_session(session)
    return result
