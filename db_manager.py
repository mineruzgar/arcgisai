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


def load_geodataframe_to_table(schema: dict[str, Any], gdf: Any) -> int:
    """GeoDataFrame kayıtlarını şemaya uygun PostGIS tablosuna yazar."""
    table_name = _validate_table_name(schema["service_name"])
    field_names = [field["name"] for field in schema.get("fields", [])]

    missing = [name for name in field_names if name not in gdf.columns]
    if missing:
        raise DatabaseError(f"GeoDataFrame'de eksik alanlar: {', '.join(missing)}")

    if field_names:
        field_cols = ", ".join(field_names)
        field_params = ", ".join(f":{name}" for name in field_names)
        insert_sql = text(
            f"INSERT INTO {table_name} ({field_cols}, geom) "
            f"VALUES ({field_params}, ST_SetSRID(ST_GeomFromText(:wkt), 4326))"
        )
    else:
        insert_sql = text(
            f"INSERT INTO {table_name} (geom) "
            f"VALUES (ST_SetSRID(ST_GeomFromText(:wkt), 4326))"
        )

    engine = get_engine()
    inserted = 0
    with engine.begin() as conn:
        for _, row in gdf.iterrows():
            geom = row.geometry
            if geom is None or geom.is_empty:
                continue
            params: dict[str, Any] = {name: row[name] for name in field_names}
            params["wkt"] = geom.wkt
            conn.execute(insert_sql, params)
            inserted += 1

    return inserted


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
