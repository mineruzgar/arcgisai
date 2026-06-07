"""ArcGIS AI CLI — doğal dil ile Feature Layer tasarlayıp yayınlar."""

import json
import sys

import click

from db_manager import DatabaseError, create_table_from_schema, test_connection
from gis_manager import publish_feature_layer, publish_from_database
from llm_manager import SchemaValidationError, generate_schema


def _print_schema(schema: dict) -> None:
    click.echo("\n--- Üretilen Şema ---")
    click.echo(json.dumps(schema, indent=2, ensure_ascii=False))
    click.echo("---------------------\n")


def _confirm_publish() -> bool:
    while True:
        answer = click.prompt("Bu şemayı yayınlamak istiyor musunuz? (y/n)", type=str).strip().lower()
        if answer in ("y", "yes", "e", "evet"):
            return True
        if answer in ("n", "no", "h", "hayir", "hayır"):
            return False
        click.echo("Lütfen 'y' veya 'n' girin.")


@click.command()
@click.option(
    "--prompt",
    "-p",
    required=True,
    help="Feature Layer tasarımı için doğal dil talimatı.",
)
@click.option(
    "--with-db",
    is_flag=True,
    default=False,
    help="Şemayı PostGIS'te tablo olarak oluşturup oradan yayınla.",
)
def cli(prompt: str, with_db: bool) -> None:
    """Doğal dil talimatından ArcGIS Feature Layer tasarlar ve yayınlar."""
    try:
        if with_db:
            click.echo("PostGIS bağlantısı kontrol ediliyor...")
            db_info = test_connection()
            click.echo(f"PostGIS: {db_info['postgis_version']}")

        click.echo("LLM şema üretiyor...")
        schema = generate_schema(prompt)
        _print_schema(schema)

        if not _confirm_publish():
            click.echo("İşlem iptal edildi.")
            sys.exit(0)

        if with_db:
            click.echo("PostGIS'te tablo oluşturuluyor...")
            table_name = create_table_from_schema(schema)
            click.echo(f"Tablo hazır: {table_name}")
            click.echo("ArcGIS üzerinde DB tabanlı katman yayınlanıyor...")
            service_url = publish_from_database(schema)
        else:
            click.echo("ArcGIS üzerinde katman yayınlanıyor...")
            service_url = publish_feature_layer(schema)

        click.echo(click.style("\nKatman başarıyla yayınlandı!", fg="green", bold=True))
        click.echo(f"Servis URL: {service_url}")

    except DatabaseError as exc:
        click.echo(click.style(f"Veritabanı hatası: {exc}", fg="red"), err=True)
        sys.exit(1)
    except SchemaValidationError as exc:
        click.echo(click.style(f"Şema doğrulama hatası: {exc}", fg="red"), err=True)
        sys.exit(1)
    except ValueError as exc:
        click.echo(click.style(f"Yapılandırma hatası: {exc}", fg="red"), err=True)
        sys.exit(1)
    except RuntimeError as exc:
        click.echo(click.style(f"İşlem hatası: {exc}", fg="red"), err=True)
        sys.exit(1)
    except Exception as exc:
        click.echo(click.style(f"Beklenmeyen hata: {exc}", fg="red"), err=True)
        sys.exit(1)


if __name__ == "__main__":
    cli()
