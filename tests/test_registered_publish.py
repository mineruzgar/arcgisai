"""Kayıtlı DB yayın yardımcıları için birim testleri."""

import os
from unittest.mock import patch

from config import get_registered_publish_config
from db_manager import build_arcgis_create_table_sql
from registered_publish_manager import (
    _datastore_name_from_path,
    _mask_connection_string,
    build_datastore_detail_rows,
    build_feature_service_url,
    build_map_service_definition,
    build_server_connection_string,
    parse_arcgis_connection_properties,
    parse_server_connection_string,
)


def test_arcgis_table_sql_uses_objectid():
    schema = {
        "service_name": "hunat_binalari",
        "geometry_type": "esriGeometryPolygon",
        "fields": [{"name": "ad", "type": "esriFieldTypeString"}],
    }
    sql = build_arcgis_create_table_sql(schema)
    assert "objectid SERIAL PRIMARY KEY" in sql
    assert "\n    id SERIAL" not in sql
    assert "hunat_binalari" in sql


def test_build_server_connection_string():
    from config import DatabaseConfig

    db = DatabaseConfig(
        host="localhost",
        port=5432,
        name="arcgisai",
        user="arcgisai",
        password="secret",
    )
    conn = build_server_connection_string(db, "host.docker.internal")
    assert "SERVER=host.docker.internal" in conn
    assert "DATABASE=arcgisai" in conn
    assert "AUTHENTICATION_MODE=DBMS" in conn


def test_parse_server_connection_string():
    raw = (
        "SERVER=db.example.com;PORT=5432;DATABASE=vanegitim;"
        "USER=gis_user;PASSWORD=secret;AUTHENTICATION_MODE=DBMS;"
    )
    db = parse_server_connection_string(raw)
    assert db.host == "db.example.com"
    assert db.port == 5432
    assert db.name == "vanegitim"
    assert db.user == "gis_user"
    assert db.password == "secret"


def test_parse_arcgis_connection_properties():
    raw = (
        "ENCRYPTED_PASSWORD_UTF8=***;SERVER=localhost;INSTANCE=sde:postgresql:localhost;"
        "DBCLIENT=postgresql;DATABASE=sdepost;USER=vanegitim;VERSION=sde.DEFAULT;"
        "AUTHENTICATION_MODE=DBMS"
    )
    props = parse_arcgis_connection_properties(raw)
    assert props["server"] == "localhost"
    assert props["database"] == "sdepost"
    assert props["user"] == "vanegitim"
    assert props["instance"] == "sde:postgresql:localhost"
    assert props["password_protected"] is True


def test_build_datastore_detail_rows():
    datastore = {
        "connection_type": "shared",
        "is_managed": False,
        "is_read_only": False,
        "connection_properties": parse_arcgis_connection_properties(
            "SERVER=localhost;DATABASE=sdepost;USER=vanegitim;AUTHENTICATION_MODE=DBMS"
        ),
    }
    rows = build_datastore_detail_rows(datastore, schema_name="public")
    labels = {row["label"] for row in rows}
    assert "Sunucu" in labels
    assert "Veritabanı" in labels
    assert "Şema" in labels
    assert any(row["value"] == "localhost" for row in rows)


def test_parse_jdbc_postgresql_connection_string():
    raw = "jdbc:postgresql://db.example.com:5432/vanegitim?user=gis_user&password=secret"
    db = parse_server_connection_string(raw)
    assert db.host == "db.example.com"
    assert db.name == "vanegitim"
    assert db.user == "gis_user"
    assert db.password == "secret"


def test_parse_encrypted_connection_returns_partial_config():
    raw = (
        "ENCRYPTED_PASSWORD_UTF8=***;SERVER=VMI1093360.CONTABOSERVER.NET;"
        "INSTANCE=sde:postgresql:VMI1093360.CONTABOSERVER.NET,9876;"
        "DBCLIENT=postgresql;DB_CONNECTION_PROPERTIES=VMI1093360.CONTABOSERVER.NET,9876;"
        "DATABASE=db_o0iv2;USER=hsu_tvxzo;VERSION=sde.DEFAULT;AUTHENTICATION_MODE=DBMS"
    )
    db = parse_server_connection_string(raw)
    assert db.host == "VMI1093360.CONTABOSERVER.NET"
    assert db.port == 9876
    assert db.name == "db_o0iv2"
    assert db.user == "hsu_tvxzo"
    assert db.password == ""


def test_parse_arcgis_connection_properties_resolves_port():
    raw = (
        "ENCRYPTED_PASSWORD_UTF8=***;SERVER=VMI1093360.CONTABOSERVER.NET;"
        "INSTANCE=sde:postgresql:VMI1093360.CONTABOSERVER.NET,9876;"
        "DATABASE=db_o0iv2;USER=hsu_tvxzo"
    )
    props = parse_arcgis_connection_properties(raw)
    assert props["server"] == "VMI1093360.CONTABOSERVER.NET"
    assert props["port"] == 9876
    assert props["database"] == "db_o0iv2"
    assert props["password_protected"] is True


def test_build_feature_service_url_with_folder():
    config = get_registered_publish_config()
    with patch.dict(
        os.environ,
        {
            "ARCGIS_PUBLISH_MODE": "registered_db",
            "ARCGIS_SERVER_PUBLIC_URL": "https://gis.example.com/arcgis",
            "ARCGIS_SERVER_FOLDER": "melikgazi",
        },
        clear=False,
    ):
        config = get_registered_publish_config()
        url = build_feature_service_url(config, "hunat_binalari")
    assert url == (
        "https://gis.example.com/arcgis/rest/services/melikgazi/hunat_binalari/FeatureServer"
    )


def test_mask_connection_string():
    raw = "SERVER=db;PASSWORD=secret;ENCRYPTED_PASSWORD_UTF8=abc123"
    masked = _mask_connection_string(raw)
    assert "PASSWORD=***" in masked
    assert "ENCRYPTED_PASSWORD_UTF8=***" in masked
    assert "secret" not in masked


def test_parse_encrypted_password_uses_target_db_override():
    with patch.dict(
        os.environ,
        {
            "ARCGIS_TARGET_DB_HOST": "db.example.com",
            "ARCGIS_TARGET_DB_PORT": "5432",
            "ARCGIS_TARGET_DB_NAME": "vanegitim",
            "ARCGIS_TARGET_DB_USER": "gis_user",
            "ARCGIS_TARGET_DB_PASSWORD": "secret",
        },
        clear=False,
    ):
        raw = (
            "SERVER=db.example.com;PORT=5432;DATABASE=vanegitim;"
            "USER=gis_user;ENCRYPTED_PASSWORD_UTF8=abc123;AUTHENTICATION_MODE=DBMS;"
        )
        db = parse_server_connection_string(raw)
    assert db.host == "db.example.com"
    assert db.name == "vanegitim"
    assert db.password == "secret"
    assert _datastore_name_from_path("/enterpriseDatabases/arcgisai_postgis") == "arcgisai_postgis"


def test_build_map_service_definition_contains_datastore():
    with patch.dict(
        os.environ,
        {
            "ARCGIS_PUBLISH_MODE": "registered_db",
            "ARCGIS_REGISTERED_DATASTORE": "arcgisai_postgis",
            "ARCGIS_DB_SCHEMA": "public",
        },
        clear=False,
    ):
        config = get_registered_publish_config()
        schema = {
            "service_name": "eczaneler",
            "geometry_type": "esriGeometryPoint",
            "fields": [{"name": "ad", "type": "esriFieldTypeString", "alias": "Ad"}],
        }
        service = build_map_service_definition(schema, config)
    assert service["serviceName"] == "eczaneler"
    assert service["type"] == "MapServer"
    layer = service["layers"][0]
    assert layer["dataSource"]["datasetName"] == "public.eczaneler"
    assert layer["dataSource"]["datastore"] == "/enterpriseDatabases/arcgisai_postgis"
