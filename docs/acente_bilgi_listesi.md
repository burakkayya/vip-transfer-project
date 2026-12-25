# Ortak Acenteden Alınacak Bilgi ve Belgeler

Platformun yasal ve ticari kurulumları (ödeme, fatura, SMS/WhatsApp, U-ETDS, mağazalar, KVKK) ortak seyahat acentesinin tüzel kişiliği üzerinden yapılır. Bu liste, acenteden **bir kerede** istenecek her şeyi ve her birinin hangi kurulumda kullanıldığını içerir. Son güncelleme: 2026-12-06.

Kurallar:
- Parolalar, e-Devlet şifreleri, kart bilgileri ve API anahtarları bu dosyaya ve repoya **yazılmaz**. Acente bunları ilgili sistemde kendisi girer ya da yalnızca sunucunun `.env` dosyasına girilir.
- Belgeler PDF olarak, güncel tarihli (son 3 ay) istenir. "Teyit" yazan maddeler hukukçu veya muhasebeciyle netleşecek (`hukukcu_sorulari.md`, `muhasebeci_sorulari.md`).
- Bütün kurumlarda **ticaret unvanı, adres ve VKN birebir aynı** yazılmalı (bir harf farkı PayTR, Meta ve Apple başvurularını geri çevirtir).

## 1. Şirket kimliği (her başvuruda kullanılır)

| # | Bilgi / belge | Kullanıldığı yer |
|---|---|---|
| 1.1 | Tam ticaret unvanı (sicildeki yazımıyla, kısaltmasız) | Her yer; `web/lib/site.ts` `legalName` |
| 1.2 | Kısa unvan / marka adı ilişkisi ("Getaway Transfers" markasının acente adına kullanılacağına dair yazı veya sözleşme maddesi) | Meta görünen ad, SMS başlığı, mağaza yayıncı adı |
| 1.3 | Şirket türü (Ltd., A.Ş., şahıs) | PayTR, muhasebe |
| 1.4 | Vergi kimlik numarası (VKN) ve vergi dairesi | PayTR, e-Arşiv, Netgsm, İYS, Google/Apple faturası |
| 1.5 | MERSİS numarası | Web alt bilgisi, mesafeli satış metni (`site.ts` `mersis`) |
| 1.6 | Ticaret sicil numarası ve sicil müdürlüğü | Yasal metinler, PayTR |
| 1.7 | Oda kaydı (TSO/İTO) ve faaliyet belgesi (son 3 ay) | PayTR, Netgsm, Meta doğrulaması |
| 1.8 | NACE kodu (79.11 / 79.12 seyahat acentesi; taşımacılık kodu varsa o da) | PayTR sektör kaydı |
| 1.9 | Kanuni merkez adresi (tebligat adresi) ve varsa şube adresi | Yasal metinler, mağazalar, Meta |
| 1.10 | Sabit telefon (Meta ve Apple bu numarayı arayarak doğrulayabilir) | Meta, Apple, Google Play |
| 1.11 | Kurumsal e-posta (alan adlı) ve KEP adresi | KVKK başvuru kanalı, VERBİS, resmi yazışma |
| 1.12 | Vergi levhası (güncel yıl) | PayTR, Netgsm, Meta |
| 1.13 | Ticaret sicil gazetesi: kuruluş ve son yönetim/temsil değişikliği | PayTR, Netgsm, Meta, Apple (gerekirse) |
| 1.14 | İmza sirküleri (yetkilinin) | PayTR, Netgsm, sözleşmeler |
| 1.15 | Ortaklık yapısı ve gerçek faydalanıcı (%25 ve üzeri pay sahipleri: ad, uyruk, pay oranı) | PayTR (MASAK/KYC) |

## 2. Yetkili kişi(ler)

Her başvuruda imza ve doğrulama yapacak kişi. Mümkünse iki kişi (asıl + yedek).

| # | Bilgi | Kullanıldığı yer |
|---|---|---|
| 2.1 | Ad soyad, unvan (müdür / yönetim kurulu üyesi), imza yetkisinin kapsamı (münferit / müşterek) | Tüm başvurular |
| 2.2 | Kimlik kartı ön-arka (renkli) | PayTR, Netgsm, Apple D-U-N-S |
| 2.3 | Cep telefonu ve e-posta (kişisel, doğrulama kodları buraya gelir) | PayTR, Meta, Apple, Google |
| 2.4 | e-Devlet'e şirket adına girebilme (yetkili kişi olarak) | U-ETDS kurum kullanıcısı, VERBİS, İYS, ETBİS |
| 2.5 | Elektronik imza veya mali mühür (varsa) | e-Arşiv, KEP, Netgsm e-sözleşme |
| 2.6 | KVKK irtibat kişisi (ad, T.C. no, iletişim; VERBİS'e yazılır) | VERBİS |

## 3. Turizm ve taşımacılık belgeleri

| # | Bilgi / belge | Kullanıldığı yer |
|---|---|---|
| 3.1 | Seyahat acentası işletme belgesi: belge no, grubu (A grubu olmalı), veriliş tarihi | Web alt bilgisi, mesafeli satış, PayTR |
| 3.2 | TÜRSAB üye/belge numarası ve TÜRSAB doğrulama bağlantısı / QR kodu | Web alt bilgisi (`site.ts` `tursabNo`), PayTR |
| 3.3 | Acentenin taşımacılık yetki belgesi (D2 vb.): türü, numarası, geçerlilik tarihi | U-ETDS bildirimi (K-94) |
| 3.4 | Yetki belgesine kayıtlı taşıt listesi (taşıt kartları) | Teyit: U-ETDS'de bildirilen aracın acentenin yetki belgesinde kayıtlı olması gerekiyor mu? Gerekiyorsa sürücü araçlarının nasıl ekleneceği |
| 3.5 | Sözleşmeli/bağımsız sürücülerle çalışma modelinin belgesi (sürücülerin kendi D2'leri mi, acente adına mı taşıdığı) | Hukukçu teyidi; sürücü sözleşmesi |
| 3.6 | Zorunlu sigortalar: seyahat acentası mesleki sorumluluk (varsa), koltuk ferdi kaza (araç sahibinde), poliçe örnekleri | Sürücü belge listesi (K-78), müşteri sözleşmesi |

## 4. Banka hesapları

| # | Bilgi | Kullanıldığı yer |
|---|---|---|
| 4.1 | TRY IBAN (hesap sahibi adı unvanla birebir) | PayTR TL ödemeleri, sürücü hakediş ödemeleri |
| 4.2 | EUR IBAN (döviz hesabı) ve SWIFT/BIC | PayTR EUR tahsilatı (K-11, K-13) |
| 4.3 | Banka ve şube adı, hesap cüzdanı / banka yazısı | PayTR |
| 4.4 | Sürücülere toplu ödeme için bankanın toplu ödeme (dosya) hizmeti var mı, dosya biçimi | Admin hakediş banka dosyası |

## 5. Ödeme: PayTR (ve yedek iyzico)

Acente başvurur; belgeler 1. ve 4. bölümden.

- [ ] Başvuru: paytr.com > Mağaza başvurusu (sektör: seyahat acentesi / turizm).
- [ ] Web sitesinin başvuru şartları (kontrol edilir): alt bilgide unvan, adres, telefon, e-posta, MERSİS, TÜRSAB no; mesafeli satış sözleşmesi, ön bilgilendirme, iptal-iade, KVKK ve çerez sayfaları erişilebilir (hukukçu onaylı).
- [ ] Mağaza onayından sonra: **Mağaza Paneli > Bilgi**'den Merchant ID, Merchant Key, Merchant Salt. Bunlar yalnız sunucu `.env`'ine girilir.
- [ ] Bildirim URL'si: `https://api.getawaytransfers.com/api/v1/payments/paytr/callback`.
- [ ] Yazılı teyitler: EUR tahsilatın EUR hesaba geçtiği; iade ve kısmi iade; alt üye işyeri / split ödeme açılabiliyor mu (sürücü ödemeleri için); komisyon oranları (yurt içi, yurt dışı kart).
- [ ] Hibrit ödeme (K-95) ve kart fiyatı farkı için PayTR'nin sektör kuralı (hukukçu sorusu 18 ile birlikte).
- [ ] Yedek: iyzico başvurusu aynı belgelerle; desteklenen para birimleri yazılı.

## 6. Fatura: e-Arşiv / e-Fatura

- [ ] Acente e-Fatura/e-Arşiv mükellefi mi; hangi entegratörü kullanıyor (ör. Logo, Foriba/Sovos, Uyumsoft, GİB portal).
- [ ] Entegratör API erişimi (kullanıcı/anahtar acentenin hesabından; sunucu `.env`'ine girilir) ve fatura seri ön eki.
- [ ] Muhasebeci iletişim bilgileri (ad, ofis, e-posta, telefon).
- [ ] Muhasebe teyitleri (`muhasebeci_sorulari.md`): hibrit ödemede faturalanacak tutar (madde 15), otel kanalı (16), sürücü hakedişinde stopaj/belge (10, 14).

## 7. SMS, WhatsApp ve santral: Netgsm

Belgeler 1. bölümden; abonelik sözleşmesini yetkili imzalar.

- [ ] Netgsm kurumsal abonelik (unvan, VKN, vergi levhası, imza sirküleri, yetkili kimliği).
- [ ] **SMS başlığı** başvurusu: başlık adı (ör. `GETAWAY`). Başlık unvanda geçmiyorsa marka tescil belgesi ya da marka kullanım izni istenir (bkz. 12.1).
- [ ] **İYS** kaydı (İleti Yönetim Sistemi, VKN ile, e-Devlet'ten yetkili) ve Netgsm'in İYS hizmet sağlayıcı olarak yetkilendirilmesi. Pazarlama iletisi ve dönüş kuponu (K-98) için zorunlu.
- [ ] **WhatsApp Business API** (Netgsm üzerinden, Meta):
  - Meta Business hesabı ve **işletme doğrulaması**: yasal unvan, adres, telefon, web sitesi, vergi levhası veya sicil gazetesi.
  - Alan adı doğrulaması (DNS TXT kaydı; Cloudflare'den biz ekleriz).
  - WhatsApp için ayrılacak **telefon numarası** (başka bir WhatsApp hesabında kayıtlı olmamalı; SMS veya sesli arama alabilmeli).
  - Görünen ad ("Getaway Transfers"; unvanla ilişkisi 1.2'deki belgeyle gösterilir), profil logosu (640×640), kısa açıklama, kategori (Seyahat).
- [ ] **Netsantral** (maskeli arama, K-92): sanal santral numarası (0850 veya şehir numarası), API alt kullanıcısı, yurt dışı arama yetkisi açık.
- [ ] Netgsm'de API erişimi ve üretim sunucusunun çıkış IP'sinin tanımlanması (sunucu alınınca biz veririz).

## 8. U-ETDS (Ulaştırma ve Altyapı Bakanlığı) — K-94

- [ ] Yetkili, e-Devlet'te şirket adına **U-ETDS > kurum (web servis) kullanıcısı** oluşturur. Kullanıcı adı ve parola yalnız sunucu `.env`'ine girilir.
- [ ] **U-ETDS IP Tanımlama**: üretim sunucusunun çıkış IPv4 adresi (biz veririz).
- [ ] Bildirimde kullanılacak yetki belgesi bilgileri (3.3) ve taşıtların durumu (3.4).
- [ ] Bakanlığın "tarifesiz (arızi) yolcu taşımacılığı kurum entegrasyonu" teknik dokümanı ve test/canlı WSDL adresleri (acente kurum kullanıcısıyla erişebiliyorsa bize iletir; site dışarıdan açılmadı).
- [ ] Bütün sürücülerin T.C. kimlik numaraları (admin paneline girilir; acente değil sürücüden alınır, bilgi olsun diye).

## 9. KVKK ve e-ticaret kayıtları

- [ ] **VERBİS** kaydı (veri sorumlusu olarak acente mi, ayrı şirket mi: hukukçu teyidi). Gerekli: KEP adresi (1.11), irtibat kişisi (2.6), işlenen veri kategorileri (kimlik, iletişim, konum, finans, yolcu pasaport/T.C. no), yurt dışı aktarımlar (Google, Meta/WhatsApp, Firebase, AeroDataBox).
- [ ] KVKK başvuru kanalları: `kvkk@` e-posta, KEP, posta adresi (aydınlatma metnine yazılır).
- [ ] **ETBİS** (Ticaret Bakanlığı Elektronik Ticaret Bilgi Sistemi) kaydı: alan adı ve şirket bilgisi; kayıt sonrası verilen doğrulama kodu/logosu siteye eklenir.
- [ ] Platform ile acente arasındaki veri sorumlusu / veri işleyen ilişkisi (sözleşme maddesi; bkz. 13).

## 10. Mobil uygulama mağazaları

Mağazada yayıncı adı acentenin unvanı olur; kuruluş (organization) hesabı gerekir.

- [ ] **D-U-N-S numarası** (Dun & Bradstreet; ücretsiz, başvurudan ~5-14 gün). Başvuruda: unvan, adres, telefon, yetkili kişi, web sitesi. Apple ve Google ikisi için de kullanılır.
- [ ] **Apple Developer Program (Organization)**: D-U-N-S, unvan (D-U-N-S kaydıyla birebir), web sitesi (alan adlı), yetkilinin Apple Kimliği (iki adımlı doğrulama açık), imza yetkisi beyanı; 99 $/yıl şirket kartıyla. Apple yetkiliyi telefonla arayabilir.
- [ ] **Google Play Console (Organization)**: D-U-N-S, kuruluş adresi ve telefonu, iletişim e-postası, yetkili kimlik doğrulaması; 25 $ tek seferlik.
- [ ] Mağaza sayfası için: destek e-postası, gizlilik politikası adresi, mağaza açıklamasında görünecek unvan.
- [ ] Sürücü uygulaması arka plan konumu için Google Play konum izni beyanı ve kısa video (biz hazırlarız; hesap acentede).

## 11. Alan adı, e-posta ve altyapı

- [ ] `getawaytransfers.com` tescil sahibi kim (acente mi, kişi mi). Acente adına olması ya da kullanım izni Meta/Apple doğrulamasını kolaylaştırır.
- [ ] Kurumsal e-posta adresleri: `info@`, `kvkk@`, `security@`, `destek@` (Cloudflare Email Routing veya acentenin e-posta altyapısı).
- [ ] Destek hatları (K-92, admin Ayarlar): müşteri destek telefonu, WhatsApp destek numarası, çalışma saatleri; sürücü operasyon telefonu ve WhatsApp'ı.
- [ ] Canlı sunucu ve Google Cloud faturalarının hangi unvana kesileceği (fatura profili: unvan, VKN, adres) ve ödeme kartı (acente kendisi girer).

## 12. Marka ve görseller

- [ ] **Marka tescili**: "Getaway Transfers" TÜRKPATENT başvurusu var mı, kimin adına; yoksa acentenin markayı kullanma izni (SMS başlığı ve Meta için gerekli olabilir).
- [x] Logo dosyaları (SVG ve 1024×1024 PNG): `docs/logo/` (K-100); profil logosu 640×640 `docs/logo/profil-640.png`. Kurumsal renkler `DESIGN.md`.

## 13. Sözleşmeler ve iş modeli (hukukçu ile)

- [ ] Platform ile acente arasındaki hizmet/aracılık sözleşmesi: tarafların rolleri, komisyon (%25, K-95), tahsilatın kimin hesabına geldiği, fatura akışı, sürücü ödemeleri, müşteri şikâyet ve iade sorumluluğu, U-ETDS bildirim sorumluluğu, KVKK rolü, sözleşmenin bitişinde veri ve hesapların (PayTR, Meta, mağaza, alan adı) devri.
- [ ] Sürücü iş ortaklığı sözleşmesi şablonu (hangi tüzel kişi adına; bağımsız sürücü modeli, K-01).
- [ ] Müşteri sözleşmeleri: mesafeli satış ve ön bilgilendirme metinlerinde satıcı olarak acentenin bilgileri.
- [ ] Otel/villa partner sözleşmesi şablonu (K-96).
- [ ] Tam iade garantisi (K-15) için sigorta/hukuk yapısı.

## 14. Acenteye sorulacak kısa sorular

1. Platformda satıcı/hizmet sağlayıcı olarak doğrudan acente mi görünecek, yoksa ayrı bir şirket kurulup acente aracı mı olacak?
2. Acentenin mevcut bir PayTR / iyzico / sanal POS hesabı var mı, yeni mağaza mı açılacak?
3. Acente e-Fatura mükellefi mi, entegratörü kim?
4. Acentenin kendi U-ETDS kullanımı var mı (başka araçlarla bildirim yapıyor mu)? Sürücü araçları acentenin yetki belgesine eklenecek mi?
5. Acentenin mevcut bir Meta Business / WhatsApp Business hesabı ya da Netgsm aboneliği var mı (yeniden kullanılabilir)?
6. D-U-N-S numarası var mı?
7. KEP adresi ve VERBİS kaydı var mı?
8. "Getaway Transfers" markası için tescil ya da izin durumu?
