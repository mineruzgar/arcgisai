"""Çok turlu sohbet ve çoktan seçmeli onay mekanizması."""

import json
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from openai import OpenAI

from config import get_arcgis_config, get_deepseek_config, get_poi_config
from filter_manager import preview_min_length_filter, publish_min_length_filter
from spatial_manager import SpatialError, execute_spatial_analysis, execute_spatial_map, list_spatial_capabilities
from db_manager import (
    DatabaseError,
    create_table_from_schema,
    load_geodataframe_to_table,
    test_connection,
)
from excel_manager import ExcelImportError, excel_bytes_to_geodataframe, parse_excel_preview
from gis_manager import (
    GISError,
    POPULATE_MODES,
    add_feature_layer_samples,
    find_portal_item_by_title,
    get_portal_item_detail,
    publish_feature_layer,
    publish_from_database,
    publish_geodataframe_layer,
    query_feature_layer,
    search_portal_items,
    update_layer_field,
)
from poi_manager import (
    CATEGORY_LABELS,
    POIError,
    build_map_point_preview,
    build_poi_highlight_preview,
    buildings_to_geodataframe,
    fetch_osm_buildings,
    fetch_osm_roads,
    fetch_pois,
    normalize_osm_dataset,
    find_poi_by_name,
    parse_category_from_text,
    parse_map_point_intent,
    parse_poi_intent,
    parse_poi_lookup_intent,
    pois_cache_from_records,
    pois_to_layer_features,
    pois_to_map_preview,
    roads_to_geodataframe,
    sanitize_service_name,
    suggest_poi_names,
)
from llm_manager import SchemaValidationError, _validate_schema

CHAT_SYSTEM_PROMPT = """Sen bir CBS (Coğrafi Bilgi Sistemleri) asistanısın.
Kullanıcıyla doğal dilde konuşarak ArcGIS Feature Layer şeması tasarlayabilir
veya portal içeriğini (katman, harita, uygulama) arayabilirsin.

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
Örnekler:
- "100m tampon at ve kesişen yolları getir" → buffer 100 + intersects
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
- copy_field: başka alandan kopyala (source_field gerekli)
- constant: sabit değer (value gerekli)
Kullanıcı "sütun aç", "alan ekle", "streetview linki bas", "google maps linki yaz" derse portal_layer_field_update kullan.
Alan name snake_case, Türkçe karakter yok. OBJECTID alanını güncelleme.

16. "portal_spatial_map" — Analiz sonuçlarını haritada göster (yayın/işlem yapmadan):
{
  "type": "portal_spatial_map",
  "message": "Sonuçlar haritada açılıyor",
  "spatial_params": { ... portal_spatial_analysis ile aynı ... }
}
Kullanıcı "haritada göster", "haritada aç", "sonuçları haritada gör" derse kullan.
Önceki analiz varsa aynı spatial_params ile tekrar çalıştır.

17. "message" — Bilgi ver veya kullanıcıyı yönlendir:
{
  "type": "message",
  "message": "Metin içeriği"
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


def _get_chat_system_prompt() -> str:
    username = get_arcgis_config().username
    return CHAT_SYSTEM_PROMPT.replace("{PORTAL_USERNAME}", username)


def _call_llm(messages: list[dict[str, str]]) -> dict[str, Any]:
    config = get_deepseek_config()
    client = OpenAI(api_key=config.api_key, base_url=config.base_url)

    response = client.chat.completions.create(
        model="deepseek-chat",
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": _get_chat_system_prompt()}, *messages],
        temperature=0.3,
    )

    content = response.choices[0].message.content
    if not content:
        raise RuntimeError("DeepSeek API boş yanıt döndürdü.")

    return json.loads(content)


def _session_to_api_messages(session: ChatSession) -> list[dict[str, str]]:
    return [{"role": m.role, "content": m.content} for m in session.messages]


def _execute_portal_search(llm_response: dict[str, Any]) -> dict[str, Any]:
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

    return {
        "type": "search_results",
        "message": llm_response.get("message") or f"{len(items)} içerik bulundu.",
        "items": items,
        "search_params": {
            "query": resolved_query,
            "item_type": item_type,
            "mine": owner_only,
        },
    }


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
    }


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


def _try_direct_poi_lookup(session: ChatSession, user_text: str) -> Optional[dict[str, Any]]:
    """Önceki POI arama listesinden seçili kaydın konumunu gösterir."""
    intent = parse_poi_lookup_intent(user_text)
    if not intent:
        return None

    if not session.last_poi_results:
        return {
            "type": "message",
            "message": (
                "Henüz bir POI listesi yok. Önce arama yapın (ör. Melikgazi marketleri getir), "
                "sonra 'Kilomarket nerede' diye sorun."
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


def _try_direct_geo_request(session: ChatSession, user_text: str) -> Optional[dict[str, Any]]:
    """POI araması ve harita noktası isteklerini LLM olmadan işler."""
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
        cat_label = CATEGORY_LABELS.get(intent["category"], intent["category"])
        session.pending_poi_place = {
            "category": intent["category"],
            "import": intent["import"],
            "source": intent["source"],
        }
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

        publish_result = publish_geodataframe_layer(gdf, title=layer_title)
    except POIError as exc:
        return {"type": "message", "message": str(exc)}
    except GISError as exc:
        return {"type": "message", "message": str(exc)}

    return {
        "type": "osm_layer_results",
        "message": (
            f"{place} bölgesinden {len(features)} {feature_label} çekildi ve "
            f"'{publish_result['item_title']}' katmanı olarak yayınlandı."
        ),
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


def send_message(session_id: str, user_text: str) -> dict[str, Any]:
    """Kullanıcı mesajını işler ve asistan yanıtını döner."""
    session = get_session(session_id)
    session.messages.append(ChatMessage(role="user", content=user_text))

    direct_poi = _try_direct_geo_request(session, user_text)
    if direct_poi:
        session.messages.append(
            ChatMessage(role="assistant", content=json.dumps(direct_poi, ensure_ascii=False))
        )
        return _format_response(session, direct_poi)

    llm_response = _call_llm(_session_to_api_messages(session))
    response_type = llm_response.get("type", "message")

    if response_type == "portal_search":
        llm_response = _execute_portal_search(llm_response)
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

    if question_id == "poi_place_pick" and selected_ids and session.pending_poi_place:
        selected = selected_ids[0]
        ctx = session.pending_poi_place
        session.pending_poi_place = None
        session.messages.append(
            ChatMessage(role="user", content=f"[Soru: {question_id}] Seçilen: {selected}")
        )
        if selected == "custom":
            llm_response = {
                "type": "message",
                "message": "Lütfen yer adını yazın (ör. Talas, Kayseri veya Hünat Mahallesi, Melikgazi).",
            }
        else:
            place_labels = {
                "talas": "Talas, Kayseri",
                "melikgazi": "Melikgazi, Kayseri",
                "kocasinan": "Kocasinan, Kayseri",
            }
            place = place_labels.get(selected, selected)
            session.last_poi_place = place
            params = {
                "place": place,
                "category": ctx["category"],
                "source": ctx["source"],
            }
            if ctx.get("import"):
                llm_response = _execute_portal_poi_import(
                    session,
                    {"type": "portal_poi_import", "poi_params": params},
                )
            else:
                llm_response = _execute_portal_poi_search(
                    session,
                    {"type": "portal_poi_search", "poi_params": params},
                )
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

    labels = ", ".join(selected_ids)
    answer_text = f"[Soru: {question_id}] Seçilen: {labels}"
    return send_message(session_id, answer_text)


def process_excel_upload(
    session_id: str,
    data: bytes,
    filename: str,
    service_name: Optional[str] = None,
) -> dict[str, Any]:
    """Excel dosyasını analiz eder, şemayı oturuma yazar ve önizleme döner."""
    session = get_session(session_id)

    try:
        preview = parse_excel_preview(data, filename, service_name=service_name)
    except ExcelImportError as exc:
        return {"type": "message", "message": str(exc)}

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
    session.schema = validated
    session.phase = SessionPhase.SCHEMA_REVIEW

    message = (
        f"{filename} dosyasından {preview['imported_count']} kayıt okundu "
        f"({preview['lat_column']} / {preview['lon_column']} koordinatları). "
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
            "skipped_count": preview["skipped_count"],
            "lat_column": preview["lat_column"],
            "lon_column": preview["lon_column"],
            "columns": preview["columns"],
            "preview_rows": preview["preview_rows"],
        },
        "phase": session.phase.value,
        "confirmation": get_confirmation_options(),
    }


def publish_session_schema(session_id: str, publish_mode: str) -> dict[str, Any]:
    """Oturumdaki şemayı (Excel verisi varsa birlikte) yayınlar."""
    session = get_session(session_id)

    if session.phase != SessionPhase.PUBLISHING or not session.schema:
        raise ValueError("Oturum yayınlamaya hazır değil.")

    schema = session.schema
    has_excel = bool(session.excel_bytes and session.excel_filename)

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
