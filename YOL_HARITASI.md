# Yol Haritası — Yapıldı / Yapılmadı Takibi

Bu dosya, CBS asistanının **planlanan yeteneklerini** ve **ilerleme durumunu** takip eder.  
Mevcut yetenekler için bkz. [YETENEKLER.md](./YETENEKLER.md).

**Son güncelleme:** 2026-06-09 (P4 paketi)

---

## Durum kodları

| Kod | Anlam |
|-----|--------|
| ✅ | Tamamlandı |
| 🟡 | Kısmen var (genişletme gerekir) |
| ⬜ | Henüz yapılmadı |
| 🔜 | Öncelikli / sıradaki |

İlerleme güncellemek için ilgili satırdaki kodu değiştirin.

---

## Özet sayaç

| Durum | Adet |
|-------|------|
| ✅ Tamamlandı | 31 |
| 🟡 Kısmen | 9 |
| ⬜ Yapılmadı | 20 |
| **Toplam madde** | **60** |

---

## 1. Excel / veri içe aktarma genişletmesi

| Durum | Madde | Notlar |
|-------|-------|--------|
| 🟡 | TM30 / ITRF projeksiyonlu koordinat (X_KOORDINAT ≈ 500000+) | TUREF TM27–TM42 (EPSG 5253–5258) otomatik algılama + WGS84 dönüşümü var. Kullanıcıya EPSG seçimi UI'si yok |
| ✅ | CSV içe aktarma | Excel ile aynı akış |
| ✅ | GeoJSON içe aktarma | VERİ butonu → `.geojson` / `.json` |
| ✅ | Shapefile (.zip) içe aktarma | `.shp+.dbf+.shx` ZIP olarak; tek .shp reddedilir |
| ⬜ | Excel çoklu sayfa seçimi | İlk sayfa okunuyor |
| ✅ | Yüklemeden önce sütun eşleştirme | Koordinat + sütun/alias/etiket eşleştirme UI (`column_mapping_required`) |
| ✅ | Virgüllü ondalık koordinat | `35,729...` parse |
| ✅ | X_KOORDINAT / Y_KOORDINAT algılama | |
| ✅ | Excel önizleme (tablo + harita) | Max ~500 nokta haritada |
| ⬜ | Büyük Excel parçalı yükleme (10k+ satır) | Tek seferde bellekte |

---

## 2. Katman yönetimi

| Durum | Madde | Notlar |
|-------|-------|--------|
| ✅ | Yayınlanan katmana append (Excel → mevcut katman) | Alan eşleştirme UI + `append_geodataframe_to_layer` |
| ✅ | Yeni katman yayınlama (ArcGIS) | |
| ✅ | PostGIS + ArcGIS yayınlama | |
| ⬜ | Yayınlanan katmanı güncelleme (upsert / replace) | Sadece append |
| ✅ | Katman silme sohbetten | Onay sorusu + `portal_layer_delete` |
| ✅ | Katman yeniden adlandırma sohbetten | `portal_layer_rename` + doğrudan komut |
| ⬜ | Portal katmanına semboloji önerisi ve uygulama | |
| ⬜ | Etiket (label) önerisi ve uygulama | |

---

## 3. Harita deneyimi

| Durum | Madde | Notlar |
|-------|-------|--------|
| ✅ | Nokta kümeleme (cluster) + sayı etiketi | 15+ noktada `leaflet.markercluster` (`map.js`) |
| ✅ | Noktaya tıklayınca öznitelik popup | Tüm dolu öznitelikler gösterilir (`map.js`) |
| 🟡 | Haritada mahalle sınırı referans katmanı | Excel'de mahalle sütunu veya “Hunat mahallesi haritada” komutu; sabit Melikgazi katmanı yok |
| ✅ | Ölçüm aracı (mesafe / alan) | Harita penceresinde `leaflet-measure` (sağ üst) |
| ✅ | Harita önizleme penceresi | Analiz, Excel, POI, export, mahalle |
| ⬜ | Melikgazi'ye özel basemap / tema katmanları | |

---

## 4. Mahalle ve adres zekâsı

| Durum | Madde | Notlar |
|-------|-------|--------|
| 🟡 | Mahalle adı geçince otomatik sınır vurgulama | Doğrudan komutla çalışır; her mahalle geçişinde otomatik değil |
| ✅ | “X mahallesindeki eczaneler” birleşik sorgu | `fetch_pois_within_mahalle` + mahalle sınırı haritada |
| 🟡 | Adres arama → koordinat (geocoding) | `geocode_place` (Nominatim); mekânsal analiz referansında kullanılıyor |
| ✅ | Yerel mahalle GeoJSON (Melikgazi) | 58/58 mahalle; Kazımkarabekir Nominatim/OSM ile eklendi |
| ✅ | Mekânsal analizde mahalle referansı | `reference.type: mahalle` |
| ⬜ | Resmi adres / parsel entegrasyonu | |

---

## 5. Belediye iş akışları

| Durum | Madde | Notlar |
|-------|-------|--------|
| ⬜ | Ruhsat / imar / zabıta hazır katman şablonları | |
| ✅ | Kayıtlı komutlar | `data/saved_commands.json` + Cmd+K + sohbet listesi |
| 🟡 | Rapor: tablo + harita görüntüsü PDF | Tablo PDF mevcut; harita ekran görüntüsü henüz yok |
| ⬜ | İş akışı onay zinciri (birim → birim) | |

---

## 6. Mekânsal analiz genişletmesi

| Durum | Madde | Notlar |
|-------|-------|--------|
| ✅ | Tampon (buffer) | `reference_steps: buffer` |
| ✅ | Kesişim / içinde / dışında / en yakın (doğal dil) | `portal_spatial_analysis` |
| ✅ | Mahalle + tampon kombinasyonu | |
| ✅ | Yol uzunluğu filtresi (min_length) | |
| ✅ | Analiz sonuçlarını haritada gösterme | `portal_spatial_map` |
| ⬜ | Yol ağı üzerinde en kısa yol | |
| ⬜ | En yakın tesis (ağ mesafesi, kuş uçuşu değil) | Kuş uçuşu `nearest` var |
| ✅ | Alan hesaplama / türetilmiş alan ekleme | `geometry_area_m2` populate modu |
| ✅ | Uzunluk hesaplama / türetilmiş uzunluk alanı | `geometry_length_m` populate modu |

---

## 7. Filtre motoru

| Durum | Madde | Notlar |
|-------|-------|--------|
| ✅ | Yol uzunluğu filtresi + önizleme | `layer_filter_preview` |
| 🟡 | Filtre sonucunu yeni katman olarak yayınlama | `layer_filter_publish` (min_length); genel WHERE filtresi yayını yok |
| 🟡 | Alan, tarih, kategori filtreleri | `target_filters: attribute_equals` tanımlı; kısıtlı |
| ✅ | SQL WHERE sorgusu (portal) | `portal_layer_query` |
| ✅ | Filtreli GeoJSON dışa aktarma | `where` parametresi + `koşul ... dışa aktar` komutu |

---

## 8. GIS uzmanı / operatör (yeni eklenenler)

| Durum | Madde | Notlar |
|-------|-------|--------|
| ✅ | Veri kalitesi (QC) skoru | Dublikat, boş geom, TR dışı |
| ✅ | Katman operasyonel özeti | Kayıt, alan, extent |
| ✅ | Alan değer dağılımı | Frekans raporu |
| ✅ | GeoJSON dışa aktarma | |
| 🟡 | Büyük katman QC (sunucu tarafı / tam tarama) | Max ~8000 kayıt örneklem |
| ⬜ | Toplu kayıt güncelleme (batch edit) | Tekil `portal_layer_field_update` var |

---

## 9. Oturum ve geçmiş

| Durum | Madde | Notlar |
|-------|-------|--------|
| 🟡 | Oturum zaman çizelgesi (timeline) | UI'da var; komut tekrar çalıştırma yok |
| ⬜ | Komut geçmişi ve tekrar çalıştırma | |
| ✅ | Oturumları kaydetme / devam etme | `data/saved_sessions/` JSON + API + sohbet komutları |
| ⬜ | Favori katmanlar ve hızlı erişim | |
| ⬜ | “Dünkü Excel katmanına devam et” | |

---

## 10. Onay ve güvenlik

| Durum | Madde | Notlar |
|-------|-------|--------|
| ✅ | Yayınlamadan önce özet onay | `publish_summary` kartı + yayın modu seçimi |
| ⬜ | Rol bazlı işlemler (okuma / yayınlama) | |
| ⬜ | Portal kimlik bilgisi yönetimi (.env dışı) | Şu an `.env` |
| ⬜ | Append / silme için ek onay katmanı | |

---

## 11. Ses ve erişilebilirlik

| Durum | Madde | Notlar |
|-------|-------|--------|
| ✅ | Sesli transkripsiyon (STT) | `/api/speech/transcribe` |
| ✅ | Sesli yanıt (TTS) | OpenAI + Web Speech |
| ⬜ | Sabit sesli komut listesi (“Excel yükle”, “haritayı kapat”) | |
| ⬜ | Ekran okuyucu uyumlu ARIA etiketleri | |
| 🟡 | Klavye kısayolları | Command palette / tema; harita ve Excel kısayolları sınırlı |

---

## 12. Kalite ve güvenilirlik

| Durum | Madde | Notlar |
|-------|-------|--------|
| 🟡 | Excel / portal akışları için otomatik testler | `tests/` pytest (16 test); portal entegrasyon testi yok |
| 🟡 | Yayınlama hatalarında Türkçe mesajlar | Kısmen (`GISError`, `ExcelImportError`) |
| ⬜ | CI pipeline (lint + test) | |
| ⬜ | Büyük dosya parçalı işleme | |

---

## 13. Entegrasyonlar

| Durum | Madde | Notlar |
|-------|-------|--------|
| ⬜ | Webhook: katman yayınlandığında bildirim | |
| ⬜ | ArcGIS Dashboard linki otomatik üretme | |
| ⬜ | Experience Builder linki otomatik üretme | |
| ⬜ | PostGIS ↔ Portal senkronizasyon zamanlayıcısı | PostGIS yazma var; zamanlayıcı yok |
| ⬜ | Web haritası keşfi ve önizleme | Portal aramada tip var; özel akış yok |

---

## Öncelik önerisi — “hemen değer katanlar”

Aşağıdaki sıra, önceki konuşmadaki öneriler + mevcut boşluklara göre düzenlendi.

| Öncelik | Madde | Bölüm | Durum |
|---------|-------|-------|-------|
| ✅ P1 | GeoJSON / Shapefile içe aktarma | §1 | ✅ |
| ✅ P1 | Yükleme öncesi tam sütun eşleştirme UI | §1 | ✅ |
| ✅ P1 | Harita popup — tüm öznitelikler | §3 | ✅ |
| ✅ P1 | Nokta kümeleme (cluster) | §3 | ✅ |
| ✅ P2 | Mahalle + POI birleşik sorgu | §4 | ✅ |
| ✅ P2 | Ölçüm aracı (mesafe / alan) | §3 | ✅ |
| ✅ P2 | Alan / uzunluk türetilmiş alan | §6 | ✅ |
| ✅ P2 | Filtreli export (WHERE) | §7 | ✅ |
| ✅ P3 | Katman silme / yeniden adlandırma | §2 | ✅ |
| ✅ P3 | Yayın öncesi özet onay kartı | §10 | ✅ |
| ✅ P3 | Kayıtlı komutlar | §5 | ✅ |
| 🟡 P3 | PDF rapor (tablo + harita) | §5 | 🟡 |
| ✅ P4 | Oturum kaydetme / devam | §9 | ✅ |
| 🟡 P4 | Otomatik testler | §12 | 🟡 |
| ✅ P4 | Kazımkarabekir mahalle tamamlama | §4 | ✅ |

---

## Nasıl güncellenir?

1. Bir özellik tamamlandığında ilgili satırdaki **Durum** sütununu `✅` yapın.
2. Kısmi implementasyonda `🟡` bırakın; **Notlar** sütununa ne eksik yazın.
3. Üstteki **Özet sayaç** tablosunu güncelleyin.
4. Büyük özellikler için `YETENEKLER.md` dosyasına da kısa açıklama ekleyin.

---

## Değişiklik günlüğü

| Tarih | Değişiklik |
|-------|------------|
| 2026-06-09 | İlk sürüm — 60 madde, mevcut kod tabanına göre durum atandı |
| 2026-06-09 | P1 paketi: GeoJSON/ZIP-SHP import, sütun eşleştirme UI, popup, cluster |
| 2026-06-09 | P2 paketi: mahalle+POI, ölçüm aracı, alan/uzunluk alanı, filtreli export |
| 2026-06-09 | P3 paketi: sil/rename, yayın özeti, kayıtlı komutlar, PDF rapor |
| 2026-06-09 | P4 paketi: oturum kalıcılığı, pytest, Kazımkarabekir 58/58 |
