"""Excel/CSV/GeoJSON/Shapefile dosyalarından katman şeması ve coğrafi veri üretimi."""

import io
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Optional

import geopandas as gpd
import pandas as pd
from pyproj import Transformer
from shapely.geometry import Point, mapping

from gis_manager import sanitize_field_name
from mahalle_manager import build_mahalle_boundary_layer
from poi_manager import match_melikgazi_mahalle, sanitize_service_name

MAHALLE_COLUMN_KEYS = frozenset(
    {
        "mahalle",
        "mahalle_adi",
        "mahalleadi",
        "mahalle_ad",
        "neighborhood",
        "bolge",
        "semt",
    }
)

# Türkiye TUREF TM zonları (EPSG)
TURKEY_TM_EPSG_CODES = (5253, 5254, 5255, 5256, 5257, 5258)
# Melikgazi / Kayseri için varsayılan: TM33
DEFAULT_PROJECTED_EPSG = 5255
TURKEY_BBOX = (25.5, 35.5, 45.5, 42.5)  # min_lon, min_lat, max_lon, max_lat

LAT_COLUMN_KEYS = frozenset(
    {
        "y",
        "lat",
        "latitude",
        "enlem",
        "north",
        "northing",
        "koordinat_y",
        "y_koordinat",
        "y_koordinati",
        "ykoordinat",
        "ykoordinati",
        "coord_y",
        "y_coord",
        "n",
    }
)

LON_COLUMN_KEYS = frozenset(
    {
        "x",
        "lon",
        "lng",
        "long",
        "longitude",
        "boylam",
        "east",
        "easting",
        "koordinat_x",
        "x_koordinat",
        "x_koordinati",
        "xkoordinat",
        "xkoordinati",
        "coord_x",
        "x_coord",
        "e",
    }
)

FIELD_NAME_TRANSLATION = str.maketrans("ıİüÜöÖşŞçÇğĞ", "iiuuoossccgg")


class ExcelImportError(ValueError):
    """Excel içe aktarma hatası."""


def _normalize_column_key(name: str) -> str:
    key = str(name or "").strip().translate(FIELD_NAME_TRANSLATION).lower()
    key = re.sub(r"[^a-z0-9]+", "_", key)
    return key.strip("_")


def _infer_coord_axis(key: str) -> Optional[str]:
    """Normalize edilmiş sütun adından 'lat' veya 'lon' eksenini çıkarır."""
    if key in LAT_COLUMN_KEYS:
        return "lat"
    if key in LON_COLUMN_KEYS:
        return "lon"

    if "enlem" in key or "latitude" in key:
        return "lat"
    if "boylam" in key or "longitude" in key:
        return "lon"

    if "koordinat" in key or key.startswith("coord"):
        if key.startswith("y_") or key.endswith("_y") or key == "y":
            return "lat"
        if key.startswith("x_") or key.endswith("_x") or key == "x":
            return "lon"

    if key.startswith("y") and len(key) <= 2:
        return "lat"
    if key.startswith("x") and len(key) <= 2:
        return "lon"

    return None


def suggest_field_mapping(
    schema_fields: list[dict[str, Any]],
    layer_fields: list[dict[str, Any]],
) -> dict[str, str]:
    """Kaynak şema alanlarını katman alanlarıyla otomatik eşleştirir."""
    layer_by_name = {str(field["name"]).lower(): field["name"] for field in layer_fields}
    layer_by_alias = {
        str(field.get("alias") or "").lower(): field["name"]
        for field in layer_fields
        if field.get("alias")
    }

    mapping: dict[str, str] = {}
    for field in schema_fields:
        source = field["name"]
        excel_col = field.get("excel_column") or field.get("alias") or source
        candidates = [
            source.lower(),
            str(excel_col).lower(),
            sanitize_field_name(str(excel_col)).lower(),
            _normalize_column_key(str(excel_col)),
        ]

        target = ""
        for candidate in candidates:
            if candidate in layer_by_name:
                target = layer_by_name[candidate]
                break
            if candidate in layer_by_alias:
                target = layer_by_alias[candidate]
                break
        mapping[source] = target

    return mapping


def build_field_mapping_review(
    schema_fields: list[dict[str, Any]],
    layer_fields: list[dict[str, Any]],
    *,
    item_id: str,
    item_title: str,
    layer_index: int = 0,
) -> dict[str, Any]:
    """Alan eşleştirme önizleme paketi üretir."""
    mapping = suggest_field_mapping(schema_fields, layer_fields)
    rows: list[dict[str, Any]] = []

    for field in schema_fields:
        source = field["name"]
        rows.append(
            {
                "source": source,
                "source_label": field.get("alias") or field.get("excel_column") or source,
                "target": mapping.get(source, ""),
            }
        )

    matched = sum(1 for row in rows if row["target"])
    return {
        "item_id": item_id,
        "item_title": item_title,
        "layer_index": layer_index,
        "source_fields": rows,
        "layer_fields": layer_fields,
        "mapping": mapping,
        "matched_count": matched,
        "total_source_fields": len(rows),
    }


def detect_mahalle_column(columns: list[str]) -> Optional[str]:
    """Mahalle adı içeren sütunu bulur."""
    for col in columns:
        key = _normalize_column_key(col)
        if key in MAHALLE_COLUMN_KEYS or "mahalle" in key:
            return col
    return None


def _attach_mahalle_boundary_layers(
    map_preview: dict[str, Any],
    df: pd.DataFrame,
    mahalle_col: Optional[str],
    *,
    max_boundaries: int = 3,
) -> None:
    """Harita önizlemesine mahalle sınır katmanları ekler."""
    if not mahalle_col or mahalle_col not in df.columns:
        return

    seen: set[str] = set()
    layers = map_preview.setdefault("layers", [])

    for raw in df[mahalle_col].dropna().unique():
        if len(seen) >= max_boundaries:
            break
        name = str(raw).strip()
        if not name or name in seen:
            continue
        seen.add(name)
        matched = match_melikgazi_mahalle(name) or name
        short = matched.split(",")[0] if "," in matched else name
        layer = build_mahalle_boundary_layer(short)
        if layer:
            layers.insert(0, layer)


def detect_coordinate_columns(columns: list[str]) -> tuple[Optional[str], Optional[str]]:
    """Sütun listesinden enlem/boylam (veya X/Y) sütunlarını bulur."""
    lat_col: Optional[str] = None
    lon_col: Optional[str] = None

    for col in columns:
        key = _normalize_column_key(col)
        axis = _infer_coord_axis(key)
        if axis == "lat" and lat_col is None:
            lat_col = col
        elif axis == "lon" and lon_col is None:
            lon_col = col

    return lat_col, lon_col


GEOSPATIAL_EXTENSIONS = (".geojson", ".json", ".zip", ".rar", ".shp")
ARCHIVE_EXTENSIONS = (".zip", ".rar")


def is_geospatial_filename(filename: str) -> bool:
    name = (filename or "").lower()
    return any(name.endswith(ext) for ext in GEOSPATIAL_EXTENSIONS)


def _service_name_from_filename(filename: str) -> str:
    base = re.sub(
        r"\.(xlsx|xlsm|xls|csv|txt|geojson|json|zip|rar|shp)$",
        "",
        filename or "veri_katmani",
        flags=re.IGNORECASE,
    )
    return sanitize_service_name(base)


def _ensure_unrar_tool() -> None:
    """RAR açmak için UnRAR aracını yapılandırır."""
    import rarfile

    if getattr(rarfile, "UNRAR_TOOL", None) and Path(rarfile.UNRAR_TOOL).is_file():
        return

    for candidate in (
        shutil.which("unrar"),
        shutil.which("UnRAR"),
        r"C:\Program Files\WinRAR\UnRAR.exe",
        r"C:\Program Files (x86)\WinRAR\UnRAR.exe",
    ):
        if candidate and Path(candidate).is_file():
            rarfile.UNRAR_TOOL = candidate
            return


def _read_shapefile_from_archive(data: bytes, filename: str, tmp: str) -> gpd.GeoDataFrame:
    """ZIP veya RAR arşivinden shapefile okur."""
    name = (filename or "").lower()
    archive_path = Path(tmp) / Path(filename or "upload.zip").name
    archive_path.write_bytes(data)

    if name.endswith(".zip"):
        with zipfile.ZipFile(archive_path) as archive:
            archive.extractall(tmp)
    elif name.endswith(".rar"):
        import rarfile

        _ensure_unrar_tool()
        try:
            with rarfile.RarFile(archive_path) as archive:
                archive.extractall(tmp)
        except rarfile.RarCannotExec as exc:
            raise ExcelImportError(
                "RAR dosyası açılamadı. WinRAR/UnRAR kurulu olmalı veya dosyayı ZIP olarak yükleyin."
            ) from exc
        except rarfile.BadRarFile as exc:
            raise ExcelImportError(f"Geçersiz RAR dosyası: {exc}") from exc
    else:
        raise ExcelImportError("Desteklenmeyen arşiv formatı.")

    shp_files = list(Path(tmp).rglob("*.shp"))
    if not shp_files:
        raise ExcelImportError("Arşiv içinde .shp dosyası bulunamadı.")
    return gpd.read_file(shp_files[0])


def read_geospatial_bytes(data: bytes, filename: str) -> gpd.GeoDataFrame:
    """GeoJSON veya ZIP/RAR içindeki Shapefile baytlarını GeoDataFrame olarak okur."""
    if not data:
        raise ExcelImportError("Coğrafi dosya boş.")

    name = (filename or "").lower()
    try:
        if name.endswith((".geojson", ".json")):
            gdf = gpd.read_file(io.BytesIO(data))
        elif name.endswith(ARCHIVE_EXTENSIONS):
            with tempfile.TemporaryDirectory() as tmp:
                gdf = _read_shapefile_from_archive(data, filename, tmp)
        elif name.endswith(".shp"):
            raise ExcelImportError(
                "Tek .shp dosyası desteklenmiyor. .shp, .dbf ve .shx dosyalarını ZIP veya RAR olarak yükleyin."
            )
        else:
            raise ExcelImportError("Desteklenmeyen coğrafi dosya uzantısı.")
    except ExcelImportError:
        raise
    except Exception as exc:
        raise ExcelImportError(f"Coğrafi dosya okunamadı: {exc}") from exc

    if gdf.empty:
        raise ExcelImportError("Coğrafi dosyada kayıt bulunamadı.")

    if gdf.crs is not None:
        try:
            if gdf.crs.to_epsg() != 4326:
                gdf = gdf.to_crs(epsg=4326)
        except Exception:
            gdf = gdf.to_crs(epsg=4326)
    else:
        gdf = gdf.set_crs(epsg=4326, allow_override=True)

    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty]
    if gdf.empty:
        raise ExcelImportError("Geçerli geometri bulunamadı.")
    return gdf


def _geometry_type_to_esri(gdf: gpd.GeoDataFrame) -> str:
    geom_types = {str(value) for value in gdf.geometry.geom_type.unique()}
    if geom_types <= {"Point", "MultiPoint"}:
        return "esriGeometryPoint"
    if geom_types <= {"LineString", "MultiLineString"}:
        return "esriGeometryPolyline"
    return "esriGeometryPolygon"


def build_schema_from_geodataframe(
    gdf: gpd.GeoDataFrame,
    service_name: Optional[str] = None,
    *,
    column_config: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """GeoDataFrame sütunlarından ArcGIS katman şeması üretir."""
    if column_config:
        fields = []
        for item in column_config:
            if not item.get("include") or item.get("role") == "coordinate":
                continue
            source = str(item["source"])
            if source not in gdf.columns:
                continue
            fields.append(
                {
                    "name": sanitize_field_name(str(item.get("field_name") or source)),
                    "type": "esriFieldTypeString",
                    "alias": str(item.get("alias") or source)[:128],
                    "excel_column": source,
                }
            )
    else:
        attribute_columns = [col for col in gdf.columns if col != "geometry"]
        field_pairs = _unique_field_names([str(col) for col in attribute_columns])
        fields = [
            {
                "name": field_name,
                "type": "esriFieldTypeString",
                "alias": str(original)[:128],
                "excel_column": str(original),
            }
            for original, field_name in field_pairs
        ]

    return {
        "service_name": sanitize_service_name(service_name or "veri_katmani"),
        "geometry_type": _geometry_type_to_esri(gdf),
        "fields": fields,
        "source": "geospatial",
    }


def _guess_label_column_from_names(columns: list[str]) -> Optional[str]:
    for col in columns:
        key = _normalize_column_key(col)
        if key in ("ad", "name", "isim", "baslik", "title", "aciklama", "label"):
            return col
    return columns[0] if columns else None


def build_column_mapping_payload(
    df: pd.DataFrame,
    lat_col: str,
    lon_col: str,
    filename: str,
) -> dict[str, Any]:
    """Yükleme öncesi sütun eşleştirme ekranı için veri üretir."""
    sample_rows: list[dict[str, Any]] = []
    for _, row in df.head(3).iterrows():
        item = {
            str(col): "" if pd.isna(row[col]) else str(row[col])[:80]
            for col in df.columns
        }
        sample_rows.append(item)

    attribute_columns = [col for col in df.columns if col not in {lat_col, lon_col}]
    label_guess = _guess_label_column_from_names([str(col) for col in attribute_columns])

    columns: list[dict[str, Any]] = []
    for col in df.columns:
        if col == lat_col:
            role = "latitude"
            include = False
        elif col == lon_col:
            role = "longitude"
            include = False
        else:
            role = "attribute"
            include = True
        field_name = sanitize_field_name(str(col))
        columns.append(
            {
                "source": str(col),
                "field_name": field_name,
                "alias": str(col),
                "include": include,
                "role": role,
            }
        )

    return {
        "filename": filename,
        "row_count": len(df),
        "lat_column": lat_col,
        "lon_column": lon_col,
        "suggested_label_column": label_guess,
        "columns": columns,
        "sample_rows": sample_rows,
    }


def build_schema_from_column_config(
    df: pd.DataFrame,
    lat_col: str,
    lon_col: str,
    column_config: list[dict[str, Any]],
    service_name: Optional[str] = None,
    *,
    label_column: Optional[str] = None,
) -> dict[str, Any]:
    """Kullanıcı onaylı sütun eşleştirmesinden şema üretir."""
    fields = []
    for item in column_config:
        if not item.get("include"):
            continue
        if item.get("role") in ("latitude", "longitude", "coordinate"):
            continue
        source = str(item["source"])
        if source not in df.columns:
            continue
        fields.append(
            {
                "name": sanitize_field_name(str(item.get("field_name") or source)),
                "type": "esriFieldTypeString",
                "alias": str(item.get("alias") or source)[:128],
                "excel_column": source,
            }
        )

    schema: dict[str, Any] = {
        "service_name": sanitize_service_name(service_name or _service_name_from_filename("data")),
        "geometry_type": "esriGeometryPoint",
        "fields": fields,
        "source": "tabular",
        "lat_column": lat_col,
        "lon_column": lon_col,
        "coord_mode": "geographic",
        "source_epsg": None,
        "label_column": label_column,
    }
    return schema


def _is_geographic_coordinate(lat: float, lon: float) -> bool:
    return -90 <= lat <= 90 and -180 <= lon <= 180 and not (lat == 0 and lon == 0)


def _is_turkish_projected_coordinate(easting: float, northing: float) -> bool:
    return (
        50_000 <= abs(easting) <= 1_200_000
        and 3_000_000 <= abs(northing) <= 5_500_000
    )


def _guess_tm_epsg(easting: float, northing: float) -> int:
    """Örnek koordinata göre uygun TUREF TM EPSG kodunu tahmin eder."""
    min_lon, min_lat, max_lon, max_lat = TURKEY_BBOX
    for epsg in TURKEY_TM_EPSG_CODES:
        try:
            lon, lat = _transform_projected(easting, northing, epsg)
        except Exception:
            continue
        if min_lon <= lon <= max_lon and min_lat <= lat <= max_lat:
            return epsg
    return DEFAULT_PROJECTED_EPSG


def _transform_projected(easting: float, northing: float, epsg: int) -> tuple[float, float]:
    transformer = Transformer.from_crs(f"EPSG:{epsg}", "EPSG:4326", always_xy=True)
    lon, lat = transformer.transform(easting, northing)
    return float(lat), float(lon)


def _detect_coordinate_mode(
    df: pd.DataFrame,
    lat_col: str,
    lon_col: str,
    *,
    sample_size: int = 50,
) -> tuple[str, Optional[int]]:
    """'geographic' veya 'projected' modunu ve EPSG kodunu döner."""
    geographic = 0
    projected = 0
    sample_epsg: Optional[int] = None

    for _, row in df.head(sample_size).iterrows():
        y_val = _parse_coordinate_value(row[lat_col])
        x_val = _parse_coordinate_value(row[lon_col])
        if y_val is None or x_val is None:
            continue
        if _is_geographic_coordinate(y_val, x_val):
            geographic += 1
        elif _is_turkish_projected_coordinate(x_val, y_val):
            projected += 1
            if sample_epsg is None:
                sample_epsg = _guess_tm_epsg(x_val, y_val)

    if projected > geographic:
        return "projected", sample_epsg or DEFAULT_PROJECTED_EPSG
    if geographic > 0:
        return "geographic", None
    if projected > 0:
        return "projected", sample_epsg or DEFAULT_PROJECTED_EPSG
    return "geographic", None


def _unique_field_names(columns: list[str]) -> list[tuple[str, str]]:
    """(orijinal_sütun, arcgis_alan_adi) listesi üretir."""
    seen: dict[str, int] = {}
    result: list[tuple[str, str]] = []

    for col in columns:
        base = sanitize_field_name(str(col))
        count = seen.get(base, 0) + 1
        seen[base] = count
        field_name = base if count == 1 else f"{base}_{count}"
        result.append((str(col), field_name))

    return result


def build_schema_from_dataframe(
    df: pd.DataFrame,
    lat_col: str,
    lon_col: str,
    service_name: Optional[str] = None,
) -> dict[str, Any]:
    """Excel DataFrame'inden ArcGIS katman şeması üretir."""
    exclude = {lat_col, lon_col}
    attribute_columns = [col for col in df.columns if col not in exclude]
    field_pairs = _unique_field_names(attribute_columns)

    fields = [
        {
            "name": field_name,
            "type": "esriFieldTypeString",
            "alias": str(original)[:128],
            "excel_column": str(original),
        }
        for original, field_name in field_pairs
    ]

    return {
        "service_name": sanitize_service_name(service_name or "veri_katmani"),
        "geometry_type": "esriGeometryPoint",
        "fields": fields,
        "source": "tabular",
        "lat_column": lat_col,
        "lon_column": lon_col,
        "coord_mode": "geographic",
        "source_epsg": None,
    }


def _parse_coordinate_value(value: Any) -> Optional[float]:
    """Sayı, metin veya Türkçe ondalık (virgül) formatındaki koordinatı float'a çevirir."""
    if value is None:
        return None
    if isinstance(value, float) and pd.isna(value):
        return None
    if isinstance(value, (int, float)):
        return float(value)

    text = str(value).strip()
    if not text:
        return None

    text = text.replace("\u00a0", "").replace(" ", "")

    if "," in text and "." in text:
        # 1.234,56 veya 1,234.56 biçimleri
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")

    try:
        return float(text)
    except ValueError:
        return None


def _read_csv_bytes(data: bytes, filename: str) -> pd.DataFrame:
    if not data:
        raise ExcelImportError("CSV dosyası boş.")

    last_error: Optional[Exception] = None
    for encoding in ("utf-8-sig", "utf-8", "cp1254", "latin-1"):
        for sep in (";", ",", "\t"):
            try:
                buffer = io.BytesIO(data)
                df = pd.read_csv(buffer, sep=sep, encoding=encoding, engine="python")
                if df.empty or len(df.columns) < 2:
                    continue
                df.columns = [str(col).strip() for col in df.columns]
                return df
            except Exception as exc:
                last_error = exc

    raise ExcelImportError(
        f"CSV okunamadı. Ayırıcı veya kodlama desteklenmiyor: {last_error}"
    )


def _read_excel_bytes(data: bytes, filename: str) -> pd.DataFrame:
    if not data:
        raise ExcelImportError("Excel dosyası boş.")

    buffer = io.BytesIO(data)
    name = (filename or "").lower()
    try:
        if name.endswith(".xls"):
            df = pd.read_excel(buffer, engine="xlrd")
        else:
            df = pd.read_excel(buffer, engine="openpyxl")
    except Exception as exc:
        raise ExcelImportError(f"Excel okunamadı: {exc}") from exc

    if df.empty:
        raise ExcelImportError("Excel dosyasında satır bulunamadı.")

    df.columns = [str(col).strip() for col in df.columns]
    return df


def read_tabular_bytes(data: bytes, filename: str) -> pd.DataFrame:
    """Excel veya CSV baytlarını DataFrame olarak okur."""
    name = (filename or "").lower()
    if name.endswith(".csv") or name.endswith(".txt"):
        return _read_csv_bytes(data, filename)
    return _read_excel_bytes(data, filename)


def dataframe_to_geodataframe(
    df: pd.DataFrame,
    schema: dict[str, Any],
) -> tuple[gpd.GeoDataFrame, int]:
    """Şema ve koordinat sütunlarına göre GeoDataFrame üretir."""
    lat_col = schema.get("lat_column")
    lon_col = schema.get("lon_column")
    if not lat_col or not lon_col:
        raise ExcelImportError("Koordinat sütunları tanımlı değil.")

    if lat_col not in df.columns or lon_col not in df.columns:
        raise ExcelImportError("Koordinat sütunları dosyada bulunamadı.")

    coord_mode = schema.get("coord_mode") or "geographic"
    source_epsg = schema.get("source_epsg") or DEFAULT_PROJECTED_EPSG

    rows: list[dict[str, Any]] = []
    geometries: list[Point] = []
    skipped = 0

    for _, row in df.iterrows():
        y_val = _parse_coordinate_value(row[lat_col])
        x_val = _parse_coordinate_value(row[lon_col])
        if y_val is None or x_val is None:
            skipped += 1
            continue

        if coord_mode == "projected":
            if not _is_turkish_projected_coordinate(x_val, y_val):
                skipped += 1
                continue
            lat, lon = _transform_projected(x_val, y_val, int(source_epsg))
        else:
            lat, lon = y_val, x_val
            if not _is_geographic_coordinate(lat, lon):
                skipped += 1
                continue

        attributes: dict[str, Any] = {}
        for field in schema.get("fields", []):
            source_col = field.get("excel_column") or field.get("alias") or field["name"]
            value = row[source_col] if source_col in df.columns else ""
            if pd.isna(value):
                attributes[field["name"]] = ""
            else:
                attributes[field["name"]] = str(value)[:255]

        rows.append(attributes)
        geometries.append(Point(lon, lat))

    if not rows:
        mode_hint = (
            "Projeksiyonlu koordinat (TM) bekleniyordu."
            if coord_mode == "projected"
            else "Enlem/boylam (WGS84) bekleniyordu."
        )
        raise ExcelImportError(
            f"Geçerli koordinatlı kayıt bulunamadı. {mode_hint} Sütunları kontrol edin."
        )

    gdf = gpd.GeoDataFrame(rows, geometry=geometries, crs="EPSG:4326")
    return gdf, skipped


def _guess_label_field(schema: dict[str, Any]) -> Optional[str]:
    if schema.get("label_column"):
        label_col = schema["label_column"]
        for field in schema.get("fields", []):
            if field.get("excel_column") == label_col or field.get("name") == label_col:
                return field["name"]
    preferred = ("ad", "name", "isim", "baslik", "title", "aciklama")
    names = {field["name"] for field in schema.get("fields", [])}
    for candidate in preferred:
        if candidate in names:
            return candidate
    fields = schema.get("fields") or []
    return fields[0]["name"] if fields else None


def _feature_properties_from_row(
    row: pd.Series,
    schema: dict[str, Any],
    *,
    label_field: Optional[str],
    idx: int,
) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    for field in schema.get("fields", []):
        source_col = field.get("excel_column") or field["name"]
        value = row.get(source_col, row.get(field["name"], ""))
        properties[field["name"]] = "" if pd.isna(value) else str(value)[:120]

    label = ""
    if label_field:
        label = str(row.get(label_field, "") or "").strip()
    if not label and schema.get("label_column") and schema["label_column"] in row.index:
        label = str(row.get(schema["label_column"], "") or "").strip()
    if not label:
        label = f"Kayıt {idx + 1}"
    properties["ad"] = label
    properties["label"] = label
    return properties


def build_gdf_map_preview(
    gdf: gpd.GeoDataFrame,
    schema: dict[str, Any],
    filename: str,
    *,
    max_features: int = 500,
) -> dict[str, Any]:
    """GeoDataFrame'den harita önizleme paketi üretir (nokta/çizgi/poligon)."""
    label_field = _guess_label_field(schema)
    limit = min(max(1, max_features), len(gdf))
    features: list[dict[str, Any]] = []

    for idx in range(limit):
        row = gdf.iloc[idx]
        geom = row.geometry
        if geom is None or geom.is_empty:
            continue
        properties = _feature_properties_from_row(row, schema, label_field=label_field, idx=idx)
        features.append(
            {
                "type": "Feature",
                "geometry": mapping(geom),
                "properties": properties,
            }
        )

    service_name = schema.get("service_name", "veri_katmani")
    return {
        "title": f"{filename} — coğrafi veri önizleme",
        "matched_count": len(gdf),
        "map_feature_count": len(features),
        "analysis": {"label": f"Coğrafi içe aktarım · {service_name}"},
        "layers": [
            {
                "id": "import_preview",
                "name": service_name,
                "style": "results",
                "geojson": {"type": "FeatureCollection", "features": features},
                "cluster": schema.get("geometry_type") == "esriGeometryPoint",
            }
        ],
    }


def build_excel_map_preview(
    gdf: gpd.GeoDataFrame,
    schema: dict[str, Any],
    filename: str,
    *,
    max_features: int = 500,
) -> dict[str, Any]:
    """Excel GeoDataFrame'inden harita önizleme paketi üretir."""
    label_field = _guess_label_field(schema)
    limit = min(max(1, max_features), len(gdf))
    features: list[dict[str, Any]] = []

    for idx in range(limit):
        row = gdf.iloc[idx]
        geom = row.geometry
        if geom is None or geom.is_empty:
            continue

        properties = _feature_properties_from_row(row, schema, label_field=label_field, idx=idx)
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [geom.x, geom.y]},
                "properties": properties,
            }
        )

    service_name = schema.get("service_name", "excel_katman")
    return {
        "title": f"{filename} — Excel önizleme",
        "matched_count": len(gdf),
        "map_feature_count": len(features),
        "analysis": {"label": f"Excel içe aktarım · {service_name}"},
        "layers": [
            {
                "id": "excel_preview",
                "name": service_name,
                "style": "results",
                "geojson": {"type": "FeatureCollection", "features": features},
                "cluster": True,
            }
        ],
    }


def build_coordinate_mapping_payload(df: pd.DataFrame, filename: str) -> dict[str, Any]:
    """Koordinat sütunu seçimi için önizleme verisi üretir."""
    sample_rows: list[dict[str, Any]] = []
    for _, row in df.head(3).iterrows():
        item = {
            str(col): "" if pd.isna(row[col]) else str(row[col])[:80]
            for col in df.columns
        }
        sample_rows.append(item)

    lat_guess, lon_guess = detect_coordinate_columns(list(df.columns))
    return {
        "filename": filename,
        "columns": [str(col) for col in df.columns],
        "sample_rows": sample_rows,
        "row_count": len(df),
        "suggested_lat_column": lat_guess,
        "suggested_lon_column": lon_guess,
    }


def parse_geospatial_preview(
    data: bytes,
    filename: str,
    service_name: Optional[str] = None,
    *,
    column_config: Optional[list[dict[str, Any]]] = None,
    label_column: Optional[str] = None,
) -> dict[str, Any]:
    """GeoJSON/Shapefile dosyasını analiz eder; şema ve önizleme döner."""
    gdf = read_geospatial_bytes(data, filename)
    resolved_service = service_name or _service_name_from_filename(filename)
    schema = build_schema_from_geodataframe(gdf, resolved_service, column_config=column_config)
    if label_column:
        schema["label_column"] = label_column

    preview_rows: list[dict[str, Any]] = []
    for idx in range(min(25, len(gdf))):
        row = gdf.iloc[idx]
        item = {field["name"]: row.get(field.get("excel_column", field["name"]), "") for field in schema["fields"]}
        geom = row.geometry
        item["_geom_type"] = geom.geom_type if geom else None
        preview_rows.append(item)

    schema_for_ui = {key: value for key, value in schema.items()}
    map_preview = build_gdf_map_preview(gdf, schema_for_ui, filename)

    return {
        "filename": filename,
        "schema": schema_for_ui,
        "full_schema": schema,
        "row_count": len(gdf),
        "imported_count": len(gdf),
        "skipped_count": 0,
        "import_type": "geospatial",
        "geometry_type": schema["geometry_type"],
        "columns": [col for col in gdf.columns if col != "geometry"],
        "preview_rows": preview_rows,
        "map_preview": map_preview,
    }


def parse_excel_preview(
    data: bytes,
    filename: str,
    service_name: Optional[str] = None,
    *,
    lat_column: Optional[str] = None,
    lon_column: Optional[str] = None,
    source_epsg: Optional[int] = None,
    df: Optional[pd.DataFrame] = None,
    column_config: Optional[list[dict[str, Any]]] = None,
    label_column: Optional[str] = None,
) -> dict[str, Any]:
    """Excel/CSV dosyasını analiz eder; şema ve önizleme döner."""
    frame = df if df is not None else read_tabular_bytes(data, filename)

    if lat_column and lon_column:
        if lat_column not in frame.columns or lon_column not in frame.columns:
            raise ExcelImportError("Belirtilen koordinat sütunları dosyada bulunamadı.")
        lat_col, lon_col = lat_column, lon_column
    else:
        lat_col, lon_col = detect_coordinate_columns(list(frame.columns))

    if not lat_col or not lon_col:
        raise ExcelImportError(
            "Koordinat sütunu bulunamadı. X/Y, enlem/boylam veya lat/lon benzeri sütun adları kullanın."
        )

    resolved_service = service_name or _service_name_from_filename(filename)
    if column_config:
        schema = build_schema_from_column_config(
            frame,
            lat_col,
            lon_col,
            column_config,
            resolved_service,
            label_column=label_column,
        )
    else:
        schema = build_schema_from_dataframe(frame, lat_col, lon_col, resolved_service)

    coord_mode, detected_epsg = _detect_coordinate_mode(frame, lat_col, lon_col)
    schema["coord_mode"] = coord_mode
    schema["source_epsg"] = source_epsg or detected_epsg
    if label_column:
        schema["label_column"] = label_column

    gdf, skipped = dataframe_to_geodataframe(frame, schema)

    preview_rows: list[dict[str, Any]] = []
    for idx in range(min(25, len(gdf))):
        row = gdf.iloc[idx]
        item = {field["name"]: row.get(field["name"], "") for field in schema["fields"]}
        geom = row.geometry
        item["_lat"] = round(geom.y, 6) if geom else None
        item["_lon"] = round(geom.x, 6) if geom else None
        preview_rows.append(item)

    schema_for_ui = {
        key: value
        for key, value in schema.items()
        if key not in {"lat_column", "lon_column"}
    }

    coord_mode_label = (
        f"Projeksiyon EPSG:{schema['source_epsg']}"
        if coord_mode == "projected"
        else "WGS84 (enlem/boylam)"
    )

    map_preview = build_excel_map_preview(gdf, schema_for_ui, filename)
    mahalle_col = detect_mahalle_column(list(frame.columns))
    _attach_mahalle_boundary_layers(map_preview, frame, mahalle_col)

    return {
        "filename": filename,
        "schema": schema_for_ui,
        "full_schema": schema,
        "row_count": len(frame),
        "imported_count": len(gdf),
        "skipped_count": skipped,
        "import_type": "tabular",
        "lat_column": lat_col,
        "lon_column": lon_col,
        "coord_mode": coord_mode,
        "coord_mode_label": coord_mode_label,
        "source_epsg": schema.get("source_epsg"),
        "columns": list(frame.columns),
        "mahalle_column": mahalle_col,
        "preview_rows": preview_rows,
        "map_preview": map_preview,
    }


def geodataframe_from_schema(
    gdf: gpd.GeoDataFrame,
    schema: dict[str, Any],
) -> gpd.GeoDataFrame:
    """Şemaya göre GeoDataFrame öznitelik sütunlarını yeniden adlandırır."""
    rows: list[dict[str, Any]] = []
    geometries = []
    for _, row in gdf.iterrows():
        attributes: dict[str, Any] = {}
        for field in schema.get("fields", []):
            source_col = field.get("excel_column") or field.get("alias") or field["name"]
            value = row[source_col] if source_col in gdf.columns else row.get(field["name"], "")
            attributes[field["name"]] = "" if pd.isna(value) else str(value)[:255]
        rows.append(attributes)
        geometries.append(row.geometry)
    return gpd.GeoDataFrame(rows, geometry=geometries, crs="EPSG:4326")


def excel_bytes_to_geodataframe(
    data: bytes,
    schema: dict[str, Any],
    filename: str,
    *,
    full_schema: Optional[dict[str, Any]] = None,
) -> gpd.GeoDataFrame:
    """Kayıtlı dosya baytlarından GeoDataFrame üretir."""
    working_schema = full_schema or schema
    if is_geospatial_filename(filename):
        gdf = read_geospatial_bytes(data, filename)
        return geodataframe_from_schema(gdf, working_schema)

    df = read_tabular_bytes(data, filename)
    gdf, _skipped = dataframe_to_geodataframe(df, working_schema)
    return gdf
