[English](../API_AND_ARCHITECTURE.md) | **Türkçe**

# Brickin — Mimari ve REST API Referansı

Bu belge **Brickin**'in iç mimarisini, SQLite veritabanı şemasını, sunucu taraflı ön yüklemeyi (SSR), uluslararasılaştırmayı (i18n), Service Worker önbellekleme stratejisini, REST API uç noktalarını ve otomatik test paketini açıklar.

---

## 1. Sıfır Bağımlılık Felsefesi

Brickin minimum operasyonel yükle her yerde çalışacak şekilde tasarlanmıştır:

- **Backend Altyapısı:** Yalnızca Python **3.10+** standart kütüphanesi (`http.server.ThreadingHTTPServer`, `sqlite3`, `urllib.request`, `xml.etree.ElementTree`, `html.parser`, `hashlib.scrypt`, `zipfile`, `zlib`, `struct`, `csv`, `json`). **Hiçbir harici PyPI bağımlılığı** yoktur.
- **Veritabanı:** WAL (Write-Ahead Logging) modunda gömülü **SQLite**; `sqlite3.Connection.backup()` aracılığıyla tutarlı çevrimiçi yedekleme/geri yükleme (`scripts/backup_sqlite.py` ve `/api/admin/backup`).
- **Frontend:** Saf CSS (`public/styles/*.css`) ile Vanilla **ES Modülleri** (`public/js/*.js`) ve `public/i18n.js`. npm harici bağımlılığı, paketleyici (bundler) veya derleme (transpilation) adımı yoktur.
- **PWA & Varlık Araçları:** `scripts/generate_icons.py` saf Python `struct` + `zlib` kullanarak PNG/SVG uygulama ikonları üretir.
- **İsteğe Bağlı Test Araçları:** **Node.js v18+** yalnızca `python scripts/run_tests.py --js` aracılığıyla frontend JS sözdizimi doğrulaması (`node --check`) ve frontend birim testlerini (`node --test tests/test_i18n_frontend.mjs`) çalıştırmak istediğinizde gereklidir.

---

## 2. Dizin Haritası

### Kök Giriş Noktaları ve Yapılandırma
- `server.py` — `ThreadingHTTPServer` HTTP/HTTPS giriş noktası, `AppConfig`, `.db_config.json` DB dosya adı çözümlemesi, `/api/health`, `/manifest.webmanifest`, `/` & `/index.html` SSR ön yükleme, statik dosya dağıtımı ve `/api/*` yönlendirmesi.
- `db.py` — `backend/db_core.py` ve `backend/repos/*` içindeki sembolleri yeniden dışa aktaran geriye uyumlu cephe (facade).
- `i18n.py` — Backend i18n yükleyicisi (`public/locales/{lang}.json`), `Accept-Language` / `?lang=` dil müzakeresi, `t()`, `translate_value()`, `canonicalize_value()`.
- `integrations.py` — Harici HTTP entegrasyonları (Brickognize, Rebrickable v3, Brickset v3, Frankfurter & TCMB döviz kurları, SSRF korumalı RSS/Atom akışları, BrickLink Wanted XML oluşturucu ve webhook göndericileri).
- `excel_importer.py` — Sıfır bağımlılıklı `.xlsx` şablon oluşturucu ve çalışma kitabı içe aktarma aracı.
- `Dockerfile`, `docker-compose.yml` — Docker ile self-hosted kurulum tanımları.

### `backend/`
- `backend/__init__.py`
- `backend/db_core.py` — SQLite bağlantı yönetimi (`PRAGMA journal_mode = WAL`, `PRAGMA busy_timeout = 5000`), şema DDL, idempotent sütun/tablo şema migrasyonları, varsayılan listeler, etiket şablonları, arama sağlayıcıları ve RBAC matrisi varsayılanları.
- `backend/html_ssr.py` — `lang`, tema CSS değişkenleri (`--primary`, `--primary-hover`, `--primary-light`), alt bilgi (footer) metni, sayılar, `data-i18n*` nitelikleri ve `#ssr-initial-data` JSON yükünü enjekte eden `HTMLParser` tabanlı sunucu taraflı ön yükleme (`hydrate_index_html`).
- `backend/http_utils.py` — Yük boyutu sınırları (`MAX_BODY_BYTES = 10 MB`, `MAX_PHOTO_BYTES = 512 KB`, `MAX_MANUAL_BYTES = 7 MB`, `MAX_BACKUP_BYTES = 7 MB`), `RouteResult`, CSV formül-enjeksiyonu temizleme (`_csv_response`), magic-byte görsel/PDF algılama ve yol geçişine (path-traversal) karşı güvenli statik dosya sunumu (`resolve_static_file`).
- `backend/importers.py` — `preview` / `commit` (`skip` veya `merge`) modlarıyla BrickLink XML/BSX, Rebrickable CSV, Brickset CSV ve Brickfact CSV için tek yönlü harici içe aktarma aracı (`MAX_IMPORT_BYTES = 5 MB`, `MAX_ZIP_UNCOMPRESSED_BYTES = 10 MB`).
- `backend/ldraw.py` — LDraw (`.ldr`/`.mpd`) ve Studio (`.io`) BOM ayrıştırıcısı, yapılabilirlik analizörü (`exact`, `color_family`, `any_color`), 3B sahne çıkarıcısı ve envanter `.ldr` çıktısı üreticisi (`MAX_LDRAW_BYTES = 5 MB`).
- `backend/repos/` — Alan veri erişim depoları (repositories):
  - `backend/repos/__init__.py`
  - `backend/repos/admin.py` — Sistem yöneticisi özeti, kullanıcı/depo CRUD işlemleri, WAL-güvenli SQLite yedekleme & geri yükleme.
  - `backend/repos/auth_rbac.py` — `scrypt` parola karma işlemi, oturum belirteçleri (`app_session`), depo çerezi (`app_warehouse`), `RequestContext`, RBAC yetki kontrolleri ve fiyat/fatura maskeleme.
  - `backend/repos/inventory.py` — Parçalar, setler, eksik parçalar, depo konumları, EAN-13 üretimi/doğrulaması, renk ailesi çıkarımı, döviz kuru önbellekleme ve çoklu para birimli portföy değerlemesi.
  - `backend/repos/lifecycle.py` — Envanter çıkışları, geri almalar, çift yönlü takaslar ve emanetler.
  - `backend/repos/photos.py` — İkili (binary) fotoğraf ve PDF kılavuz depolama/temizleme.
  - `backend/repos/reports.py` — Hazır rapor sorguları (`purchases`, `valuation`, `inventory`, `loans`) ve CSV serileştirme.
  - `backend/repos/settings_lookups.py` — Genel/depo ayarları, arayüz görünümü, listeler, RSS kaynakları, arama sağlayıcıları ve etiket şablonları.
- `backend/routes/` — `backend/routes/__init__.py` tarafından yönlendirilen alan REST API işleyicileri:
  - `backend/routes/__init__.py` (`dispatch_api`)
  - `backend/routes/auth_warehouses.py`
  - `backend/routes/admin.py`
  - `backend/routes/inventory.py`
  - `backend/routes/lifecycle.py`
  - `backend/routes/photos.py`
  - `backend/routes/lookups_settings.py`
  - `backend/routes/import_export.py`
  - `backend/routes/reports.py`
  - `backend/routes/integrations.py`

### `public/`
- `public/index.html`, `public/manifest.webmanifest`
- `public/i18n.js` — Frontend `I18n` yardımcısı (Node.js testleri için UMD uyumludur).
- `public/sw.js` — Service Worker (`app-shell-v55`, `app-api-v2`, `app-photos-v1`).
- `public/locales/tr.json`, `public/locales/en.json` — Dil dosyaları (`tr.json` / `en.json`).
- `public/icons/` — `icon.svg`, `icon-192.png`, `icon-512.png`, `icon-maskable-512.png`.
- `public/styles.css` + `public/styles/` (`base.css`, `components.css`, `modals.css`, `reports.css`, `responsive.css`).
- `public/js/` — Vanilla ES modülleri:
  - `main.js`, `api.js`, `state.js`, `utils.js`, `photos.js`, `qrcode.js`, `barcode.js`, `calendar.js`, `ldraw_3d.js`
  - `public/js/views/`: `auth.js`, `inventory.js`, `reports.js`, `settings.js`, `summary.js`, `tracking.js`
  - `public/js/modals/`: `actions.js`, `labels.js`, `ldraw.js`, `records.js`

### `scripts/` ve `tests/`
- `scripts/run_tests.py` — Sıfır bağımlılıklı zaman aşımı korumalı test aracı (`--timeout`, `--idle-timeout`, `--js`, `--cmd`).
- `scripts/backup_sqlite.py` — WAL-güvenli SQLite CLI `backup` (`--dir` + `--keep` döndürme veya `--output` ile) ve `restore` (`--yes` gerektirir).
- `scripts/generate_icons.py` — Saf Python RGBA PNG & SVG ikon üreticisi.
- `tests/` — 14 Python `unittest` modülü (`test_app.py`, `test_c1_portfolio_currency.py`, `test_c2_external_importers.py`, `test_c3a_ldraw_bom.py`, `test_c3b_ldraw_3d.py`, `test_c4_storage_locations.py`, `test_c5_reports.py`, `test_d1_auth_rbac.py`, `test_d2_admin_backup.py`, `test_d4_docker_health.py`, `test_f1_webhooks.py`, `test_i18n.py`, `test_schema_migration_en.py`, `test_security_hardening.py`) ve 1 Node.js test dosyası (`test_i18n_frontend.mjs`).

---

## 3. SQLite WAL Modu ve Veritabanı Şeması

`backend/db_core.get_connection()` tarafından açılan her bağlantı şu ayarları uygular:
- `timeout=10.0`
- `conn.row_factory = sqlite3.Row`
- `PRAGMA busy_timeout = 5000`
- `PRAGMA journal_mode = WAL`

Tüm yazma ağırlıklı uç noktalar `db.connection_scope(db_path)` içinde çalışır (başarıda `commit`, istisnada `rollback` yapar) ve ID üretimi veya stok kontrolleri yazma serileştirmesi gerektirdiğinde `BEGIN IMMEDIATE` kullanır.

### Tablolar (`backend/db_core.py`)

| Tablo | Birincil Anahtar / Benzersiz Kısıtlar | Amaç ve Temel Sütunlar |
|---|---|---|
| `users` | `id INTEGER PRIMARY KEY AUTOINCREMENT`, `username TEXT NOT NULL UNIQUE` | Kullanıcı hesapları (`display_name`, `email`, `password_hash`, `is_platform_admin`, `is_active`, `created_at`). |
| `sessions` | `token_hash TEXT PRIMARY KEY` | Aktif oturumlar (`user_id`, `active_warehouse_id`, `expires_at`, `created_at`). |
| `warehouses` | `id INTEGER PRIMARY KEY AUTOINCREMENT`, `slug TEXT NOT NULL UNIQUE` | Çoklu depolar (`name`, `description`, `owner_user_id`, `visibility_matrix_json`, `created_at`). Varsayılan depo `id = 1` (`Main Warehouse`, `slug: "main-warehouse"`). |
| `warehouse_members` | `PRIMARY KEY (warehouse_id, user_id)` | Depo üyeliği ve rolü (`owner`, `editor`, `viewer`, `created_at`). |
| `warehouse_settings` | `PRIMARY KEY (warehouse_id, key)` | Depo bazlı ayarlar (`value`, `updated_at`); özellik bayrakları, API anahtarları, para birimi yapılandırması, RSS kaynakları, arama sağlayıcıları ve etiket şablonları dahil. |
| `storage_locations` | `id INTEGER PRIMARY KEY AUTOINCREMENT`, `UNIQUE(warehouse_id, code)` | Yapılandırılmış depo raf/kutu konumları (`warehouse_id`, `code`, `name`, `notes`, `created_at`). |
| `lookup_options` | `id INTEGER PRIMARY KEY AUTOINCREMENT`, `UNIQUE(warehouse_id, category, value)` | Dinamik açılır liste seçenekleri (`sort_order`, `parent_key`, `label_tr`, `label_en`, `labels_json`). |
| `sets` | `PRIMARY KEY (warehouse_id, set_code)` | Set envanteri (`brand`, `set_name`, `theme_series`, `year`, `catalog_part_count`, `completeness_status`, `box_manual`, `storage_location`, `location_id`, `photo_id`, `manual_pdf_id`, `manual_url`, `purchase_price`, `currency`, `purchase_exchange_rate`, `purchase_rate_base`, `receipt_photo_id`, `current_value`, `eol_status`, `inventory_status`, `barcode`, `compatibility_system`, `trade_removal_id`). |
| `parts` | `PRIMARY KEY (warehouse_id, part_id)` | Parça envanteri (`brand`, `part_code`, `part_name`, `color`, `color_family`, `category`, `set_connection`, `linked_set_code`, `quantity`, `target_quantity`, `storage_location`, `location_id`, `condition`, `photo_id`, `purchase_price`, `currency`, `purchase_exchange_rate`, `purchase_rate_base`, `receipt_photo_id`, `inventory_status`, `barcode`, `compatibility_system`, `trade_removal_id`). |
| `missing_parts` | `PRIMARY KEY (warehouse_id, missing_id)` | Eksik parça takibi (`related_set_code` varsayılan `'UNKNOWN'`, `brand`, `part_code`, `part_name`, `color`, `color_family`, `missing_quantity`, `procurement_status`, `priority`, `detected_date`, `notes`, `compatibility_system`). |
| `photos` | `id TEXT PRIMARY KEY` | İkili görsel nesneleri (`warehouse_id`, `mime_type`, `data BLOB`, `byte_size`, `width`, `height`, `created_at`). |
| `manuals` | `id TEXT PRIMARY KEY` | İkili PDF yapım kılavuzları (`warehouse_id`, `filename`, `mime_type`, `data BLOB`, `byte_size`, `created_at`). |
| `inventory_removals` | `id INTEGER PRIMARY KEY AUTOINCREMENT` | Çıkış ve takas geçmişi (`warehouse_id`, `item_type`, `item_id`, `item_name`, `quantity`, `reason`, `related_person_place`, `removal_date`, `is_full_removal`, `is_restored`, `sale_price`, `currency`, `trade_received_description`, `linked_item_type`, `linked_item_id`). |
| `loans` | `id INTEGER PRIMARY KEY AUTOINCREMENT` | Emanet takibi (`warehouse_id`, `item_type`, `item_id`, `loan_type`, `recipient_or_location`, `contact`, `quantity`, `loan_date`, `expected_return_date`, `return_date`, `status`, `notes`). |
| `app_settings` | `key TEXT PRIMARY KEY` | Genel sistem ayarları (`default_language`, `auth_mode`, `allow_public_registration`, `brand_*` anahtarları). |
| `exchange_rates_cache` | `base_currency TEXT PRIMARY KEY` | Önbelleğe alınmış güncel döviz kurları (`rates_json`, `fetched_at`, `source`). |
| `historical_rates_cache` | `cache_key TEXT PRIMARY KEY` | Önbelleğe alınmış tarihsel döviz kurları (`rates_json`, `effective_date`, `fetched_at`, `source`). |

### Idempotent Şema Migrasyonları (`init_db`)
`init_db(conn)` başlangıçta eski veritabanlarını güvenli biçimde yükseltir:
- `parts` ve `sets` tablolarına eksik sütunları ekler (`_MIGRATION_COLUMNS` ile `sets` üzerindeki `manual_pdf_id`, `manual_url`, `current_value`, `eol_status`).
- `missing_parts` tablosuna `compatibility_system` ve `color_family` sütunlarını ekler (`color_family` sütununu `infer_color_family` ile geriye dönük doldurur).
- Eski Türkçe SQLite sütun adlarını ve liste/durum değerlerini veri kaybı olmadan kanonik İngilizceye geçirir.
- `lookup_options` tablosuna `parent_key`, `label_tr`, `label_en`, `labels_json` sütunlarını ve `inventory_removals` tablosuna takas sütunlarını ekler.
- `photos`, `manuals`, `inventory_removals`, `loans` tablolarına `warehouse_id` ekler ve eski tek depolu `lookup_options`, `sets`, `parts`, `missing_parts` tablolarını (`_D1_REBUILD_TABLES`) bileşik `(warehouse_id, ...)` birincil/benzersiz anahtarlarla yeniden oluşturur.
- Depo kapsamlı anahtarları (`WAREHOUSE_SETTING_KEYS`) `app_settings` tablosundan `warehouse_id = 1` için `warehouse_settings` tablosuna taşır.

---

## 4. SSR, i18n ve Service Worker Mimarisi

### Sunucu Taraflı Ön Yükleme (SSR) (`backend/html_ssr.py` & `server.py`)
`GET /` veya `GET /index.html` sunulurken:
1. `server.py` aktif dili çözer (`?lang=` sorgu parametresi -> `app_lang` çerezi -> yapılandırılmış `default_language` -> `Accept-Language` başlığı -> `"en"`).
2. `RequestContext` bilgisini çözer (`auth_mode`, `authenticated`, `warehouse_id`, `role`, `permissions`).
3. `auth_mode == "auth"` ve kullanıcı oturum açmamışsa (veya aktif deposu yoksa), özel envanterin HTML içine sızmaması için boş veri dizileri ve `auth-gate-active` sınıfı enjekte edilir.
4. Aksi durumda `hydrate_index_html()`, `public/index.html` dosyasını `_SsrShellParser` ile ayrıştırır; `<html lang>` niteliğini ayarlar, `--primary` / `--primary-hover` / `--primary-light` CSS değişkenlerini enjekte eder, `[data-i18n*]`, uygulama adı ve logosu, alt bilgi (footer) metni ve rozet sayılarını doldurur ve XSS-kaçışlı güvenli bir JSON önyükleme bloğu `<script id="ssr-initial-data" type="application/json">` gömer.
5. İstemci tarafında `public/js/main.js`, ek ağ gidiş-dönüşü olmadan anında ilk çizim için `hydrateFromBootstrap()` çağrısı yapar.

### Uluslararasılaştırma (`i18n.py`, `public/i18n.js`, `public/locales/`)
- **Desteklenen diller:** `en` (varsayılan) ve `tr`; `public/locales/en.json` ve `public/locales/tr.json` içinde saklanır.
- **Kanonik DB değerleri:** Yerleşik liste değerleri ve kategoriler SQLite'da kanonik İngilizce olarak saklanır (`DEFAULT_LOOKUPS`, `PROTECTED_LOOKUPS`) ve sunum/dışa aktarım sırasında `i18n.translate_value()` / `I18n.tValue()` ve `I18n.tCategory()` aracılığıyla çevrilir.
- **Özel dinamik listeler:** Kullanıcı tarafından oluşturulan `lookup_options` kayıtları `label_tr`, `label_en` ve `labels_json` tutar; frontend'de `I18n.setDynamicLookups(lookups)` ile kaydedilir.
- **Renk aileleri ve tonları:** `backend/db_core.py` içindeki `COLOR_FAMILIES` ve `COLOR_FAMILY_SHADES`, dil dosyalarındaki (`tr.json` / `en.json`) `colorFamilies` ve `colorShades` ile eşleşir; `I18n.tColorShade()` içinde TR/EN takma ad çözümlemesi yapılır.

### Service Worker (`public/sw.js`)
- **Önbellekler:**
  - `SHELL_CACHE = 'app-shell-v55'` (`install` sırasında tüm statik HTML, CSS, JS modüllerini, dil dosyalarını, manifesti ve ikonları önceden önbelleğe alır; `activate` sırasında eski önbellekleri siler).
  - `API_CACHE = 'app-api-v2'` (`buildApiCacheKey()` aracılığıyla `__sw_lang` ile anahtarlanmış GET yanıtlarını saklar).
  - `PHOTOS_CACHE = 'app-photos-v1'` (değişmez fotoğraf yanıtları).
- **Getirme Stratejileri (`fetch` dinleyicisi):**
  1. **Çapraz kaynak (Cross-origin) istekler:** Yoksayılır (tarayıcı varsayılanı).
  2. **GET olmayan mutasyonlar (`POST`, `PUT`, `DELETE`):** Yalnızca ağ (network-only); çevrimdışıysa `error_code: "OFFLINE_MUTATION"` içeren HTTP `503` JSON döndürür.
  3. **Ağa özel API atlama listesi (SW'de asla önbelleğe alınmaz):** `/api/export/*`, `/api/ldraw/*`, `/api/templates/*`, `/api/integrations/*`, `/api/auth/*`, `/api/warehouses`, `/api/warehouses/*`, `/api/locations`, `/api/locations/*`, `/api/admin`, `/api/admin/*`, `/api/portfolio`, `/api/currency/*`, `/api/reports/*`.
  4. **`/api/photos/*`:** Önce önbellek (`handlePhotoCacheFirst`).
  5. **Diğer `/api/*` GET istekleri:** `API_CACHE` yedeklemeli önce ağ (`handleApiNetworkFirst`); ne ağ ne de önbellek varsa `503` `OFFLINE_NO_CACHE` döndürür.
  6. **Statik varlıklar ve gezinmeler:** `SHELL_CACHE` yedeklemeli önce ağ (`handleStaticNetworkFirst`); gezinme istekleri için `/index.html` veya `/` yoluna düşer.

---

## 5. Kimlik Doğrulama ve RBAC Modeli

`backend/repos/auth_rbac.py`, `app_settings.auth_mode` üzerinden üç modu destekler:
- `""` (boş): İlk kurulum gereklidir (`needs_setup = True`). Kullanıcı yerel tek kullanıcılı modu (`POST /api/auth/setup-local`) veya çok kullanıcılı hesap modunu (`POST /api/auth/register`) seçer.
- `"local"`: Giriş kapısı olmayan tek kullanıcılı yerel mod; istekler `DEFAULT_WAREHOUSE_ID = 1` üzerinde `owner` olarak çözülür.
- `"auth"`: `app_session` (`HttpOnly; SameSite=Lax`) ve `app_warehouse` (`SameSite=Lax`) çerezlerini kullanan çok kullanıcılı oturum modu.

**Depo Rolleri (`VALID_WAREHOUSE_ROLES`):** `owner`, `editor`, `viewer`.
**RBAC Yetki Anahtarları (`RBAC_FEATURES`):**
- `view_prices_invoices`
- `manage_inventory`
- `manage_loans`
- `export_data`
- `import_data`
- `print_labels`
- `manage_lookups`
- `manage_integrations`

`view_prices_invoices` değeri `False` olduğunda fiyat, döviz kuru, değerleme ve fatura fotoğrafı alanları (`receipt_photo_id`) sunucu tarafında maskelenir ve `GET /api/photos/<id>` fatura fotoğrafları için `403` döndürür.

---

## 6. REST API Uç Noktası Referansı

> **Not:** `auth_mode == "auth"` iken **Auth** olarak işaretlenen uç noktalar geçerli bir `app_session` çerezi ve aktif `warehouse_id > 0` gerektirir (aksi durumda `401` / `403`). **Perm: `<key>`** olarak işaretlenen uç noktalar ek olarak ilgili RBAC yetkisini gerektirir. **Platform Admin** olarak işaretlenen uç noktalar `"auth"` modunda `is_platform_admin = 1` gerektirir.

### 6.1 Çekirdek Kabuk, Sağlık ve Statik Dosyalar (`server.py`)

| Metot | Yol | Auth / RBAC | Sorgu Parametreleri | Notlar |
|---|---|---|---|---|
| `GET`, `HEAD` | `/api/health` | Public | — | `SELECT 1` çalıştırır; `200 {"status":"ok","database":"ok"}` veya `503` döndürür. |
| `GET` | `/`, `/index.html` | Public (SSR korumalı) | `lang` | SSR ile doldurulmuş `index.html` döndürür; `auth_mode="auth"` ve oturum kapalıyken özel envanteri gizler. |
| `GET` | `/manifest.webmanifest` | Public | `lang` | Aktif marka `brand_name`, `theme_color` ve ikonlarla dinamik PWA manifesti döndürür. |
| `GET` | `/*` (`/api/` dışı) | Public | — | `public/` içinden yol geçişi korumalı ve `.html/.js/.css/.json/.webmanifest` için `no-cache` başlıklarıyla statik dosya sunar. |

### 6.2 Kimlik Doğrulama ve Depolar (`backend/routes/auth_warehouses.py`)

| Metot | Yol | Auth / RBAC | İstek / Yanıt Notları |
|---|---|---|---|
| `GET` | `/api/auth/status` | Public | Güncel `RequestContext` yükünü döndürür (`auth_mode`, `needs_setup`, `authenticated`, `user`, `warehouse_id`, `role`, `permissions`, `warehouses`). |
| `GET` | `/api/auth/me` | Auth (`auth` modunda) | Güncel `RequestContext` yükünü döndürür; `auth` modunda oturum yoksa `401`. |
| `POST` | `/api/auth/setup-local` | İlk kurulum | `"local"` modu etkinleştirir; ilk kurulumda isteğe bağlı olarak `db_name` ile DB dosyasını yeniden adlandırır. |
| `POST` | `/api/auth/register` | Public (`allow_public_registration` açıksa veya ilk kurulumda) | Gövde: `username`, `password`, isteğe bağlı `display_name`, `email`, `warehouse_name`, `db_name`. `201` döndürür + oturum/depo çerezlerini ayarlar. |
| `POST` | `/api/auth/login` | Public | Gövde: `username`, `password`. `200` döndürür + `app_session` & `app_warehouse` çerezlerini ayarlar. |
| `POST` | `/api/auth/logout` | Public | Oturum belirtecini geçersiz kılar ve `app_session` & `app_warehouse` çerezlerini temizler. |
| `PUT` | `/api/auth/profile` | Auth | `display_name`, `email` veya parolayı (`current_password`, `new_password`) günceller. |
| `GET` | `/api/warehouses` | Auth (`auth` modunda) | Erişilebilir depoları (`items`) ve aktif `warehouse_id` değerini listeler. |
| `POST` | `/api/warehouses` | Auth | Yeni depo oluşturur (`name`, isteğe bağlı `description`); çağıran kullanıcı `owner` olur. `201` döndürür. |
| `PUT` | `/api/warehouses/<id>` | Auth + Owner | Depo `name` / `description` alanlarını günceller. |
| `DELETE` | `/api/warehouses/<id>` | Auth + Owner | Depoyu siler ve `app_warehouse` çerezini yedek depoya günceller. |
| `POST` | `/api/warehouses/<id>/switch` | Auth | Aktif depoyu değiştirir; oturumu ve `app_warehouse` çerezini günceller. |
| `GET` | `/api/warehouses/<id>/members` | Auth + Owner (veya Admin) | Depo üyelerini ve rollerini listeler. |
| `POST` | `/api/warehouses/<id>/members` | Auth + Owner (veya Admin) | Mevcut kullanıcıyı ekler veya yeni kullanıcı oluşturur (`username`, `role`, isteğe bağlı `password`, `display_name`, `email`). `201` döndürür. |
| `PUT` | `/api/warehouses/<id>/members/<user_id>` | Auth + Owner (veya Admin) | Üye `role` değerini günceller (`owner`, `editor`, `viewer`). |
| `DELETE` | `/api/warehouses/<id>/members/<user_id>` | Auth + Owner (veya Admin) | Üyeyi depodan çıkarır. |
| `GET` | `/api/warehouses/<id>/permissions` | Auth + Owner (veya Admin) | Depo `visibility_matrix` nesnesini döndürür. |
| `PUT` | `/api/warehouses/<id>/permissions` | Auth + Owner (veya Admin) | `editor` ve `viewer` rolleri için `visibility_matrix` matrisini günceller. |

### 6.3 Platform Yönetimi (`backend/routes/admin.py`)

Tüm `/api/admin/*` rotaları **Platform Admin** (`db.require_platform_admin`) gerektirir.

| Metot | Yol | Notlar |
|---|---|---|
| `GET` | `/api/admin/overview` | Platform genelindeki kullanıcı, depo ve depolama istatistiklerini döndürür. |
| `GET` | `/api/admin/users` | Tüm kullanıcıları listeler (`items`). |
| `POST` | `/api/admin/users` | Kullanıcı oluşturur (`username`, `password`, `display_name`, `email`, `is_platform_admin`, `warehouse_name`, `create_warehouse_for_user`). `201` döndürür. |
| `PUT` | `/api/admin/users/<id>` | `display_name`, `email`, `is_active`, `is_platform_admin`, `new_password` alanlarını günceller. |
| `DELETE` | `/api/admin/users/<id>` | ID ile kullanıcıyı siler. |
| `GET` | `/api/admin/warehouses` | Kurulumdaki tüm depoları listeler (`items`). |
| `PUT` | `/api/admin/warehouses/<id>` | `name`, `description`, `owner_user_id` alanlarını günceller. |
| `DELETE` | `/api/admin/warehouses/<id>` | ID ile depoyu siler. |
| `GET` | `/api/admin/backup` | WAL-tutarlı SQLite yedek ikili dosyasını (`<slug>-backup-YYYYMMDD-HHMMSS.db`) akıtır. |
| `POST` | `/api/admin/restore` | Gövde: `data_base64` (çözümlenmiş maks. 7 MB). SQLite yedeğini doğrular ve geri yükler. |

### 6.4 Envanter, Portföy ve Depo Konumları (`backend/routes/inventory.py`)

| Metot | Yol | Auth / RBAC | Sorgu Parametreleri | Notlar |
|---|---|---|---|---|
| `GET` | `/api/health` | Public | — | Yedek sağlık kontrolü (`{"status":"ok"}`). |
| `GET` | `/api/summary` | Auth | — | `kpis` (`part_entries`, `total_parts_in_stock`, `on_hand_parts`, `loaned_parts`, `total_sets`, `complete_sets`, `incomplete_sets`, `unknown_set_entries`, `unknown_set_part_qty`, `open_missing_parts`, `active_loans`, `total_loaned_quantity`, `overdue_loans`, `removed_records`, `sold_records`, `sales_totals`), `brand_breakdown` (`brand`, `part_quantity`, `set_count`, `open_missing_count`) ve `brand_totals` döndürür (`view_prices_invoices` yoksa fiyatlar maskelenir). |
| `GET` | `/api/portfolio` | Auth + `view_prices_invoices` | `refresh` (`1`/`true`/`yes`) | Çoklu para birimli portföy değerlemesi, kâr/zarar ve set bazlı dağılım. |
| `GET` | `/api/parts` | Auth | — | Aktif depodaki aktif/çıkarılmış parçaları listeler. |
| `GET` | `/api/parts/<part_id>` | Auth | — | Çıkışlar ve aktif emanetler dahil parça detayı. |
| `POST` | `/api/parts` | Auth + `manage_inventory` | — | Parça oluşturur (`part_id` verilmezse `P-NNN` otomatik üretilir). `201` döndürür. |
| `PUT` | `/api/parts/<part_id>` | Auth + `manage_inventory` | — | Parçayı günceller; `quantity >= active_loan_qty` kuralını uygular ve değiştirilen fotoğrafları temizler. |
| `DELETE` | `/api/parts/<part_id>` | Auth + `manage_inventory` | — | Parçayı kalıcı olarak siler (aktif emanet varsa engellenir). |
| `GET` | `/api/sets` | Auth | — | Aktif depodaki setleri listeler. |
| `GET` | `/api/sets/<set_code>` | Auth | — | Bağlı parçalar, eksik parçalar, çıkışlar ve emanetler dahil set detayı. |
| `POST` | `/api/sets` | Auth + `manage_inventory` | — | Set oluşturur (`set_code`, `set_name`, isteğe bağlı `eol_status`, `current_value`, `manual_pdf_id`, `manual_url`, vb.). `201` döndürür. |
| `PUT` | `/api/sets/<set_code>` | Auth + `manage_inventory` | — | Seti günceller ve değiştirilen fotoğraf/kılavuzları temizler. |
| `DELETE` | `/api/sets/<set_code>` | Auth + `manage_inventory` | — | Seti kalıcı olarak siler (aktif emanet varsa engellenir). |
| `GET` | `/api/missing` | Auth | — | Eksik parçaları listeler (`items`). |
| `POST` | `/api/missing` | Auth + `manage_inventory` | — | Eksik parça oluşturur (`missing_id` verilmezse `M-NNN`). Etkinse eşzamansız webhook tetikler. `201` döndürür. |
| `PUT` | `/api/missing/<missing_id>` | Auth + `manage_inventory` | — | Eksik parça kaydını günceller. |
| `DELETE` | `/api/missing/<missing_id>` | Auth + `manage_inventory` | — | Eksik parça kaydını siler. |
| `GET` | `/api/locations` | Auth | — | Yapılandırılmış depo konumlarını listeler (`items`). |
| `POST` | `/api/locations` | Auth + `manage_lookups` | — | Depo konumu oluşturur (`code`, `name`, `notes`). `201` veya yinelenen kodda `409` döndürür. |
| `PUT` | `/api/locations/<id>` | Auth + `manage_lookups` | — | Depo konumunu günceller. |
| `DELETE` | `/api/locations/<id>` | Auth + `manage_lookups` | — | Depo konumunu siler. |
| `POST` | `/api/barcodes/generate` | Auth + `manage_inventory` | — | Gövde: `scope` (`"parts"` veya `"sets"`), `ids` (dizi). Benzersiz EAN-13 barkodlar üretir. |

### 6.5 Yaşam Döngüsü: Çıkışlar, Takaslar ve Emanetler (`backend/routes/lifecycle.py`)

| Metot | Yol | Auth / RBAC | Notlar |
|---|---|---|---|
| `GET` | `/api/removals` | Auth | Çıkış/takas kayıtlarını listeler (`items`); `view_prices_invoices` yoksa fiyatlar maskelenir. |
| `POST` | `/api/parts/<part_id>/remove` | Auth + `manage_inventory` | Kısmi/tam adet çıkarır (`reason`, `quantity`, `permanent_delete`, `add_to_missing` veya `incoming_record` / `linked_item_*` ile `Traded`). |
| `POST` | `/api/sets/<set_code>/remove` | Auth + `manage_inventory` | Seti çıkarır (`inventory_status = 'Removed'`), kalıcı olarak siler (`permanent_delete: true`) veya takas kaydı oluşturur. |
| `POST` | `/api/removals/<id>/restore` | Auth + `manage_inventory` | Geri alınmamış bir çıkışı aktif envantere geri yükler. |
| `GET` | `/api/loans` | Auth | Emanetleri listeler (`items`). |
| `POST` | `/api/loans` | Auth + `manage_loans` | Emanet oluşturur (`item_type`: `"part"`/`"set"`, `item_id`, `recipient_or_location`, `quantity`, `loan_date`, `expected_return_date`). `201` döndürür. |
| `POST` | `/api/loans/<id>/return` | Auth + `manage_loans` | Emaneti `return_date` ile `'Returned'` olarak işaretler. |
| `DELETE` | `/api/loans/<id>` | Auth + `manage_loans` | Emanet kaydını siler. |

### 6.6 Fotoğraflar ve PDF Kılavuzlar (`backend/routes/photos.py`)

| Metot | Yol | Auth / RBAC | Notlar |
|---|---|---|---|
| `GET` | `/api/photos/<id>` | Auth (aktif `brand_logo_photo_id` hariç) | JPEG/PNG/WebP baytlarını `Cache-Control: public, max-age=31536000, immutable` ile sunar. Fatura fotoğrafları `view_prices_invoices` gerektirir. |
| `POST` | `/api/photos` | Auth + `manage_inventory` | Gövde: `data` (base64, çözümlenmiş maks. 512 KB), isteğe bağlı `width`, `height`. `201` döndürür. |
| `DELETE` | `/api/photos/<id>` | Auth + `manage_inventory` | Fotoğrafı siler ve referansları temizler; marka logosu `owner`, fatura fotoğrafı `view_prices_invoices` gerektirir. |
| `GET` | `/api/manuals/<id>` | Auth | PDF kılavuzu satır içi (`Content-Disposition: inline`) sunar. |
| `POST` | `/api/manuals` | Auth + `manage_inventory` | Gövde: `data` (base64 PDF, çözümlenmiş maks. 7 MB), `filename`. `201` döndürür. |
| `DELETE` | `/api/manuals/<id>` | Auth + `manage_inventory` | PDF kılavuzu siler ve `sets.manual_pdf_id` alanını temizler. |

### 6.7 Listeler, Ayarlar, Arayüz Görünümü ve Yasal Belgeler (`backend/routes/lookups_settings.py`)

| Metot | Yol | Auth / RBAC | Notlar |
|---|---|---|---|
| `GET` | `/api/legal/license`, `/api/legal/notices` | Public | `LICENSE` ve `THIRD_PARTY_NOTICES.md` dosyalarını `text/plain` olarak sunar. |
| `GET` | `/api/lookups` | Auth | Yerelleştirilmiş etiketlerle gruplanmış `lookup_options` döndürür. |
| `POST` | `/api/lookups` | Auth + `manage_lookups` | Liste seçeneği oluşturur (`category`, `value`, `labels`/`label_tr`/`label_en`, `Color Shades` için `parent_key`). `201` döndürür. |
| `PUT` | `/api/lookups/<id>` | Auth + `manage_lookups` | Etiketleri / `parent_key` değerini günceller (korunan seçenekleri `400` ile reddeder). |
| `DELETE` | `/api/lookups/<id>` | Auth + `manage_lookups` | Korunmayan liste seçeneğini siler. |
| `GET` | `/api/settings` | Auth | Genel depo/sistem ayarlarını döndürür (gizli anahtarlar maskelenir/çıkarılır). |
| `PUT` | `/api/settings` | Auth + `manage_integrations` (genel anahtarlar Platform Admin gerektirir) | Depo ayarlarını günceller; `default_language` ve `allow_public_registration` Platform Admin gerektirir. |
| `GET` | `/api/branding` | Public | Uygulama adı ve logosu ile diğer görünüm ayarlarını döndürür (`brand_name`, `theme_color`, `logo_url`, sloganlar, feragatnameler). |
| `PUT` | `/api/branding` | Platform Admin | Marka ayarlarını günceller. |
| `POST` | `/api/branding/reset` | Platform Admin | Arayüz görünümünü `DEFAULT_BRANDING` değerine sıfırlar. |
| `GET` | `/api/rss-feeds` | Auth | Yapılandırılmış RSS kaynaklarını listeler. |
| `POST` | `/api/rss-feeds` | Auth + `manage_integrations` | RSS kaynağı ekler (SSRF doğrulamalı). `201` döndürür. |
| `PUT` | `/api/rss-feeds/<id>` | Auth + `manage_integrations` | RSS kaynağını günceller. |
| `DELETE` | `/api/rss-feeds/<id>` | Auth + `manage_integrations` | RSS kaynağını siler. |
| `GET` | `/api/search-providers` | Auth | Harici arama sağlayıcılarını listeler. |
| `POST` | `/api/search-providers` | Auth + `manage_integrations` | Özel arama sağlayıcısı ekler. `201` döndürür. |
| `PUT` | `/api/search-providers/<id>` | Auth + `manage_integrations` | Arama sağlayıcısını günceller. |
| `DELETE` | `/api/search-providers/<id>` | Auth + `manage_integrations` | Arama sağlayıcısını siler. |
| `GET` | `/api/label-templates` | Auth | Etiket yazdırma şablonlarını listeler. |
| `POST` | `/api/label-templates` | Auth + (`print_labels` veya `manage_integrations`) | Özel etiket şablonu oluşturur. `201` döndürür. |
| `PUT` | `/api/label-templates/<id>` | Auth + (`print_labels` veya `manage_integrations`) | Etiket şablonunu günceller. |
| `DELETE` | `/api/label-templates/<id>` | Auth + (`print_labels` veya `manage_integrations`) | Özel etiket şablonunu siler. |
| `POST` | `/api/label-templates/reset` | Auth + (`print_labels` veya `manage_integrations`) | Etiket şablonlarını `DEFAULT_LABEL_TEMPLATES` değerine sıfırlar. |

### 6.8 İçe Aktarma, Dışa Aktarma ve LDraw (`backend/routes/import_export.py`)

| Metot | Yol | Auth / RBAC | Notlar |
|---|---|---|---|
| `GET` | `/api/templates/import.xlsx` | Auth + (`import_data` veya `export_data`) | Yerelleştirilmiş `.xlsx` içe aktarma şablonunu indirir. |
| `GET` | `/api/export/missing_bricklink.xml` | Auth + `export_data` | Açık eksik parçaları BrickLink Wanted XML olarak dışa aktarır (`bricklink_xml_export_enabled` gerektirir). |
| `GET` | `/api/export/parts.csv` | Auth + `export_data` | Parçaları UTF-8 BOM noktalı virgülle ayrılmış CSV olarak dışa aktarır (formül temizlemeli). |
| `GET` | `/api/export/sets.csv` | Auth + `export_data` | Setleri UTF-8 BOM noktalı virgülle ayrılmış CSV olarak dışa aktarır. |
| `GET` | `/api/export/missing.csv` | Auth + `export_data` | Eksik parçaları UTF-8 BOM noktalı virgülle ayrılmış CSV olarak dışa aktarır. |
| `POST` | `/api/import/xlsx` | Auth + `import_data` | Gövde: `data` (base64 `.xlsx`), `replace` (bool, varsayılan `true`). |
| `POST` | `/api/import/external` | Auth + `import_data` | Gövde: `data` (base64, maks. 5 MB), `filename`, `source` (`auto`/`bricklink_xml`/`rebrickable_csv`/`brickset_csv`/`brickfact_csv`), `mode` (`preview`/`commit`), `strategy` (`skip`/`merge`). |
| `POST` | `/api/ldraw/analyze` | Auth | Gövde: `data` (base64 `.ldr`/`.mpd`/`.io`, maks. 5 MB), `filename`, `match_mode` (`exact`/`color_family`/`any_color`). BOM yapılabilirlik raporu + 3B `scene` döndürür. |
| `POST` | `/api/ldraw/add-missing` | Auth + `manage_inventory` | Gövde: `items` (`missing > 0` olanlar), isteğe bağlı `related_set_code` (varsayılan `'UNKNOWN'`), `notes`. `M-NNN` eksik kayıtları oluşturur. `201` döndürür. |
| `POST` | `/api/ldraw/export-tray` | Auth + `export_data` | Gövde: isteğe bağlı `part_codes` (dizi), `title`. Envanter `.ldr` dosyası (`parts_tray.ldr`) indirir. |

### 6.9 Hazır Raporlar (`backend/routes/reports.py`)

Tüm `/api/reports/*` uç noktaları yalnızca `GET` metodunu destekler ve `format=json|csv` parametresini kabul eder (`format=csv` ek olarak `export_data` gerektirir).

| Yol | Auth / RBAC | Sorgu Parametreleri | Notlar |
|---|---|---|---|
| `/api/reports/purchases` | Auth + `view_prices_invoices` (CSV için + `export_data`) | `format`, `date_from`, `date_to`, `brand`, `item_type` (`set`/`part`), `currency` | Satın alma geçmişi ve harcama özeti (`YYYY-MM-DD` tarihleri). |
| `/api/reports/valuation` | Auth + `view_prices_invoices` (CSV için + `export_data`) | `format`, `brand`, `eol_status` (`active`/`retiring_soon`/`retired`/`rumored`/`unknown`) | Set alış maliyeti ile `current_value` karşılaştırması ve kâr/zarar (`set_code`, `set_name`, `brand`, `part_count`, `eol_status`). |
| `/api/reports/inventory` | Auth (CSV için + `export_data`) | `format`, `brand`, `location_id` (pozitif tam sayı veya `"unassigned"`) | Envanter stoku ve depo konumu dağılımı. |
| `/api/reports/loans` | Auth (CSV için + `export_data`) | `format`, `status`, `date_from`, `date_to` | Emanet geçmişi ve aktif/gecikmiş dağılımı. |

### 6.10 Harici Entegrasyonlar ve Döviz Kurları (`backend/routes/integrations.py`)

| Metot | Yol | Auth / RBAC | Sorgu / Gövde Parametreleri | Notlar |
|---|---|---|---|---|
| `POST` | `/api/integrations/brickognize` | Auth + `manage_inventory` | Gövde: `data` (base64 görsel) veya `photo_id` | `brickognize_enabled` gerektirir. Parça tanıma adaylarını döndürür. |
| `POST` | `/api/integrations/webhooks/test` | Auth + `manage_integrations` | — | Yapılandırılmış webhook kanallarına test bildirimi gönderir. |
| `POST` | `/api/integrations/webhooks/check-overdue` | Auth + `manage_integrations` | — | Gecikmiş emanetleri sorgular ve özet bildirimi gönderir. |
| `GET` | `/api/currency/rates` | Auth | `base`, `provider` (`frankfurter`/`tcmb`/`manual`), `refresh` (`1`/`true`/`yes`) | Önbellekteki veya taze çekilmiş döviz kurlarını döndürür. |
| `GET` | `/api/currency/verify-historical` | Auth | `date` (`YYYY-MM-DD`), `currency`, `base`, `recorded_rate`, `provider` | Kayıtlı alış kurunu tarihsel Frankfurter kuruyla karşılaştırır. |
| `GET` | `/api/integrations/lookup` | Auth + `manage_inventory` | `type` (`set`/`part`), `code`, `provider` (`rebrickable`/`brickset`) | Etkinleştirilmiş harici katalog API'sinden set/parça üstverilerini çeker. |
| `GET` | `/api/integrations/rss` | Auth | `refresh` (`1`/`true`) | `rss_news_enabled` doğruysa 15 dakikalık önbellekli RSS/Atom akış öğelerini döndürür. |

---

## 7. Otomatik Test Paketi (`scripts/run_tests.py`)

`scripts/run_tests.py`, `unittest` ve Node.js kontrollerini hem toplam süre zaman aşımını hem de boşta kalma (idle) zaman aşımlarını zorunlu kılan zaman aşımı korumalı test aracı ile sarmalar (varsayılan: `--timeout 180 --idle-timeout 45`).

### Sık Kullanılan Komutlar
```bash
# Tüm Python testlerini çalıştır (varsayılan: --timeout 180 --idle-timeout 45)
python scripts/run_tests.py

# Belirli Python test modüllerini çalıştır
python scripts/run_tests.py tests/test_app.py tests/test_d1_auth_rbac.py

# Frontend JS sözdizimi kontrollerini (node --check) + Node.js birim testlerini çalıştır
python scripts/run_tests.py --js

# Zaman aşımı korumalı test aracı ile isteğe bağlı bir komut çalıştır
python scripts/run_tests.py --timeout 60 --idle-timeout 20 --cmd python scripts/backup_sqlite.py --help
```

### Doğrulanmış Test Envanteri (Toplam 225 Test)

| Dosya | Test Aracı | Test | Kapsam Alanı |
|---|---|---|---|
| `tests/test_app.py` | `unittest` | 40 | Çekirdek CRUD, çıkışlar, takaslar, emanetler, fotoğraflar, kılavuzlar, CSV dışa aktarma, XLSX içe aktarma, SSR |
| `tests/test_c1_portfolio_currency.py` | `unittest` | 29 | Çoklu para birimi kurları, TCMB/Frankfurter, tarihsel doğrulama, portföy kâr/zararı |
| `tests/test_c2_external_importers.py` | `unittest` | 12 | BrickLink XML/BSX, Rebrickable/Brickset/Brickfact CSV, XXE/ZIP-bomb korumaları |
| `tests/test_c3a_ldraw_bom.py` | `unittest` | 11 | `.ldr`/`.mpd`/`.io` BOM ayrıştırma, yapılabilirlik eşleştirme, eksik parça ekleme, envanter .ldr çıktısı |
| `tests/test_c3b_ldraw_3d.py` | `unittest` | 9 | LDraw 3B sahne çıkarımı, alt model dönüşümleri, derinlik ve boyut korumaları |
| `tests/test_c4_storage_locations.py` | `unittest` | 7 | Yapılandırılmış `storage_locations` CRUD, bağlama ve silme yedeği |
| `tests/test_c5_reports.py` | `unittest` | 10 | Hazır `purchases`, `valuation`, `inventory`, `loans` JSON/CSV raporları ve RBAC |
| `tests/test_d1_auth_rbac.py` | `unittest` | 10 | Kimlik doğrulama modları, oturumlar, depolar, RBAC matrisi, fiyat/fatura maskeleme |
| `tests/test_d2_admin_backup.py` | `unittest` | 7 | Sistem yöneticisi özeti/kullanıcılar/depolar, yedekleme/geri yükleme API & CLI |
| `tests/test_d4_docker_health.py` | `unittest` | 22 | `/api/health`, `DATA_DIR` / `DB_PATH`, `.db_config.json`, ilk kurulum DB yeniden adlandırma |
| `tests/test_f1_webhooks.py` | `unittest` | 8 | Webhook gönderimi, gizli anahtar maskeleme, eksik parça ve gecikmiş emanet tetikleyicileri |
| `tests/test_i18n.py` | `unittest` | 22 | Backend `i18n.py`, dil dosyası tutarlılığı (`tr.json` ve `en.json`), SSR dil ön yüklemesi |
| `tests/test_schema_migration_en.py` | `unittest` | 3 | İngilizce SQLite şema varsayılanları ve eski Türkçe sütun/değerlerin kayıpsız şema migrasyonu |
| `tests/test_security_hardening.py` | `unittest` | 24 | CSRF, CSP/başlıklar, çerez bayrakları, hız sınırlama, SSRF, ZIP-bomb/XXE, geri yükleme ve RBAC korumaları |
| `tests/test_i18n_frontend.mjs` | `node --test` | 11 | `public/i18n.js`, `qrcode.js`, `calendar.js`, `barcode.js`, `ldraw_3d.js` |

---

## İlgili Belgeler
- [Brickin Türkçe Ana Sayfa](../../README.tr.md)
- [Kullanım Kılavuzu](KULLANIM_KILAVUZU.md)
- [Kurulum Kılavuzu](KURULUM.md)
- [Yönetim ve Yedekleme Kılavuzu](YONETIM_VE_YEDEKLEME.md)
- [Katkıda Bulunma Rehberi](../../CONTRIBUTING.md)
- [Güvenlik Politikası](../../SECURITY.md)
