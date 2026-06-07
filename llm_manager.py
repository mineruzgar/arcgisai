"""DeepSeek API ile doğal dil talimatlarını Esri şemasına dönüştüren modül."""

import json
from typing import Any

from openai import OpenAI

from config import get_deepseek_config

SYSTEM_PROMPT = """Sen bir CBS (Coğrafi Bilgi Sistemleri) uzmanısın.
Kullanıcının doğal dil talimatını analiz ederek ArcGIS Feature Layer şeması üretirsin.

Yanıtın YALNIZCA geçerli bir JSON nesnesi olmalıdır. Şu anahtarları içermelidir:
- "service_name": Servis adı (İngilizce, boşluksuz, alt çizgi kullanılabilir, Türkçe karakter yok)
- "geometry_type": Geometri tipi
- "fields": Alan tanımları listesi

KURALLAR:
1. geometry_type SADECE şunlardan biri olabilir:
   - esriGeometryPoint
   - esriGeometryPolyline
   - esriGeometryPolygon

2. fields içindeki her alanın "type" değeri SADECE şunlardan biri olabilir:
   - esriFieldTypeString
   - esriFieldTypeInteger
   - esriFieldTypeDouble
   - esriFieldTypeDate

3. Alan "name" değerleri:
   - Türkçe karakter İÇEREMEZ (ç, ğ, ı, ö, ş, ü vb.)
   - Boşluk İÇEREMEZ
   - snake_case veya UPPER_SNAKE_CASE kullan
   - OBJECTID alanını EKLEME (sistem otomatik ekler)

4. Alan "alias" değerleri:
   - Türkçe karakter ve boşluk kullanılabilir
   - Kullanıcıya görünen okunabilir isim olmalı

5. Her alan nesnesi şu yapıda olmalı:
   {"name": "alan_adi", "type": "esriFieldTypeString", "alias": "Alan Adı"}

ÖRNEK ÇIKTI:
{
  "service_name": "su_hatlari_servisi",
  "geometry_type": "esriGeometryPolyline",
  "fields": [
    {"name": "hat_adi", "type": "esriFieldTypeString", "alias": "Hat Adı"},
    {"name": "cap_mm", "type": "esriFieldTypeInteger", "alias": "Çap (mm)"},
    {"name": "uzunluk_m", "type": "esriFieldTypeDouble", "alias": "Uzunluk (m)"},
    {"name": "kurulum_tarihi", "type": "esriFieldTypeDate", "alias": "Kurulum Tarihi"}
  ]
}
"""

VALID_GEOMETRY_TYPES = {
    "esriGeometryPoint",
    "esriGeometryPolyline",
    "esriGeometryPolygon",
}

VALID_FIELD_TYPES = {
    "esriFieldTypeString",
    "esriFieldTypeInteger",
    "esriFieldTypeDouble",
    "esriFieldTypeDate",
}


class SchemaValidationError(ValueError):
    """LLM şeması doğrulama hatası."""


def _validate_schema(schema: dict[str, Any]) -> dict[str, Any]:
    required_keys = {"service_name", "geometry_type", "fields"}
    missing = required_keys - schema.keys()
    if missing:
        raise SchemaValidationError(f"Şemada eksik anahtarlar: {', '.join(sorted(missing))}")

    geometry_type = schema["geometry_type"]
    if geometry_type not in VALID_GEOMETRY_TYPES:
        raise SchemaValidationError(
            f"Geçersiz geometry_type: {geometry_type}. "
            f"İzin verilenler: {', '.join(sorted(VALID_GEOMETRY_TYPES))}"
        )

    fields = schema["fields"]
    if not isinstance(fields, list) or not fields:
        raise SchemaValidationError("'fields' boş olmayan bir liste olmalıdır.")

    for index, field in enumerate(fields):
        if not isinstance(field, dict):
            raise SchemaValidationError(f"Alan {index + 1} geçerli bir nesne değil.")

        for key in ("name", "type", "alias"):
            if key not in field:
                raise SchemaValidationError(f"Alan {index + 1} için eksik '{key}' anahtarı.")

        name = field["name"]
        if name.upper() == "OBJECTID":
            raise SchemaValidationError("OBJECTID alanı LLM tarafından eklenmemelidir.")

        if " " in name or any(ord(c) > 127 for c in name):
            raise SchemaValidationError(
                f"Alan adı '{name}' geçersiz: boşluk veya Türkçe karakter içeremez."
            )

        field_type = field["type"]
        if field_type not in VALID_FIELD_TYPES:
            raise SchemaValidationError(
                f"Alan '{name}' için geçersiz tip: {field_type}. "
                f"İzin verilenler: {', '.join(sorted(VALID_FIELD_TYPES))}"
            )

    return schema


def generate_schema(prompt: str) -> dict[str, Any]:
    """Doğal dil talimatını Esri Feature Layer şemasına dönüştürür."""
    config = get_deepseek_config()
    client = OpenAI(api_key=config.api_key, base_url=config.base_url)

    response = client.chat.completions.create(
        model="deepseek-chat",
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        temperature=0.2,
    )

    content = response.choices[0].message.content
    if not content:
        raise RuntimeError("DeepSeek API boş yanıt döndürdü.")

    schema = json.loads(content)
    return _validate_schema(schema)
