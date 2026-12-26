# Proje Rehberi

Bu dosya projenin tek yerden bakılan özetidir: ne olduğu, nasıl çalıştığı, hangi karar nerede, nelerin bittiği ve nelerin kaldığı. Ayrıntılar ilgili dosyalara bağlanır. Son güncelleme: 2026-12-25.

> Kural: Her değişiklikten sonra ilgili `.md` dosyaları güncellenir ve `degisiklik_gunlugu.md` dosyasına satır eklenir (kök `CLAUDE.md`).

## 1. Proje nedir

getawaytransfers.com: İstanbul, Ankara, İzmir, Antalya, Muğla ve Kapadokya'da havalimanı, otel ve şehirlerarası özel şoförlü transfer ve günlük araç kiralama platformu. Müşteri web sitesi, müşteri mobil uygulaması, sürücü mobil uygulaması ve yönetim paneli (admin) vardır. Geliştirme tek kişi tarafından Claude ile yapılır; vergi ve operasyon maliyetlerini düşük tutmak önceliktir.

## 2. Parçalar ve adresler (geliştirme)

| Parça | Klasör | Teknoloji | Adres |
|---|---|---|---|
| Backend API | `backend/` | FastAPI, PostgreSQL + PostGIS, Redis, ARQ | http://localhost:8000/docs |
| Müşteri web sitesi | `web/` | Next.js, next-intl | http://localhost:3000 |
| Otel paneli (K-96) | `web/app/otel` | aynı web uygulaması, ayrı alan adı | http://partners.localhost:3000 |
| Admin paneli | `admin/` | Next.js, 2FA, rol bazlı menü | http://localhost:3001 |
| Mobil (müşteri ve sürücü) | `mobile/` | Expo SDK 58, tek kod tabanı | web önizleme 8081 (müşteri), 8082 (sürücü); Android emülatörü |
| Dokümantasyon | `docs/` | Markdown | bu klasör |

Çalıştırma adımları: kök `README.md`. Ekrandan deneme senaryoları ve test hesapları: `test_senaryolari.md`.

## 3. Nasıl çalışır (kısa)

1. Müşteri istediği adresi arar (otel, cadde, marina; yalnızca Google Places, backend üzerinden). Backend adresi imzalı jetonla taşır, ilçe istemci tarafından değiştirilemez.
2. Fiyatı backend hesaplar: seçilen gerçek noktalar arası karayolu mesafesi (K-58; yalnızca Google Routes) x 1,10 € x araç çarpanı, minimum 60 €, gidiş-dönüşte %5 indirim, 5'in katına yukarı yuvarlama. TRY için kur TCMB'den otomatik alınır. Bkz. `fiyatlandirma.md`.
3. Müşteri telefonla OTP girişi yapar (misafir rezervasyon yok), paketini seçer (K-104) ve kartla öder (PayTR, geliştirmede sahte sağlayıcı). Telefonu +90 olan TL, diğer herkes euro görür ve öder (K-105). **Standart:** %25 kapora kartla, kalanı araçta nakit. **Plus:** tamamı kartla, normal fiyat + %10; 24 saate kadar tam iade ve daha uzun ücretsiz bekleme. Oteller kendi panelinden (`partners.`) misafirleri için Plus fiyatıyla rezervasyon yapar (K-96).
4. Rezervasyon en az 2 saat önceden yapılır (anlık çağırma yok, K-91, K-94); her yolcunun kimlik bilgisi (ad, uyruk, cinsiyet, TC/pasaport no) rezervasyonda alınır ve atanan iş alıştan 2 saat önce şirket adına U-ETDS'ye otomatik bildirilir (K-94); planlı işte admin sürücü atar ya da iş havuzundan sürücü alır. Sürücü yolculuk adımlarını işaretler, konum paylaşır, müşteri canlı izler.
5. Yolculuk bitince sürücü hakedişi (komisyon %25 düşülür, K-95; bahşiş de toplam fiyata eklenir ve aynı oranla bölünür, K-75) oluşur, admin banka dosyası ile öder. Uçuş verisi silinmeye işaretlenir.

Mimari notlar ve güvenlik ilkeleri: kök `README.md` ve `yasal_ve_guvenlik.md`.

## 4. Test hesapları (geliştirme)

| Rol | Giriş |
|---|---|
| Müşteri | Herhangi bir telefon numarası. SMS kodu ekranda sarı kutuda görünür. |
| Sürücü 1 | +90 530 000 00 01, Mehmet Demir, Minivan, 07GA001 |
| Sürücü 2 | +90 530 000 00 02, Ayşe Kaya, VIP Van, 48GA002 |
| Araç tipleri | Minivan, VIP Van, Minibüs, VIP Minibüs (K-35) |
| Admin | Proje sahibinin e-postası (repoya yazılmaz). Parola repoya yazılmaz; sohbette iletilen geçici parola kullanılır, ilk girişte 2FA QR kurulumu istenir, sonra **Parolamı değiştir**. |

## 5. Kararlar

Tam liste: `kararlar.md` (K-01 ... K-106). Son eklenenler (2026-10-31, 2026-11-02 ve 2026-11-03):

| No | Karar | Uygulama durumu |
|---|---|---|
| K-83 | Olay kaydı ve e-posta bildirimi, yolculuk geçmişi, saklama süreleri | Uygulandı 2026-11-23 (migration 0021); SMTP üretim kurulumu ve sürelerin hukukçu teyidi bekliyor |
| K-81 | Açık konulardan dış bağımlılığı olmayan iyileştirmeler | Uygulandı 2026-11-21 (migration 0019) |
| K-82 | Kesin günlük kiralama fiyatları (tam gün, 200 km dahil) | Uygulandı 2026-11-21 (migration 0020) |
| K-29 | Günlük araç kiralama MVP'de | Uygulandı 2026-11-21 (K-79: şoförlü, tam gün 10 sa / yarım gün 5 sa, tahmini fiyatlar, migration 0017; K-80 tamamlama: tek gün iptali, admin manuel, toplu atama, dinlenme, gün sonu km, migration 0018) |
| K-30 | Gidiş-dönüş indirimi %5 | Uygulandı (seed) |
| K-31 | Uçuş verisi yolculuk tamamlanınca silinir | Uygulandı; kuruma bildirim akışı yok |
| K-32 | Tüm para birimleri 5'in katına yuvarlanır | Uygulandı |
| K-33 | Kur manuel değil, TCMB'den otomatik | Uygulandı (saatlik görev) |
| K-34 | MVP'de on dil | 2026-11-15 on iki dil uygulandı (K-77) |
| K-78 | Sürücü ve araç detayları, yeni zorunlu belgeler | 2026-11-18 uygulandı (migration 0015) |
| K-84 | Sürücüye nakit ödeme, müşteriye yumuşak rötar bildirimi | 2026-11-29 uygulandı (migration 0023) |
| K-85 | Canlı kurulum mimarisi (tek sunucu, Docker Compose, Cloudflare) | 2026-11-29 dosyalar hazır (`deploy/`), sunucu bekleniyor |
| K-35 | VIP Minibüs ayrı araç tipi | Uygulandı (çarpan 2,40 kesin, K-88) |
| K-88 | Kur (müşteri efektif satış, hakediş alış), kesin araç çarpanları, nakit işte yolcu gelmedi kararı | Uygulandı 2026-11-30 (migration 0027) |
| K-89 | Sürücü web paneli: web'den başvuru, hakediş dökümü (Excel/PDF), belgeler, hesap ve araçlar | Uygulandı 2026-11-30 |
| K-94..K-99 | 2 saat + U-ETDS, hibrit ödeme ve %25 komisyon, otel/villa portalı, havalimanı buluşma noktası, dönüş kuponu, boş dönüş önceliği (tasarım `superpowers/specs/2026-12-05-b2b-b2c-moduller-design.md`) | K-94 uygulandı 2026-12-06, ek 2026-12-22 (gerçek U-ETDS SOAP adları ve kurum hesabı bekliyor); K-95..K-99 uygulandı 2026-12-25 (migration 0034-0037), hukukçu/muhasebeci teyidi bekliyor |
| K-101 | Şoför ve operasyon uyarıları: gecikme, sorun bildirimi, yolda şoför değişimi, işi bırakma, yeni iş bildirimi | Uygulandı 2026-12-25 (migration 0031) |
| K-102 | Müşteri haberleri (uçuş iptali, yönlendirme, personel iptali, özür kuponu), bildirime WhatsApp/SMS yedeği, internetsiz kullanım | Uygulandı 2026-12-25 (migration 0032) |
| K-103 | Personelin tarih/adres/araç değiştirmesi, yolculuk başına iptal, ek yolcu, günlük aşım ücreti | Uygulandı 2026-12-25 (migration 0033) |
| K-104 | Standart ve Plus paketi | Uygulandı 2026-12-25 (migration 0034) |
| K-105 | Para birimi telefonun ülke kodundan: +90 TL, diğer herkes euro | Uygulandı 2026-12-26 (migration yok); hukuki teyit bekliyor |
| K-106 | Güvenlik taraması düzeltmeleri ve yasal metinler 1.2 | Uygulandı 2026-12-26 (migration 0038); metinler hukukçu onayı bekliyor |
| K-100 | Logo: papyon ve buluşma noktası, `getawaytransfers` yazısı | Uygulandı: web, admin, mobil ve simgeler; marka araştırması açık |
| K-92 | Uygulamasız müşteriye WhatsApp (olmazsa SMS) yolculuk bildirimi, maskeli arama (Netgsm santral), destek hatları (web, uygulama, bildirim, sürücü) | Uygulandı 2026-12-05; Netgsm hesapları ve numaralar canlıda girilecek |
| K-91 | Anlık çağırma yok; rezervasyon alış saatinden en az 1 saat önce (web, mobil, admin; teklif aşamasında da) | Uygulandı 2026-12-01 |
| K-90 | Sürücü paneli `driver.` alan adında, admin `ADMIN_HOST` bağlı; yeni cihaz SMS'i, cihaz listesi, tüm cihazlardan çıkış, sürücü web oturumu 14 gün | Uygulandı 2026-11-30 |
| K-36 | Arayüz dilleri fr, es, it, zh, ja, ar; yasal metinler taslak çeviri | Bekliyor (K-34'ün uygulaması) |
| K-37 | Mobil gerçek harita; backend `route_polyline` | Uygulandı: backend (rezervasyon detayı ve sürücü yolculuğu), mobil `MapCanvas` native gerçek harita (web SVG), iki ekrana bağlandı (D7); Android emülatörde doğrulandı; iOS simülatörde Apple Maps 2026-11-10 doğrulandı |
| K-38 | Renk tokenlarının tek kaynağı kök `DESIGN.md` | Üretici hazır (`scripts/sync-tokens.mjs`); web ve admin bağlı, mobil `ui.tsx` bağlantısı bekliyor |
| K-39 | Görsel yön "Kıyı Yolu" | Bekliyor (arayüz taraması) |
| K-40 | Ön yüz test altyapısı (ESLint, Playwright, axe, jest-expo) | Kuruldu: web (A3) ve admin (A4) ESLint + Playwright + axe; mobil (A5) ESLint + jest-expo + RNTL. Ekran bazlı testler arayüz taraması sırasında yazılacak |
| K-41 | SMS kodu tekrar gönderme beklemesi 45 sn (yalnızca görsel; asıl sınır backend saatte 5 kod) | Uygulandı: web `OtpLogin` (B-W3), mobil giriş |
| K-42 | Web ödeme: sağlayıcı sayfası açıkken yeniden deneme yok, tek başlatma isteği, "ok" dönüşünde 75 sn onay beklemesi ve iki seçenek | Uygulandı: web `PaymentPanel` (B-W4) |
| K-43 | Ortak iskelet parıltısı yalnızca hareket serbestken | Uygulandı: `web/app/home.css` (B-W4) |
| K-44 | Web canlı takipte eski konum canlı gösterilmez: son farklı konum zamanı 3 yoklama aralığından (15 sn) uzun süredir görülmediyse (duvar saati; asılı istek veya değişmeyen `at` dahil) kehribar "Konum güncellenemiyor" + son güncelleme saati, ETA yok | Uygulandı: web `BookingDetail` (B-W6, düzeltme turu 1) |
| K-45 | Web ödeme ekranı açıkken oturum düşerse iFrame kalır, yoklama durur, engellemeyen not + kullanıcının bastığı "Yeniden giriş yap"; yeniden girişte yeni ödeme otomatik açılmaz, aynı rezervasyon yoklanır | Uygulandı: web `PaymentPanel` (yüzey 1 incelemesi) |
| K-57 | Admin: başlamış yolculuk iptali, elle iade, hakediş iptali | Uygulandı (backend + admin; 5 test) |
| K-58 | Serbest adres, gerçek noktaya göre fiyat, haritada her şey Google (yedek yok) | Uygulandı; anahtarlar yerelde ve CI gizli değişkenlerinde |
| K-59 | Yolculuk durumu canlı etkinliği (iOS Canlı Etkinlik, Android kalıcı bildirim) | Uygulandı (uygulama açıkken güncelleme); APNs/FCM ile uzaktan güncelleme açık |

## 6. Durum matrisi (2026-12-25)

| Alan | Durum | Eksik |
|---|---|---|
| Backend | Tamamlandı; 2026-12-26: K-105 ve K-106 (migration 0038); 2026-12-25: K-95..K-99 ve K-101..K-104 (migration 0031-0037), 934 test (2026-12-25); önce 613 test (2026-11-29); 2026-12-06: K-94 (en az 2 saat, yolcu kimlikleri, U-ETDS; migration 0029, 0030) backend: `booking_passengers`, `uetds_submissions`, `submit_uetds` işi (40 sn bütçe, eksik yolcu listesi, yeniden atamada yeniden deneme), U-ETDS sağlayıcısı; 2026-12-22: yolcu kimliği düzeltme ucu, sonucu belirsiz seferde yeniden açmama ve elle sonuç girme ucu (K-94), 790 test; 2026-11-29: canlı kurulum dosyaları (deploy/, K-85), işçi sağlık denetimi, Netgsm REST v2, DB-01 uygulama rolü, S3 uyumlu depo; 2026-11-29: K-84 sürücüye nakit, sürücüden alınacaklar, müşteriye yumuşak rötar bildirimi (migration 0023); 2026-11-23: K-83 olay kaydı, e-posta bildirimi, yolculuk geçmişi, saklama görevi, istek kimliği ve JSON log (migration 0021); 2026-11-21: K-82 kesin günlük fiyatlar (migration 0020); K-81 iyileştirmeleri (BIZ-04 fiyat sınırı ve görev ayrılığı, `/admin/payments/under-review`, `tip-refund`, sürücü fotoğrafı onayı ve migration 0019, `accept-all`, `/ready`, `me/bookings` sayfalama, veri talebi geri çekme, `cleanup-e2e`, `requirements.lock`); 2026-11-21: günlük kiralama tamamlama (K-80: gün iptali uçları, `/admin/daily-quotes` ve `/admin/daily-bookings`, toplu atama, `daily_rest_hours`, `day-report`, migration 0018, günlük SMS şablonları; Google rotasında sıfır mesafe düzeltmesi); şoförlü günlük kiralama (K-29/K-79: `daily_rates`, `POST /daily-quotes`, `POST /me/daily-bookings`, admin günlük fiyat sürümleri, gün bazlı iade, migration 0017); 2026-11-20: 429'da kalan süre (`Retry-After`), rezervasyonda `payment_due_at`, sohbet okundu işareti ayrı POST (WEB-07), devredilen bacakta eski yazışma gizli (RT-07), kilit sırası ve kilitlenmede 409 (BIZ-08), sohbet hız sınırı kilidi (RT-10), eşleştirme listesi toplamı (REV-C-7), worker hata konumu (REV-C-8), push jetonu benzersiz indeksi (migration 0016); 2026-11-18: sürücü ve araç detayları, yeni zorunlu belgeler, WhatsApp ve il, migration 0015 (K-78); 2026-11-15: kısa yolculukta en düşük ücret 30 € (K-76), bildirim ve SMS metinleri 12 dil (K-77); komisyon %20, bahşiş toplam fiyatta ve komisyonlu, yedi il ve 10 havalimanı (K-75); 2026-11-12: sürücü araçları (K-63: kanıtlı bekleme ve yolcu gelmedi, çıkış önerisi, günlük plan), buluşma deneyimi (K-62: yolcu durumu, buluşma rehberi, sürücü kartı, girişsiz takip, sohbet çevirisi, puan ve bahşiş), ücretli API önbelleği ve popüler yerler (K-61); 2026-11-11: uçuş takibi (K-60, AeroDataBox; anahtar bekliyor); 2026-11-10: gerçek noktaya göre fiyat, Google Places adres araması ve Google Routes yol rotası, yedeksiz (K-58), admin başlamış yolculuk iptali, elle iade ve hakediş iptali (K-57); FCM push (K-56); iş havuzu, sohbet, ETA bildirimleri (K-47..K-52), admin manuel rezervasyon ve elle tahsilat (K-54) | PayTR gerçek doğrulama, iyzico yedeği, e-Arşiv, APNs (iOS push), S3 depolama |
| Müşteri web | Tamamlandı; 2026-12-25 paket seçimi, kupon, uçuş iptalinde yeni tarih, yolculuk başına iptal, ek ödeme ve ek yolcu formu, buluşma noktası haritası, otel paneli (`partners.`, K-96); 2026-12-22 yeni logo (K-100) ve yüksek çözünürlüklü görseller; 2026-11-29 nakit ödeme notu (K-84); 2026-11-23 tarayıcı hata raporu ve BFF istek kimliği (K-83); 2026-11-21 günlük kiralama sayfası `/daily` ve menü bağlantısı (K-79), tek gün iptali ve ortak `Segmented` seçici (K-80); (12 dil, Arapça sağdan sola, ülkeye göre açılış dili, K-77), 2026-10-31 yeni tasarım ve animasyonlar; 2026-11-02 ana sayfa Impeccable geçişi (B-W1, critique 31/36), rezervasyon sihirbazı geçişi (B-W2, critique 35/40), SMS doğrulama geçişi (B-W3, critique 36/40), ödeme ekranı geçişi (B-W4, critique 36/40), ödeme sonucu geçiş ekranı (B-W5, critique 22/24), rezervasyon detayı ve iptal (B-W6, critique 36/40); 2026-11-03 Rezervasyonlarım (B-W8, critique 35/40), Hesabım (B-W9, critique 34/40), veri talebi (B-W10, critique 34/40), yasal sayfalar (B-W11–14, critique 24/28, 28/32, 23/28, 23/28), 404 (B-W15, critique 30/36); 2026-11-08 rezervasyon sayfasında Google rota haritası (harita | araçlar | özet, mobilde üstte); rezervasyon detayında kalan süre, sürücüyle mesajlaşma ve yolculuğu bitirme (K-55) | Çevirilerin anadili konuşanlarca gözden geçirilmesi |
| Admin | Tamamlandı; 2026-12-25 partner oteller, tarih/adres/araç değiştirme, ek ödemeler, şoförün sorun bildirimleri ve yolda şoför değişimi, buluşma noktası onayı, iptal kaynağı seçimi; 2026-12-22 yeni logo (K-100) ve yüksek çözünürlüklü görseller (29 rota); 2026-12-22 rezervasyonda "Kimlikleri düzelt" ve U-ETDS "Kontrol sonucunu gir" (K-94); 2026-12-06 bacak başına U-ETDS rozeti ve "Yeniden dene", yolcu listesi (maskeli kimlik), sürücüde T.C. kimlik no, yolcu kimlik formu manuel rezervasyonda (K-94); 2026-11-29 "sürücüye nakit" seçeneği ve "Sürücüden alınacak" listesi (K-84); 2026-11-23 Olaylar ekranı (liste, ayrıntı, inceleme/çözüm), menüde açık olay sayısı, rezervasyonda gerekçeyle açılan yolculuk geçmişi (K-83); 2026-11-21 Fiyatlandırma'da günlük kiralama fiyatları, rezervasyonlarda hizmet filtresi ve günlük özet (K-79), manuel günlük rezervasyon ve günler kartı (K-80); 2026-11-18 sürücü detayında "Sürücü detayları" ve "Araç detayları", fotoğraf ızgarası, tarihsiz belge onayı (K-78); 2026-11-15 Buluşma rehberi sayfası (K-62, K-75); 2026-11-12 Popüler yerler sayfası (liste, adaylar, API kullanım tablosu; K-61); 2026-11-10 rezervasyon detayında para iadesi kartı, sürücü hakedişleri tablosu ve hakediş iptali, başlamış yolculuğu iptal (K-57); 2026-11-08 manuel müşteri ve rezervasyon (WhatsApp/telefon, ödeme bağlantısı veya elle tahsilat, K-54); şikâyet incelemesi: gerekçeli sohbet görüntüleme ve müşteri bitirişleri listesi (K-55); yolculuk olayları Türkçe etiketli | WhatsApp Business entegrasyonu |
| Mobil müşteri ve sürücü | Tamamlandı; 2026-12-25 paketler, internetsiz görüntüleme ve saklanan "Vardım", sorun bildirme, işi bırakma, isim tabelası, boş dönüş onayı, ek yolcu bildirimi (iPhone telefon bildirimi yok); 2026-12-22 yeni logo, uygulama ve bildirim simgeleri (K-100), yüksek çözünürlüklü görseller, 2026-12-06 yolcu kimlik formu ve 2 saat ön süre (K-94), 2026-11-29 nakit tahsil ve "Şirkete ödenecek" (K-84); 2026-11-23 JavaScript hata raporu, istek kimliği ve platform/sürüm başlıkları (K-83); 2026-11-21 müşteride gün iptali, sürücüde gün sonu km (K-80); müşteri günlük kiralama ekranı, sürücüde günlük iş etiketi, serbest bitiş noktası ve müşteri notu / gün planı (K-79); 2026-11-18 sürücü Belgeler ekranı "Sürücü detayları" / "Araç detayları" (K-78), dosya yükleme XMLHttpRequest ile, yetkili görüntüler jetonla; 2026-11-15 müşteri uygulaması 12 dil ve Arapçada sağdan sola (K-77), lint tabanı 0, `onDark` saydamlık ölçeği, "7 ilde hizmet"; 2026-10-31 Uber tarzı yeni tasarım; web önizlemede uçtan uca denendi; 2026-11-08 Android emülatöründe gerçek Google haritası ve rezervasyon rotası doğrulandı; Uber tarzı akış (havuz, navigasyon, arka plan konum, sohbet, bitirme); 2026-11-10 iOS simülatörde (GitHub Actions, Maestro) müşteri ve sürücü uçtan uca geçti; 2026-11-10 yolculuk durumu canlı etkinliği (iOS Canlı Etkinlik, Android kalıcı bildirim, K-59), serbest adres araması, Android emülatör iş akışı; iOS ve Android'de Google Haritalar | APNs (iOS uygulama kapalıyken bildirim; Android FCM 2026-11-09 tamam), mağaza konum izni beyanı, iOS gerçek cihaz (arka plan konum, APNs); Android Maps anahtarı (kendi derlememiz için) ve iOS harita doğrulaması, Arapça düzenin gerçek cihazda gözden geçirilmesi, push, mağaza derlemesi |
| Ön yüz testleri | Altyapı kuruldu (K-40): web/admin Playwright + axe smoke, ESLint; mobil jest-expo + RNTL, ESLint; `scripts/` testleri; `scripts/ui-shots` | Lint taban ihlalleri (web 0, admin 2 uyarı, mobil 0; `ui-review/lint-taban.md`), ekran bazlı e2e ve axe testleri (arayüz taraması; web ortak dosyalar B-W0, ana sayfa B-W1 ve rezervasyon sihirbazı B-W2 ve SMS doğrulama B-W3 ve ödeme B-W4 ve ödeme sonucu B-W5 ve rezervasyon detayı B-W6 tamamlandı: `web/e2e/shared.spec.ts`, `web/e2e/home.spec.ts`, `web/e2e/book.spec.ts`, `web/e2e/otp.spec.ts`, `web/e2e/pay.spec.ts`, `web/e2e/payment-result.spec.ts`, `web/e2e/booking-detail.spec.ts`) |
| Geliştirme süreci | Claude ajan düzeni (K-53): `code-reviewer`, `qa-tester`, `ui-auditor`; riske göre çağrılır (kök `CLAUDE.md`); GitHub CI (backend, mobil, web, admin testleri ve lint tabanı) | Playwright e2e ve `next build` CI'da yok |
| Güvenlik | 2026-11-14 uçtan uca denetim: tehdit modeli, 94 bulgu, Faz 0, Faz 1 ve Faz 2'nin kod tarafı uygulandı (`docs/security/`); CI güvenlik taraması (gitleaks, bandit, pip-audit, npm audit, CodeQL), Dependabot, `SECURITY.md`, CODEOWNERS; 2026-11-30 canlı öncesi tarama (49 bulgu, `findings.md`), personel ilk parola zorunluluğu, otomatik şifreli yedek (K-86), KVKK erişim talebi için tek tuşla veri dökümü (K-87) | Migration ve altyapı gerektirenler (DB rolleri, koordinat şifreleme, saklama süresi görevleri, hata izleme, runbook), mobil sertifika sabitleme; ayrıntı `acik_konular.md` "Güvenlik denetimi" |
| Yasal metinler | Taslak; 1.1 sürümü 2026-12-25'te 12 dilde projenin son haline göre yeniden yazıldı | Hukukçu onayı, şirket bilgileri (`web/lib/site.ts`) |

## 7. Açık konular

`acik_konular.md`. Hukuki ve ödeme maddeleri doğrulanmadan ilgili özellikler canlıya alınmaz. Hukukçu ve muhasebeci soruları: `hukukcu_sorulari.md`, `muhasebeci_sorulari.md`.

## 8. Dosya dizini

| Dosya | İçerik |
|---|---|
| `README.md` | Dokümantasyon girişi ve dizin |
| `proje_rehberi.md` | Bu dosya, genel özet |
| `degisiklik_gunlugu.md` | Tarihli değişiklik kaydı |
| `kararlar.md` | Tüm kararlar (K-01 ...) |
| `acik_konular.md` | Netleşmemiş ve bekleyen işler |
| `is_modeli.md`, `fiyatlandirma.md`, `odeme.md` | İş, fiyat ve ödeme kuralları |
| `veritabani.md`, `teknoloji.md`, `ekranlar.md` | Teknik tasarım |
| `yasal_ve_guvenlik.md` | Yasal gereksinimler ve veri güvenliği |
| `hukukcu_sorulari.md`, `muhasebeci_sorulari.md` | Hukukçu ve muhasebeciye sorulacaklar (görüşme listesi) |
| `security/` | Güvenlik denetimi: `threat-model.md`, `findings.md` (bulgular ve durumları), `remediation-plan.md`, `checklist.md`, `client-ip.md` |
| `mvp_plani.md` | MVP ve tam sürüm kapsamı |
| `test_senaryolari.md` | Ekrandan test senaryoları ve hesaplar |
| `gercek_hayat_senaryolari.md` | Gerçek hayat durumları, sistemin bugünkü davranışı ve eksikler |
| `hesap_kurulumu.md` | Google Cloud, PayTR, Firebase, Expo, Netgsm, Cloudflare hesap adımları |
| `acente_bilgi_listesi.md` | Ortak acenteden istenecek bilgi ve belgeler (kurulum, başvuru, satın alma) |
