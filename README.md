# KuraklıkGözü 🛰️ – Uydu ile Tarımsal Kuraklık İzleme

**TÜBİTAK 2204 – Yazılım** · Tematik alan: *Küresel Isınma ve İklim Değişikliği / Ekolojik Denge*

Türkiye'de kuraklık her yıl daha kötüleşiyor. Konya Kapalı Havzası, Gediz ve Büyük Menderes havzaları su
kıtlığı riskine yaklaşıyor; çiftçiler hangi arazinin kuruduğunu çoğu zaman geç fark ediyor.
Bu proje, **ücretsiz ve açık Sentinel-2 uydu verisini** Google Earth Engine ile işleyerek Türkiye'nin 81 ilindeki tarım alanlarının
bitki örtüsünü (NDVI) izleyen, kuruyan alanları haritada işaretleyen ve abone olan çiftçiye
**uyarı gönderen** bir web sitesidir.

## Nasıl çalışıyor?

| Adım | Ne oluyor | Kodda nerede |
|---|---|---|
| 1. Uydu fotoğraf çeker | Sentinel-2 Türkiye'yi ~5 günde bir 10 m çözünürlükte görüntüler | `COPERNICUS/S2_SR_HARMONIZED` |
| 2. Python ile işlenir | Bulut/gölge pikselleri atılır, NDVI = (B8 − B4)/(B8 + B4) hesaplanır, aylık medyan kompozit üretilir | `backend/gee_source.py` |
| 3. Otomatik hesaplanır | Her ayın NDVI'si aynı ayın 2017'den beri min/max'ı ile kıyaslanır → **VCI** kuraklık indeksi. Sadece ESA WorldCover'a göre tarım alanı olan pikseller sayılır | `backend/analysis.py` |
| 4. Haritada gösterilir | Yeşil = sağlıklı, kırmızı = kurak. Tarla tıklanınca geçmiş + öneri; abone çiftçiye e-posta | `frontend/`, `backend/alerts.py` |

### Kullanılan bilimsel yöntem

- **NDVI** (Normalize Fark Bitki İndeksi): Sağlıklı yaprak yakın kızılötesini (NIR, B8) güçlü yansıtır,
  kırmızı ışığı (B4) fotosentez için emer. Kuru toprakta bu fark azalır. Değer −1…+1; tarımda 0.2 altı çıplak/kuru,
  0.5 üstü yoğun bitki.
- **VCI** (Bitkisel Durum İndeksi, Kogan 1995): `VCI = (NDVI − NDVImin) / (NDVImax − NDVImin) × 100`.
  Aynı ayın geçmiş yıllarıyla kıyasladığı için "bu tarla normalde bu ay yeşil olmalıydı ama değil" durumunu yakalar.
  Sınıflar: < 20 şiddetli kuraklık · 20–35 orta · 35–50 hafif stres · ≥ 50 sağlıklı.
- **Eğilim analizi**: Her yılın büyüme mevsimi (zirve ayı ± 1 ay) ortalama NDVI'sine en küçük kareler doğrusu
  uydurulur; yıllık % değişim ve R² raporlanır.
- **Fenoloji**: Ortalama aylık NDVI eğrisinden yeşillenme, zirve ve hasat ayları çıkarılır (ekim takvimine yardımcı).

## Sitenin özellikleri

- **Bütün Türkiye ve 81 il:** Türkiye ~10 km'lik ~8 bin kareye bölünür, her kare bir ile aittir. Türkiye haritasında
  her il kurak tarım alanı oranına göre renklenir ve en kurak 10 il listelenir; bir ile tıklayınca ilin içinde
  hangi bölgenin kurak, hangisinin sağlıklı olduğu kare kare görünür (VCI / NDVI / geçen yıla göre değişim)
- Öne çıkan 3 tarım havzası (Konya Kapalı, Gediz, Büyük Menderes) ayrıca seçilebilir; bunlar için son ayın
  10 m çözünürlüklü NDVI/VCI görüntüsü de vardır
- **"Yılları oynat"**: aynı ayın 2017'den bugüne kuraklık haritasını animasyonla gösterir
- Grafikler: aylık NDVI serisi, yıldan yıla büyüme mevsimi + eğilim çizgisi, yıllara göre kurak alan oranı, bu yıl vs. ortalama yıl
- **Tarla analizi**: haritada herhangi bir noktaya tıklayın → 2017'den bugüne NDVI geçmişi, güncel durum ve öneriler
- **Çiftçi uyarı sistemi**: konum + eşik ile abonelik, aylık otomatik kontrol, e-posta bildirimi (aynı dönem için tekrar göndermez)
- **QGIS için dışa aktarma**: GeoJSON (sitedeki "QGIS için indir" düğmesi) veya 30 m GeoTIFF (`scripts/export_qgis.py`)

## Kurulum

```bash
pip install -r requirements.txt
python -m backend.app
# Tarayıcıda: http://localhost:5000
```

Google Earth Engine bağlı değilse site otomatik olarak **demo moduna** geçer: Sentinel-2 davranışını taklit eden
**yapay** veri gösterir ve sayfanın üstünde bunu açıkça belirtir. Sunum öncesi arayüzü denemek için kullanışlıdır,
ama **projede sonuç olarak demo verisini kullanmayın** — gerçek analiz için aşağıdaki GEE kurulumunu yapın.

Leaflet ve Chart.js projenin içinde (`frontend/static/vendor/`) olduğundan site, altlık harita hariç internetsiz de açılır.

### Google Earth Engine'i bağlama (gerçek uydu verisi)

1. <https://earthengine.google.com> adresinden **ticari olmayan / eğitim** amaçlı kayıt olun ve bir Google Cloud projesi oluşturun.
2. Kendi bilgisayarınızda:
   ```bash
   earthengine authenticate
   export GEE_PROJECT=sizin-proje-id
   python -m backend.app
   ```
3. Sunucuda çalıştırmak için servis hesabı kullanın:
   ```bash
   export GEE_PROJECT=sizin-proje-id
   export GEE_SERVICE_ACCOUNT=hesap@proje.iam.gserviceaccount.com
   export GEE_KEY_FILE=/yol/gee-key.json
   ```
4. Sayfanın sağ üstünde **"Google Earth Engine (Sentinel-2)"** yazısını görmelisiniz.

İlk sorgular uydu verisi işlendiği için birkaç dakika sürebilir; sonuçlar `data/cache/` içinde saklanır.
Veri kaynağı: `data/store/tr.json`'da kayıtlı gerçek veri varsa o, yoksa demo. `DATA_MODE=store` (yalnızca gerçek) veya `DATA_MODE=demo` ile biri zorlanabilir. Earth Engine'e yalnızca `scripts/update_data.py` bağlanır.

### E-posta uyarıları

```bash
export SMTP_HOST=smtp.gmail.com SMTP_PORT=587
export SMTP_USER=adres@gmail.com SMTP_PASSWORD=uygulama-sifresi
```

Ayarlanmazsa uyarılar yalnızca sitedeki "Uyarılar" listesinde görünür. Her ay otomatik kontrol için:

```bash
# cron: her ayın 3'ünde 08:00
0 8 3 * *  cd /proje/yolu && python -m scripts.check_alerts
```

### QGIS ile çalışma

```bash
python -m scripts.export_qgis konya 2025 5             # data/export/*.geojson
python -m scripts.export_qgis konya 2025 5 --geotiff   # Google Drive'a NDVI+VCI GeoTIFF (GEE gerekli)
```

QGIS'te *Katman → Katman Ekle → Vektör Katman* ile GeoJSON'u açıp `vci` alanına göre *Kademeli* semboloji uygulayın.

## 7/24 yayın (GitHub Pages + otomatik aylık güncelleme)

Site sunucusuz çalışır: GitHub her ayın 5'inde Earth Engine'den yeni ayın uydu verisini çeker
(`scripts/update_data.py`), repoya kaydeder (`data/store/`), çiftçi uyarılarını gönderir ve bütün
haritaları önceden hesaplayıp GitHub Pages'te yayınlar (`scripts/build_site.py`). Ziyaretçiler
Earth Engine kotası harcamaz; site hiç uyumaz ve ücretsizdir.

**Bir kez yapılacak kurulum**

1. **Earth Engine projesi:** <https://code.earthengine.google.com/register> → ticari olmayan kullanım →
   yeni Cloud projesi (ör. `kuraklik-gozu-2204`). Bazı Google servisleri 18 yaş istediği için hesabı
   danışman öğretmen veya veli açabilir.
2. **Servis hesabı ve anahtar:** Google Cloud Console → *IAM ve Yönetici → Hizmet hesapları → Hizmet hesabı oluştur*.
   Rolleri: **Earth Engine Resource Viewer** ve **Service Usage Consumer**. Sonra hesabın
   *Anahtarlar → Anahtar ekle → JSON* ile anahtar dosyasını indirin. Bu dosya bir şifredir: kimseyle paylaşmayın,
   repoya koymayın.
3. **GitHub sırrı:** repo → *Settings → Secrets and variables → Actions → New repository secret*:
   ad `GEE_KEY_JSON`, değer olarak JSON dosyasının **tüm içeriği**.
4. **Pages:** repo → *Settings → Pages → Build and deployment → Source: GitHub Actions*.
   Ücretsiz GitHub hesabında Pages yalnızca **herkese açık (public)** repolarda çalışır
   (öğrenciler GitHub Student Developer Pack ile özel repoda da kullanabilir).
5. **Kodu `main` dalına alın** (pull request'i birleştirin). Otomatik çalışma sadece `main` dalında olur.
6. **İlk veri çekimi:** repo → *Actions → "Uydu verisini güncelle ve siteyi yayınla" → Run workflow*.
   2017'den bugüne ~118 ay × Türkiye'nin bütün tarım kareleri çekilir (600'lük parçalar hâlinde); bir çalıştırma
   en fazla 5 saat sürer. Bitmezse site "Geçmiş uydu verisi yükleniyor: X/Y ay" uyarısı gösterir; workflow'u
   tekrar çalıştırın, kaldığı yerden devam eder. Gerçek veri hiç yokken site yayınlanmaz, eski site yayında kalır.

Site adresi: `https://<kullanıcı-adı>.github.io/tubitak-proje/`. `GEE_KEY_JSON` yoksa site demo
(yapay) veriyle yayınlanır ve bunu açıkça yazar.

Repoya kaydedilen `data/store/` sayesinde siteyi kendi bilgisayarınızda (`python -m backend.app`)
çalıştırdığınızda da Earth Engine hesabı olmadan gerçek veri görünür.

**Çiftçi uyarıları (isteğe bağlı)**

Statik sitede sunucu olmadığı için abonelikleri bir Google Formu toplar:

1. Google Formu oluşturun. Sorular: *Ad Soyad*, *E-posta*, *Tarla adı*, *Enlem*, *Boylam*, *Uyarı eşiği*
   (20/35/50) ve *KVKK onayı* ("Bilgilerimin yalnızca kuraklık uyarısı göndermek için kullanılmasına onay veriyorum").
2. Formun *Yanıtlar → E-Tablolar'a bağla* ile yanıt tablosu oluşturun. Tabloyu servis hesabının e-posta
   adresiyle (JSON'daki `client_email`) **Görüntüleyen** olarak paylaşın. Tabloyu herkese açık yapmayın.
   Cloud Console'da **Google Sheets API**'yi etkinleştirin.
3. Formda *⋮ → Önceden doldurulmuş bağlantı al* → Enlem'e `ENLEM`, Boylam'a `BOYLAM` yazıp bağlantıyı kopyalayın.
   GitHub'da *Settings → Secrets and variables → Actions → Variables* → `ABONE_FORM_URL` = bu bağlantı.
   Sitedeki "Bu tarla için uyarı al" düğmesi formu tıklanan konumla doldurarak açar.
4. Sırlar: `ABONE_SHEET_ID` (tablo adresindeki `/d/` ile `/edit` arasındaki kimlik), e-posta için
   `SMTP_HOST` (ör. `smtp.gmail.com`), `SMTP_USER`, `SMTP_PASSWORD` (Gmail'de "uygulama şifresi").

Her ay eşiğin altına düşen abonelere e-posta gider (aynı dönem için bir kez). Sitedeki uyarı listesinde isim ve
e-posta görünmez; repoda kime gönderildiği yalnızca tek yönlü özet (hash) olarak tutulur.

## Proje yapısı

```
backend/
  app.py            Flask sunucusu ve REST API (yerel kullanım)
  config.py         Havza sınırları, eşikler, ortam değişkenleri
  regions.py        Türkiye ızgarası (~10 km kareler), 81 il ve havzalar; her karenin ili
  gee_source.py     Google Earth Engine: Sentinel-2, bulut maskesi, NDVI; ızgara ve görüntü sorguları
  store.py          Uydu verisi deposu (data/store/tr.json – her kare için aylık NDVI)
  store_source.py   Depodan çalışan veri kaynağı: VCI, il/havza/Türkiye özetleri (hızlı, internetsiz)
  api.py            Sitenin okuduğu veri dosyaları (api/...json); statik site ve Flask aynısını sunar
  demo_source.py    GEE yokken yapay veri üretici
  analysis.py       NDVI, VCI, sınıflandırma, eğilim, fenoloji, öneriler
  service.py        Veri kaynağı seçimi ve analiz katmanı
  alerts.py         Abonelik + uyarı (yerelde SQLite, e-posta)
  sheets.py         Google Formu yanıt tablosundan abonelik okuma
  places.py         Havzalardaki ilçe merkezleri (harita etiketleri, "en yakın yerleşim")
data/provinces.geojson   81 ilin sadeleştirilmiş sınırları (geoBoundaries / OpenStreetMap)
frontend/           index.html, static/app.js, static/style.css (Leaflet + Chart.js)
scripts/
  update_data.py    GEE'den eksik ayları çekip data/store'a yazar (aylık)
  send_alerts.py    Form abonelerine kuraklık e-postası (aylık)
  build_site.py     Statik siteyi _site/ klasörüne üretir (GitHub Pages)
  check_alerts.py   Yerel sunucu için uyarı kontrolü (cron)
  export_qgis.py    QGIS için GeoJSON / GeoTIFF
  prepare_provinces.py   il sınırlarını sadeleştirip data/provinces.geojson üretir (bir kez)
.github/workflows/site.yml   Her ayın 5'inde: veri güncelle → uyarı gönder → siteyi yayınla
tests/              pytest testleri  →  python -m pytest
```

### Veri dosyaları (api/)

Statik sitede dosya, yerel sunucuda (`python -m backend.app`) aynı adreslerden yanıt olarak sunulur:

| Dosya | İçerik |
|---|---|
| `api/status.json` | Veri modu, en son ay, kapsama |
| `api/regions.json` | Türkiye, 3 havza, 81 il; her birinin kare sıra numaraları |
| `api/provinces.geojson` | İl sınırları |
| `api/cells.json` | Tarım karelerinin kimliği, konumu, ili, tarım oranı |
| `api/grid/2025-05.json` | O ay her kare için NDVI, VCI, geçen yıla göre değişim (cells.json sırasıyla) |
| `api/timeseries/<bölge>.json` | Aylık seri, yıllık büyüme mevsimi, eğilim, bitki takvimi |
| `api/drought-history/<bölge>.json` | Her ay için yıllara göre kurak alan oranı |
| `api/cell/<kare>.json` | Tek karenin raporu ve öneriler |
| `api/alerts.json` | Gönderilen uyarıların kişisel bilgi içermeyen özeti |

Bölge kimlikleri: `tr`, `konya`, `gediz`, `menderes`, `il-01` … `il-81` (plaka kodu).
Yerel sunucuda ayrıca `GET/POST /api/subscriptions`, `DELETE /api/subscriptions/<id>`, `POST /api/alerts/check`.

## Sınırlamalar

- Havza sınırları sadeleştirilmiş poligonlardır; resmî DSİ sınırlarını `data/regions/<id>.geojson` olarak eklerseniz otomatik kullanılır.
- Bir kare, merkezinin düştüğü ile atanır; il sınırındaki kareler komşu ilin topraklarını da kısmen içerir.
  Kıyıda merkezi denize düşen kareler analize girmez.
- NDVI düşüşünün tek nedeni kuraklık değildir (hasat, nadas, ürün değişimi). VCI aynı ayı kıyasladığı için bu etkiyi azaltır ama tamamen yok etmez.
- Statik sitede tıklanan noktanın analizi, o noktayı içeren ~10 km'lik karenin tarım alanı ortalamasıdır (tek tarla değil).
- Hasat sonrası ve ekim öncesi aylarda tarlalar çıplak olduğundan VCI güvenilir değildir; site bu aylarda uyarı gösterir, çiftçi uyarıları yalnızca büyüme mevsiminde gönderilir.
- Öneriler kural tabanlı ve bilgilendirme amaçlıdır; ziraat mühendisi tavsiyesinin yerini tutmaz.

## Gelecek çalışmalar (yarışma sonrası)

1. **Yağış verisiyle doğrulama:** CHIRPS yağış verisini Earth Engine'den çekip kurak yıllarla (2021, 2022, 2025) karşılaştırmak.
2. **Verim verisiyle doğrulama:** TÜİK il bazlı buğday verimi ile uydu kuraklık oranını karşılaştırmak.
3. **Sulama hipotezi:** 2017–2026'da büyüme mevsimi NDVI'si kurak yıllar dışında azalmıyor; bunun yeraltı suyuyla sulamadan kaynaklanıp kaynaklanmadığını sulanan/sulanmayan alanları ayırarak test etmek.
4. **Bulgular sayfası:** En kurak yıl, kurak alan oranı gibi özetleri sitede otomatik göstermek.
5. **Sergi için QR kod** ve ilçe düzeyinde analiz.
6. **Kendi alan adı** (ör. kuraklikgozu.com) ve daha uzun dönem için Landsat 8/9 (2013'ten itibaren), toprak nemi için Sentinel-1 radar verisi.

## Veri kaynakları ve lisanslar

Copernicus Sentinel-2 (ESA) · ESA WorldCover 10 m 2021 (CC BY 4.0) · Google Earth Engine ·
İl sınırları: geoBoundaries (gbOpen TUR ADM1), © OpenStreetMap katkıcıları, CC BY-SA 2.0 ·
Leaflet (BSD-2) · Chart.js (MIT) · Altlık: Esri World Imagery, OpenStreetMap.
