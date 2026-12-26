[English](../USER_GUIDE.md) | **Türkçe**

# Brickin Kullanım Kılavuzu

**Brickin**; parça, set, eksik parça, edinme kaynağı, emanet, değerleme ve yapılabilirlik takibi için kendi sunucunuzda barındırabileceğiniz (self-hosted), çok markalı bir yapı bloğu envanter platformudur. Varsayılan arayüz görünümü **Ayarlar → Marka & Görünüm** bölümünden tamamen özelleştirilebilir.

---

## 1. Gezinme ve Ana Görünümler

Brickin, herhangi bir görünümü doğrudan yer imlerinize ekleyebilmeniz veya paylaşabilmeniz için URL hash yönlendirmeli tek sayfa sekme düzeni kullanır:

| Gezinme Öğesi | Hash | Amaç |
|---|---|---|
| **Özet** | `#summary` | KPI panosu, çoklu para birimli portföy özeti, marka dağılımı, Kullanım Rehberi ve Topluluk Haberleri (RSS). |
| **Parçalar** | `#parts` | Serbest, sete bağlı ve seti belirsiz parça envanteri; fotoğraflar, kaynak/kur bilgileri ve toplu etiket yazdırma. |
| **Setler** | `#sets` | Kayıtlı setler, tamlık durumu, EoL yaşam döngüsü, PDF kılavuzlar, set karşılaştırma ve bağlı parça dağılımı. |
| **Eksikler** | `#missing` | Eksik parça takibi, uyumlu yedek muadil önerileri ve BrickLink Wanted List XML dışa aktarımı. |
| **Takip** | `#tracking` | Üç alt sekme: **Emanetler** (`#tracking/loans`), **Takvim** (`#tracking/calendar`) ve **Çıkış / Arşiv Geçmişi** (`#tracking/removals`). |
| **Raporlar** | `#reports` | Dört hazır rapor: **Satın Alımlar**, **Set Değerlemesi**, **Envanter** ve **Emanet ve Çıkışlar**. |
| **LDraw / Studio** | `#ldraw` | Etkileşimli 3B önizleme ve envanter `.ldr` çıktısı destekli tam sayfa `.ldr`, `.mpd` ve Studio `.io` BOM analiz aracı. |
| **Ayarlar** | `#settings` | Tam sayfa Ayarlar Konsolu (üst çubuktaki **Ayarlar** butonuyla açılır). |

### Üst Çubuk Kontrolleri
- **Marka Logosu / Başlık:** **Özet** (`#summary`) sekmesine dönmek için tıklayın.
- **Dil Seçici (`TR` / `EN`):** Aktif oturum dilini anında değiştirir.
- **Uygulamayı Kur:** Tarayıcınız PWA kurulumunu desteklediğinde görünür.
- **Aktif Depo Seçimi:** Üyesi olduğunuz depolar arasında geçiş yapın (birden fazla depo olduğunda veya Çok Kullanıcılı modda görünür).
- **Hesap Butonu & Çıkış:** Çok Kullanıcılı modda **Hesap & Profil** bölümüne gitmek veya oturumu kapatmak için gösterilir.
- **Ayarlar:** Tam sayfa Ayarlar Konsolunu (`#settings`) açar.

---

## 2. Özet (`#summary`)

**Özet** sekmesi aktif deponuzun etkileşimli bir genel görünümünü sunar:

- **KPI Kartları:** **Kayıtlı Parça Satırı**, **Toplam Mevcut Parça** (emanette ürün varsa *elde · emanette* ayrımını gösterir), **Toplam Kayıtlı Set**, **Tam Set Sayısı**, **Eksik Parçalı Set**, **Seti Bilinmeyen Parça Satırı**, **Seti Bilinmeyen Parça Adedi**, **Açık Eksik Parça** ve **Emanetteki Kayıtlar** (gecikmiş emanetleri vurgular) sayılarını gösterir. Herhangi bir KPI kartına tıkladığınızda ilgili sekmeye uygun filtre uygulanmış şekilde doğrudan geçebilirsiniz.
- **Portföy Özeti** *(`Fiyat, Satış & Fatura Görsellerini Gör` yetkisine sahip roller için görünür)*:
  - **Toplam Maliyet**, **Güncel Değer**, **Kâr / Zarar**, **Ort. Parça Başı**, **Parça Maliyeti** ve **Yaşam Döngüsü (EoL)** dağılım etiketlerini gösterir.
  - **Çift Değerli Kur İpucu:** Ürünler kayıtlı bir alış kuruyla yabancı para biriminde satın alındığında Brickin, **Toplam Maliyet** ve **Kâr / Zarar** için hem güncel kurdaki değeri hem de alt satırda **Kayıtlı kur** (`Kayıtlı kur: ...`) bilgisini gösterir.
  - Yapılandırılmış sağlayıcınızdan en güncel kurları çekmek için **Kurları Yenile** butonuna tıklayın.
- **Markaya Göre Özet & Markaya Göre Parça Adedi:** Markaya göre gruplanmış dinamik tablo ve grafik görünümü.
- **Kullanım Rehberi & Topluluk Haberleri (RSS):** Sayfanın alt kısmındaki açılır/kapanır akordeonlar. **Ayarlar → Entegrasyonlar** bölümünden RSS etkinleştirildiğinde **Topluluk Haberleri (RSS)** üzerinden başlıklarda arama yapabilir, kaynağa göre filtreleyebilir, **Yenile** veya **Kaynakları Yönet** butonlarına tıklayabilirsiniz.

---

## 3. Parçalar (`#parts`)

**Parçalar** sekmesinde tekil yapı bloğu kayıtlarını yönetin.

### Parça Ekleme ve Düzenleme (`+ Yeni Parça` / `Düzenle`)
- **Set Bağlantısı:** Üç moddan birini seçin:
  - **Sete Ait:** Parçayı **Bağlı Set** altında kayıtlı bir sete bağlar. Parçanın markası bağlı setin markasından farklıysa Brickin marka uyumsuzluğu uyarısı gösterir ve kaydetmeden önce onay ister.
  - **Serbest / Tekil Parça:** Bağımsız yedek veya tekil parçalar.
  - **Bilinmiyor (Seti Belirsiz):** Hangi sete ait olduğu henüz belirlenmemiş parçalar.
- **Kimlik ve Sınıflandırma:** **Kayıt ID** (boş bırakılırsa otomatik üretilir), **Marka**, **Parça Kodu**, **Parça Adı / Açıklama**, **Barkod (EAN-13 / SKU)** (benzersiz yerel EAN-13 üretmek için **Barkod Oluştur**), **Renk Ailesi** & **Renk Detayı / Ton**, **Uyumluluk Sistemi**, **Kategori**, **Mevcut Adet**, **Hedef Adet**, **Saklama Yeri** ve **Kondisyon** alanlarını doldurun.
- **Katalogdan Otomatik Doldur:** **Ayarlar → Entegrasyonlar** altında Rebrickable veya Brickset etkinse, **Parça Kodu** yanındaki **Katalogdan Doldur** butonuna tıklayarak üstverileri otomatik doldurun.
- **Fotoğraflar & Yapay Zeka Tanıma:** **Parça Fotoğrafı (Opsiyonel)** yükleyin (istemci tarafında WebP veya JPEG olarak sıkıştırılır). **Brickognize Yapay Zeka Parça Tanıma** etkinse **Fotoğraftan Tanı** butonuna tıklayarak parça kodu ve adını tespit edin ve adaylardan birinde **Uygula** butonuna basın.
- **Kaynak / Edinme Bilgisi & Kur Detayları:** İsteğe bağlı olarak **Kaynak Türü** (`Satın Alma`, `Hediye`, `Bulundu`, `Takas`), **Edinme Tarihi**, satıcı/kişi, **Satın Alma Fiyatı**, **Para Birimi**, **Alış Kuru** (para birimi **Baz Para Birimi**'nizden farklı olduğunda), **Tarihsel Kurla Doğrula**, **Kaynak Notu** ve **Fatura / Fiş Görseli (Opsiyonel)** kaydedin.

### Filtreleme, Toplu İşlemler ve `Araçlar ▾`
- Arama kutusuna (`Parça kodu, barkod, adı, renk veya konum ara... (/)`) odaklanmak için giriş alanları dışında herhangi bir yerde `/` tuşuna basın.
- **Tüm Markalar**, **Tüm Renk Aileleri**, **Tüm Kategoriler** ve **Tüm Set Bağlantıları** filtrelerini kullanın.
- Parçaları seçmek için satır onay kutularını kullanın; **Etiket Yazdır** (**Etiket Yazdırma Stüdyosu** içinde) veya **CSV İndir** (`/api/export/parts.csv`) için **Araçlar ▾** menüsünü açın. Seçimi kaldırmak için **Seçimi Temizle**'ye tıklayın.
- Geçici emanet kaydı oluşturmak veya adet çıkarmak/arşivlemek (onay kelimesi `SİL` ile kalıcı silme dahil) için satırdaki **Çıkar / Emanet** butonuna tıklayın.

---

## 4. Setler (`#sets`)

**Setler** sekmesinde tam veya eksik yapı bloğu setlerini takip edin.

- **Set Ekleme ve Düzenleme (`+ Yeni Set` / `Düzenle`):** **Set Kodu**, **Marka**, **Barkod (EAN-13)**, **Set Adı**, **Tema / Seri**, **Yıl**, **Katalog Parça Sayısı**, **Tamlık Durumu** (`Tam`, `Eksik Parçalı`, `Kurulu`, `Dağıtılmış / Parçalar Karışık`), **Kutu / Kitapçık** durumu, **Uyumluluk Sistemi**, **Saklama Yeri**, **Güncel Değer**, **Yaşam Döngüsü (EoL)** (`Aktif`, `Yakında Kalkacak`, `Emekli (EoL)`, `Söylenti`, `Bilinmiyor`) ve **Kaynak / Edinme Bilgisi** alanlarını kaydedin.
- **Dijital Yapım Kılavuzu:** **Dijital Yapım Kılavuzu (Opsiyonel)** altında bir PDF kılavuz (en fazla 7 MB) yükleyin veya **Harici Kılavuz URL'si** girin.
- **Set Detayı (`Detay`):** Tüm set üstverilerini görüntüleyin, PDF veya harici kılavuzu açın, **Bağlı Parçalar** ve **İlgili Eksik Parçalar** dağılımlarını inceleyin ve (etkinse) **Dış Ekosistem Linkleri**'ne erişin.
- **Set Karşılaştırma (`Karşılaştır`):** Satır onay kutularıyla **2 ile 4** set seçin ve fotoğraflar, marka, tema, parça sayıları, tamlık, EoL durumu, alış fiyatı, güncel değer, kâr/zarar ve parça başı maliyeti yan yana görmek için **Karşılaştır** butonuna tıklayın.
- **`Araçlar ▾` Menüsü:** Seçili setler için **Etiket Yazdır** veya **CSV İndir** (`/api/export/sets.csv`).

---

## 5. Eksikler (`#missing`)

**Eksikler** sekmesinde setler veya genel yapımlar için eksik parçaları takip edin.

- **Eksik Parça Ekleme (`+ Yeni Eksik Parça`):** Bir **İlgili Set**'e (veya `UNKNOWN` / `BİLİNMİYOR — Seti Belirsiz / Genel`) bağlayın, **Marka**, **Parça Kodu**, **Parça Adı / Açıklama**, **Renk Ailesi** & **Renk Detayı / Ton**, **Eksik Adet**, **Temin Durumu** (`Eksik / Aranıyor`, `Sipariş Verildi`, `Bulundu / Tamamlandı`, `Yedek ile İdare Edildi`), **Öncelik** (`Yüksek`, `Orta`, `Düşük`) ve **Notlar** bilgilerini girin. Pencere içinde Brickognize fotoğraf tanıma özelliği de kullanılabilir.
- **Uyumlu Muadiller:** Envanterinizde eşleşen yedek parçalar bulunduğunda (**Marka Dışı Uyumlu** eşleşmeler dahil) **Muadil Öneri (N)** butonu görünür. Stoktaki uyumlu parçaları incelemek ve isteğe bağlı olarak **Yedek ile İdare Edildi İşaretle** butonuna basmak için tıklayın.
- **Hızlı İşlemler:** Bir eksik parçayı bugünün tarihiyle `Bulundu / Tamamlandı` olarak işaretlemek için **Bulundu**'ya, ayrıca **Düzenle** veya **Sil** butonlarına tıklayın.
- **BrickLink Wanted List XML:** **Araçlar ▾** menüsünü açın ve **BrickLink XML İndir** (`/api/export/missing_bricklink.xml`, **Ayarlar → Entegrasyonlar** üzerinden etkinleştirilir) veya **CSV İndir** (`/api/export/missing.csv`) seçeneğine tıklayın.

---

## 6. Takip (`#tracking`)

**Takip** sekmesi geçici hareketleri ve kalıcı çıkışları üç alt sekmede düzenler:

1. **Emanetler (`#tracking/loans`):**
   - Parça ve setler için aktif ve iade edilmiş emanetleri; **Emanet Türü** (`Kişiye Emanet` veya `Geçici Konum`), **Adet**, **Veriliş Tarihi**, **Beklenen İade Tarihi**, **İade Tarihi** ve durum rozetleriyle (**Emanette**, **Gecikmiş**, **İade Edildi**) listeler.
   - Öğeleri kullanılabilir stoka döndürmek için **İade Al**, emanet kaydını kaldırmak için **Sil** veya beklenen iade tarihi girilmiş emanetler için RFC 5545 takvim hatırlatıcısı (1 gün öncesi uyarılı) indirmek üzere **.ics Takvim** butonuna tıklayın.
2. **Takvim (`#tracking/calendar`):**
   - Pazartesi ile başlayan aylık takvim ızgarasını **Gecikmiş**, **Beklenen İade** ve **İade Edildi** renk kodlarıyla gösterir; yanında hızlı **Detay**, **İade Al** ve `.ics` indirme butonları içeren **Yaklaşan & Geciken İadeler** ajandası yer alır.
3. **Çıkış / Arşiv Geçmişi (`#tracking/removals`):**
   - Aktif envanterden çıkarılan kayıtları tutar (`Kırıldı / Çöpe Atıldı`, `Hediye Edildi`, `Kayıp / Bulunamıyor`, `Satıldı`, `Takas Edildi`).
   - **Takas Edildi** çıkışları için Brickin, gelen envanter kayıtlarıyla **Takas Karşılığı (X Gitti ↔ Y Geldi)** bağlantılarını destekler.
   - Arşivlenmiş bir çıkış kaydını aktif stoka döndürmek için **Envantere Geri Al** butonuna tıklayın.

---

## 7. Raporlar (`#reports`)

**Raporlar** sekmesi **Yenile**, **CSV İndir** ve **Yazdır** işlemlerine sahip dört hazır, filtrelenebilir rapor sunar:

1. **Satın Alımlar (`#reports/purchases`):** *(`Fiyat, Satış & Fatura Görsellerini Gör` yetkisi gerektirir)* **Başlangıç Tarihi**, **Bitiş Tarihi**, **Marka**, **Öğe Türü** (`Set` / `Parça`) ve **Para Birimi** ile filtreleyin. **Para Birimine Göre Özet**, **Markaya Göre Özet** ve **Kayıt Baz Tutar** ile **Güncel Baz Tutar** toplamlarını karşılaştıran ayrıntılı **Satın Alım Listesi**'ni gösterir.
2. **Set Değerlemesi (`#reports/valuation`):** *(`Fiyat, Satış & Fatura Görsellerini Gör` yetkisi gerektirir)* **Marka** ve **EOL Durumu** ile filtreleyin. **EOL Durumuna Göre Dağılım** ve **Alış (Baz)**, **Güncel Değer (Baz)**, **Kâr / Zarar**, **Kâr / Zarar %** ve **Parça Maliyeti** sütunlarıyla **Set Değerleme Listesi**'ni gösterir.
3. **Envanter (`#reports/inventory`):** **Marka** ve **Konum** (`Atanmamış` dahil) ile filtreleyin. **Konuma Göre Envanter** ve **Eksik Parçalı Setler**'i gösterir.
4. **Emanet ve Çıkışlar (`#reports/loans`):** **Durum** (`Aktif`, `Gecikmiş`, `İade Edildi`), **Başlangıç Tarihi** ve **Bitiş Tarihi** ile filtreleyin. **Emanet Listesi** ve **Çıkış Listesi**'ni (takas göstergeleri dahil) gösterir.

---

## 8. LDraw / Studio (`#ldraw`)

Tam sayfa **LDraw / Studio** çalışma alanında (`#ldraw`) dijital modellerin aktif depo envanterinize göre yapılabilirliğini analiz edin:

1. **Yükleme ve Ayarlar:** Bir `.ldr`, `.mpd` veya Studio `.io` dosyası (en fazla 5 MB) seçin, **Renk Eşleştirme Modu** (**Tam Renk**, **Renk Ailesi** veya **Herhangi Bir Renk**) seçin ve **Analiz Et**'e tıklayın.
2. **2 Sütunlu Çalışma Alanı:**
   - **Sol Sütun — 3B Önizleme:** Etkileşimli çevrimdışı-öncelikli WebGL 1.0 işleyici (otomatik 2D `<canvas>` yedeklemeli). Döndürmek için sürükleyin, yakınlaştırmak için kaydırın, `+` / `-` / **Sıfırla** kullanın, **Orijinal** ve **Stok** bulunabilirlik renkleri arasında geçiş yapın ve yapım katmanlarını adım adım incelemek için **Katman** kaydırıcısını kullanın.
   - **Sağ Sütun — BOM & Yapılabilirlik:** **Yapılabilirlik** yüzde çubuğunu, **Gereken** / **Mevcut** / **Eksik** KPI'larını, **Uyarılar**'ı, **Sadece eksikleri göster** filtresini ve parça bazlı BOM tablosunu gösterir.
3. **İşlemler:**
   - Tüm eksik BOM parçalarını **Eksikler** sekmesine toplu eklemek için **Eksikleri Listeye Ekle**'ye tıklayın.
   - Envanter parçalarınızdan bir envanter `.ldr` dosyası indirmek için **Envanteri .ldr Olarak İndir** butonuna tıklayın.

---

## 9. Çoklu Depo ve Depo Konumları

**Ayarlar → Depo & Yetkiler** (`#settings/warehouse`) altında birden fazla izole envanteri ve depo konumunu yönetin:

- **Depolarım:** Üyesi olduğunuz tüm depoları görüntüleyin, aktif depoya **Geçiş Yap**'ın veya **Yeni Depo Oluştur**'un (ad + isteğe bağlı açıklama). Depo sahipleri (birden fazla depo kaldığı sürece) bir depoyu yeniden adlandırabilir veya silebilir.
- **Depo Konumları Akordeonu:** Aktif depo satırının içinde **Depo Konumları** akordeonunu açarak düz raf, kutu veya bölme kodları ekleyin (örn. `RAF-A1` — `Kırmızı Parçalar`). Bir parça veya sette kayıtlı bir konum seçildiğinde **Saklama Yeri** metni otomatik eşitlenir; bir konum adı/kodu güncellendiğinde tüm bağlı kayıtlar eşitlenir.
- **Depo Üyeleri & RBAC (Çok Kullanıcılı Mod):** Depo sahipleri mevcut kullanıcıları ekleyebilir veya **Sahip (Owner)**, **Editör (Editor)** ya da **İzleyici (Viewer)** rolleriyle satır içi hesap oluşturabilir ve 8 yetki üzerinden **Rol × Özellik Görünürlük Matrisi**'ni yapılandırabilir (`Fiyat, Satış & Fatura Görsellerini Gör`, `Parça / Set / Eksik Ekle, Düzenle & Çıkar`, `Emanet Ver, İade Al & Sil`, `CSV & BrickLink XML Dışa Aktar`, `Excel (.xlsx) İçe Aktar`, `Etiket Yazdırma Stüdyosu`, `Listeler & Özel Renk Tonlarını Yönet`, `Entegrasyonlar, RSS & Etiket Şablonlarını Yönet`).

---

## 10. Etiket ve Barkod/QR Stüdyosu

Harici bir servise ihtiyaç duymadan yerel SVG grafiklerle özel kutu, çekmece ve kayıt etiketleri yazdırın.

- **Etiket Yazdırma Stüdyosu:** **Parçalar** veya **Setler** sekmesinde satırları seçip **Araçlar ▾ → Etiket Yazdır**'a tıklayın. **Kayıt Etiketi** veya **Kutu / Çekmece Etiketi** seçin, bir **Etiket Şablonu** belirleyin, **Kopya** ve **Başlangıç Boşluğu** (kısmen kullanılmış A4 sayfalar için) değerlerini ayarlayın, **Görünür Alanlar**'ı açıp kapatın, yer tutucularla (`{code}`, `{id}`, `{storage}`, `{brand}`, `{qty}`, `{name}`) **Özel Metin İçeriği**'ni özelleştirin ve **Yazdır**'a tıklayın.
- **Desteklenen Barkod Türleri:**
  - **QR Kod (2D):** Hibrit arama belirteçlerini kodlar (`part:...`, `set:...`, `box:...`).
  - **Code 128 (USB Alfanümerik):** USB okuyucular için ideal kompakt 1D barkod.
  - **Code 39 (Endüstriyel):** Standart alfanümerik 1D barkod.
  - **EAN-13 (13 Haneli):** 13 haneli perakende/yerel barkod. Seçili kayıtlarda geçerli EAN-13 yoksa doğrudan stüdyodan **Eksik Barkodları Oluştur**'u kullanın.
  - **Barkod Yok:** Yalnızca metin/fotoğraf içeren etiketler.
- **Şablon Yönetimi:** **Ayarlar → Etiket Şablonları** altında A4/US Letter sayfaları (örn. Tanex TW-2024 3×8) veya termal rulolar (`62×29 mm`, `100×50 mm`) yapılandırın.
- **USB Barkod Okuyucu Desteği:** Brickin, hiçbir giriş alanı odaklı değilken `Enter` ile biten hızlı klavye-emülasyonlu okuyucu girdilerini dinler; eşleşen parça/set detayını otomatik açar veya eşleşen kutuyu filtreler.

---

## 11. Excel ve Dış Platformlardan İçe Aktarma (`#settings/data`)

**Ayarlar → Veri & İçe Aktar** bölümünde toplu verileri yönetin:

- **Excel (`.xlsx`) Şablonu ve İçe Aktarma:**
  1. **Setler**, **Parça Envanteri** ve **Eksik Parçalar** sayfalarını içeren sade ve formülsüz bir çalışma kitabı almak için **Örnek Excel Şablonu İndir (.xlsx)** butonuna tıklayın.
  2. **İçe Aktarma Modu**'nu seçin: **Mevcut envanterle birleştir (Önerilen)** veya **Mevcut tüm verilerin üzerine yaz** (uyarıyı onaylamayı ve `SIFIRLA` yazmayı gerektirir).
  3. `.xlsx` dosyanızı seçin ve **Yükle ve İçe Aktar**'a tıklayın.
- **Diğer Platformlardan İçe Aktar (Tek Yönlü Yerel İçe Aktarım):**
  - **Otomatik Algıla**, **BrickLink XML (.xml / .bsx)**, **Rebrickable CSV (Set / Parça)**, **Brickset CSV** ve **Brickfact CSV** formatlarını destekler (en fazla 5 MB, yerel olarak işlenir).
  - **Mevcut Kayıt Stratejisi**'ni (**Mevcut olanları atla** veya **Birleştir**) seçin, dosyanızı belirleyin, sayıları ve örnek kayıtları incelemek için **Önizle**'ye ve ardından **Şimdi İçe Aktar**'a tıklayın.

---

## 12. Tam Sayfa Ayarlar Konsolu (`#settings`)

Ayarlar Konsolu sol kenar çubuğunda (rolünüze ve yetkilerinize göre filtrelenen) 11 bölüm halinde düzenlenmiştir:

- **Hesap & Profil (`#settings/account`):** Görünen ad, e-posta ve parolayı güncelleyin (veya Yerel Moddan Çok Kullanıcılı Moda geçin).
- **Depo & Yetkiler (`#settings/warehouse`):** Depoları, **Depo Konumları** akordeonunu, üyeleri ve RBAC matrisini yönetin.
- **Genel (`#settings/general`):** **Varsayılan / Ana Dil**, **Baz Para Birimi**, **Aktif Para Birimleri (ISO 4217)**, **Kur Sağlayıcısı** (**Frankfurter / ECB**, **TCMB (Türkiye Cumhuriyet Merkez Bankası)** veya **Manuel (Sabit Kur)**) ve (Çok Kullanıcılı modda) **Genel Kullanıcı Kaydı** ayarlarını belirleyin.
- **Listeler (`#settings/lists`, ayrıca `#lists`):** Açılır liste referans değerlerini (`Markalar`, `Kategoriler`, `Set Bağlantısı`, `Kondisyon`, `Set Tamlık Durumu`, `Kutu / Kitapçık`, `Temin Durumu`, `Öncelik`, `Kaynak Türü`, `Çıkış Nedeni`, `Emanet Türü`, `Uyumluluk Sistemi`) ve **Renk Tonları (Renk Ailesine Bağlı)** bölümünü kategori açılır menüsü ve canlı arama filtresiyle yönetin. Sistem varsayılanları kilitlidir (`Sistem`); özel değerler çoklu dil etiketlerini destekler.
- **Marka & Görünüm (`#settings/branding`):** *(Sistem Yöneticisi)* **Marka / Platform Adı**, çok dilli **Slogan / Alt Başlık** ve **Marka Feragatnamesi**, **Tema Ana Rengi**, **Özel Marka Logosu / İkonu** ile alt bilgi (footer) metni ve iletişim bağlantılarını özelleştirin.
- **Yönetim & Yedek (`#settings/admin`):** *(Sistem Yöneticisi)* Sistem özeti KPI'larını görüntüleyin, kullanıcıları ve depoları yönetin, **Genel Kullanıcı Kaydına İzin Ver** ayarını değiştirin ve **SQLite Yedekleme** (**Yedeği İndir (.db)** / **Yedekten Geri Yükle** — *yalnızca masaüstü görünümünde kullanılabilir*) işlemlerini gerçekleştirin. Ayrıntılı CLI yedekleme ve yönetim prosedürleri için [Yönetim ve Yedekleme Kılavuzu](YONETIM_VE_YEDEKLEME.md)'na bakın.
- **Entegrasyonlar (`#settings/integrations`):** Yerel araçları (**LEGO / BrickLink / Rebrickable / Brickset Hızlı Linkleri**, **BrickLink Wanted List (.xml) Dışa Aktarımı**, **Yazdırılabilir Kutu / Raf Etiketleri**) ve harici servisleri (**Rebrickable v3**, **Brickset v3**, **Brickognize Yapay Zeka**, **Topluluk Haber Akışı (RSS / Atom)**) açıp kapatın ve API anahtarlarını yapılandırın.
- **RSS & Dış Arama (`#settings/feeds`):** **RSS / Atom Kaynakları** ve (`{code}`, `{query}`, `{set_num}` yer tutucularıyla) **Dış Arama Sağlayıcıları** ekleyin, düzenleyin veya açıp kapatın.
- **Etiket Şablonları (`#settings/labels`):** Tabaka veya rulo etiket şablonları oluşturun, çoğaltın, önizleyin ve varsayılan olarak ayarlayın.
- **Veri & İçe Aktar (`#settings/data`):** Excel `.xlsx` şablonu/içe aktarımı ve harici platformlardan içe aktarma işlemleri.
- **Hakkında ve Lisans (`#settings/about`):** GNU AGPL-3.0 lisansını, üçüncü taraf bildirimlerini, ticari marka feragatnamelerini ve veri taşınabilirliği biçimlerini görüntüleyin.

---

## 13. Mobil ve PWA Kullanımı

- **Uygulama Olarak Kur (PWA):** Desteklenen mobil ve masaüstü tarayıcılarda bağımsız bir uygulama deneyimi için üst çubuktaki **Uygulamayı Kur** butonuna (veya tarayıcınızın *Ana Ekrana Ekle* / *Uygulamayı Yükle* menüsüne) tıklayın.
- **Çevrimdışı Salt Okunur Mod:** Brickin'in service worker'ı temel varlıkları ve API GET yanıtlarını önbelleğe alır. Çevrimdışıyken bilgilendirici bir banner görünür (*"Çevrimdışı moddasınız — veriler önbellekten salt okunur olarak gösteriliyor. Değişiklik yapmak için internet bağlantısı gerekir."*). Önbelleğe alınmış envanteri görüntüleme çalışmaya devam eder; düzenleme kaydetmek, yükleme veya içe aktarma yapmak aktif bağlantı gerektirir.
- **Yalnızca Masaüstü Yönetici Yedekleme/Geri Yükleme:** Güvenlik amacıyla **Ayarlar → Yönetim & Yedek** altındaki **Yedeği İndir (.db)** ve **Yedekten Geri Yükle** işlemleri masaüstü görünümleriyle sınırlandırılmıştır; mobil görünümlerde bunun yerine bir bilgilendirme mesajı gösterilir.

---

## İlgili Belgeler
- [Brickin Türkçe Ana Sayfa](../../README.tr.md)
- [Kurulum Kılavuzu](KURULUM.md)
- [Yönetim ve Yedekleme Kılavuzu](YONETIM_VE_YEDEKLEME.md)
- [Mimari ve REST API Referansı](MIMARI_VE_API.md)