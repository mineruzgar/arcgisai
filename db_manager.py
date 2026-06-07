"""PostgreSQL/PostGIS bağlantısı ve tablo yönetimi."""

import re
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from config import get_database_config

GEOMETRY_TYPE_MAP = {
    "esriGeometryPoint": "POINT",
    "esriGeometryPolyline": "LINESTRING",
    "esriGeometryPolygon": "POLYGON",
}

FIELD_TYPE_MAP = {
    "esriFieldTypeString": "VARCHAR(255)",
    "esriFieldTypeInteger": "INTEGER",
    "esriFieldTypeDouble": "DOUBLE PRECISION",
    "esriFieldTypeDate": "TIMESTAMP",
}

TABLE_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")


class DatabaseError(RuntimeError):
    """Veritabanı işlem hatası."""


def _validate_table_name(table_name: str) -> str:
    if not TABLE_NAME_PATTERN.match(table_name):
        raise DatabaseError(
            f"Geçersiz tablo adı: {table_name}. "
            "Sadece küçük harf, rakam ve alt çizgi kullanılabilir."
        )
    return table_name


def get_engine() -> Engine:
    config = get_database_config()
    return create_engine(config.url, pool_pre_ping=True)


def test_connection() -> dict[str, Any]:
    """PostGIS bağlantısını ve sürüm bilgisini doğrular."""
    engine = get_engine()
    with engine.connect() as conn:
        pg_version = conn.execute(text("SELECT version()")).scalar()
        postgis_version = conn.execute(
            text("SELECT PostGIS_Version()")
        ).scalar()

    return {
        "postgres_version": pg_version,
        "postgis_version": postgis_version,
    }


def build_create_table_sql(schema: dict[str, Any]) -> str:
    """LLM şemasından PostGIS CREATE TABLE SQL'i üretir."""
    table_name = _validate_table_name(schema["service_name"])
    geometry_type = GEOMETRY_TYPE_MAP.get(schema["geometry_type"])
    if not geometry_type:
        raise DatabaseError(f"Desteklenmeyen geometri tipi: {schema['geometry_type']}")

    columns = ['    id SERIAL PRIMARY KEY']
    for field in schema["fields"]:
        pg_type = FIELD_TYPE_MAP.get(field["type"])
        if not pg_type:
            raise DatabaseError(f"Desteklenmeyen alan tipi: {field['type']}")
        columns.append(f"    {field['name']} {pg_type}")

    columns.append(f"    geom geometry({geometry_type}, 4326)")

    columns_sql = ",\n".join(columns)
    return f"""
CREATE TABLE IF NOT EXISTS {table_name} (
{columns_sql}
);

CREATE INDEX IF NOT EXISTS idx_{table_name}_geom
    ON {table_name} USING GIST (geom);
""".strip()


def create_table_from_schema(schema: dict[str, Any]) -> str:
    """Şemaya göre PostGIS tablosu oluşturur ve tablo adını döner."""
    table_name = _validate_table_name(schema["service_name"])
    sql = build_create_table_sql(schema)

    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        conn.execute(text(sql))

    return table_name


def get_table_info(table_name: str) -> list[dict[str, str]]:
    """Tablo kolon bilgilerini döner."""
    table_name = _validate_table_name(table_name)
    engine = get_engine()

    query = text("""
        SELECT column_name, data_type
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = :table_name
        ORDER BY ordinal_position
    """)

    with engine.connect() as conn:
        rows = conn.execute(query, {"table_name": table_name}).mappings().all()

    if not rows:
        raise DatabaseError(f"Tablo bulunamadı: {table_name}")

    return [{"name": row["column_name"], "type": row["data_type"]} for row in rows]
