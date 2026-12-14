from excel_manager import (
    ARCHIVE_EXTENSIONS,
    detect_coordinate_columns,
    detect_mahalle_column,
    is_geospatial_filename,
    suggest_field_mapping,
)


def test_is_geospatial_filename_accepts_rar():
    assert is_geospatial_filename("katman.rar")
    assert ".rar" in ARCHIVE_EXTENSIONS


def test_detect_coordinate_columns_lat_lon():
    lat, lon = detect_coordinate_columns(["id", "enlem", "boylam", "ad"])
    assert lat == "enlem"
    assert lon == "boylam"


def test_detect_mahalle_column():
    assert detect_mahalle_column(["id", "mahalle_adi", "adet"]) == "mahalle_adi"


def test_suggest_field_mapping_maps_known_columns():
    schema_fields = [
        {"name": "ad_soyad", "alias": "Ad Soyad", "excel_column": "Ad Soyad"},
        {"name": "lat", "alias": "Enlem", "excel_column": "Enlem"},
        {"name": "lon", "alias": "Boylam", "excel_column": "Boylam"},
    ]
    layer_fields = [
        {"name": "ad_soyad", "alias": "Ad Soyad", "type": "esriFieldTypeString"},
        {"name": "lat", "alias": "Enlem", "type": "esriFieldTypeDouble"},
        {"name": "lon", "alias": "Boylam", "type": "esriFieldTypeDouble"},
    ]
    mapping = suggest_field_mapping(schema_fields, layer_fields)
    assert mapping["ad_soyad"] == "ad_soyad"
    assert mapping["lat"] == "lat"
    assert mapping["lon"] == "lon"
