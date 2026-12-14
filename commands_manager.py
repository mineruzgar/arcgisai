"""Kayıtlı komutlar — belediye iş akışı kısayolları."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

DATA_DIR = Path(__file__).resolve().parent / "data"
SAVED_COMMANDS_FILE = DATA_DIR / "saved_commands.json"

SHAPEFILE_UPLOAD_ACTION = "shapefile_upload"

DEFAULT_COMMANDS: list[dict[str, str]] = [
    {
        "id": "shapefile_ekle",
        "label": "Shapefile ekle",
        "text": "shapefile ekle",
        "category": "import",
        "action": SHAPEFILE_UPLOAD_ACTION,
    },
    {
        "id": "hunat_eczane",
        "label": "Hunat eczaneleri",
        "text": "Hunat mahallesindeki eczaneleri göster",
        "category": "poi",
    },
    {
        "id": "hunat_sinir",
        "label": "Hunat mahalle sınırı",
        "text": "Hunat mahallesi sınırını haritada göster",
        "category": "mahalle",
    },
    {
        "id": "erciyesevler_sinir",
        "label": "Erciyesevler mahalle sınırı",
        "text": "Erciyesevler mahallesi sınırını haritada göster",
        "category": "mahalle",
    },
    {
        "id": "kazimkarabekir_sinir",
        "label": "Kazımkarabekir mahalle sınırı",
        "text": "Kazımkarabekir mahallesi sınırını haritada göster",
        "category": "mahalle",
    },
    {
        "id": "yollar_30m",
        "label": "30m+ yollar",
        "text": "hunat_yollari katmanında 30 metreden uzun yolları önizle",
        "category": "analiz",
    },
    {
        "id": "qc_katman",
        "label": "Veri kalitesi",
        "text": "veri kalitesi kontrol et",
        "category": "qc",
    },
    {
        "id": "portal_katmanlar",
        "label": "Katmanlarım",
        "text": "portaldaki katmanları getir",
        "category": "portal",
    },
]


def _load_file_commands() -> list[dict[str, str]]:
    if not SAVED_COMMANDS_FILE.exists():
        return []
    try:
        with SAVED_COMMANDS_FILE.open(encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict) and item.get("text")]
    except (OSError, json.JSONDecodeError):
        pass
    return []


def list_saved_commands() -> list[dict[str, str]]:
    """Varsayılan + dosyadan kayıtlı komutları döner."""
    seen: set[str] = set()
    merged: list[dict[str, str]] = []
    for item in DEFAULT_COMMANDS + _load_file_commands():
        text = str(item.get("text", "")).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        entry: dict[str, str] = {
            "id": str(item.get("id") or f"cmd_{len(merged)}"),
            "label": str(item.get("label") or text[:48]),
            "text": text,
            "category": str(item.get("category") or "genel"),
        }
        action = item.get("action")
        if action:
            entry["action"] = str(action)
        merged.append(entry)
    return merged


def _normalize_command_text(text: str) -> str:
    return (
        text.lower()
        .replace("ı", "i")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ş", "s")
        .replace("ç", "c")
    )


def parse_shapefile_import_intent(text: str) -> bool:
    """Shapefile içe aktarma niyetini algılar."""
    norm = _normalize_command_text(text.strip())
    if not norm:
        return False
    if any(
        phrase in norm
        for phrase in (
            "shapefile ekle",
            "shapefile yukle",
            "shapefile ice aktar",
            "shape file ekle",
            "shp ekle",
            "shp yukle",
            "shp ice aktar",
            "shape dosyasi",
            "shape dosyasini",
        )
    ):
        return True
    return bool(re.search(r"\b(shp|shapefile)\b.*\b(ekle|yukle|ice aktar|aktar)\b", norm))


def build_shapefile_upload_response() -> dict[str, Any]:
    """Masaüstü istemcinin dosya seçicisini açması için yanıt."""
    return {
        "type": "file_upload_requested",
        "import_kind": "shapefile",
        "accept": ".zip,.rar,.shp,application/zip,application/x-rar-compressed,application/vnd.rar",
        "message": (
            "Shapefile seçin (.shp, .dbf ve .shx dosyalarını ZIP veya RAR olarak paketleyin). "
            "Koordinatlar dosyadan okunur; Excel/CSV sütun eşleştirmesi gerekmez."
        ),
    }


def parse_saved_commands_intent(text: str) -> Optional[dict[str, Any]]:
    """Kayıtlı komut listesi veya çalıştırma niyeti."""
    norm = _normalize_command_text(text)
    if any(
        phrase in norm
        for phrase in (
            "kayitli komut",
            "kayıtlı komut",
            "sik kullanilan",
            "sık kullanılan",
            "hazir komut",
            "hazır komut",
            "komut listesi",
        )
    ):
        return {"op": "list"}

    match = re.search(r"(?:komut(?:u)?|kisayol)\s+(?:calistir|çalıştır|kos|koş)\s+(.+)$", norm)
    if match:
        return {"op": "run", "query": match.group(1).strip()}

    return None


def find_saved_command(query: str) -> Optional[dict[str, str]]:
    """Etiket veya metinle kayıtlı komut bulur."""
    q = query.strip().lower()
    if not q:
        return None
    for cmd in list_saved_commands():
        label = cmd["label"].lower()
        if q == label or q in label or label in q:
            return cmd
        if q in cmd["text"].lower():
            return cmd
    return None
