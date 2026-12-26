# Hukukçuya sorulacaklar

Görüşmede tek seferde sorulmak üzere toplanan sorular. Yanıt gelince ilgili madde `docs/kararlar.md`'ye karar olarak
yazılır ve buradan "Yanıtlandı" bölümüne taşınır. Kaynak madde parantez içinde.

## KVKK ve kişisel veri

1. **Saklama süreleri** (K-83, `docs/yasal_ve_guvenlik.md`): yolculuk geçmişi 2 yıl, konum 180 gün, denetim kaydı
   2 yıl, oturum 90 gün uygun mu? Ödeme ve iade ile ilgili denetim kayıtları için 10 yıl gerekir mi?
2. **Sürücü verisi** (SEC-DATA-6): ayrılan sürücünün kimlik, ehliyet, adli sicil, D2, ruhsat, sigorta belgeleri ve
   konum/yolculuk kayıtları ne kadar saklanır? Şu an hiçbiri silinmiyor (kullanıcı kararı, 2026-11-30: süre
   belirlenene kadar silme yok).
3. **Müşteri hesabı ve rezervasyon kayıtları** (acik_konular): silme talebinde kişisel alanlar siliniyor, tutar ve
   tarih saklanıyor. Fatura ve rezervasyon kaydı için yasal süre nedir? Silinmeden önce hangi alanlar tutulmalı?
4. **Erişim talebi (KVKK m.11)** (SEC-DATA-5, K-87): admin müşterinin verilerini tek tuşla JSON dosyası olarak
   indiriyor. Bu biçim yeterli mi, okunabilir bir PDF de gerekir mi? Dosya müşteriye hangi kanaldan (e-posta,
   şifreli arşiv) iletilmeli, talep edenin kimliği nasıl doğrulanmalı?
5. **Yurt dışına aktarım (KVKK m.9):**
   - Sohbet çevirisi Google Cloud Translation'a mesaj metni gönderir (kapalı; `GETAWAY_TRANSLATION_PROVIDER=off`).
   - Adres araması ve rota koordinatları Google'a gider.
   - Uçuş durumu sorgusu AeroDataBox'a yalnızca uçuş numarası ve tarih gönderir.
   Aydınlatma metni yeterli mi, açık rıza gerekir mi?
6. **Sürücü uygulamasında arka plan konumu** (K-52) ve sürücü fotoğrafının yolcuya gösterilmesi (K-81): sürücü
   aydınlatma metnine eklenecek ifade.
7. **Yedekler** (SEC-DATA-3): silinen kişinin verisi 14 güne kadar şifreli yedekte kalıyor. Bu süre ve "yedekten geri
   dönülürse silmeler yeniden uygulanır" kuralı aydınlatma metninde nasıl anlatılmalı?

## Yasal metinler ve şirket bilgileri

8. Web yasal metinlerinin 1.2 sürümü (2026-12-26; KVKK aydınlatma, mesafeli satış ön bilgilendirme, iptal politikası,
   çerez politikası; projenin son haline göre yeniden yazıldı, 12 dil).
   Şirket unvanı, adres, telefon, TÜRSAB ve MERSİS numarası (`web/lib/site.ts` yer tutucuları).
   - **Cayma hakkı:** metin artık yolcu taşımayı Mesafeli Sözleşmeler Yönetmeliği m.2/2 kapsam dışı hükmüne, şoförlü
     günlük kiralamayı m.15'teki belirli tarihte ifa istisnasına dayandırıyor (1.1'de ikisi için de m.15 yazıyordu). Doğru mu?
   - **Hukuki sebepler:** her amaç KVKK m.5/2'nin bir bendine bağlandı (c, ç, e, f). Eşleştirme doğru mu?
   - **Sürücünün adli sicil belgesi** özel nitelikli veridir (KVKK m.6). Hangi işleme şartına dayanır, açık rıza gerekir
     mi, belge değerlendirmeden sonra silinmeli mi (şu an silinmiyor)?
   - **Yurt dışı aktarım (m.9):** Google, Meta ve Cloudflare'e düzenli aktarım var. Standart sözleşme ve Kurum'a bildirim
     gerekir mi? Metin aktarımı söylüyor, dayanağını söylemiyor.
9. Yeni dillerdeki (fr, es, it, zh, ja, ar) yasal metin çevirilerinin kontrolü; "çeviri doğrulanmadı" notu yeterli mi?
10. Veri talebi formunda hakların kısa açıklaması (her talep türü için bir cümle).
11. İptal metninde 3. kademe "iade yapılmaz" ifadesi (K-14) uygun mu?

## Sürücü ve işletme

12. **Sürücü belge listesi** (K-78): kimlik, ehliyet, adli sicil, D2 yetki belgesi, TÜRSAB belgesi; araç için ruhsat,
    muayene, kasko, trafik sigortası. SRC belgesi ve turizm yetki belgesi zorunlu mu?
13. **Bahşiş** (K-75): bahşişin %25'i şirkette kalıyor (K-95); müşteri metni "toplamınıza eklenir ve sürücünüze iletilir"
    diyor. Tüketici mevzuatı açısından bu ifade yeterli mi?
14. **Rötar bildirimi** (K-84): gelen uçuş gecikince müşteriye "inişiniz yaklaşık HH:MM görünüyor, sürücünüz
    bekleyecek" şeklinde yumuşak bildirim gidiyor (kalkış uçuşları takip edilmiyor). Bildirim yanlış çıkarsa (uçuş
    verisi hatalı, sürücü bekleyemedi) sorumluluk doğurur mu? Metne bir uyarı cümlesi eklenmeli mi?
15. **SMS ve ileti izni (İYS):** ödeme bağlantılı SMS (`booking_created_admin`) ve hizmet bildirimleri ticari ileti
    sayılır mı?

16. **Rezervasyon ön süresi (K-91):** transferde anlık çağırma yapılamaz, rezervasyon alış saatinden en az 2 saat önce
    yapılır (K-94). Dayanak düzenleme nedir, süre tüm hizmet türleri için mi (havalimanı karşılaması, şehir içi, günlük kiralama)?
    Süre sınırı kaç saat olmalı, mevzuat değişirse güncelleme yükümlülüğü ve müşteriye bildirim metni?

17. **WhatsApp bildirimi ve maskeli arama (K-92):** uygulamasız müşteriye yolculuk bildirimi WhatsApp (Meta, yurt dışı)
    ile gider, olmazsa SMS. Aydınlatma metnine eklenecek madde; yurt dışı aktarım için açık rıza gerekir mi?
    Rezervasyonla ilgili bilgilendirme (utility) iletisi ticari elektronik ileti sayılır mı (İYS)? Maskeli aramada
    santral sağlayıcısının (Netgsm) arama kayıtları ve bizim numarasız arama kaydımız (180 gün) için yükümlülükler?

## B2B/B2C modülleri (2026-12-05)

18. **Standart ve Plus paketi (K-95, K-104):** Standart: %25 kapora kartla, kalanı araçta şoföre nakit euro. Plus: tamamı
    kartla, normal fiyat + %10; karşılığında 24 saate kadar tam iade ve daha uzun ücretsiz bekleme. 5464 s. Kanun m.17
    kartla ödemede ek ücreti yasaklıyor. Plus yalnızca kartla alınabildiği için fark yine de kart farkı sayılır mı?
    a) Para birimi (32 sayılı Karar, 2008-32/34 sayılı Tebliğ m.8; K-105): telefonu +90 olan müşteri iki pakette de TL,
       diğer herkes euro görür ve öder. Şunlar uygun mu?
       - Türkiye'de yerleşik olup yabancı numara kullanan müşteriden euro alınması.
       - Giriş yapmamış ziyaretçiye (Türkiye'den olsa da) euro fiyat gösterilmesi (Fiyat Etiketi Yönetmeliği m.9).
       - Türkiye'deki otelin (iki taraf da yerleşik) euro ödemesi (K-96). Yasaksa otel panelini de TL yapmamız gerekir.
    b) Uçuş iptalinde müşteriye tam iade yerine yeni tarih ya da yeni uçuş sunuluyor, kendi iptalinde normal kademe
       uygulanıyor (K-102). Metin bunu yeterince açık söylüyor mu?
    c) Gidiş-dönüşte biri iptal edilince indirim iadeden düşülüyor (K-103). Uygun mu?
19. **U-ETDS ve TÜRSAB (K-94):** bildirim şirket hesabıyla, alıştan 2 saat önce. Danıştay'ın 2 saat şartını durdurma kararı
    (TÜRSAB, Mart 2026) güncel mi? Yolcu kimlik/pasaport bilgisi ne kadar saklanmalı (şu an yolculuktan 24 saat sonra
    silinir)? U-ETDS dışında TÜRSAB'a sefer bazlı bildirim yükümlülüğü var mı? Aydınlatma metnine eklenecek madde?
20. **Otel kanalı (K-96):** otel misafirden fiyatı (kendi %10 payı dahil) nakit alır, platforma kartla öder. Otelin bu
    satışı yapması için belge (acente yetkisi) gerekir mi? Misafire karşı sorumluluk kimde? Sözleşmenin alıcısı otel;
    misafirin aydınlatılması ve bilgilerinin aktarımı için otel hangi onayı almalı?
21. **Dönüş kuponu (K-98):** onaylı müşteriye e-posta/WhatsApp ile %5 kupon ticari elektronik ileti; İYS kaydı ve onay metni.
    Kuponun yalnızca onay sayfasında gösterilmesi ileti sayılır mı? Bizim kaynaklı iptalde hizmet iletisinin içinde verilen
    %5 özür kuponu iletiyi ticari yapar mı (K-102)?
22. **Sonradan eklenen yolcu (K-94, K-103):** alış saatinden sonra eklenen yolcunun U-ETDS'ye ayrıca bildirilmesi gerekir mi?

## Yanıtlandı

(Henüz yok.)
