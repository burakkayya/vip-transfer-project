# Yasal Uyum ve Güvenlik

Bu dosya hukuki danışmanlık değildir. Maddeler bir hukukçuyla doğrulanmalıdır.

## Mevzuat

| Konu | Açıklama | Durum |
|---|---|---|
| TÜRSAB | Seyahat acentesi üyeliği, hizmetin acente üzerinden satışı | Mevcut, doğrulanacak |
| Turizm taşımacılığı yetki belgesi | Sürücü ve araç bazında Ulaştırma Bakanlığı belgesi | Sürücü kaydında kontrol edilecek |
| Araç ticari plaka ve yetki | Araç bazında belge | Sürücü kaydında kontrol edilecek |
| KVKK | Kişisel verilerin işlenmesi, aydınlatma, açık rıza, veri talebi | Tasarımda kapsanıyor |
| GDPR | AB'deki müşteriler için ek gereksinimler | Tasarımda kapsanıyor |
| Mesafeli Sözleşmeler Yönetmeliği | Ön bilgilendirme, cayma hakkı istisnaları | Hukuki teyit bekliyor |
| e-Arşiv Fatura | GİB onaylı fatura zorunluluğu | Entegratör ile çözülecek |
| Sigorta mevzuatı | Tam iade garantisi ürününün yapısı | Hukuki teyit bekliyor |

## Veri güvenliği

- Yolcu kimlik ve pasaport bilgisi şifreli saklanır, U-ETDS ile bakanlığa bildirilir ve son yolculuktan 24 saat sonra silinir (K-94; K-17'nin yerini aldı). Panelde yalnızca son 3 hane görünür.
- Otel hesabı (K-96): vergi no şifrelidir; fatura ve iletişim bilgisi denetim kaydına değeriyle yazılmaz. Otel misafirin dökümünde kendi alış fiyatı görünmez. Hesap ekleme hızı sınırlıdır.
- Yaklaşan yolculuk telefonda şifreli saklanır; yolculuk bitince ve çıkışta silinir (K-102).
- Uçuş verisi yolculuk tamamlanınca silinir (K-31). Kuruma bildirim gerekiyorsa bildirimden sonra silinir.
- Kart verisi tutulmaz, ödeme sağlayıcının sayfası kullanılır.
- Hassas alanlar (telefon, e-posta, belge yolu, 2FA sırrı) alan düzeyinde şifrelenir. Anahtarlar şu an ortam değişkeninden okunur; KMS ile yönetim hedeftir, henüz kurulmadı (`docs/security/findings.md` MON-10, DB-08, DB-09). Kesin alış ve bırakış koordinatları şifresizdir (DB-04).
- K-83: hatalar ve alarmlar `incidents` tablosunda (ayrıntı maskelenmiş ve şifreli), rezervasyon adımları `booking_activities` tablosunda (yalnızca eklenebilir, konum yalnızca önemli anda ve şifreli) tutulur. Admin'de yalnızca admin ve operasyon görür; yolculuk geçmişi gerekçeyle açılır ve denetime düşer. Olay e-postası kişisel veri içermez; istemci hata raporları e-posta göndermez ve başlıkları sabittir. Silme talebinde olay anı konumları da boşaltılır. Konum admin'de koordinat olarak gösterilir, harita servisine gönderilmez. Loglarda telefon, e-posta ve gerçek yol yazılmaz; istek kimliği ve yol şablonu yazılır.
- Yazma işlemleri, girişler, belge ve sohbet görüntüleme ile güvenlik olayları `audit_logs` tablosuna yazılır. Rezervasyon detayını açan personel de yazılır (`booking.view`, kişi başına saatte bir; K-106). Kayıtlar veritabanı tetikleyicisiyle değiştirilemez; veritabanı sahibi rolü tetikleyiciyi atlatabilir (DB-02).
- Admin girişi 2FA ile korunur. Paylaşımlı admin hesabı yoktur.
- Sürücüye yalnızca karşılama için gereken bilgiler gösterilir. Yolcu adı, adres, kesin konum, not ve yazışma iptalde hemen, biten yolculukta 24 saat sonra gizlenir (K-106).
- Google Routes ve FCM gibi servislere yalnızca koordinat ve rota veya bildirim tokenı gönderilir, kimlik bilgisi gönderilmez.
- İstisna (K-62, hukuki teyit bekliyor, varsayılan kapalı): sohbet çevirisi açıksa mesaj metni Google Cloud Translation'a gider; telefon ve e-posta gönderilmeden maskelenir.
- Yedekleme hedefi: şifreli ve Türkiye'de. Yedekleme yapılandırması ve felaket kurtarma senaryosu henüz yok (DB-12, `acik_konular.md`).
- Güvenlik denetimi (2026-11-14): tehdit modeli, bulgular ve düzeltme planı `docs/security/` altındadır. Açık bildirimi: kök `SECURITY.md`.

## Veri saklama süreleri (K-83, taslak, hukukçu teyidi bekliyor)

Tek kaynak `backend/app/retention.py`; günlük görev (`retention.purge`) uygular. Şifreleme saklama süresinin yerine
geçmez (KVKK m.4, GDPR m.5).

| Veri | Süre | İşlem | Dayanak |
|---|---|---|---|
| Yolculuk geçmişi (`booking_activities`) | 2 yıl | Silinir | Uyuşmazlık ve şikâyet incelemesi |
| Olay anındaki konum (geçmiş ve `trip_events`) | 180 gün | Konum boşaltılır | Kanıtlı bekleme ve şikâyet |
| Denetim kaydı (`audit_logs`) | 2 yıl | Silinir | 5651 erişim kaydı, güvenlik incelemesi |
| Olay tekrarları (`incident_occurrences`) | 180 gün | Silinir | Teşhis |
| Olay (`incidents`, açık ya da çözülmüş) | Son görülmeden 1 yıl | Silinir | Teşhis, tekrar analizi |
| Biten oturumlar (`sessions`, IP içerir) | Bitişten 90 gün | Silinir | Güvenlik incelemesi |
| Uçuş bilgisi | Yolculuk tamamlanınca (bildirim gerekiyorsa bildirimden sonra) | Silinir | K-31 |
| Sohbet mesajları | Yolculuktan 30 gün | Silinir | K-50 |
| Şoförün sorun bildirimi (`trip_issues`: şifreli not, konum) ve yolda şoför değişiminin yeri | Yolculuktan 30 gün | Not ve konum boşaltılır | Yolculuğun sürdürülmesi, şikâyet incelemesi (K-101) |
| Şoförün boş dönüş onayı (`empty_leg_optins`) ve yaşadığı ilçe | Yolculuktan 30 gün; onay geri çekilince hemen | Silinir | Açık rıza (K-99) |
| SMS doğrulama kodları | 1 gün | Silinir | Kimlik doğrulama |
| Müşteri WhatsApp/SMS bildirim kaydı (`outbound_messages`, şifreli metin, numaranın kör dizini) | 30 gün | Silinir; müşteri silinince hemen | Teslim takibi ve SMS yedeği (K-92) |
| Maskeli arama kaydı (`call_sessions`, numara yok) | 180 gün | Silinir | Kötüye kullanım ve şikâyet incelemesi (K-92) |
| Yolcu kimlik bilgileri (`booking_passengers`, şifreli: ad, soyad, TC/pasaport no) ve sürücü T.C. no | Yolcu: son aktif bacaktan veya iptalden 24 saat sonra; müşteri silinince hemen (aynı anda U-ETDS kaydının bakanlık hata iletisi de boşaltılır, yolcu adı içerebilir). Sürücü: sürücü kaydı süresince | Silinir | U-ETDS bildirimi (K-94); süre hukukçu teyidi bekliyor |
| Rezervasyon, ödeme ve fatura | 10 yıl | Saklanır; silme talebinde kişisel alanlar anonimleşir (K-70) | VUK 253, TTK 82 |
| Müşteri hesabı | Son rezervasyondan itibaren belirlenecek süre | Henüz uygulanmadı | Hukukçu teyidi |
| Sürücü belgeleri | Sürücü aktif olduğu süre + yasal saklama süresi | Henüz uygulanmadı | Hukukçu teyidi |

## Müşteri hakları

- Aydınlatma metni, açık rıza ve pazarlama onayı ayrı alınır.
- Erişim, düzeltme ve silme talepleri için `data_requests` akışı kurulur.
- Yurt dışı müşteriler için GDPR haklarının karşılığı uygulanır.
- Erişim talebinde admin müşterinin verilerini tek tuşla JSON olarak indirir (K-87, `app/services/data_export.py`).

## Aktarılan taraflar

Erişim talebi dökümündeki liste (`data_export.RECIPIENTS`) ile aynı tutulur; yeni bir dış servis eklenince ikisi
birlikte güncellenir. Aydınlatma metninin 1.2 sürümü (2026-12-26, 12 dil) bu listeyi içerir; hukukçu onayı bekler.

| Alıcı | Aktarılan veri |
|---|---|
| Yolculuğu yapan sürücü | Yolcu adı, yolcu ve bagaj sayısı, alış ve bırakış adresi, uçuş bilgisi, müşteri notu, uygulama içi mesajlar (telefon paylaşılmaz) |
| PayTR | Ad, telefon, e-posta, IP adresi, ödeme tutarı (kart bilgisi yalnızca PayTR sayfasında) |
| Netgsm, Firebase | Telefon numarası ya da cihaz jetonu, bildirim metni |
| Netgsm WhatsApp Business, Meta (yurt dışı) | Uygulamasız müşteriye yolculuk bildiriminde telefon numarası, sürücü adı, araç ve plaka, rezervasyon kodu ve bağlantısı (K-92) |
| Netgsm Netsantral | Maskeli aramada müşteri ve sürücünün telefon numarası (iki taraf birbirinin numarasını görmez, K-92) |
| Google | Yazılan adres metni, rota koordinatları |
| AeroDataBox | Uçuş numarası ve tarih |
| Cloudflare (yurt dışı) | IP adresi ve bağlantı bilgisi; site ve uygulama trafiği üzerinden geçer (K-106 ile metne eklendi) |
| Ulaştırma ve Altyapı Bakanlığı (U-ETDS) | Yolcunun adı, soyadı, uyruğu, cinsiyeti, T.C. kimlik veya pasaport no; sürücünün adı ve T.C. kimlik no; araç plakası; güzergâh ve alış zamanı. Şirketin kurum hesabıyla, yasal yükümlülük gereği, alıştan önce otomatik (K-94) |
| Rezervasyonu yapan otel ya da villa (yalnızca otelin yaptığı rezervasyonda) | Rezervasyonun durumu, sürücünün adı ve aracı (K-96) |
