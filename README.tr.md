[English](README.md) | **Türkçe**

# Brickin

**Brickin**, markadan bağımsız, self-hosted bir yapı bloğu ve set envanter yönetimi uygulamasıdır. Harici bağımlılığı olmayan Python arka ucu ve yalın ES modüllü web arayüzü sayesinde Python 3.10+ veya Docker bulunan her ortamda çalışır; ek paket yöneticisi, bundler veya ayrı veritabanı sunucusu gerektirmez.

> Varsayılan uygulama adı ve logosu, tema rengi ile alt bilgi (footer) metni doğrudan **Ayarlar → Marka & Görünüm** bölümünden özelleştirilebilir.
>
> **Canlı Demo:** Etkileşimli tarayıcı demosunu **[https://washaqq.github.io/brickin/](https://washaqq.github.io/brickin/)** adresinden deneyebilirsiniz *(örnek verilerle tamamen tarayıcınızın `localStorage` alanında çalışır; ayar değişiklikleri, SQLite yedekleme, harici API'ler ve Çok Kullanıcılı RBAC için [kendi bilgisayarınızda kurun](#hızlı-başlangıç)).*

---

## Öne Çıkan Özellikler

- **Harici Bağımlılık Yok**: Saf Python 3.10+ standart kütüphanesiyle geliştirilmiş arka uç (`server.py`, `db.py`, `backend/`) ve tarayıcıda doğrudan çalışan yerel ES modülleri (`public/js/`, `public/styles/`).
- **WAL Modlu SQLite**: Write-Ahead Logging (`WAL`), çevrimiçi yedekleme ve atomik geri yükleme doğrulaması sunan tek dosyalı yerel veri depolama (varsayılan: `inventory.db`).
- **İki Dilli Arayüz ve Dışa Aktarma (EN / TR)**: Eksiksiz İngilizce ve Türkçe arayüz, seçilebilir varsayılan dil, formül enjeksiyonuna karşı korumalı yerelleştirilmiş CSV dışa aktarma dosyaları ve yerelleştirilmiş Excel (`.xlsx`) şablonları.
- **Çoklu Depo ve Rol Tabanlı Erişim (RBAC)**: **Tek Kullanıcılı** yerel mod ile depo bazlı rollere (`owner`, `editor`, `viewer`) ve özelleştirilebilir yetki matrisine sahip **Çok Kullanıcılı** mod arasında sorunsuz geçiş.
- **Progressive Web App (PWA)**: `public/sw.js` (`app-shell-v54`) üzerinden çevrimdışı okuma önbelleği sunan kurulabilir web uygulaması.

---

## Özellik Özeti

### 7 Ana Çalışma Alanı Sekmesi + Ayarlar Konsolu

1. **Özet (`#summary`)**: Canlı KPI kartları, portföy değerleme özeti, marka bazlı dağılım tablosu ve çubuk grafiği, kullanım rehberi ve isteğe bağlı topluluk RSS/Atom haber akışları.
2. **Parçalar (`#parts`)**: Birden fazla marka, renk ailesi ve tonu, kondisyon, saklama konumu, birim maliyet/para birimi, alış kuru, fotoğraf ve üretilen barkodlarla tekil parça takibi.
3. **Setler (`#sets`)**: Kutulu/açık set kataloğu, EOL durumu (`active`, `retiring_soon`, `retired`, `rumored`, `unknown`), kutu/kitapçık durumu, PDF yapım kılavuzları ve BOM/LDraw bağlantıları.
4. **Eksikler (`#missing`)**: Mevcut parça envanterinizden otomatik eşdeğer parça eşleştirmesiyle eksik veya aranan parçaların (`Eksik / Aranıyor`, `Sipariş Verildi` ve çözümlenmiş durumlar) takibi.
5. **Takip (`#tracking`)**: Aktif emanet/ödünç kayıtları, iade tarihleri, RFC 5545 `.ics` dışa aktarma destekli yerleşik takvim görünümü ve kalıcı çıkış/arşiv kayıtları.
6. **Raporlar (`#reports`)**: Yazdırılabilir ve dışa aktarılabilir yerleşik envanter, değerleme, eksik parça ve yaşam döngüsü raporları.
7. **LDraw / Studio (`#ldraw`)**: LDraw (`.ldr`, `.mpd`, `.dat`) ve BrickLink Studio (`.io`) dosyalarını içe aktarma, Malzeme Listesi (BOM) inceleme ve etkileşimli WebGL 3D görüntüleyicide (`public/js/ldraw_3d.js`) model önizleme.
8. **Ayarlar Konsolu (`#settings`)**: Genel tercihler (varsayılan dil, para birimi, kur sağlayıcısı), Excel (`.xlsx`) içe/dışa aktarma, özel açılır listeler (`#settings/lists`), modüler entegrasyonlar, Barkod/QR etiket şablonları, marka ayarları, depolar, kullanıcı yönetimi ve SQLite yedekleme/geri yükleme.

### Ekosistem ve İçe Aktarım Entegrasyonları

- **Excel (`.xlsx`) ve CSV**: Yerelleştirilmiş `.xlsx` şablonları indirme, envanteri toplu içe aktarma veya güncelleme ve formül korumalı, noktalı virgül ayraçlı UTF-8 CSV dışa aktarma.
- **Harici Kataloglar ve Araçlar**: İsteğe bağlı BrickLink XML arananlar listesi içe/dışa aktarma, Rebrickable API v3 senkronizasyonu, Brickset API v3 sorgulama, Brickognize görsel tabanlı parça tanıma ve yapılandırılabilir RSS/Atom akışları.
- **Barkod ve QR Etiket Stüdyosu**: Özelleştirilebilir etiket şablonları ve çoklu etiket yazdırma sayfalarıyla saf kodlu SVG 1D barkod (EAN-13) ve QR kod üreteçleri.

---

## Mimari Özeti

| Katman | Teknoloji | Ayrıntılar |
|---|---|---|
| **Arka Uç (Backend)** | Python 3.10+ stdlib | `server.py` içinde `ThreadingHTTPServer`, ön yükleme (SSR) HTML üretimi (`backend/html_ssr.py`), modüler rotalar (`backend/routes/`) ve veri erişim katmanı (`backend/repos/`). |
| **Veritabanı** | SQLite (`sqlite3`) | WAL modu, otomatik şema başlatma ve şema migrasyonları (`backend/db_core.py`), çevrimiçi yedekleme/geri yükleme (`scripts/backup_sqlite.py`). |
| **Ön Yüz (Frontend)** | Vanilla JS (ES Modülleri) & CSS | `public/js/` altında derleme gerektirmeyen modüler JS, `public/styles/` altında modüler CSS, iki dilli `public/i18n.js` ve dil dosyaları (`public/locales/{en,tr}.json`). |
| **PWA** | Service Worker | Arayüz önbelleklemesi ve çevrimdışı okuma desteği için `public/sw.js` (`app-shell-v54`). |
| **Docker** | `python:3.13-slim` | Root olmayan `appuser`, kalıcı `/data` birimi, yerleşik `/api/health` sağlık kontrolü. |
| **Testler (İsteğe Bağlı JS)** | Node.js v18+ | Yalnızca `python scripts/run_tests.py --js` ile `node --check` ve `tests/test_i18n_frontend.mjs` testlerini çalıştırmak için gereklidir. |

> **Yapay Limit Yok:** Bu self-hosted çözümde parça, set, depo veya kullanıcı sayısı için **uygulama kaynaklı hiçbir kota yoktur**. Tek dosyalı SQLite (WAL) üzerinde çalıştığı için pratik tek sınır kendi donanımınız ile SQLite'ın depolama ve eşzamanlılık kapasitesidir.

---

## Hızlı Başlangıç

### Seçenek 1: Yerel Python (3.10+)

```bash
git clone <repository-url>
cd brickin
python server.py
```

Varsayılan olarak sunucu `0.0.0.0:8080` adresini dinler ve SQLite veritabanını proje dizininde (`inventory.db` veya ilk kurulum sırasında seçilen adla) saklar. Tarayıcınızda `http://127.0.0.1:8080` adresini açın.

Özel bir ana bilgisayar/port veya veritabanı yolu belirlemek için:

```bash
HOST=127.0.0.1 PORT=9000 DB_PATH=/path/to/inventory.db python server.py
```

### Seçenek 2: Docker Compose

```bash
docker compose up -d --build
```

`docker-compose.yml`, `Dockerfile` (`python:3.13-slim`) üzerinden derleme yapar, verileri `/data` noktasına bağlanan `inventory_data` biriminde kalıcı olarak saklar ve `8080` portunu dışa açar (konak portunu `PORT` ile değiştirebilirsiniz).

Desteklenen tüm ortam değişkenleri ve TLS yapılandırması için [.env.example](.env.example) dosyasına bakın.

---

## Dokümantasyon Dizini

| Konu | Türkçe | English |
|---|---|---|
| **Proje Özeti** | [README.tr.md](README.tr.md) | [README.md](README.md) |
| **Kurulum ve Dağıtım** | [docs/tr/KURULUM.md](docs/tr/KURULUM.md) | [docs/INSTALLATION.md](docs/INSTALLATION.md) |
| **Kullanım Kılavuzu** | [docs/tr/KULLANIM_KILAVUZU.md](docs/tr/KULLANIM_KILAVUZU.md) | [docs/USER_GUIDE.md](docs/USER_GUIDE.md) |
| **Yönetim, RBAC ve Yedekleme** | [docs/tr/YONETIM_VE_YEDEKLEME.md](docs/tr/YONETIM_VE_YEDEKLEME.md) | [docs/ADMIN_AND_BACKUP.md](docs/ADMIN_AND_BACKUP.md) |
| **Mimari ve API Referansı** | [docs/tr/MIMARI_VE_API.md](docs/tr/MIMARI_VE_API.md) | [docs/API_AND_ARCHITECTURE.md](docs/API_AND_ARCHITECTURE.md) |
| **Ortam Değişkenleri** | [.env.example](.env.example) | [.env.example](.env.example) |
| **Güvenlik Politikası** | [SECURITY.md](SECURITY.md) | [SECURITY.md](SECURITY.md) |
| **Katkı Rehberi** | [CONTRIBUTING.md](CONTRIBUTING.md) | [CONTRIBUTING.md](CONTRIBUTING.md) |

---

## Testleri Çalıştırma

Tüm test komutları harici bağımlılığı olmayan zaman aşımı korumalı test aracı (`scripts/run_tests.py`) üzerinden çalışır:

```bash
# Tam Python birim ve entegrasyon test paketini çalıştır
python scripts/run_tests.py

# Ön yüz JS sözdizimi kontrollerini (node --check) ve birim testleri çalıştır (Node.js v18+ gerektirir)
python scripts/run_tests.py --js

# Hedefli tek bir test modülünü çalıştır
python scripts/run_tests.py tests.test_i18n
```

---

## Lisans ve Marka Bildirimi

- **Lisans**: **GNU Affero General Public License v3.0 (AGPL-3.0)** kapsamında lisanslanmıştır. Ayrıntılar için [LICENSE](LICENSE) ve [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) dosyalarına bakın.
- **Bağımsız Proje**: Brickin bağımsız, kendi sunucunuzda barındırabileceğiniz açık kaynaklı bir projedir. LEGO Group, BrickLink, Rebrickable, Brickset, Brickognize veya başka herhangi bir marka sahibiyle **bağlantılı değildir; bunlar tarafından desteklenmez, yetkilendirilmez veya onaylanmaz**. Tüm ürün adları ve ticari markalar ilgili sahiplerinin mülkiyetindedir.
