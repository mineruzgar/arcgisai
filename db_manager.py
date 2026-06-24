"""PostgreSQL/PostGIS bağlantısı ve tablo yönetimi."""

import json
import re
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from config import DatabaseConfig, get_database_config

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
SCHEMA_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
REGISTRY_TABLE = "arcgis_layer_registry"
OBJECTID_COLUMN = "objectid"


class DatabaseError(RuntimeError):
    """Veritabanı işlem hatası."""


def _validate_table_name(table_name: str) -> str:
    if not TABLE_NAME_PATTERN.match(table_name):
        raise DatabaseError(
            f"Geçersiz tablo adı: {table_name}. "
            "Sadece küçük harf, rakam ve alt çizgi kullanılabilir."
        )
    return table_name


def _validate_schema_name(schema_name: str) -> str:
    normalized = (schema_name or "public").strip().lower()
    if not SCHEMA_NAME_PATTERN.match(normalized):
        raise DatabaseError(f"Geçersiz şema adı: {schema_name}")
    return normalized


def _qualified_table_name(schema_name: str, table_name: str) -> str:
    schema_name = _validate_schema_name(schema_name)
    table_name = _validate_table_name(table_name)
    if schema_name == "public":
        return table_name
    return f"{schema_name}.{table_name}"


def get_engine(config: Optional[DatabaseConfig] = None) -> Engine:
    db_config = config or get_database_config()
    return create_engine(db_config.url, pool_pre_ping=True)


def _resolve_engine(engine: Optional[Engine] = None) -> Engine:
    return engine or get_engine()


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
    return _build_create_table_sql(schema, primary_key="id")


def build_arcgis_create_table_sql(
    schema: dict[str, Any],
    *,
    schema_name: str = "public",
) -> str:
    """ArcGIS Server uyumlu tablo SQL'i (objectid PK)."""
    return _build_create_table_sql(
        schema,
        primary_key=OBJECTID_COLUMN,
        schema_name=schema_name,
    )


def _build_create_table_sql(
    schema: dict[str, Any],
    primary_key: str,
    *,
    schema_name: str = "public",
) -> str:
    table_name = _validate_table_name(schema["service_name"])
    schema_name = _validate_schema_name(schema_name)
    qualified_table = _qualified_table_name(schema_name, table_name)
    geometry_type = GEOMETRY_TYPE_MAP.get(schema["geometry_type"])
    if not geometry_type:
        raise DatabaseError(f"Desteklenmeyen geometri tipi: {schema['geometry_type']}")

    columns = [f"    {primary_key} SERIAL PRIMARY KEY"]
    for field in schema["fields"]:
        pg_type = FIELD_TYPE_MAP.get(field["type"])
        if not pg_type:
            raise DatabaseError(f"Desteklenmeyen alan tipi: {field['type']}")
        columns.append(f"    {field['name']} {pg_type}")

    columns.append(f"    geom geometry({geometry_type}, 4326)")

    columns_sql = ",\n".join(columns)
    statements = []
    if schema_name != "public":
        statements.append(f"CREATE SCHEMA IF NOT EXISTS {schema_name};")
    statements.append(
        f"""
CREATE TABLE IF NOT EXISTS {qualified_table} (
{columns_sql}
);

CREATE INDEX IF NOT EXISTS idx_{table_name}_geom
    ON {qualified_table} USING GIST (geom);
""".strip()
    )
    return "\n\n".join(statements)


def create_table_from_schema(schema: dict[str, Any]) -> str:
    """Şemaya göre PostGIS tablosu oluşturur ve tablo adını döner."""
    table_name = _validate_table_name(schema["service_name"])
    sql = build_create_table_sql(schema)

    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        conn.execute(text(sql))

    return table_name


def create_arcgis_table_from_schema(
    schema: dict[str, Any],
    *,
    engine: Optional[Engine] = None,
    schema_name: str = "public",
) -> str:
    """ArcGIS uyumlu PostGIS tablosu oluşturur."""
    table_name = _validate_table_name(schema["service_name"])
    sql = build_arcgis_create_table_sql(schema, schema_name=schema_name)

    db_engine = _resolve_engine(engine)
    with db_engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        conn.execute(text(sql))

    return table_name


def ensure_layer_registry_table() -> None:
    engine = get_engine()
    sql = f"""
CREATE TABLE IF NOT EXISTS {REGISTRY_TABLE} (
    table_name VARCHAR(128) PRIMARY KEY,
    service_name VARCHAR(128) NOT NULL,
    service_url TEXT,
    item_id VARCHAR(64),
    datastore_path TEXT,
    publish_status VARCHAR(32) NOT NULL DEFAULT 'pending',
    feature_count INTEGER NOT NULL DEFAULT 0,
    metadata JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""
    with engine.begin() as conn:
        conn.execute(text(sql))


def _datastore_match_values(datastore_ref: str) -> tuple[str, str]:
    ref = (datastore_ref or "").strip()
    if not ref:
        return "", ""
    if ref.startswith("/"):
        path = ref
        name = ref.rstrip("/").rsplit("/", 1)[-1]
    else:
        name = ref
        path = f"/enterpriseDatabases/{name}"
    return path, name


def _json_safe_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, (dict, list)):
        return _json_safe_mapping(value) if isinstance(value, dict) else [
            _json_safe_value(item) for item in value
        ]
    return str(value)


def _json_safe_mapping(data: dict[str, Any]) -> dict[str, Any]:
    return {str(key): _json_safe_value(val) for key, val in data.items()}


def _serialize_registry_row(row: Any) -> dict[str, Any]:
    return _json_safe_mapping(dict(row))


def list_layer_registry_by_datastore(datastore_ref: str) -> list[dict[str, Any]]:
    """Belirtilen datastore adı veya yolu ile eşleşen yayın kayıtlarını döndürür."""
    path, name = _datastore_match_values(datastore_ref)
    if not path:
        return []

    try:
        ensure_layer_registry_table()
        engine = get_engine()
    except Exception as exc:
        raise DatabaseError(
            "Yerel kayıt defteri veritabanına bağlanılamadı "
            f"(DB_HOST/DB_NAME). Detay: {exc}"
        ) from exc

    query = text(
        f"""
        SELECT table_name, service_name, service_url, item_id, datastore_path,
               publish_status, feature_count, metadata, created_at, updated_at
        FROM {REGISTRY_TABLE}
        WHERE LOWER(datastore_path) = LOWER(:path)
           OR LOWER(datastore_path) LIKE LOWER(:name_suffix)
        ORDER BY updated_at DESC
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(
            query,
            {"path": path, "name_suffix": f"%/{name}"},
        ).mappings().all()
    return [_serialize_registry_row(row) for row in rows]


def get_layer_registry(table_name: str) -> Optional[dict[str, Any]]:
    table_name = _validate_table_name(table_name)
    ensure_layer_registry_table()
    engine = get_engine()
    query = text(
        f"""
        SELECT table_name, service_name, service_url, item_id, datastore_path,
               publish_status, feature_count, metadata, created_at, updated_at
        FROM {REGISTRY_TABLE}
        WHERE table_name = :table_name
        """
    )
    with engine.connect() as conn:
        row = conn.execute(query, {"table_name": table_name}).mappings().first()
    if not row:
        return None
    return dict(row)


def upsert_layer_registry(
    table_name: str,
    *,
    service_name: str,
    service_url: Optional[str] = None,
    item_id: Optional[str] = None,
    datastore_path: Optional[str] = None,
    publish_status: str = "pending",
    feature_count: int = 0,
    metadata: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    table_name = _validate_table_name(table_name)
    ensure_layer_registry_table()
    engine = get_engine()
    now = datetime.now(timezone.utc)
    payload = json.dumps(metadata or {})
    query = text(
        f"""
        INSERT INTO {REGISTRY_TABLE} (
            table_name, service_name, service_url, item_id, datastore_path,
            publish_status, feature_count, metadata, created_at, updated_at
        ) VALUES (
            :table_name, :service_name, :service_url, :item_id, :datastore_path,
            :publish_status, :feature_count, CAST(:metadata AS JSONB), :now, :now
        )
        ON CONFLICT (table_name) DO UPDATE SET
            service_name = EXCLUDED.service_name,
            service_url = COALESCE(EXCLUDED.service_url, {REGISTRY_TABLE}.service_url),
            item_id = COALESCE(EXCLUDED.item_id, {REGISTRY_TABLE}.item_id),
            datastore_path = COALESCE(EXCLUDED.datastore_path, {REGISTRY_TABLE}.datastore_path),
            publish_status = EXCLUDED.publish_status,
            feature_count = EXCLUDED.feature_count,
            metadata = EXCLUDED.metadata,
            updated_at = EXCLUDED.updated_at
        RETURNING table_name, service_name, service_url, item_id, datastore_path,
                  publish_status, feature_count, metadata, created_at, updated_at
        """
    )
    with engine.begin() as conn:
        row = conn.execute(
            query,
            {
                "table_name": table_name,
                "service_name": service_name,
                "service_url": service_url,
                "item_id": item_id,
                "datastore_path": datastore_path,
                "publish_status": publish_status,
                "feature_count": feature_count,
                "metadata": payload,
                "now": now,
            },
        ).mappings().first()
    return dict(row) if row else {}


def table_exists(
    table_name: str,
    *,
    engine: Optional[Engine] = None,
    schema_name: str = "public",
) -> bool:
    table_name = _validate_table_name(table_name)
    schema_name = _validate_schema_name(schema_name)
    db_engine = _resolve_engine(engine)
    query = text(
        """
        SELECT 1
        FROM information_schema.tables
        WHERE table_schema = :schema_name AND table_name = :table_name
        LIMIT 1
        """
    )
    with db_engine.connect() as conn:
        return (
            conn.execute(
                query,
                {"schema_name": schema_name, "table_name": table_name},
            ).scalar()
            is not None
        )


def get_table_row_count(
    table_name: str,
    *,
    engine: Optional[Engine] = None,
    schema_name: str = "public",
) -> int:
    table_name = _validate_table_name(table_name)
    qualified_table = _qualified_table_name(schema_name, table_name)
    db_engine = _resolve_engine(engine)
    with db_engine.connect() as conn:
        return int(conn.execute(text(f"SELECT COUNT(*) FROM {qualified_table}")).scalar() or 0)


def load_geodataframe_to_table(schema: dict[str, Any], gdf: Any) -> int:
    """GeoDataFrame kayıtlarını şemaya uygun PostGIS tablosuna yazar."""
    return _insert_geodataframe(schema, gdf, id_column="id")


def append_geodataframe_to_arcgis_table(
    schema: dict[str, Any],
    gdf: Any,
    *,
    engine: Optional[Engine] = None,
    schema_name: str = "public",
) -> int:
    """Kayıtlı DB katmanına yeni satırlar ekler (objectid tablosu)."""
    return _insert_geodataframe(
        schema,
        gdf,
        id_column=OBJECTID_COLUMN,
        engine=engine,
        schema_name=schema_name,
    )


def test_connection_for_engine(engine: Engine) -> dict[str, Any]:
    """Verilen engine üzerinde PostGIS bağlantısını doğrular."""
    with engine.connect() as conn:
        pg_version = conn.execute(text("SELECT version()")).scalar()
        postgis_version = conn.execute(text("SELECT PostGIS_Version()")).scalar()

    return {
        "postgres_version": pg_version,
        "postgis_version": postgis_version,
    }


def _insert_geodataframe(
    schema: dict[str, Any],
    gdf: Any,
    id_column: str,
    *,
    engine: Optional[Engine] = None,
    schema_name: str = "public",
) -> int:
    table_name = _validate_table_name(schema["service_name"])
    qualified_table = _qualified_table_name(schema_name, table_name)
    field_names = [field["name"] for field in schema.get("fields", [])]

    missing = [name for name in field_names if name not in gdf.columns]
    if missing:
        raise DatabaseError(f"GeoDataFrame'de eksik alanlar: {', '.join(missing)}")

    if field_names:
        field_cols = ", ".join(field_names)
        field_params = ", ".join(f":{name}" for name in field_names)
        insert_sql = text(
            f"INSERT INTO {qualified_table} ({field_cols}, geom) "
            f"VALUES ({field_params}, ST_SetSRID(ST_GeomFromText(:wkt), 4326))"
        )
    else:
        insert_sql = text(
            f"INSERT INTO {qualified_table} (geom) "
            f"VALUES (ST_SetSRID(ST_GeomFromText(:wkt), 4326))"
        )

    db_engine = _resolve_engine(engine)
    inserted = 0
    with db_engine.begin() as conn:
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
