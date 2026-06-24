"""Kayıtlı PostGIS datastore üzerinden referanslı Feature Service yayını."""

from __future__ import annotations

import re
from typing import Any, Optional

import geopandas as gpd
from arcgis.gis import GIS
from sqlalchemy import text
from sqlalchemy.engine import Engine

from config import DatabaseConfig, RegisteredPublishConfig, get_database_config, get_registered_publish_config, get_target_database_config, update_env_variable
from db_manager import (
    append_geodataframe_to_arcgis_table,
    create_arcgis_table_from_schema,
    get_engine,
    get_layer_registry,
    get_table_row_count,
    table_exists,
    test_connection_for_engine,
    upsert_layer_registry,
)
from gis_manager import GISError, build_layer_definition, connect_gis

SERVICE_NAME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


class RegisteredPublishError(GISError):
    """Kayıtlı DB yayın hatası."""


def _validate_service_name(service_name: str) -> str:
    normalized = re.sub(r"[^a-z0-9_]", "_", service_name.lower()).strip("_")
    if not normalized:
        raise RegisteredPublishError("Geçersiz servis adı.")
    if not SERVICE_NAME_PATTERN.match(normalized):
        normalized = f"svc_{normalized}"
    return normalized


def build_server_connection_string(
    db_config: DatabaseConfig,
    server_host: str,
) -> str:
    return (
        f"SERVER={server_host};"
        f"PORT={db_config.port};"
        f"DATABASE={db_config.name};"
        f"USER={db_config.user};"
        f"PASSWORD={db_config.password};"
        f"AUTHENTICATION_MODE=DBMS;"
    )


def _host_port_from_instance(instance: str) -> tuple[Optional[str], Optional[int]]:
    """sde:postgresql:host,port biçiminden sunucu ve port çıkarır."""
    value = (instance or "").strip()
    if not value:
        return None, None
    tail = value.split(":", 2)[-1] if value.count(":") >= 2 else value
    if "," in tail:
        host_part, port_part = tail.rsplit(",", 1)
        try:
            return host_part.strip(), int(port_part.strip())
        except ValueError:
            return tail.strip(), None
    return tail.strip(), None


def _resolve_host_port_from_arcgis_parts(parts: dict[str, str]) -> tuple[str, int]:
    host = (parts.get("SERVER") or parts.get("HOST") or "").strip()
    port_raw = (parts.get("PORT") or "").strip()
    port = int(port_raw) if port_raw.isdigit() else 5432

    instance_host, instance_port = _host_port_from_instance(parts.get("INSTANCE") or "")
    if instance_host:
        host = host or instance_host
    if instance_port:
        port = instance_port

    conn_props = (parts.get("DB_CONNECTION_PROPERTIES") or "").strip()
    if conn_props:
        if "," in conn_props:
            host_part, port_part = conn_props.rsplit(",", 1)
            host = host or host_part.strip()
            if port_part.strip().isdigit():
                port = int(port_part.strip())
        elif not host:
            host = conn_props

    return host, port


def database_config_from_arcgis_properties(props: dict[str, Any]) -> Optional[DatabaseConfig]:
    """Şifreli veya kısmi ArcGIS bağlantı özelliklerinden DB yapılandırması üretir."""
    host = str(props.get("server") or "").strip()
    port_raw = props.get("port")
    try:
        port = int(port_raw) if port_raw not in (None, "") else 5432
    except (TypeError, ValueError):
        port = 5432
    name = str(props.get("database") or "").strip()
    user = str(props.get("user") or "").strip()
    if not host or not name or not user:
        return None
    return DatabaseConfig(host=host, port=port, name=name, user=user, password="")


def parse_server_connection_string(connection_string: str) -> DatabaseConfig:
    """ArcGIS Server datastore bağlantı dizesinden PostgreSQL yapılandırması üretir."""
    raw = (connection_string or "").strip()
    if not raw:
        raise RegisteredPublishError("Datastore bağlantı dizesi bulunamadı.")

    if raw.lower().startswith("jdbc:postgresql://"):
        return _parse_jdbc_postgresql_url(raw)

    parts: dict[str, str] = {}
    for segment in raw.split(";"):
        segment = segment.strip()
        if not segment or "=" not in segment:
            continue
        key, value = segment.split("=", 1)
        parts[key.strip().upper()] = value.strip()

    if parts.get("ENCRYPTED_PASSWORD") or parts.get("ENCRYPTED_PASSWORD_UTF8"):
        override = get_target_database_config()
        if override:
            return override
        props = parse_arcgis_connection_properties(raw)
        partial = database_config_from_arcgis_properties(props)
        if partial:
            return partial
        host, port = _resolve_host_port_from_arcgis_parts(parts)
        name = parts.get("DATABASE") or parts.get("DBNAME")
        user = parts.get("USER") or parts.get("UID")
        if host and name and user:
            return DatabaseConfig(
                host=host,
                port=port,
                name=str(name),
                user=str(user),
                password="",
            )
        raise RegisteredPublishError(
            "Datastore bağlantı dizesi şifreli ve okunamadı. "
            "ARCGIS_TARGET_DB_* değişkenlerini yapılandırın."
        )

    host, port = _resolve_host_port_from_arcgis_parts(parts)
    name = parts.get("DATABASE") or parts.get("DBNAME")
    user = parts.get("USER") or parts.get("UID")
    password = parts.get("PASSWORD") or parts.get("PASSWORD_UTF8") or ""

    if not host or not name or not user:
        raise RegisteredPublishError(
            "Datastore bağlantı dizesi eksik veya okunamadı: "
            f"{_mask_connection_string(raw)}"
        )

    return DatabaseConfig(
        host=host,
        port=port,
        name=str(name),
        user=str(user),
        password=password,
    )


def _parse_jdbc_postgresql_url(jdbc_url: str) -> DatabaseConfig:
    from urllib.parse import parse_qs, urlparse

    normalized = jdbc_url[len("jdbc:") :]
    parsed = urlparse(normalized)
    if parsed.scheme != "postgresql":
        raise RegisteredPublishError(f"Desteklenmeyen JDBC bağlantısı: {jdbc_url}")

    query = parse_qs(parsed.query)
    user = parsed.username or (query.get("user", [""])[0])
    password = parsed.password or (query.get("password", [""])[0])
    name = (parsed.path or "").lstrip("/")
    if not parsed.hostname or not name or not user:
        raise RegisteredPublishError("JDBC PostgreSQL bağlantı dizesi eksik.")

    return DatabaseConfig(
        host=parsed.hostname,
        port=parsed.port or 5432,
        name=name,
        user=user,
        password=password,
    )


def _connection_strings_from_item(item: Any) -> list[str]:
    if hasattr(item, "properties") and item.properties:
        data = dict(item.properties)
    elif isinstance(item, dict):
        data = item
    else:
        data = {}

    info = data.get("info") or {}
    strings: list[str] = []
    for key in ("clientConnectionString", "JDBCConnection", "connectionString"):
        value = str(info.get(key) or "").strip()
        if value and value not in strings:
            strings.append(value)
    return strings


def _raw_connection_string_from_item(item: Any) -> str:
    strings = _connection_strings_from_item(item)
    return strings[0] if strings else ""


def fetch_datastore_database_config(
    gis: GIS,
    publish_config: RegisteredPublishConfig,
) -> DatabaseConfig:
    """Seçili datastore'un ArcGIS Server kaydındaki bağlantısını çözümler."""
    server = get_hosting_server(gis)
    target = publish_config.datastore_path.lower()

    try:
        raw_items = server.datastores.list()
    except Exception as exc:
        raise RegisteredPublishError(f"Datastore listesi alınamadı: {exc}") from exc

    for item in raw_items:
        path = str(getattr(item, "path", "") or getattr(item, "_path", "") or "")
        if path.lower() != target:
            continue

        conn_errors: list[str] = []
        for conn_str in _connection_strings_from_item(item):
            try:
                return parse_server_connection_string(conn_str)
            except RegisteredPublishError as exc:
                conn_errors.append(str(exc))

        override = get_target_database_config()
        if override:
            return override

        detail = conn_errors[-1] if conn_errors else "Bağlantı dizesi alınamadı."
        raise RegisteredPublishError(
            f"«{publish_config.datastore_name}» veritabanına bağlanılamadı: {detail}"
        )

    raise RegisteredPublishError(
        f"Kayıtlı datastore bulunamadı: {publish_config.datastore_name}"
    )


def resolve_datastore_engine(
    gis: GIS,
    publish_config: RegisteredPublishConfig,
) -> tuple[Engine, DatabaseConfig]:
    db_config = fetch_datastore_database_config(gis, publish_config)
    return get_engine(db_config), db_config


def parse_arcgis_connection_properties(connection_string: str) -> dict[str, Any]:
    """ArcGIS enterprise geodatabase bağlantı dizesini okunur alanlara çevirir."""
    parts: dict[str, str] = {}
    for segment in (connection_string or "").split(";"):
        segment = segment.strip()
        if not segment or "=" not in segment:
            continue
        key, value = segment.split("=", 1)
        parts[key.strip().upper()] = value.strip()

    host, port = _resolve_host_port_from_arcgis_parts(parts)
    password_protected = bool(
        parts.get("ENCRYPTED_PASSWORD") or parts.get("ENCRYPTED_PASSWORD_UTF8")
    )

    return {
        "server": host,
        "instance": parts.get("INSTANCE") or "",
        "database": parts.get("DATABASE") or parts.get("DBNAME") or "",
        "user": parts.get("USER") or parts.get("UID") or "",
        "port": port,
        "db_client": parts.get("DBCLIENT") or "",
        "version": parts.get("VERSION") or "",
        "authentication_mode": parts.get("AUTHENTICATION_MODE") or "",
        "password_protected": password_protected,
    }


def build_datastore_detail_rows(
    datastore: dict[str, Any],
    *,
    schema_name: str = "public",
) -> list[dict[str, str]]:
    props = datastore.get("connection_properties") or parse_arcgis_connection_properties(
        str(datastore.get("connection_summary") or "")
    )
    conn_type = str(datastore.get("connection_type") or "")
    conn_labels = {
        "shared": "paylaşımlı (shared)",
        "private": "özel (private)",
    }
    read_only = datastore.get("is_read_only")
    if read_only is True:
        access = "salt okunur"
    elif read_only is False:
        access = "okuma-yazma"
    else:
        access = ""

    rows = [
        {"label": "Sunucu", "value": props.get("server") or ""},
        {"label": "Veritabanı", "value": props.get("database") or ""},
        {"label": "Kullanıcı", "value": props.get("user") or ""},
        {"label": "Şema", "value": schema_name},
        {"label": "Instance", "value": props.get("instance") or ""},
        {"label": "Bağlantı tipi", "value": conn_labels.get(conn_type.lower(), conn_type)},
        {"label": "Erişim", "value": access},
        {
            "label": "Yönetilen",
            "value": "evet" if datastore.get("is_managed") else "hayır" if datastore.get("is_managed") is False else "",
        },
        {"label": "Kimlik doğrulama", "value": props.get("authentication_mode") or ""},
        {"label": "SDE sürümü", "value": props.get("version") or ""},
    ]
    if props.get("password_protected"):
        rows.append({"label": "Şifre", "value": "ArcGIS üzerinde şifreli"})
    return [row for row in rows if row.get("value")]


def fetch_datastore_record(
    gis: GIS,
    datastore_ref: str,
    *,
    configured_path: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Sunucudan tek bir datastore kaydını bağlantı özellikleriyle döndürür."""
    publish_config = get_registered_publish_config()
    configured_path = configured_path or publish_config.datastore_path
    ref = (datastore_ref or "").strip()
    if ref.startswith("/"):
        target = ref.lower()
        name = _datastore_name_from_path(ref)
    else:
        name = ref
        target = f"/enterpriseDatabases/{name}".lower()

    server = get_hosting_server(gis)
    try:
        raw_items = server.datastores.list()
    except Exception as exc:
        raise RegisteredPublishError(f"Datastore kaydı alınamadı: {exc}") from exc

    for item in raw_items:
        path = str(getattr(item, "path", "") or getattr(item, "_path", "") or "")
        item_name = _datastore_name_from_path(path)
        if path.lower() != target and item_name.lower() != name.lower():
            continue

        record = _normalize_datastore_item(
            item,
            server_url=getattr(server, "url", None),
            server_role=_server_role(server),
            configured_path=configured_path,
        )
        for conn_str in _connection_strings_from_item(item):
            record["connection_properties"] = parse_arcgis_connection_properties(conn_str)
            record["connection_summary"] = _mask_connection_string(conn_str)
            break
        else:
            record["connection_properties"] = parse_arcgis_connection_properties(
                str(record.get("connection_summary") or "")
            )
        return record

    return None


def _mask_connection_string(connection_string: str) -> str:
    if not connection_string:
        return ""
    masked = re.sub(
        r"(PASSWORD(?:_UTF8)?=)([^;]+)",
        r"\1***",
        connection_string,
        flags=re.IGNORECASE,
    )
    masked = re.sub(
        r"(ENCRYPTED_PASSWORD(?:_UTF8)?=)([^;]+)",
        r"\1***",
        masked,
        flags=re.IGNORECASE,
    )
    return masked


def _server_role(server: Any) -> Optional[str]:
    return getattr(server, "role", None) or getattr(server, "serverFunction", None)


def _datastore_name_from_path(path: str) -> str:
    if not path:
        return ""
    return path.rstrip("/").rsplit("/", 1)[-1]


def _normalize_datastore_item(
    item: Any,
    *,
    server_url: Optional[str],
    server_role: Optional[str],
    configured_path: str,
) -> dict[str, Any]:
    if hasattr(item, "properties") and item.properties:
        data = dict(item.properties)
    elif isinstance(item, dict):
        data = item
    else:
        data = {}

    path = str(data.get("path") or getattr(item, "path", "") or getattr(item, "_path", "") or "")
    info = data.get("info") or {}
    connection_string = (
        info.get("connectionString")
        or info.get("clientConnectionString")
        or info.get("JDBCConnection")
        or ""
    )

    return {
        "path": path,
        "name": _datastore_name_from_path(path),
        "type": data.get("type"),
        "id": data.get("id"),
        "provider": data.get("provider"),
        "connection_type": info.get("dataStoreConnectionType") or info.get("connectionType"),
        "is_managed": info.get("isManaged"),
        "is_read_only": info.get("isReadOnly"),
        "total_ref_count": data.get("totalRefCount"),
        "server_url": server_url,
        "server_role": server_role,
        "configured": bool(path and path.lower() == configured_path.lower()),
        "connection_summary": _mask_connection_string(str(connection_string)),
    }


def _list_datastores_for_server(
    server: Any,
    *,
    types: Optional[str] = None,
    configured_path: str,
) -> tuple[dict[str, Any], list[dict[str, Any]], Optional[str]]:
    server_url = getattr(server, "url", None)
    role = _server_role(server)
    server_summary = {
        "url": server_url,
        "role": role,
        "has_datastores": False,
    }
    records: list[dict[str, Any]] = []

    datastore_manager = getattr(server, "datastores", None)
    if datastore_manager is None:
        return server_summary, records, "Sunucuda datastore yöneticisi yok."

    server_summary["has_datastores"] = True
    try:
        if types:
            search_result = datastore_manager.search(types=types)
            raw_items = search_result.get("items", []) if isinstance(search_result, dict) else []
        else:
            raw_items = datastore_manager.list()
    except Exception as exc:
        return server_summary, records, f"Datastore listesi alınamadı: {exc}"

    for item in raw_items:
        records.append(
            _normalize_datastore_item(
                item,
                server_url=server_url,
                server_role=role,
                configured_path=configured_path,
            )
        )

    try:
        roots = datastore_manager.data_items.get("rootItems", [])
        server_summary["root_categories"] = roots
    except Exception:
        server_summary["root_categories"] = []

    return server_summary, records, None


def _list_portal_datastore_items(gis: GIS) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    try:
        results = gis.content.search('type:"Data Store"', max_items=50)
    except Exception:
        return items

    portal_url = (gis.url or "").rstrip("/")
    for item in results:
        item_id = getattr(item, "id", None)
        items.append(
            {
                "item_id": item_id,
                "title": getattr(item, "title", ""),
                "type": getattr(item, "type", ""),
                "owner": getattr(item, "owner", ""),
                "portal_url": (
                    f"{portal_url}/home/item.html?id={item_id}" if portal_url and item_id else None
                ),
            }
        )
    return items


def get_registered_publish_config_payload() -> dict[str, Any]:
    publish_config = get_registered_publish_config()
    return {
        "mode": publish_config.mode,
        "enabled": publish_config.enabled,
        "datastore_name": publish_config.datastore_name,
        "datastore_path": publish_config.datastore_path,
        "server_public_url": publish_config.server_public_url or None,
        "server_folder": publish_config.server_folder or None,
        "db_server_host": publish_config.db_server_host,
        "schema_name": publish_config.schema_name,
        "auto_register_datastore": publish_config.auto_register_datastore,
    }


def update_registered_datastore(datastore_name: str, *, enable_mode: bool = True) -> dict[str, Any]:
    normalized = datastore_name.strip().strip("/")
    if normalized.startswith("/enterpriseDatabases/"):
        normalized = _datastore_name_from_path(normalized)
    if not normalized:
        raise RegisteredPublishError("Datastore adı boş olamaz.")

    update_env_variable("ARCGIS_REGISTERED_DATASTORE", normalized)
    if enable_mode and get_registered_publish_config().mode != "registered_db":
        update_env_variable("ARCGIS_PUBLISH_MODE", "registered_db")

    return get_registered_publish_config_payload()


def list_server_datastores(
    gis: Optional[GIS] = None,
    *,
    server_role: Optional[str] = None,
    types: Optional[str] = None,
    include_portal_items: bool = True,
) -> dict[str, Any]:
    """Federasyonlu ArcGIS Server(lar) üzerindeki kayıtlı datastore'ları listeler."""
    gis = gis or connect_gis()
    publish_config = get_registered_publish_config()
    configured_path = publish_config.datastore_path

    servers: list[dict[str, Any]] = []
    datastores: list[dict[str, Any]] = []
    errors: list[str] = []

    try:
        server_list = gis.admin.servers.list()
    except Exception as exc:
        raise RegisteredPublishError(f"Federasyon sunucuları alınamadı: {exc}") from exc

    if not server_list:
        raise RegisteredPublishError("Portal ile federasyonlu ArcGIS Server bulunamadı.")

    role_filter = server_role.upper() if server_role else None
    for server in server_list:
        role = _server_role(server)
        if role_filter and role_filter not in str(role or "").upper():
            continue

        summary, records, error = _list_datastores_for_server(
            server,
            types=types,
            configured_path=configured_path,
        )
        servers.append(summary)
        datastores.extend(records)
        if error:
            errors.append(error)

    configured = next((item for item in datastores if item.get("configured")), None)
    portal_items = _list_portal_datastore_items(gis) if include_portal_items else []

    return {
        "configured_datastore_path": configured_path,
        "configured_datastore": configured,
        "count": len(datastores),
        "types_filter": types,
        "server_role_filter": server_role,
        "servers": servers,
        "datastores": datastores,
        "portal_datastore_items": portal_items,
        "errors": errors,
    }


def get_hosting_server(gis: GIS):
    try:
        servers = gis.admin.servers.list()
    except Exception as exc:
        raise RegisteredPublishError(f"Federasyon sunucuları alınamadı: {exc}") from exc

    if not servers:
        raise RegisteredPublishError("Portal ile federasyonlu ArcGIS Server bulunamadı.")

    for server in servers:
        role = str(getattr(server, "role", "") or "").upper()
        if "HOSTING" in role:
            return server

    return servers[0]


def build_feature_service_url(
    publish_config: RegisteredPublishConfig,
    service_name: str,
) -> Optional[str]:
    if not publish_config.server_public_url:
        return None
    folder = publish_config.server_folder
    if folder:
        return (
            f"{publish_config.server_public_url}/rest/services/"
            f"{folder}/{service_name}/FeatureServer"
        )
    return f"{publish_config.server_public_url}/rest/services/{service_name}/FeatureServer"


def build_map_service_definition(
    schema: dict[str, Any],
    publish_config: RegisteredPublishConfig,
) -> dict[str, Any]:
    service_name = _validate_service_name(schema["service_name"])
    layer_name = schema.get("layer_name", service_name)
    layer_definition = build_layer_definition(schema)
    layer_definition["id"] = 0
    layer_definition["name"] = layer_name
    qualified_table = f"{publish_config.schema_name}.{service_name}"
    layer_definition["dataSource"] = {
        "type": "table",
        "workspaceFactory": "sde",
        "datasetName": qualified_table,
        "datastore": publish_config.datastore_path,
    }

    return {
        "serviceName": service_name,
        "type": "MapServer",
        "description": schema.get("description", layer_name),
        "capabilities": "Map,Query,Data",
        "properties": {
            "maxRecordCount": 2000,
            "supportedQueryFormats": "JSON, geoJSON, PBF",
        },
        "extensions": [
            {
                "typeName": "FeatureServer",
                "capabilities": "Create,Delete,Query,Update,Editing",
                "enabled": "true",
                "properties": {},
            }
        ],
        "frameworkProperties": {},
        "datasets": [],
        "tables": [],
        "layers": [layer_definition],
    }


def _datastore_registered(server, publish_config: RegisteredPublishConfig) -> bool:
    try:
        datastores = server.datastores.list()
    except Exception:
        return False

    target = publish_config.datastore_path.lower()
    for item in datastores:
        path = str(getattr(item, "path", "") or getattr(item, "_path", "")).lower()
        if path == target:
            return True
    return False


def ensure_registered_datastore(gis: GIS, publish_config: RegisteredPublishConfig) -> dict[str, Any]:
    server = get_hosting_server(gis)
    if _datastore_registered(server, publish_config):
        return {"registered": True, "status": "exists", "datastore_path": publish_config.datastore_path}

    if not publish_config.auto_register_datastore:
        return {
            "registered": False,
            "status": "missing",
            "datastore_path": publish_config.datastore_path,
            "message": (
                "PostGIS datastore ArcGIS Server'da kayıtlı değil. "
                "ARCGIS_AUTO_REGISTER_DATASTORE=true yapın veya Server Manager'dan kaydedin."
            ),
        }

    db_config = get_database_config()
    conn_str = build_server_connection_string(db_config, publish_config.db_server_host)
    result = server.datastores.add_database(
        name=publish_config.datastore_name,
        conn_str=conn_str,
        conn_type="shared",
    )
    if result is None:
        return {
            "registered": False,
            "status": "register_failed",
            "datastore_path": publish_config.datastore_path,
            "message": "Datastore otomatik kaydı başarısız oldu.",
        }
    return {"registered": True, "status": "registered", "datastore_path": publish_config.datastore_path}


def get_registered_publish_status(
    gis: Optional[GIS] = None,
    *,
    datastore_ref: Optional[str] = None,
) -> dict[str, Any]:
    publish_config = get_registered_publish_config()
    active_datastore = (datastore_ref or publish_config.datastore_name or "").strip()
    db_info: dict[str, Any] = {"connected": False, "source": "local"}
    server_info: dict[str, Any] = {"available": False}
    datastore_info: dict[str, Any] = {"registered": False}

    if publish_config.enabled:
        try:
            gis = gis or connect_gis()
            server = get_hosting_server(gis)
            server_info = {
                "available": True,
                "url": getattr(server, "url", None),
                "role": getattr(server, "role", None),
            }
            lookup_config = publish_config
            if active_datastore and active_datastore != publish_config.datastore_name:
                lookup_config = RegisteredPublishConfig(
                    mode=publish_config.mode,
                    datastore_name=active_datastore,
                    server_folder=publish_config.server_folder,
                    server_public_url=publish_config.server_public_url,
                    db_server_host=publish_config.db_server_host,
                    auto_register_datastore=publish_config.auto_register_datastore,
                    schema_name=publish_config.schema_name,
                )
            datastore_info = ensure_registered_datastore(gis, lookup_config)
            if datastore_info.get("registered"):
                db_config = fetch_datastore_database_config(gis, lookup_config)
                db_info = {
                    "host": db_config.host,
                    "database": db_config.name,
                    "user": db_config.user,
                    "port": db_config.port,
                    "source": "datastore",
                    "datastore_name": lookup_config.datastore_name,
                    "password_protected": not bool(db_config.password),
                }
                if db_config.password:
                    engine = get_engine(db_config)
                    db_info.update(
                        {
                            **test_connection_for_engine(engine),
                            "connected": True,
                            "password_protected": False,
                        }
                    )
                else:
                    db_info["connected"] = False
                    db_info["note"] = (
                        "Bağlantı bilgileri datastore kaydından okundu; "
                        "şifre ArcGIS sunucusunda saklı."
                    )
            elif active_datastore:
                try:
                    record = fetch_datastore_record(gis, active_datastore)
                    props = (record or {}).get("connection_properties") or {}
                    partial = database_config_from_arcgis_properties(props)
                    if partial:
                        db_info.update(
                            {
                                "host": partial.host,
                                "database": partial.name,
                                "user": partial.user,
                                "port": partial.port,
                                "source": "datastore",
                                "datastore_name": active_datastore,
                                "password_protected": bool(props.get("password_protected")),
                                "connected": False,
                                "note": (
                                    "Bağlantı bilgileri datastore kaydından okundu; "
                                    "şifre ArcGIS sunucusunda saklı."
                                ),
                            }
                        )
                except Exception:
                    pass
        except GISError as exc:
            server_info["error"] = str(exc)
            db_info["error"] = str(exc)
        except Exception as exc:
            server_info["error"] = str(exc)
            db_info["error"] = str(exc)
    else:
        try:
            engine = get_engine()
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            db_info = {**test_connection_for_engine(engine), "connected": True, "source": "local"}
        except Exception as exc:
            db_info["error"] = str(exc)

    resolved_name = active_datastore or publish_config.datastore_name
    return {
        "mode": publish_config.mode,
        "enabled": publish_config.enabled,
        "datastore_name": resolved_name,
        "datastore_path": f"/enterpriseDatabases/{resolved_name}",
        "server_public_url": publish_config.server_public_url or None,
        "server_folder": publish_config.server_folder or None,
        "db_server_host": publish_config.db_server_host,
        "database": db_info,
        "server": server_info,
        "datastore": datastore_info,
        "live_sync": (
            "DB'ye eklenen kayıtlar, referanslı servis yayınlandıktan sonra "
            "web haritasında anında sorgulanabilir (yeniden yayın gerekmez)."
        ),
    }


def _find_portal_item(gis: GIS, service_name: str) -> Optional[dict[str, Any]]:
    try:
        results = gis.content.search(
            query=f'title:"{service_name}" AND type:"Feature Service"',
            max_items=5,
        )
    except Exception:
        return None

    for item in results:
        url = getattr(item, "url", "") or ""
        if service_name.lower() in url.lower():
            return {
                "item_id": item.id,
                "item_title": item.title,
                "service_url": url,
                "type": item.type,
            }
    return None


def _create_map_service(gis: GIS, service_definition: dict[str, Any], folder: str) -> dict[str, Any]:
    server = get_hosting_server(gis)
    services = server.services
    if folder:
        if folder not in services.folders:
            services.create_folder(folder)
        services._folder = folder

    response = services.create_service(service_definition)
    if not isinstance(response, dict):
        raise RegisteredPublishError("Sunucu servis oluşturma yanıtı geçersiz.")

    status = str(response.get("status", "")).lower()
    if status not in ("success", "succeeded", "ok"):
        message = response.get("messages") or response.get("error") or response
        raise RegisteredPublishError(f"Referanslı servis oluşturulamadı: {message}")

    return response


def _ensure_arcgis_table(
    schema: dict[str, Any],
    *,
    engine: Engine,
    schema_name: str,
) -> str:
    table_name = schema["service_name"]
    if not table_exists(table_name, engine=engine, schema_name=schema_name):
        return create_arcgis_table_from_schema(
            schema,
            engine=engine,
            schema_name=schema_name,
        )
    return table_name


def publish_registered_layer(
    schema: dict[str, Any],
    gdf: Optional[gpd.GeoDataFrame] = None,
    *,
    gis: Optional[GIS] = None,
    publish_config: Optional[RegisteredPublishConfig] = None,
) -> dict[str, Any]:
    """
    PostGIS tablosuna yazar ve mümkünse kayıtlı datastore üzerinden referanslı servis yayınlar.
    Servis zaten varsa yalnızca DB'ye ekler — web katmanı anında güncellenir.
    """
    publish_config = publish_config or get_registered_publish_config()
    if not publish_config.enabled:
        raise RegisteredPublishError(
            "Kayıtlı DB yayın modu kapalı. ARCGIS_PUBLISH_MODE=registered_db ayarlayın."
        )

    gis = gis or connect_gis()
    portal_url = gis.url or ""
    service_name = _validate_service_name(schema["service_name"])
    schema = {**schema, "service_name": service_name}
    schema_name = publish_config.schema_name

    try:
        datastore_engine, datastore_db = resolve_datastore_engine(gis, publish_config)
    except RegisteredPublishError as exc:
        raise RegisteredPublishError(
            f"Seçili datastore veritabanına bağlanılamadı: {exc}"
        ) from exc

    registry = get_layer_registry(service_name)
    _ensure_arcgis_table(schema, engine=datastore_engine, schema_name=schema_name)

    inserted = 0
    if gdf is not None and not gdf.empty:
        if gdf.crs is None:
            gdf = gdf.set_crs(epsg=4326)
        inserted = append_geodataframe_to_arcgis_table(
            schema,
            gdf,
            engine=datastore_engine,
            schema_name=schema_name,
        )

    total_rows = get_table_row_count(
        service_name,
        engine=datastore_engine,
        schema_name=schema_name,
    )
    target_db_label = f"{datastore_db.host}/{datastore_db.name}"

    if registry and registry.get("service_url") and registry.get("publish_status") == "published":
        upsert_layer_registry(
            service_name,
            service_name=service_name,
            service_url=registry["service_url"],
            item_id=registry.get("item_id"),
            datastore_path=publish_config.datastore_path,
            publish_status="published",
            feature_count=total_rows,
            metadata={"last_append": inserted, "database": target_db_label},
        )
        return {
            "publish_mode": "registered_db",
            "service_name": service_name,
            "service_url": registry["service_url"],
            "item_id": registry.get("item_id"),
            "portal_url": (
                f"{portal_url.rstrip('/')}/home/item.html?id={registry['item_id']}"
                if registry.get("item_id")
                else None
            ),
            "feature_count": total_rows,
            "inserted_count": inserted,
            "live_sync": True,
            "database": target_db_label,
            "datastore_path": publish_config.datastore_path,
            "message": (
                f"{inserted} kayıt {target_db_label} veritabanına eklendi. "
                "Referanslı servis canlı — web haritasında anında görünür."
            ),
        }

    datastore_status = ensure_registered_datastore(gis, publish_config)
    service_url = build_feature_service_url(publish_config, service_name)
    item_info: Optional[dict[str, Any]] = None
    publish_status = "db_only"
    publish_error: Optional[str] = None

    if datastore_status.get("registered"):
        try:
            service_definition = build_map_service_definition(schema, publish_config)
            _create_map_service(gis, service_definition, publish_config.server_folder)
            item_info = _find_portal_item(gis, service_name)
            if item_info:
                service_url = item_info["service_url"]
            publish_status = "published"
        except GISError as exc:
            publish_error = str(exc)
            publish_status = "pending_service"

    registry_row = upsert_layer_registry(
        service_name,
        service_name=service_name,
        service_url=service_url,
        item_id=item_info.get("item_id") if item_info else None,
        datastore_path=publish_config.datastore_path,
        publish_status=publish_status,
        feature_count=total_rows,
        metadata={
            "datastore_status": datastore_status,
            "publish_error": publish_error,
            "database": target_db_label,
        },
    )

    message_parts = [f"{total_rows} kayıt {target_db_label} veritabanında."]
    if publish_status == "published" and service_url:
        message_parts.append("Referanslı Feature Service yayınlandı; DB güncellemeleri web'de anında görünür.")
    elif publish_status == "pending_service":
        message_parts.append(
            "Veri PostGIS'te hazır. Servis yayını için ArcGIS Pro'dan 'Reference registered data' "
            "ile bir kez yayınlayın veya ARCGIS_SERVER_PUBLIC_URL ayarını doğrulayın."
        )
    else:
        message_parts.append(datastore_status.get("message", "Datastore kaydı gerekli."))

    return {
        "publish_mode": "registered_db",
        "service_name": service_name,
        "service_url": service_url,
        "item_id": registry_row.get("item_id"),
        "portal_url": (
            f"{portal_url.rstrip('/')}/home/item.html?id={registry_row['item_id']}"
            if registry_row.get("item_id")
            else None
        ),
        "feature_count": total_rows,
        "inserted_count": inserted,
        "live_sync": publish_status == "published",
        "publish_status": publish_status,
        "datastore": datastore_status,
        "database": target_db_label,
        "datastore_path": publish_config.datastore_path,
        "publish_error": publish_error,
        "message": " ".join(message_parts),
    }


def append_to_registered_layer(
    table_name: str,
    gdf: gpd.GeoDataFrame,
    schema: dict[str, Any],
    *,
    gis: Optional[GIS] = None,
) -> dict[str, Any]:
    """Mevcut kayıtlı DB katmanına veri ekler."""
    schema = {**schema, "service_name": table_name}
    return publish_registered_layer(schema, gdf, gis=gis)
