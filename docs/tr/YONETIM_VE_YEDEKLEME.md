[English](../ADMIN_AND_BACKUP.md) | **Türkçe**

# Yönetim, RBAC ve Yedekleme Kılavuzu

Bu kılavuz; Brickin'in kimlik doğrulama modlarını, Rol Tabanlı Erişim Kontrolünü (RBAC), çoklu depo sahiplik kurallarını, Yönetim Konsolunu, SQLite yedekleme ve geri yükleme iş akışlarını, sağlık izlemeyi ve veri taşınabilirliğini kapsar.

---

## 1. Çalışma Modları: Tek Kullanıcılı ve Çok Kullanıcılı

Brickin, `app_settings` (`auth_mode`) içinde saklanan iki kimlik doğrulama modunu destekler:

| Mod | `auth_mode` | Davranış |
|---|---|---|
| **Yerel Mod (Tek Kullanıcı)** | `local` | Giriş ekranı veya oturum çerezi gerekmez. Her istek `role = "owner"` ve tüm RBAC özellikleri etkin olacak şekilde çalışır. |
| **Çok Kullanıcılı Mod** | `auth` | `app_session` (`HttpOnly; SameSite=Lax`, 30 gün TTL) ve `app_warehouse` çerezleri üzerinden kimlik doğrulama gerektirir. Parolalar `scrypt` ile özetlenir. Birden fazla kullanıcıyı, çoklu depoyu ve depo bazlı RBAC'yi destekler. |

> **Yerel Mod'dan Çok Kullanıcılı Mod'a Geçiş:** Yerel Mod'da **Ayarlar → Hesap & Profil** bölümünü açın ve **Hesap Oluştur ve Girişi Aktifleştir** seçeneğini kullanın. Mevcut envanter kayıtları otomatik olarak 1 numaralı depoya ve yeni sahip hesabınıza (aynı zamanda Sistem Yöneticisi olur) devredilir.

---

## 2. Roller, İzinler ve RBAC Matrisi

Çok Kullanıcılı Mod'da izinler **depo bazında** tanımlanır. Her depo üç rol içerir (`VALID_WAREHOUSE_ROLES`):

- `owner` (Sahip): Depo, üyeleri ve RBAC görünürlük matrisi üzerinde tam kontrol. 8 izin bayrağının tamamı `owner` için kalıcı olarak `true` değerindedir.
- `editor` (Editör): Operasyonel katılımcı. İzinler depo bazında özelleştirilebilir.
- `viewer` (İzleyici): Varsayılan olarak salt okunur üye. `view_prices_invoices` değeri `false` olduğunda finansal alanlar ve fatura görselleri gizlenir.

### İzin Anahtarları ve Varsayılan Matris

Aşağıdaki tablo 8 `RBAC_FEATURES` anahtarının tamamını ve varsayılan değerlerini (`DEFAULT_VISIBILITY_MATRIX`) gösterir:

| İzin Anahtarı | Açıklama | `owner` | `editor` (varsayılan) | `viewer` (varsayılan) |
|---|---|---|---|---|
| `view_prices_invoices` | Alış/satış fiyatlarını, değerleme metriklerini ve fatura görsellerini görüntüle | `true` | `true` | `false` |
| `manage_inventory` | Parça, set, eksik parça ve fotoğraf oluştur, düzenle ve sil | `true` | `true` | `false` |
| `manage_loans` | Emanet oluştur, iade al ve sil | `true` | `true` | `false` |
| `export_data` | CSV dosyalarını, BrickLink XML ve CSV raporlarını dışa aktar | `true` | `true` | `false` |
| `import_data` | Excel (`.xlsx`) ve dış katalog dosyalarını içe aktar | `true` | `false` | `false` |
| `print_labels` | Etiket Yazdırma Stüdyosunu kullan | `true` | `true` | `false` |
| `manage_lookups` | Liste seçeneklerini ve özel renk tonlarını yönet | `true` | `true` | `false` |
| `manage_integrations` | Entegrasyonları, RSS akışlarını ve etiket şablonlarını yönet | `true` | `false` | `false` |

Depo sahipleri **Ayarlar → Depo & Yetkiler** (`GET/PUT /api/warehouses/<id>/permissions`) altından `editor` ve `viewer` sütunlarını depo bazında özelleştirebilir.

> **Fiyat ve Fatura Maskeleme:** `view_prices_invoices` değeri `false` olduğunda arka uç; satın alma fiyatlarını, döviz kurlarını, para birimlerini, değerleme/kâr metriklerini, satış fiyatlarını ve fatura fotoğrafı referanslarını API yanıtlarından ve özet toplamlarından çıkarır.

---

## 3. Depo Sahipliği ve Üyelik Kuralları

- **Birincil Sahip (`owner_user_id`):** Her deponun `warehouses.owner_user_id` (ve `warehouse_members`) üzerinde kayıtlı bir birincil sahibi vardır. Birincil sahip, üye yönetimi üzerinden alt role düşürülemez veya depodan çıkarılamaz.
- **Sistem Yöneticileri (`is_platform_admin = 1`):** Sistem yöneticileri tüm depolarda etkin `owner` erişimine sahiptir.
- **Depo Oluşturma ve Geçiş Yapma:** Oturum açmış kullanıcılar yeni depolar oluşturabilir (`POST /api/warehouses`) ve aktif depolarını değiştirebilir (`POST /api/warehouses/<id>/switch`).
- **Üye Yönetimi:** Depo sahipleri mevcut kullanıcıları ekleyebilir veya satır içi yeni kullanıcı hesabı oluşturabilir (`POST /api/warehouses/<id>/members`), üye rollerini değiştirebilir (`PUT /api/warehouses/<id>/members/<user_id>`) veya üyeleri çıkarabilir (`DELETE /api/warehouses/<id>/members/<user_id>`).
- **Depo Silme:** Yalnızca bir `owner` (veya sistem yöneticisi) bir depoyu silebilir (`DELETE /api/warehouses/<id>`). Bir depoyu silmek; o depoya bağlı parçaları, setleri, eksik parçaları, emanetleri, çıkış kayıtlarını, liste değerlerini, depo ayarlarını, kılavuzları ve fotoğrafları (uygulama logosu olarak kullanılan fotoğraflar hariç) kalıcı olarak siler. **Kalan son depo silinemez** ve yönetici olmayan bir sahip erişebildiği tek depoyu silemez.

---

## 4. Yönetim Konsolu Özeti

Sistem yöneticileri (ve Yerel Mod kullanıcıları) tüm örneği yönetmek için **Ayarlar → Yönetim & Yedek** ekranını açabilir.

| Yetenek | Uç Nokta(lar) | Ayrıntılar |
|---|---|---|
| **Sistem Özeti** | `GET /api/admin/overview` | Toplam/aktif/yönetici kullanıcı sayısını, depo sayısını, parça/set/eksik sayılarını, fotoğraf/kılavuz sayılarını, SQLite veritabanı boyutunu (`db_size_bytes`), `auth_mode`, `allow_public_registration` ve `default_language` değerlerini gösterir. |
| **Erişim & Marka Ayarları** | Settings API | **Genel Kullanıcı Kaydına İzin Ver** (giriş ekranında kendi kendine kayıt) seçeneğini açıp kapatın ve **Marka & Görünüm** ayarlarına geçin. |
| **Kullanıcı Yönetimi** | `GET/POST /api/admin/users`, `PUT/DELETE /api/admin/users/<id>` | Kullanıcı oluşturun (isteğe bağlı olarak sistem yöneticisi yetkisi vererek veya kişisel depo oluşturarak), görünen ad/e-posta düzenleyin, parola sıfırlayın, hesapları aktifleştirin/pasife alın, yönetici rolü verin/geri alın ve kullanıcıları silin. Bir kullanıcıyı silmek, sahip olduğu depoları işlemi yapan yöneticiye devreder. Güvenlik korumaları kendinizi veya son aktif sistem yöneticisini pasife almanızı, yetkisini düşürmenizi ya da silmenizi engeller. |
| **Depo Yönetimi** | `GET /api/admin/warehouses`, `PUT/DELETE /api/admin/warehouses/<id>` | Tüm depoları sahip ve kayıt sayılarıyla inceleyin, depo sahipliğini başka bir aktif kullanıcıya devredin veya kullanılmayan depoları silin (son depo korunur). |
| **SQLite Yedekleme ve Geri Yükleme** | `GET /api/admin/backup`, `POST /api/admin/restore` | Canlı bir SQLite anlık görüntüsü indirin veya bir `.db` yedeğinden geri yükleyin (yalnızca masaüstü görünümü). |

---

## 5. Web Arayüzü SQLite Yedekleme ve Geri Yükleme

**Ayarlar → Yönetim & Yedek → SQLite Yedekleme** bölümünde:

> **Yalnızca Masaüstü Kullanımı:** Veritabanı (`.db`) indirme ve geri yükleme denetimleri **yalnızca masaüstü ekran boyutlarında** kullanılabilir. Mobil ekranlarda arayüz, bir masaüstü tarayıcı (veya CLI aracını) kullanmanızı belirten bir uyarı gösterir.

- **Yedeği İndir (`.db`):** Sunucuyu durdurmadan tutarlı bir anlık görüntü üretmek için SQLite'ın çevrimiçi `sqlite3.Connection.backup()` API'sini (15 saniye zaman aşımı ile) kullanan `GET /api/admin/backup` uç noktasını çağırır. Dosya `Cache-Control: no-store` başlığıyla `<brand-slug>-backup-YYYYMMDD-HHMMSS.db` adıyla indirilir.
- **Yedekten Geri Yükle:** Base64 kodlu `.db`, `.sqlite` veya `.sqlite3` dosyasıyla (Web arayüzü üzerinden ham en fazla `7 MB`) `POST /api/admin/restore` uç noktasını çağırır. Canlı veritabanının üzerine yazmadan önce arka uç:
  1. SQLite dosya başlığını (`SQLite format 3\0`) doğrular.
  2. `PRAGMA integrity_check` çalıştırır.
  3. Gerekli temel tabloların (`warehouses`, `parts`, `sets`, `app_settings`) var olduğunu onaylar.
  4. Hazırlanan kopya üzerinde `init_db()` şema migrasyonlarını çalıştırır, `sqlite3.Connection.backup()` ile canlı veritabanını atomik olarak değiştirir ve WAL'ı kontrol noktalar (`PRAGMA wal_checkpoint(TRUNCATE)`).

---

## 6. CLI Yedekleme ve Geri Yükleme (`scripts/backup_sqlite.py`)

Otomatik yedeklemeler, büyük veritabanları (`7 MB` üzeri) veya yalnızca komut satırı bulunan (headless) sunucular için harici bağımlılığı olmayan `scripts/backup_sqlite.py` CLI betiğini kullanın. Aynı WAL güvenli çevrimiçi `sqlite3.Connection.backup()` mekanizmasını kullanır ve etkin veritabanı yolunu `DB_PATH`, `DATA_DIR/.db_config.json` veya varsayılan yol üzerinden otomatik olarak çözümler.

### Rotasyonlu Yedekleme

`./backups` içinde zaman damgalı `backup-YYYYMMDD-HHMMSS.db` dosyaları oluşturun ve yalnızca en yeni 7 yedeği saklayın:

```bash
python scripts/backup_sqlite.py backup --dir ./backups --keep 7
```

Gerekirse açık bir veritabanı yolu belirtin:

```bash
python scripts/backup_sqlite.py backup --dir ./backups --keep 7 --db /path/to/inventory.db
```

### Belirli Bir Dosyaya Yedekleme

```bash
python scripts/backup_sqlite.py backup --output ./backup.db
python scripts/backup_sqlite.py backup --output ./backup.db --db /path/to/inventory.db
```

### Yedek Dosyasından Geri Yükleme

Geri yükleme hedef veritabanının üzerine yazar; bu nedenle etkileşimsiz onay için `--yes` gereklidir:

```bash
python scripts/backup_sqlite.py restore ./backups/backup-20260101-020000.db --yes
python scripts/backup_sqlite.py restore ./backup.db --db /path/to/inventory.db --yes
```

### Docker Compose Yedeklemesi

`/data` dizinini yedeklemek için CLI betiğini çalışan `app` konteyneri içinde çalıştırın:

```bash
docker compose exec app python scripts/backup_sqlite.py backup --dir /data/backups --keep 7
```

### Otomatik Zamanlama

#### Linux / macOS (`cron`)

UTC 03:00'te günlük yedekleme çalıştırın ve 7 günlük anlık görüntüyü saklayın:

```cron
0 3 * * * cd /opt/brickin && /usr/bin/python3 scripts/backup_sqlite.py backup --dir /var/backups/brickin --keep 7 >> /var/log/brickin-backup.log 2>&1
```

Docker Compose için:

```cron
0 3 * * * cd /opt/brickin && docker compose exec -T app python scripts/backup_sqlite.py backup --dir /data/backups --keep 7 >> /var/log/brickin-backup.log 2>&1
```

#### Windows (Görev Zamanlayıcı)

PowerShell üzerinden günlük zamanlanmış bir görev oluşturun (`03:00` saatinde çalışır):

```powershell
$action = New-ScheduledTaskAction -Execute "python.exe" -Argument "scripts\backup_sqlite.py backup --dir C:\brickin-backups --keep 7" -WorkingDirectory "C:\path\to\brickin"
$trigger = New-ScheduledTaskTrigger -Daily -At 3am
Register-ScheduledTask -TaskName "BrickinSQLiteBackup" -Action $action -Trigger $trigger -Description "Daily WAL-safe SQLite backup for Brickin"
```

---

## 7. Sağlık İzleme (`GET /api/health`)

Brickin, hem `GET` hem de `HEAD` isteklerini destekleyen kimlik doğrulamasız bir sağlık uç noktası sunar:

- **Sağlıklı (`200 OK`):** SQLite üzerinde `SELECT 1` sorgusunu çalıştırır ve `Cache-Control: no-store` başlığıyla şu yanıtı döndürür:
  ```json
  {"status": "ok", "database": "ok"}
  ```
- **Sağlıksız (`503 Service Unavailable`):** `sqlite3.Error` veya `OSError` durumunda şu yanıtı döndürür:
  ```json
  {"status": "error", "database": "error"}
  ```

Bu uç nokta hem `Dockerfile` hem de `docker-compose.yml` sağlık kontrolleri tarafından kullanılır ve Uptime Kuma, Prometheus blackbox exporter veya ters proxy sağlık yoklamaları için uygundur.

---

## 8. Bakım ve Veri Taşınabilirliği

Tüm depoları, kullanıcıları, ayarları, fotoğrafları, kılavuzları ve geçmişi koruyan tam SQLite `.db` anlık görüntülerine ek olarak Brickin, aktif depoya göre filtrelenmiş taşınabilir dışa aktarma dosyaları sunar:

- **CSV Dışa Aktarma Dosyaları** (`export_data` izni gerektirir):
  - `GET /api/export/parts.csv`
  - `GET /api/export/sets.csv`
  - `GET /api/export/missing.csv`
- **BrickLink Wanted List XML** (`export_data` ve `bricklink_xml_export_enabled` gerektirir):
  - `GET /api/export/missing_bricklink.xml`
- **JSON veya CSV Formatında Hazır Raporlar** (`format=json` veya `format=csv`; CSV için `export_data` izni gerekir):
  - `GET /api/reports/purchases?format=json|csv`
  - `GET /api/reports/valuation?format=json|csv`
  - `GET /api/reports/inventory?format=json|csv`
  - `GET /api/reports/loans?format=json|csv`
- **Excel İçe Aktarma Şablonu** (`import_data` veya `export_data` izni gerektirir):
  - `GET /api/templates/import.xlsx`
