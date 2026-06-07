"""ArcGIS Enterprise bağlantısı ve Feature Layer yayınlama modülü."""

from typing import Any, Optional

import geopandas as gpd
from arcgis.features import FeatureLayerCollection
from arcgis.features.geo._accessor import GeoAccessor
from arcgis.gis import GIS
from sqlalchemy.engine import Engine

from config import get_arcgis_config
from db_manager import _validate_table_name, get_engine

OBJECTID_FIELD: dict[str, Any] = {
    "name": "OBJECTID",
    "type": "esriFieldTypeOID",
    "actualType": "int",
    "alias": "OBJECTID",
    "sqlType": "sqlTypeInteger",
    "nullable": False,
    "editable": False,
}

FIELD_TYPE_DEFAULTS: dict[str, dict[str, Any]] = {
    "esriFieldTypeString": {
        "actualType": "nvarchar",
        "sqlType": "sqlTypeNVarchar",
        "length": 255,
    },
    "esriFieldTypeInteger": {
        "actualType": "int",
        "sqlType": "sqlTypeInteger",
    },
    "esriFieldTypeDouble": {
        "actualType": "float",
        "sqlType": "sqlTypeFloat",
    },
    "esriFieldTypeDate": {
        "sqlType": "sqlTypeOther",
    },
}


def connect_gis() -> GIS:
    """ArcGIS Enterprise / Portal bağlantısı kurar."""
    config = get_arcgis_config()
    return GIS(config.portal_url, config.username, config.password)


def _build_field_definition(field: dict[str, Any]) -> dict[str, Any]:
    field_type = field["type"]
    defaults = FIELD_TYPE_DEFAULTS.get(field_type, {})

    definition: dict[str, Any] = {
        "name": field["name"],
        "type": field_type,
        "alias": field.get("alias", field["name"]),
        "nullable": True,
        "editable": True,
        **defaults,
    }
    return definition


def build_layer_definition(schema: dict[str, Any]) -> dict[str, Any]:
    """LLM şemasından ArcGIS katman tanımı oluşturur."""
    user_fields = [_build_field_definition(field) for field in schema["fields"]]
    layer_name = schema.get("layer_name", schema["service_name"])

    return {
        "type": "Feature Layer",
        "name": layer_name,
        "geometryType": schema["geometry_type"],
        "fields": [OBJECTID_FIELD, *user_fields],
        "indexes": [
            {
                "name": "PK_IDX",
                "fields": "OBJECTID",
                "isAscending": True,
                "isUnique": True,
                "description": "clustered, unique, primary key",
            }
        ],
        "objectIdField": "OBJECTID",
        "uniqueField": {
            "name": "OBJECTID",
            "isSystemMaintained": True,
        },
    }


def publish_feature_layer(schema: dict[str, Any], gis: Optional[GIS] = None) -> str:
    """
    Boş bir Feature Service oluşturur, şemayı enjekte eder ve servis URL'sini döner.
    """
    gis = gis or connect_gis()
    service_name = schema["service_name"]

    service_item = gis.content.create_service(
        name=service_name,
        service_type="featureService",
    )

    layer_definition = build_layer_definition(schema)
    flc = FeatureLayerCollection.fromitem(service_item)
    result = flc.manager.add_to_definition({"layers": [layer_definition]})

    if not result.get("success", False):
        error = result.get("error", {})
        message = error.get("message", "Bilinmeyen hata")
        raise RuntimeError(f"Katman şeması eklenemedi: {message}")

    return service_item.url


def publish_from_database(
    schema: dict[str, Any],
    gis: Optional[GIS] = None,
    engine: Optional[Engine] = None,
) -> str:
    """
    PostGIS tablosunu okuyup hosted Feature Layer olarak yayınlar.
    Tablo boş olsa bile şema korunarak servis oluşturulur.
    """
    gis = gis or connect_gis()
    engine = engine or get_engine()
    table_name = _validate_table_name(schema["service_name"])

    gdf = gpd.read_postgis(
        f"SELECT * FROM {table_name}",
        engine,
        geom_col="geom",
    )

    if "id" in gdf.columns:
        gdf = gdf.drop(columns=["id"])

    if gdf.crs is None:
        gdf = gdf.set_crs(epsg=4326)

    sdf = GeoAccessor.from_geodataframe(gdf, column_name="SHAPE")

    if sdf.empty:
        return publish_feature_layer(schema, gis=gis)

    item = gis.content.import_data(
        data=sdf,
        title=schema["service_name"],
    )
    return item.url
