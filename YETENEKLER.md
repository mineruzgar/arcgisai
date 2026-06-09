# Melikgazi CBS Asistanı — Yetenekler ve Örnek Kullanımlar

Bu belge, sohbet tabanlı CBS asistanının **şu an yapabildiklerini** özetler. Asistan hem **GIS uzmanı** (analiz, kalite, tasarım) hem **GIS operatörü** (günlük portal işleri) rolünde çalışır.

**Arayüz:** Electron masaüstü uygulaması (`desktop/`)  
**Backend:** FastAPI (`api_server.py`)  
**Etkileşim:** Doğal dil sohbeti + seçim listeleri + dosya yükleme + harita önizlemesi

---

## Rol özeti

| Rol | Ne yapar? |
|-----|-----------|
| **GIS uzmanı** | Veri kalitesi (QC), şema/metadata inceleme, mekânsal analiz, koordinat sistemi yorumlama, katman tasarımı |
| **GIS operatörü** | Portal arama, SQL sorgu, kayıt ekleme/güncelleme, Excel/CSV içe aktarma, filtre, harita, dışa aktarma, POI/OSM |

---

## 1. Portal ve katman yönetimi

### Portal arama
Kendi veya paylaşılan içerikleri arar.

**Örnek sohbet:**
- `Yayınladığım katmanları listele`
- `Portalda "hunat" geçen katmanları bul`
- `Web haritalarımı göster`

### Katman detayı
Alan listesi, kayıt sayısı, servis bilgisi.

**Örnek:**
- `hunat_noktalar katmanının detaylarını göster`
- `Bu katmanda hangi alanlar var?`

### SQL sorgu (WHERE)
ArcGIS SQL formatında filtre ve kayıt listesi.

**Örnek:**
- `kapali_alanlar katmanında alan_m2 > 500 olanları getir`
- `hunat_yollari katmanında kaç kayıt var?` → sayım
- `Tüm kayıtları listele` → `where: 1=1`

### Katman operasyonel özeti
Kayıt sayısı, geometri tipi, extent, alan şeması.

**Örnek:**
- `hunat_noktalar katman özeti`
- `Kaç kayıt var?`

### Örnek veri ekleme (seed)
Test veya demo kayıtları katmana yazar.

**Örnek:**
- `test_nokta_katmanına 5 örnek nokta ekle`
- `Bu katmana test verisi oluştur`

---

## 2. GIS uzmanı — veri kalitesi ve raporlama

### Veri kalitesi (QC)
Katmandaki kayıtları analiz eder; skor ve öneriler üretir.

**Kontroller:**
- Boş geometri
- Türkiye sınırları dışı koordinatlar
- Aynı koordinata düşen dublikat kayıtlar
- Boş ad/etiket alanı

**Örnek:**
- `hunat_noktalar veri kalitesi`
- `Kalite kontrol yap`
- `Dublikat var mı?`

> Büyük katmanlarda en fazla ~8000 kayıt örneklenir; tam QC için API veya sunucu tarafı sorgu önerilir.

### Alan dağılımı (frekans)
Bir alandaki benzersiz değerlerin sayısı.

**Örnek:**
- `yol_tipi alanında dağılım`
- `mahalle sütununda kaç benzersiz değer var?`

### GeoJSON dışa aktarma
Katmanı GeoJSON olarak indirir ve haritada gösterir (en fazla ~2000 kayıt). SQL WHERE ile filtrelenebilir.

**Örnek:**
- `hunat_noktalar dışa aktar`
- `kapali_alanlar koşul alan_m2 > 500 dışa aktar`
- `GeoJSON olarak export et`

### Alan / uzunluk türetme
Katmana geometriden hesaplanan alan (m²) veya uzunluk (m) alanı ekler.

**Örnek:**
- `hunat_yollari katmanına uzunluk hesapla`
- `parseller katmanında alan hesapla`

---

## 3. Mekânsal analiz

Tüm coğrafi sorgular için birincil intent: **`portal_spatial_analysis`**.

### Desteklenen ilişkiler

| İlişki | Anlamı |
|--------|--------|
| `intersects` | Kesişen / çakışan |
| `within` | Tamamen içinde kalan |
| `contains` | Referansı kapsayan |
| `disjoint` | Dışında kalan |
| `nearest` | En yakın N kayıt |
| `all` | Yalnızca filtre (ör. min uzunluk) |

### Referans tipleri
- **place** — Adres/mekân geocode (ör. `Melikgazi Belediyesi, Kayseri`)
- **mahalle** — Yerel mahalle sınırı (57 mahalle GeoJSON)
- **bbox** — Sınırlayıcı kutu
- **buffer** — Referansa tampon (metre)

### Örnek sohbet komutları
- `Melikgazi Belediyesi konumuna 100m tampon at ve kesişen yolları getir`
- `Hunat mahallesi içindeki kayıtları listele`
- `Erciyesevler mahallesine 500 metre tampon çiz`
- `Belediye binasına en yakın 5 yol`
- `30 metreden uzun yolları göster`
- `Sonuçları haritada göster`

### Uzunluk filtresi (yol katmanları)
Polyline uzunluğuna göre filtre ve isteğe bağlı yeni katman yayını.

**Örnek:**
- `hunat_yollari katmanında 30 metreden uzun yolları önizle`
- `Filtreyi yeni katman olarak yayınla`

---

## 4. Katman alan güncelleme

Mevcut katmana yeni sütun ekleyip değerleri doldurur.

**Populate modları:**
| Mod | Açıklama |
|-----|----------|
| `streetview_url` | Google Street View linki |
| `google_maps_url` | Google Maps konum linki |
| `copy_field` | Başka alandan kopyala |
| `constant` | Sabit değer |

**Örnek:**
- `hunat_yollari katmanına streetview_url alanı ekle ve doldur`
- `google maps linki yaz`

---

## 5. Dış kaynak veri — POI ve OSM

### POI arama (eczane, büfe, kafe, market, restoran)
OpenStreetMap veya yapılandırılmış kaynaktan nokta arar; haritada gösterir.

**Mahalle sınırı içinde POI:** Mahalle poligonu ile kesişen noktalar filtrelenir; sınır haritada gösterilir.

**Örnek:**
- `Talas'ta eczaneleri bul`
- `Hunat mahallesindeki eczaneleri göster`
- `Erciyesevler mahallesinde kaç market var?`

### POI'yi katmana aktarma
Bulunan noktaları mevcut Feature Layer'a yazar.

**Örnek:**
- `Eczaneleri test_nokta_katmanına aktar`
- `Bulunan POI'leri sisteme yaz`

### OSM'den yeni katman
Yol ağı veya bina poligonları çekip yayınlar.

**Dataset:** `roads` | `buildings`

**Örnek:**
- `Hünat mahallesi için OSM yol katmanı oluştur`
- `Talas bina katmanını çek`

---

## 6. Mahalle sınırları

Yerel GeoJSON (`data/melikgazi_mahalleler.geojson`, 57 mahalle) önceliklidir.

**Örnek:**
- `Hunat mahallesi sınırını haritada göster`
- Mekânsal analizde: `Hunat mahallesi içindeki yollar`

**API:**
- `GET /api/mahalleler` — mahalle listesi
- `POST /api/mahalleler/build` — GeoJSON yeniden üret

---

## 7. Excel / CSV içe aktarma

**UI:** Sohbet alanındaki **VERİ** butonu ile dosya seçimi.

### Desteklenen formatlar
- `.xlsx`, `.xls`, `.csv`
- `.geojson`, `.json` (GeoJSON)
- `.zip` (içinde `.shp` + `.dbf` + `.shx` shapefile)

### İçe aktarma adımları
1. **VERİ** butonu ile dosya seçimi
2. Koordinat sütunu bulunamazsa → koordinat eşleştirme ekranı
3. Tabular dosyalarda → sütun eşleştirme (dahil et / alan adı / alias / etiket sütunu)
4. Önizleme tablo + harita → yayın veya append

### Koordinat algılama
Otomatik sütun eşleştirme:
- `X_KOORDINAT` / `Y_KOORDINAT`
- `enlem` / `boylam`, `lat` / `lon`
- Virgüllü ondalık (`35,729...`)

Algılanamazsa **koordinat sütunu seçim ekranı** açılır.

### Koordinat sistemleri
- WGS84 (enlem/boylam)
- TUREF TM27–TM42 (EPSG 5253–5258); Melikgazi varsayılanı TM33 (5255)

### Yayınlama seçenekleri
Şema onayından sonra:
1. **Sadece ArcGIS'e yayınla**
2. **PostGIS tablosu + ArcGIS'e yayınla**
3. **Mevcut katmana ekle (append)** — alan eşleştirme UI ile

**Örnek akış:**
1. Excel yükle → önizleme tablo + harita (max 500 nokta)
2. Mahalle sütunu varsa sınır katmanı haritaya eklenir
3. Onay → yayın veya append

---

## 8. Yeni katman tasarımı (şema)

Sohbetle Feature Layer şeması tasarlanır; alan tipleri ve geometri tipi belirlenir.

**Örnek:**
- `Hunat mahallesi için nokta katmanı tasarla; ad, telefon, açıklama alanları olsun`
- `Yol envanteri için çizgi katmanı şeması öner`

Onay sonrası Excel verisi veya boş katman olarak yayınlanabilir.

---

## 9. Doğrudan komutlar (LLM olmadan)

Bazı Türkçe ifadeler anında işlenir; daha hızlı yanıt verir.

| Tetikleyici | İşlem |
|-------------|--------|
| `veri kalitesi`, `kalite kontrol`, `qc` | QC analizi |
| `katman özeti`, `kaç kayıt` | Operasyonel özet |
| `dışa aktar`, `export`, `geojson` | Dışa aktarım |
| `X alanında dağılım` | Alan frekansı |
| Mahalle + harita/göster | Mahalle sınırı haritası |
| POI kategorisi + yer | POI arama |

Son kullanılan katman hatırlanır; katman adı yazılmazsa önceki katman üzerinde işlem yapılır.

---

## 10. Arayüz özellikleri

| Özellik | Açıklama |
|---------|----------|
| Harita cluster | 15+ noktada otomatik kümeleme |
| Ölçüm aracı | Harita penceresi sağ üst — mesafe ve alan |
| Popup | Tüm öznitelik alanları |
| Sohbet | Doğal dil komutları |
| Çoktan seçmeli sorular | Belirsiz katman/alan seçimi |
| Harita önizlemesi | Analiz, Excel, POI, export, mahalle |
| Excel önizleme paneli | Tablo + harita |
| Alan eşleştirme | Append öncesi sütun eşleme |
| Koordinat eşleştirme | Manuel X/Y veya enlem/boylam |
| QC kartı | Skor, kontrol grid'i, öneriler |
| GeoJSON indir | Export sonrası buton |

---

## 11. REST API özeti

Temel adres: `http://localhost:8000` (varsayılan)

### Oturum
| Metot | Uç | Açıklama |
|-------|-----|----------|
| POST | `/api/sessions` | Yeni sohbet oturumu |
| POST | `/api/sessions/{id}/message` | Mesaj gönder |
| POST | `/api/sessions/{id}/answer` | Soruya cevap |
| POST | `/api/sessions/{id}/confirm` | Şema onayı |
| POST | `/api/sessions/{id}/excel` | Excel/CSV yükle |
| POST | `/api/sessions/{id}/publish` | Yayınla |

### Portal
| Metot | Uç |
|-------|-----|
| GET | `/api/portal/search` |
| GET | `/api/portal/items/{id}` |
| POST | `/api/portal/items/{id}/query` |
| POST | `/api/portal/items/{id}/spatial-analyze` |
| POST | `/api/portal/items/{id}/spatial-map` |
| GET | `/api/portal/items/{id}/summary` |
| GET | `/api/portal/items/{id}/quality` |
| GET | `/api/portal/items/{id}/fields/{field}/breakdown` |
| GET | `/api/portal/items/{id}/export` |

### Yetenek listeleri
| Metot | Uç |
|-------|-----|
| GET | `/api/gis/capabilities` |
| GET | `/api/spatial/capabilities` |
| GET | `/api/poi/categories` |

### Mahalle
| Metot | Uç |
|-------|-----|
| GET | `/api/mahalleler` |
| POST | `/api/mahalleler/build` |

---

## 12. Bilinen sınırlamalar

- QC ve export büyük katmanlarda örneklemeli çalışır (8000 / 2000 kayıt).
- Export'ta özel `WHERE` ile filtre henüz yok; önce mekânsal analiz filtresi uygulanmalı.
- Mahalle GeoJSON: 58 mahalleden 57'si (Kazımkarabekir eksik).
- Alan hesaplama (area/length türetme) listede hedeflenmiş, henüz ayrı intent olarak yok.
- Tampon/analiz performansı katman boyutuna bağlıdır.

---

## 13. Hızlı başlangıç — 5 örnek senaryo

1. **Envanter kontrolü**  
   `hunat_noktalar veri kalitesi` → skor ve dublikat listesi

2. **Mahalle içi yollar**  
   `Hunat mahallesi içindeki yolları getir` → `sonuçları haritada göster`

3. **Excel'den katman**  
   VERİ → dosya seç → önizleme → ArcGIS'e yayınla

4. **POI toplama**  
   `Talas eczaneleri` → `test_nokta_katmanına aktar`

5. **Rapor**  
   `yol_tipi alanında dağılım` → frekans tablosu

---

## Katman yönetimi (P3)

### Silme ve yeniden adlandırma
Portal içeriğini sohbetten yönetir; silme öncesi onay sorar.

**Örnek:**
- `test_katman katmanını sil`
- `hunat_noktalar adını hunat_noktalar_v2 olarak değiştir`

### Yayın öncesi özet kartı
Excel/şema onayından önce kayıt sayısı, alan listesi ve örnek satırlar gösterilir.

### Kayıtlı komutlar
`Cmd+K` paletinde ve `kayıtlı komutları göster` ile erişilir. `data/saved_commands.json` dosyasına yeni komut eklenebilir.

### PDF rapor
Sorgu ve analiz sonuçlarında **PDF RAPOR** butonu ile tablo özeti indirilir.

---

## Yol haritası ve ilerleme takibi

Planlanan özellikler, yapıldı/yapılmadı durumu ve öncelik sırası için:

**[YOL_HARITASI.md](./YOL_HARITASI.md)**

Orada Excel genişletmesi, harita deneyimi, belediye iş akışları, entegrasyonlar ve daha fazlası madde madde takip edilir.
