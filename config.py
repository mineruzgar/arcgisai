"""Çevre değişkenlerini yükleyen yapılandırma modülü."""

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

ENV_FILE_PATH = Path(__file__).resolve().parent / ".env"


@dataclass(frozen=True)
class DeepSeekConfig:
    api_key: str
    base_url: str


@dataclass(frozen=True)
class ArcGISConfig:
    portal_url: str
    username: str
    password: str


@dataclass(frozen=True)
class DatabaseConfig:
    host: str
    port: int
    name: str
    user: str
    password: str

    @property
    def url(self) -> str:
        return (
            f"postgresql+psycopg2://{self.user}:{self.password}"
            f"@{self.host}:{self.port}/{self.name}"
        )


@dataclass(frozen=True)
class RegisteredPublishConfig:
    """Kayıtlı PostGIS datastore üzerinden referanslı yayın ayarları."""

    mode: str
    datastore_name: str
    server_folder: str
    server_public_url: str
    db_server_host: str
    auto_register_datastore: bool
    schema_name: str

    @property
    def enabled(self) -> bool:
        return self.mode == "registered_db"

    @property
    def datastore_path(self) -> str:
        return f"/enterpriseDatabases/{self.datastore_name}"


@dataclass(frozen=True)
class POIConfig:
    user_agent: str
    default_source: str


@dataclass(frozen=True)
class OpenAIConfig:
    api_key: Optional[str]
    base_url: Optional[str]

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.api_key.strip())


def get_openai_config() -> OpenAIConfig:
    return OpenAIConfig(
        api_key=os.getenv("OPENAI_API_KEY"),
        base_url=os.getenv("OPENAI_BASE_URL") or None,
    )


def get_poi_config() -> POIConfig:
    return POIConfig(
        user_agent=os.getenv("NOMINATIM_USER_AGENT", "arcgisai/1.0 (contact@local)"),
        default_source=os.getenv("POI_DEFAULT_SOURCE", "osm"),
    )


def _require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise ValueError(f"Eksik çevre değişkeni: {name}")
    return value


def get_deepseek_config() -> DeepSeekConfig:
    return DeepSeekConfig(
        api_key=_require_env("DEEPSEEK_API_KEY"),
        base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
    )


def get_arcgis_config() -> ArcGISConfig:
    return ArcGISConfig(
        portal_url=_require_env("ARCGIS_PORTAL_URL"),
        username=_require_env("ARCGIS_USERNAME"),
        password=_require_env("ARCGIS_PASSWORD"),
    )


def get_database_config() -> DatabaseConfig:
    return DatabaseConfig(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5432")),
        name=os.getenv("DB_NAME", "arcgisai"),
        user=os.getenv("DB_USER", "arcgisai"),
        password=os.getenv("DB_PASSWORD", "arcgisai"),
    )


def get_target_database_config() -> Optional[DatabaseConfig]:
    """
    Seçili datastore'un PostgreSQL bağlantısı (ArcGIS API şifreli döndürdüğünde).
    ARCGIS_TARGET_DB_* değişkenleri tanımlıysa kullanılır.
    """
    host = os.getenv("ARCGIS_TARGET_DB_HOST", "").strip()
    if not host:
        return None

    name = os.getenv("ARCGIS_TARGET_DB_NAME", "").strip()
    user = os.getenv("ARCGIS_TARGET_DB_USER", "").strip()
    if not name or not user:
        return None

    return DatabaseConfig(
        host=host,
        port=int(os.getenv("ARCGIS_TARGET_DB_PORT", "5432")),
        name=name,
        user=user,
        password=os.getenv("ARCGIS_TARGET_DB_PASSWORD", ""),
    )


def get_registered_publish_config() -> RegisteredPublishConfig:
    db = get_database_config()
    return RegisteredPublishConfig(
        mode=os.getenv("ARCGIS_PUBLISH_MODE", "hosted").strip().lower(),
        datastore_name=os.getenv("ARCGIS_REGISTERED_DATASTORE", "arcgisai_postgis").strip(),
        server_folder=os.getenv("ARCGIS_SERVER_FOLDER", "").strip().strip("/"),
        server_public_url=os.getenv("ARCGIS_SERVER_PUBLIC_URL", "").strip().rstrip("/"),
        db_server_host=os.getenv("ARCGIS_DB_SERVER_HOST", db.host).strip(),
        auto_register_datastore=os.getenv("ARCGIS_AUTO_REGISTER_DATASTORE", "false").lower()
        in ("1", "true", "yes"),
        schema_name=os.getenv("ARCGIS_DB_SCHEMA", "public").strip() or "public",
    )


def update_env_variable(name: str, value: str) -> None:
    """`.env` dosyasındaki bir değişkeni günceller ve süreç ortamına yazar."""
    if not name or not re.match(r"^[A-Z][A-Z0-9_]*$", name):
        raise ValueError(f"Geçersiz çevre değişkeni adı: {name}")

    lines: list[str] = []
    if ENV_FILE_PATH.exists():
        lines = ENV_FILE_PATH.read_text(encoding="utf-8").splitlines(keepends=True)

    pattern = re.compile(rf"^{re.escape(name)}=")
    new_line = f"{name}={value}\n"
    found = False
    for index, line in enumerate(lines):
        if pattern.match(line):
            lines[index] = new_line
            found = True
            break

    if not found:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] = f"{lines[-1]}\n"
        lines.append(new_line)

    ENV_FILE_PATH.write_text("".join(lines), encoding="utf-8")
    os.environ[name] = value
