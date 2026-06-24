"""Sohbet oturumunda katman/datastore listelerini bağlam değişkeni olarak yönetir."""

from __future__ import annotations

import re
from typing import Any, Optional

CONTEXT_HINT_DATASTORE = (
    "Katman tasarlayın · yayında «Kayıtlı DB» seçin · başka DS: d:2"
)

CONTEXT_HINT_PORTAL = (
    "Devam için sıra numarası veya ad yazın "
    "(ör. «3. katmanı seç», «hunat_binalari detay», «ikinci katmanı göster»)."
)

PICKER_HINT_LAYER = "Katman seçici: l: yazın (ör. l:2, l:hunat). Liste için sadece l:"
PICKER_HINT_DATASTORE = "Datastore seçici: d: yazın (ör. d:2, d:test). Liste için sadece d:"
PICKER_HINT_MENTION = "@ ile aktif bağlam ve listelerden hızlı seçim (ör. @vanegitim)"

PICKER_COMMAND_PATTERN = re.compile(r"^([ld]):\s*(.*)$", re.IGNORECASE)
MENTION_INLINE_PATTERN = re.compile(r"@([^\s@]+)")
EXPANDED_LAYER_PATTERN = re.compile(r"«([^»]{2,80})»\s*katman")

ORDINAL_WORDS: dict[str, int] = {
    "birinci": 1,
    "birinciyi": 1,
    "birincinin": 1,
    "ikinci": 2,
    "ikinciyi": 2,
    "ikincinin": 2,
    "ucuncu": 3,
    "ucuncuyu": 3,
    "ucuncunun": 3,
    "üçüncü": 3,
    "üçüncüyü": 3,
    "dorduncu": 4,
    "dördüncü": 4,
    "besinci": 5,
    "beşinci": 5,
    "altinci": 6,
    "altıncı": 6,
    "yedinci": 7,
    "sekizinci": 8,
    "dokuzuncu": 9,
    "onuncu": 10,
}


def normalize_tr(text: str) -> str:
    return (
        text.lower()
        .replace("ı", "i")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ş", "s")
        .replace("ç", "c")
        .replace("’", "'")
    )


def parse_datastore_detail_intent(text: str) -> bool:
    """Aktif/seçili datastore'un DB bağlantı detaylarını sorma niyeti."""
    norm = normalize_tr(text)
    if not any(token in norm for token in ("datastore", "veritaban", "aktif datastore", "secili datastore", "seçili datastore")):
        return False
    detail_markers = (
        "baglanti",
        "bağlantı",
        "connection",
        "detay",
        "bilgi",
        "postgres",
        "postgresql",
        "db bilgi",
        "db baglanti",
        "db bağlantı",
    )
    return any(marker in norm for marker in detail_markers)


def parse_active_datastore_reference(text: str) -> bool:
    """Zaten seçili datastore'a atıf — listeden yeni seçim değildir."""
    norm = normalize_tr(text)
    markers = ("aktif datastore", "secili datastore", "seçili datastore", "mevcut datastore")
    if not any(marker in norm for marker in markers):
        return False

    if re.search(r"(?:^|[\s,'\"])(?:#|no\.?|sira\s*)?\d{1,2}\s*\.?", norm):
        return False
    if re.search(r"[\w\-]{2,60}\s+datastore['\s]?[uü]\s+kullan", norm):
        return False
    if "listeden" in norm and re.search(r"\b(?:sec|seç)\b", norm):
        return False
    return True


def is_explicit_datastore_list_pick(intent: dict[str, Any]) -> bool:
    """Listedeki belirli bir datastore'u işaret eden açık seçim."""
    if intent.get("index") is not None:
        return True
    if intent.get("name_query"):
        return True

    norm = normalize_tr(intent.get("raw") or "")
    if re.search(r"\bkullan\b", norm) and "kullanarak" not in norm:
        return True
    if "listeden" in norm:
        return True
    if re.search(r"\b(?:sec|seç)\b", norm) and "datastore" in norm:
        return True
    return False


def parse_layer_design_intent(text: str) -> bool:
    """Yeni katman/şema tasarımı isteği — listeden datastore seçimi değildir."""
    norm = normalize_tr(text)
    design_verbs = (
        "tasarla",
        "tasarlaman",
        "tasarlayalim",
        "tasarlayalım",
        "olustur",
        "oluştur",
        "yarat",
        "hazirla",
        "hazırla",
        "sema",
        "şema",
        "schema",
        "yeni katman",
        "katman tasar",
        "feature layer",
        "veri olarak sakla",
        "saklayacagim",
        "saklayacağım",
        "alanlari olsun",
        "alanları olsun",
        "istiyorum",
    )
    layer_markers = (
        "katman",
        "layer",
        "nokta",
        "point",
        "cizgi",
        "çizgi",
        "polyline",
        "poligon",
        "polygon",
        "servis",
    )
    has_design = any(verb in norm for verb in design_verbs)
    has_layer = any(marker in norm for marker in layer_markers)
    return has_design and has_layer


def parse_datastore_published_layers_intent(text: str) -> bool:
    """Seçili/belirtilen datastore ile yayınlanmış katmanları sorma niyeti."""
    norm = normalize_tr(text)
    if not any(token in norm for token in ("katman", "layer", "servis", "service")):
        return False

    publish_markers = (
        "yayinlan",
        "published",
        "referans",
        "bagli",
        "bağlı",
        "kullanilarak",
        "kullanılarak",
    )
    question_markers = ("hangi", "kac", "kaç", "neler", "listele")
    if not any(marker in norm for marker in publish_markers) and not any(
        marker in norm for marker in question_markers
    ):
        return False

    datastore_markers = (
        "datastore",
        "veritaban",
        " ds ",
        "ds'",
        "aktif datastore",
        "secili datastore",
        "seçili datastore",
        "bu datastore",
    )
    return any(marker in norm for marker in datastore_markers) or " bu " in f" {norm} "


def parse_datastore_list_intent(text: str) -> bool:
    if parse_datastore_published_layers_intent(text):
        return False

    norm = normalize_tr(text)
    explicit_phrases = (
        "datastore'lari getir",
        "datastorelari getir",
        "datastore'ları getir",
        "data storelari getir",
        "veritabanlarini getir",
        "veritabanlari getir",
        "veritabani listesi",
        "datastore listesi",
        "kayitli veritabanlari listele",
        "kayitli veritabanlari getir",
        "registered datastore list",
    )
    if any(phrase in norm for phrase in explicit_phrases):
        return True

    has_datastore = any(
        phrase in norm
        for phrase in (
            "datastore",
            "data store",
            "kayitli veritaban",
            "registered datastore",
        )
    )
    if not has_datastore:
        return False

    list_verbs = ("getir", "listele", "goster", "göster", "listesi", "listeleme")
    return any(verb in norm for verb in list_verbs)


def parse_context_pick_intent(text: str) -> Optional[dict[str, Any]]:
    """Listeden seçim veya işlem niyetini ayrıştırır."""
    from gis_ops_manager import parse_thematic_map_intent

    if parse_thematic_map_intent(text):
        return None

    if parse_layer_design_intent(text):
        return None

    if parse_active_datastore_reference(text):
        return None

    norm = normalize_tr(text.strip())
    norm = norm.replace("verieri", "verileri")
    if not norm:
        return None

    if "kullanarak" in norm and any(
        marker in norm for marker in ("katman", "layer", "nokta", "cizgi", "çizgi", "poligon")
    ):
        return None

    context: Optional[str] = None
    if any(token in norm for token in ("datastore", "veritaban", " registered", " ds ", "ds'")):
        context = "datastore"
    if any(token in norm for token in ("katman", "layer", "servis", "portal", "icerik", "içerik")):
        context = "portal_layer" if context is None else context

    action = "select"
    if re.search(r"\bkullan\b", norm) and "kullanarak" not in norm:
        action = "use"
    elif any(token in norm for token in ("ayarla", "aktif et", "aktif yap", "ata")):
        action = "use"
    elif any(token in norm for token in ("detay", "incele", "bilgi")):
        action = "detail"
    elif any(token in norm for token in ("sorgu", "kayit say", "kayitlari", "kayitlari getir")):
        action = "query"
    elif any(
        phrase in norm
        for phrase in (
            "verileri goster",
            "verileri göster",
            "veriyi goster",
            "veriyi göster",
            "kayitlari getir",
            "kayitlari goster",
            "kayıtları getir",
            "kayıtları göster",
            "kayitlari goster",
        )
    ):
        action = "query"
    elif any(token in norm for token in ("haritada", "harita", "map", "goster", "göster", "ac", "aç")):
        action = "map"

    if any(token in norm for token in ("sec", "seç", "secili", "seçili", "hatirla", "hatırla")):
        if action == "select":
            action = "select"

    index: Optional[int] = None
    number_match = re.search(r"(?:^|[\s,'\"])(?:#|no\.?|sira\s*)?(\d{1,2})\s*\.?", norm)
    if number_match:
        index = int(number_match.group(1))

    if index is None:
        for word, value in ORDINAL_WORDS.items():
            if re.search(rf"\b{re.escape(word)}\b", norm):
                index = value
                break

    name_query: Optional[str] = None
    quoted = re.search(r"['\"]([^'\"]{2,80})['\"]", text)
    if quoted:
        name_query = quoted.group(1).strip()
    else:
        named = re.search(
            r"(?:ad[ıi]|ismi|basligi|başlığı)\s+([a-z0-9_][a-z0-9_\-\s]{1,60})",
            norm,
        )
        if named:
            name_query = named.group(1).strip()
        else:
            named_ds = re.search(
                r"([\w][\w\-]{1,60}?)\s+datastore['\s]?[uü]\s+kullan",
                norm,
            )
            if named_ds:
                name_query = named_ds.group(1).strip()

    if not name_query:
        name_query = extract_context_name_reference(text)

    pick_verbs = (
        "sec",
        "seç",
        "ayarla",
        "detay",
        "goster",
        "göster",
        "ac",
        "aç",
        "sorgu",
        "harita",
        "listeden",
        "siradaki",
        "sıradaki",
    )
    has_pick_signal = index is not None or any(token in norm for token in pick_verbs)
    if re.search(r"\bkullan\b", norm) and "kullanarak" not in norm:
        has_pick_signal = True
    if not has_pick_signal and not name_query:
        return None

    if context is None and index is not None:
        context = "auto"

    return {
        "context": context,
        "action": action,
        "index": index,
        "name_query": name_query,
        "raw": text.strip(),
    }


def number_portal_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    numbered: list[dict[str, Any]] = []
    for position, item in enumerate(items, start=1):
        numbered.append(
            {
                **item,
                "index": position,
                "label": f"{position}. {item.get('title', '(İsimsiz)')}",
            }
        )
    return numbered


def number_datastore_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    numbered: list[dict[str, Any]] = []
    for position, item in enumerate(items, start=1):
        title = item.get("display_name") or item.get("name") or item.get("path", "")
        numbered.append(
            {
                **item,
                "index": position,
                "label": item.get("label") or f"{position}. {title}",
            }
        )
    return numbered


def resolve_indexed_item(
    items: list[dict[str, Any]],
    *,
    index: Optional[int] = None,
    name_query: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    if not items:
        return None

    if index is not None:
        for item in items:
            if int(item.get("index", -1)) == index:
                return item
        if 1 <= index <= len(items):
            return items[index - 1]

    if name_query:
        query = normalize_tr(name_query)
        exact = [
            item
            for item in items
            if query
            in normalize_tr(
                str(
                    item.get("title")
                    or item.get("name")
                    or item.get("display_name")
                    or item.get("path")
                    or ""
                )
            )
        ]
        if exact:
            return exact[0]

        partial = []
        for item in items:
            haystacks = [
                str(item.get("title") or ""),
                str(item.get("name") or ""),
                str(item.get("display_name") or ""),
                str(item.get("path") or ""),
            ]
            if any(query in normalize_tr(value) for value in haystacks if value):
                partial.append(item)
        if len(partial) == 1:
            return partial[0]
        if partial:
            return partial[0]

    return None


def build_dialog_context_prompt(
    *,
    portal_items: list[dict[str, Any]],
    datastore_items: list[dict[str, Any]],
    active_layer_title: Optional[str],
    active_layer_id: Optional[str],
    active_datastore_name: Optional[str],
    last_context_type: Optional[str],
) -> str:
    lines: list[str] = []

    if portal_items:
        lines.append("SON PORTAL KATMAN LİSTESİ:")
        for item in portal_items[:15]:
            lines.append(
                f"  {item.get('index')}. {item.get('title')} "
                f"(id={item.get('id')}, type={item.get('type')})"
            )

    if datastore_items:
        lines.append("SON DATASTORE LİSTESİ:")
        for item in datastore_items[:15]:
            lines.append(
                f"  {item.get('index')}. {item.get('display_name') or item.get('name')} "
                f"(name={item.get('name')}, path={item.get('path')})"
            )

    if active_layer_title and active_layer_id:
        lines.append(f"AKTİF KATMAN: {active_layer_title} (id={active_layer_id})")

    if active_datastore_name:
        lines.append(f"AKTİF DATASTORE: {active_datastore_name}")

    if last_context_type:
        lines.append(f"SON LİSTE TİPİ: {last_context_type}")

    if not lines:
        return ""

    return (
        "OTURUM BAĞLAMI (kullanıcı listeden sıra numarası veya ad ile devam edebilir):\n"
        + "\n".join(lines)
    )


def parse_picker_command(text: str) -> Optional[dict[str, Any]]:
    """l: / d: kısayol komutlarını ayrıştırır."""
    match = PICKER_COMMAND_PATTERN.match(text.strip())
    if not match:
        return None

    kind_token = match.group(1).lower()
    query = (match.group(2) or "").strip()
    return {
        "kind": "layer" if kind_token == "l" else "datastore",
        "prefix": f"{kind_token}:",
        "query": query,
    }


def filter_picker_items(
    items: list[dict[str, Any]],
    query: str,
    *,
    search_keys: tuple[str, ...],
    limit: int = 25,
) -> list[dict[str, Any]]:
    if not items:
        return []

    cleaned = query.strip()
    if not cleaned:
        return items[:limit]

    if cleaned.isdigit():
        index = int(cleaned)
        exact = [item for item in items if int(item.get("index", -1)) == index]
        if exact:
            return exact[:limit]

    norm_query = normalize_tr(cleaned)
    filtered: list[dict[str, Any]] = []
    for item in items:
        haystacks = [normalize_tr(str(item.get(key, ""))) for key in search_keys]
        if any(norm_query in value for value in haystacks if value):
            filtered.append(item)

    return filtered[:limit]


def extract_context_name_reference(text: str) -> Optional[str]:
    """@token veya genişletilmiş «katman» referansından ad çıkarır."""
    mention = MENTION_INLINE_PATTERN.search(text or "")
    if mention:
        return mention.group(1).strip()

    expanded = EXPANDED_LAYER_PATTERN.search(text or "")
    if expanded:
        return expanded.group(1).strip()

    guillemet = re.search(r"«([^»]{2,80})»", text or "")
    if guillemet:
        return guillemet.group(1).strip()

    return None


def datastore_short_name(name: str) -> str:
    cleaned = str(name or "").strip()
    if "_ds_" in cleaned:
        return cleaned.split("_ds_", 1)[0]
    return cleaned


def mention_tokens_for_item(kind: str, item: dict[str, Any]) -> list[str]:
    tokens: list[str] = []
    if kind == "datastore":
        for key in ("display_name", "name", "path"):
            value = str(item.get(key) or "").strip()
            if not value:
                continue
            tokens.append(value)
            short = datastore_short_name(value)
            if short and short not in tokens:
                tokens.append(short)
        if item.get("index") is not None:
            tokens.append(str(item.get("index")))
    else:
        for key in ("title", "name", "id"):
            value = str(item.get(key) or "").strip()
            if value:
                tokens.append(value)
        if item.get("index") is not None:
            tokens.append(str(item.get("index")))
    return tokens


def build_mention_picker_item(kind: str, item: dict[str, Any], *, active: bool = False) -> dict[str, Any]:
    if kind == "datastore":
        display = str(item.get("display_name") or datastore_short_name(str(item.get("name") or "")) or "Datastore")
        token = display
        label = f"★ {display}" if active else display
        return {
            "kind": "datastore",
            "mention_token": token,
            "index": item.get("index"),
            "name": item.get("name"),
            "display_name": display,
            "path": item.get("path"),
            "type": item.get("type"),
            "label": label,
            "active": active,
            "section": "active" if active else "datastore",
        }

    title = str(item.get("title") or item.get("name") or "Katman")
    token = title
    label = f"★ {title}" if active else title
    return {
        "kind": "layer",
        "mention_token": token,
        "index": item.get("index"),
        "id": item.get("id"),
        "title": title,
        "type": item.get("type"),
        "owner": item.get("owner"),
        "label": label,
        "active": active,
        "section": "active" if active else "layer",
    }


def resolve_mention_token(
    token: str,
    *,
    active_datastore: Optional[dict[str, Any]],
    active_layer: Optional[dict[str, Any]],
    datastore_items: list[dict[str, Any]],
    layer_items: list[dict[str, Any]],
) -> Optional[tuple[str, dict[str, Any]]]:
    norm = normalize_tr(token)
    if not norm:
        return None

    candidates: list[tuple[str, dict[str, Any]]] = []
    if active_datastore:
        candidates.append(("datastore", active_datastore))
    if active_layer:
        candidates.append(("layer", active_layer))
    for item in layer_items:
        candidates.append(("layer", item))
    for item in datastore_items:
        candidates.append(("datastore", item))

    exact: list[tuple[str, dict[str, Any]]] = []
    partial: list[tuple[str, dict[str, Any]]] = []
    for kind, item in candidates:
        for mention_token in mention_tokens_for_item(kind, item):
            mention_norm = normalize_tr(mention_token)
            if not mention_norm:
                continue
            if mention_norm == norm:
                exact.append((kind, item))
                break
            if norm in mention_norm or mention_norm in norm:
                partial.append((kind, item))
                break

    if exact:
        return exact[0]
    if partial:
        return partial[0]
    return None


def expand_mentions_in_message(
    text: str,
    *,
    active_datastore: Optional[dict[str, Any]],
    active_layer: Optional[dict[str, Any]],
    datastore_items: list[dict[str, Any]],
    layer_items: list[dict[str, Any]],
) -> str:
    """@token ifadelerini sohbet işleme için okunur Türkçe referanslara çevirir."""

    def _replace(match: re.Match[str]) -> str:
        resolved = resolve_mention_token(
            match.group(1),
            active_datastore=active_datastore,
            active_layer=active_layer,
            datastore_items=datastore_items,
            layer_items=layer_items,
        )
        if not resolved:
            return match.group(0)
        kind, item = resolved
        if kind == "datastore":
            label = str(item.get("display_name") or datastore_short_name(str(item.get("name") or "")) or item.get("name"))
            return f"{label} datastore'u"
        title = str(item.get("title") or item.get("name") or "katman")
        return f"«{title}» katmanı"

    return MENTION_INLINE_PATTERN.sub(_replace, text)
