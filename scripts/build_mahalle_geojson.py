#!/usr/bin/env python3
"""Melikgazi mahalle sınırlarını yerel GeoJSON dosyasına yazar."""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mahalle_manager import build_local_geojson_file


def main() -> int:
    parser = argparse.ArgumentParser(description="Melikgazi mahalle GeoJSON oluşturucu")
    parser.add_argument(
        "--all",
        action="store_true",
        help="Mevcut kayıtları da yeniden indir (varsayılan: yalnızca eksikler)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=1.1,
        help="Nominatim istekleri arası bekleme (sn)",
    )
    args = parser.parse_args()

    result = build_local_geojson_file(delay_s=args.delay, only_missing=not args.all)
    print(f"Dosya: {result['path']}")
    print(f"Toplam: {result['total']} · Yeni: {result['added']} · Atlanan: {result['skipped']}")
    if result["failed"]:
        print("Başarısız:", ", ".join(result["failed"]))
    return 0 if not result["failed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
