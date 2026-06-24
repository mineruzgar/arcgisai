# Dağıtım — Sunucu + Masaüstü

## 1. API sunucusu (DB sunucusunda)

### Gereksinimler

- Linux (systemd)
- Python 3.10+
- PostgreSQL / PostGIS erişimi
- `.env` içinde ArcGIS ve DB bilgileri

### Kurulum

```bash
cd /path/to/arcgisai
sudo bash deploy/install-api-service.sh
```

Özel dizin:

```bash
sudo INSTALL_DIR=/srv/arcgisai bash deploy/install-api-service.sh
```

### Yapılandırma

`/opt/arcgisai/.env` dosyasını düzenleyin. Sunucunun tüm ağdan dinlemesi için (varsayılan serviste zaten ayarlı):

```env
ARCGIS_API_HOST=0.0.0.0
ARCGIS_API_PORT=8765
```

### Servis komutları

```bash
sudo systemctl start arcgisai-api
sudo systemctl status arcgisai-api
sudo journalctl -u arcgisai-api -f
sudo systemctl restart arcgisai-api
```

### Güvenlik duvarı

```bash
# örnek: ufw
sudo ufw allow 8765/tcp comment 'ArcGIS AI API'
```

API yalnızca kurum içi ağ / VPN üzerinden erişilebilir olmalıdır.

### Sağlık kontrolü

```bash
curl http://SUNUCU-IP:8765/api/health
```

---

## 2. Masaüstü istemci (kullanıcı PC'leri)

Masaüstü uygulaması **ince istemcidir** — Python veya DB kurulumu gerekmez.

### Geliştirme

```bash
cd desktop
npm install
npm start
```

### Kurulum paketi oluşturma

```bash
cd desktop
npm install
npm run build        # mevcut işletim sistemi için
npm run build:win    # Windows (.exe installer)
npm run build:mac    # macOS (.dmg)
npm run build:linux  # Linux (AppImage + .deb)
```

Çıktı: `desktop/dist/`

### İlk açılış

1. Paketli uygulama varsayılan olarak **uzak sunucu** modundadır.
2. Header'daki **sunucu ayarları** (dişli) ile API sunucu IP'sini girin.
3. **Bağlantıyı test et** → **Kaydet ve yeniden başlat**.

### İkon (isteğe bağlı)

`desktop/build/icon.png` (512×512) ekleyerek paket ikonunu özelleştirebilirsiniz.
