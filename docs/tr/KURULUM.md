[English](../INSTALLATION.md) | **Türkçe**

# Kurulum ve Dağıtım Kılavuzu

Brickin, SQLite (WAL modu) ve yalın JavaScript ön yüzüyle çalışan, harici bağımlılığı olmayan bir Python web uygulamasıdır. Doğrudan Python ile çalıştırabilir veya Docker ve Docker Compose ile dağıtabilirsiniz.

---

## 1. Ön Koşullar

| Gereksinim | Notlar |
|---|---|
| **Python 3.10+** | Yerel çalıştırma için gereklidir. Yalnızca Python standart kütüphanesini (`sqlite3`, `http.server`, `ssl`, `json` vb.) kullanır — `pip install` gerekmez. |
| **Docker & Docker Compose** | İsteğe bağlıdır; Docker ile self-hosted kurulum için önerilir (`Dockerfile`, `python:3.13-slim` tabanını kullanır). |
| **Node.js v18+** | İsteğe bağlıdır; yalnızca ön yüz çoklu dil (i18n) doğrulama betiğini (`node tests/test_i18n_frontend.mjs`) çalıştırmak istediğinizde gereklidir. |

> **Yapay Limit Yok:** Bu self-hosted çözümde parça, set, depo veya kullanıcı sayısı için **uygulama kaynaklı hiçbir kota yoktur**. Tek dosyalı SQLite (WAL) üzerinde çalıştığı için pratik tek sınır kendi donanımınız ile SQLite'ın depolama ve eşzamanlılık kapasitesidir.

---

## 2. Yerel Python Kurulumu

Depoyu klonlayın veya indirin, ardından sunucuyu doğrudan proje kök dizininden başlatın.

### Windows (PowerShell)

```powershell
# Varsayılanlarla başlat (http://0.0.0.0:8080, veritabanı geçerli dizinde)
python server.py
```

Özel host, port ve veri dizini ile:

```powershell
$env:HOST = "127.0.0.1"
$env:PORT = "8080"
$env:DATA_DIR = "C:\brickin-data"
python server.py
```

### macOS / Linux

```bash
# Varsayılanlarla başlat (http://0.0.0.0:8080, veritabanı geçerli dizinde)
python3 server.py
```

Özel host, port ve veri dizini ile:

```bash
HOST=127.0.0.1 PORT=8080 DATA_DIR=/var/lib/brickin python3 server.py
```

### İsteğe Bağlı: Kurulumunuzu Doğrulayın

```bash
python -m unittest discover -s tests
node tests/test_i18n_frontend.mjs   # İsteğe bağlı, Node.js v18+ gerektirir
```

---

## 3. Docker & Docker Compose Kurulumu

Depo, üretime hazır bir `Dockerfile` ve `docker-compose.yml` dosyası içerir:

- Root olmayan bir kullanıcı (`appuser`) ile çalışır.
- SQLite veritabanını ve `.db_config.json` dosyasını `inventory_data` adlı kalıcı birim (named volume) ile desteklenen `/data` (`DATA_DIR=/data`) dizininde saklar.
- `8080` portunu dışa açar (kabuk ortamınızda veya `.env` dosyasında `PORT` ile ayarlanabilir).
- Her `30s` aralıkla `GET /api/health` adresini yoklayan yerleşik bir `HEALTHCHECK` içerir (`timeout: 5s`, `retries: 3`, `start_period: 10s`).
- `restart: unless-stopped` ilkesiyle çalışır.

Konteyneri başlatın:

```bash
docker compose up -d --build
```

Konteyner durumunu ve sağlığını kontrol edin:

```bash
docker compose ps
docker compose logs -f app
```

Konteyneri durdurun:

```bash
docker compose down
```

> **Not:** `docker compose down` komutu `inventory_data` birimini korur. Veritabanı biriminizi silmeyi amaçlamıyorsanız asla `-v` parametresini kullanmayın.

---

## 4. İlk Kurulum Sihirbazı (Başlangıç Kurulumu)

Brickin'i tarayıcıda ilk kez açtığınızda (henüz kullanıcı yoksa ve `auth_mode` tanımlanmamışsa), **Başlangıç Kurulumu** sihirbazı otomatik olarak açılır.

### İsteğe Bağlı Veritabanı Dosya Adı

Kurulum ekranının üst kısmında isteğe bağlı bir **Veritabanı Dosya Adı** (`db_name`) girebilirsiniz:

- İzin verilen karakterler: `1–48` adet ASCII harf, rakam, alt çizgi veya tire (`^[a-zA-Z0-9_-]{1,48}$`, isteğe bağlı `.db` uzantısı ile).
- Boş bırakılırsa, Brickin otomatik olarak `inv_<8hex>.db` biçiminde rastgele bir dosya adı oluşturur (örneğin, `inv_a3f9c1b2.db`).
- Seçilen dosya adı `DATA_DIR` içinde (veya `DATA_DIR` tanımlı değilse uygulama kök dizininde) `.db_config.json` dosyasına kaydedilir.
- `DB_PATH` ortam değişkeni açıkça tanımlanmışsa, ilk kurulum sırasında yeniden adlandırma devre dışı kalır ve doğrudan `DB_PATH` kullanılır.

### Çalışma Modu Seçimi

1. **Yerel Mod (Tek Kullanıcı)** (`POST /api/auth/setup-local`):
   - Giriş ekranı olmadan doğrudan envantere geçer.
   - Tüm özelliklerde tam `owner` (Sahip) yetkileri tanımlar.
   - Daha sonra istediğiniz zaman **Ayarlar → Hesap & Profil** (*Hesap Oluştur ve Girişi Aktifleştir*) altından Çok Kullanıcılı Mod'a geçebilirsiniz; bu işlem mevcut envanteri yeni sahip hesabına ve 1 numaralı depoya aktarır.
2. **Hesaplı & Çoklu Depo Modu** (`POST /api/auth/register`):
   - İlk kullanıcı hesabını oluşturur; hesabı otomatik olarak **Sistem Yöneticisi** (`is_platform_admin = 1`) ve 1 numaralı deponun **Sahibi** (`owner`) yapar.
   - Bir **Kullanıcı Adı** (3–40 karakter: harf, rakam, `.`, `_`, `-`) ve **Parola** (en az 6 karakter, `scrypt` ile özetlenir) gerektirir.
   - İsteğe bağlı olarak **Görünen Ad**, **E-posta** ve **İlk Depo Adı** alanlarını kabul eder.

---

## 5. Ortam Değişkenleri Başvurusu

Tüm ayarlar ortam değişkenleri üzerinden sağlanabilir. Hızlı başlangıç şablonu ve proje özeti için [`.env.example`](../../.env.example), [`README.tr.md`](../../README.tr.md) ve [`README.md`](../../README.md) dosyalarına bakın.

| Değişken | Varsayılan | Açıklama |
|---|---|---|
| `HOST` | `0.0.0.0` | Dinlenecek ağ arayüzü. Yalnızca localhost ile sınırlandırmak için (örneğin bir ters proxy arkasında) `127.0.0.1` kullanın. |
| `PORT` | `8080` | HTTP/HTTPS sunucusunun dinlediği TCP portu. |
| `DATA_DIR` | Uygulama kökü | `.db_config.json` ve varsayılan SQLite veritabanı dosyasının saklandığı temel dizin. Docker'da `/data` olarak ayarlıdır. |
| `DB_PATH` | *(tanımsız)* | SQLite veritabanı dosyasının açık yolu. Ayarlandığında `DATA_DIR` ve `.db_config.json` ayarlarını geçersiz kılar ve ilk kurulumdaki veritabanı adlandırmasını devre dışı bırakır. |
| `SSL_CERT` | *(tanımsız)* | PEM kodlu TLS sertifika zinciri dosyasının yolu. Yerleşik HTTPS'i etkinleştirmek için `SSL_KEY` ile birlikte verilmelidir. |
| `SSL_KEY` | *(tanımsız)* | `SSL_CERT` ile eşleşen PEM kodlu özel anahtar dosyasının yolu. |
| `APP_QUIET` | `0` | İstek başına HTTP erişim günlüğü satırlarını gizlemek için `1` olarak ayarlayın. |
| `ALLOW_PRIVATE_RSS` | `0` | Özel/LAN IP adreslerine işaret eden RSS akışı URL'lerine izin vermek için `1` olarak ayarlayın. |

---

## 6. Yerel Ağ (LAN) Erişimi ve Yerleşik HTTPS

### Yerel Ağ (LAN) Erişimi

Varsayılan olarak `HOST=0.0.0.0` tüm ağ arayüzlerini dinler. Başlangıçta Brickin hem yerel URL'yi hem de algılanan LAN IP adresini yazdırır:

```text
Inventory web server running:
  Local:   http://127.0.0.1:8080
  Network: http://192.168.1.50:8080
```

Yerel ağınızdaki telefonlardan, tabletlerden veya diğer bilgisayarlardan Brickin'e erişmek istiyorsanız işletim sistemi güvenlik duvarınızın `PORT` (varsayılan `8080`) üzerindeki gelen TCP trafiğine izin verdiğinden emin olun.

### Yerleşik HTTPS

Ters proxy olmadan doğrudan TLS sonlandırması istiyorsanız hem `SSL_CERT` hem de `SSL_KEY` değişkenlerini sağlayın:

```bash
SSL_CERT=/path/to/fullchain.pem SSL_KEY=/path/to/privkey.pem python3 server.py
```

Brickin sertifikayı ve anahtarı `ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)` içine yükler ve `https://` üzerinden hizmet verir.

---

## 7. Ters Proxy Örnekleri (Nginx & Caddy)

İnternete açık veya özel alan adlı dağıtımlar için Brickin'i `HOST=127.0.0.1` adresine bağlayın ve önüne Nginx veya Caddy yerleştirin.

> **Yükleme Boyutu Sınırı:** Brickin, base64 kodlu `.xlsx` içe aktarımları, PDF kılavuzlar (ham en fazla `7 MB`) ve `.db` yedek geri yüklemeleri (ham en fazla `7 MB`) dahil olmak üzere `10 MB` (`MAX_BODY_BYTES`) boyutuna kadar istek gövdelerini kabul eder. Base64 yüklerinin `413` hatasıyla reddedilmemesi için proxy'nizi en az `15M` izin verecek şekilde ayarlayın.

### Nginx

```nginx
server {
    listen 80;
    server_name brickin.example.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name brickin.example.com;

    ssl_certificate     /etc/letsencrypt/live/brickin.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/brickin.example.com/privkey.pem;

    client_max_body_size 15M;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

### Caddy

Caddy, TLS sertifikalarını otomatik olarak alır ve yeniler; standart `Host` ve `X-Forwarded-*` başlıklarını iletir:

```caddyfile
brickin.example.com {
    request_body {
        max_size 15MB
    }
    reverse_proxy 127.0.0.1:8080
}
```

---

## 8. Güvenli Yükseltmeler ve Şema Güncellemeleri

Brickin her başlangıçta eşgüçlü (idempotent) şema başlatma ve şema migrasyonu işlemlerini (`init_db()`) otomatik olarak çalıştırır. Güvenli bir şekilde yükseltmek için:

1. **Önce bir yedek alın** (**Ayarlar → Yönetim & Yedek → SQLite Yedekleme** üzerinden veya `scripts/backup_sqlite.py` ile).
2. **Yeni kodu çekin** (`git pull`) veya sürüm arşivinizi güncelleyin.
3. **Hizmeti yeniden başlatın**:
   - **Yerel Python:** `server.py` işlemini durdurun (`Ctrl+C`) ve yeniden başlatın (`python server.py` / `python3 server.py`).
   - **Docker Compose:**
     ```bash
     docker compose up -d --build
     ```
4. **Sağlık durumunu doğrulayın:** `GET /api/health` isteğinin `200 {"status": "ok", "database": "ok"}` döndürdüğünü kontrol edin.

---

## 9. Sorun Giderme SSS

**8080 portu zaten kullanımda**
- Farklı bir port ile başlatın: `PORT=8090 python3 server.py` (veya Docker Compose içinde `PORT=8090` ayarlayın).

**Veritabanım nerede saklanıyor?**
- `DB_PATH` tanımlıysa tam olarak o yol kullanılır.
- Aksi halde Brickin `{"db_filename": "..."}` kaydı için `DATA_DIR/.db_config.json` (veya `DATA_DIR` tanımsızsa `./.db_config.json`) dosyasını kontrol eder. Bu dosya yoksa `DATA_DIR` (veya uygulama kökü) içinde varsayılan `inventory.db` dosyasını kullanır.

**Neden `.db` dosyamın yanında `.db-wal` ve `.db-shm` dosyaları görüyorum?**
- Brickin, güvenli eşzamanlı okuma ve yazma işlemleri için SQLite'ı WAL (`PRAGMA journal_mode = WAL`) modunda açar. Sunucu çalışırken `-wal` veya `-shm` dosyalarını silmeyin; çalışan bir sunucuda ham `.db` dosyalarını kopyalamak yerine her zaman Yönetim Konsolu yedeğini veya `scripts/backup_sqlite.py` aracını kullanın.

**Web arayüzünden geri yükleme dosya boyutu hatasıyla başarısız oluyor**
- Web arayüzü geri yükleme uç noktası (`POST /api/admin/restore`) `7 MB` ham yedek sınırı (`MAX_BACKUP_BYTES`) uygular. `7 MB` üzerindeki veritabanları için CLI aracını kullanın: `python scripts/backup_sqlite.py restore <yedek_dosyasi> --yes`.

**Yerel ağımdaki başka bir cihazdan erişemiyorum**
- `HOST` değerinin `0.0.0.0` (`127.0.0.1` değil) olduğundan emin olun ve ana bilgisayar güvenlik duvarınızdan `8080` (veya özel `PORT`) TCP portuna izin verin.
