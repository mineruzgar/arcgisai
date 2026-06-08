"""Çevre değişkenlerini yükleyen yapılandırma modülü."""

import os
from dataclasses import dataclass
from typing import Optional

from dotenv import load_dotenv

load_dotenv()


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
