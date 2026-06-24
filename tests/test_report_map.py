"""PDF harita önizleme görüntüsü testleri."""

from report_manager import build_preview_report_pdf, render_map_preview_png


def test_render_map_preview_png_from_geojson():
    preview = {
        "layers": [
            {
                "name": "Sonuclar",
                "style": "results",
                "geojson": {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "geometry": {
                                "type": "Polygon",
                                "coordinates": [
                                    [
                                        [35.48, 38.72],
                                        [35.49, 38.72],
                                        [35.49, 38.73],
                                        [35.48, 38.73],
                                        [35.48, 38.72],
                                    ]
                                ],
                            },
                            "properties": {"_theme_color": "#2a6aab"},
                        }
                    ],
                },
            }
        ]
    }
    png = render_map_preview_png(preview)
    assert png
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


def test_build_preview_report_pdf_with_map_preview():
    preview = {
        "layers": [
            {
                "name": "Noktalar",
                "style": "results",
                "geojson": {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "geometry": {"type": "Point", "coordinates": [35.48, 38.72]},
                            "properties": {},
                        }
                    ],
                },
            }
        ]
    }
    pdf = build_preview_report_pdf(
        title="Test raporu",
        columns=["ad"],
        rows=[{"ad": "A"}],
        map_preview=preview,
    )
    assert pdf.startswith(b"%PDF")
