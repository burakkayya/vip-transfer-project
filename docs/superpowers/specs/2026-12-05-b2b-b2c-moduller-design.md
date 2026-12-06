# B2C hibrit ödeme, otel/villa portalı ve operasyon modülleri: tasarım

Tarih: 2026-12-05. Durum: kullanıcı kararları alındı, tasarım onayı bekliyor. Kararlar: K-94 ... K-99 (`docs/kararlar.md`).

## 1. Amaç

- Vergi ve POS maliyetini düşürmek: müşterinin yalnızca platform payını (%25) kartla ödediği, kalanını araçta şoföre nakit verdiği **hibrit ödeme** varsayılan olur.
- Yeni satış kanalı: otel ve villa resepsiyonlarının kendi misafirlerine %10 hizmet payıyla transfer sattığı **partner portalı**.
- Ek gelir ve doluluk: tek yön müşteriye **dönüş kuponu**, şoförün boş dönüşünü dolduran **boş dönüş önceliği**.
- Mevzuat: **U-ETDS** bildirimi ve en az 2 saat önceden rezervasyon.
- Havalimanında şoför ile müşterinin kolay buluşması.

**Kapsam dışı (sonra konuşulacak):** geçiş ücretleri (köprü, tünel, otoyol, havalimanı girişi ve otopark). Araştırma notu `acik_konular.md` en üstte.

**Anti-hedefler:** şoförün otel payını ya da kart fiyatını görmesi; onaysız müşteriye ticari ileti; kimlik verisinin gereğinden uzun tutulması.

## 2. Mevcut yapı (dokunulan yerler)

- Fiyat: `services/quotes.py`, `pricing_rules` (km x 1,10 € x araç çarpanı, min 60 €, 5'e yuvarlama). Fiyat ve komisyon oranı rezervasyonda dondurulur (`bookings.commission_rate`, `commission_rule_id`).
- Komisyon: `commission_rules` genel kural %20 (K-75).
- Nakit: K-84 akışı (`bookings.cash_by_driver`, `driver_receivables`, yolculuk sonunda `surucu_nakit` ödeme kaydı). Şu an yalnızca admin manuel ve tek yön.
- Ödeme: `payments` (PayTR, `purpose`), iade `refunds`, K-14 kademeleri `cancellation_policies`.
- Kimlik: `users.kind` (staff, customer, driver), personel e-posta+parola+2FA. Sürücü paneli `driver.` alan adında aynı web uygulaması (K-90).
- Bildirim: WhatsApp/SMS/push (K-92), e-posta (K-83). Maskeli arama ve sohbet var (K-50, K-92).
- Buluşma: `meeting_guides` (havalimanı + terminal başına fotoğraflı adımlar, K-62).
- Kural: `services/booking_rules.py` `LEGAL_MIN_LEAD_HOURS = 1` (K-91).

## 3. Modüller

### 3.1 En az 2 saat ve U-ETDS (K-94) — sıra 1

**Kurallar**
- `LEGAL_MIN_LEAD_HOURS` 2 olur. Admin ayarı (`scheduled_min_lead_hours`) yalnızca daha uzun süre verebilir. Kullanıcıya görünen metinler 12 dilde güncellenir.
- U-ETDS bildirimi **şirketin hesabıyla**, alıştan `uetds_submit_before_minutes` (varsayılan 120, admin ayarı) önce otomatik yapılır. Danıştay kararıyla 1 saat yeterli görünüyor (TÜRSAB, Mart 2026); ayar bunun için tutulur.
- Ayrı bir "TÜRSAB bildirimi" sistemi bulunamadı. Hukukçuya sorulur; bulunursa ek bir sağlayıcı olarak eklenir.
- Yolcu kimlik bilgileri **rezervasyonda zorunlu**: her yolcu için ad soyad, uyruk, TC kimlik no (TC uyruklu) ya da pasaport no, gerekiyorsa cinsiyet. Kesin alan listesi U-ETDS teknik dokümanından alınır. Saklama süresi hukukçuya sorulur; o zamana kadar yolculuktan 24 saat sonra silinir (K-17 değişir).
- Alıştan 3 saat önce atanmamış iş admin'e alarm olarak gider (panel + e-posta). 2 saat kala bildirim yapılamamışsa iş kırmızı işaretlenir; atama yapılınca bildirim hemen gider.

**Veri**
- `booking_passengers` (bacağa değil rezervasyona bağlı; `full_name`, `nationality`, `id_number` şifreli + kör dizin yok, `gender`, `purge_at`).
- `uetds_submissions` (bacak, durum, sağlayıcı referansı, hata, deneme sayısı, zaman).

**Backend**
- Sağlayıcı `providers/uetds.py` (sahte + gerçek web servisi). ARQ dakikalık görev: bildirim zamanı gelmiş, atanmış bacakları gönderir; şoför ya da araç değişirse güncelleme ya da iptal gönderir.
- Gerçek web servisi bağlantısı için şirketin U-ETDS kullanıcı bilgileri gerekir (canlıda girilir, `hesap_kurulumu.md`).

**Ön yüz**
- Web, mobil müşteri ve admin manuel rezervasyonda yolcu kimlik formu. Admin'de U-ETDS durum rozeti ve "Atanmamış işler" alarmı.

### 3.2 Hibrit ödeme ve %25 komisyon (K-95) — sıra 2

**Fiyat**
- Mevcut formülün sonucu **hibrit fiyatıdır** (normal fiyat, P).
- **Tamamı kartla** fiyatı = P x 1,10, 5'e yuvarlanır. Kullanıcı kararıyla müşteriye "kart fiyatı" ana fiyat olarak gösterilir, hibrit "%10 indirimli" olarak sunulur (hukuki not 5.1).
- Hibrit: kapora = P x 0,25 (5'e yuvarlanmaz, kuruşa yuvarlanır; tutar ödeme ekranında açıkça yazar), kalan P x 0,75 araçta şoföre **EUR nakit**.
- Komisyon **%25** olur (yeni `commission_rules` sürümü). Şoför hakedişi her ödeme türünde **P x 0,75**. Kart farkı (P x 0,10) platformda kalır.

**Ödeme türleri** (`bookings.payment_plan`): `full_card`, `hybrid`, `partner_card` (otel), `manual` (mevcut admin akışları).
- Yeni alanlar: `card_amount` (kartla tahsil edilecek), `cash_amount` (araçta şoföre), `deposit_rate` (dondurulur, 0,25).
- Hibrit her zaman EUR. TL'li müşteri (Türkiye) hibrit seçerse para birimi EUR olur; tam kart seçeneğinde mevcut TL davranışı sürer.

**Kapsam**
- Tek yön ve gidiş-dönüş transfer: her bacakta o bacağın nakdi o bacağın şoförüne.
- Günlük kiralama: kapora alınır, kalan tutarın tamamı **ilk gün** şoföre nakit verilir; hibrit seçilen günlük kiralamada tüm günler **aynı şoföre** atanır (atama ve havuz bunu zorlar).

**Yolculuk sonu ve muhasebe**
- Hibritte şoför hakedişi = nakit tutarı; şoföre ayrıca ödeme oluşmaz, alacak da oluşmaz (kapora = platform payı). Nakit için `surucu_nakit` ödeme kaydı tutulur (K-84 ile aynı).
- Fatura: platform yalnızca kendi payını faturalar; şoför kendi payını kendisi belgeler, sistem takip etmez (kullanıcı kararı; muhasebeci teyidi 5.2).

**İptal ve gelmedi**
- İptal: K-14 kademeleri **kaporaya** uygulanır; nakit kısım zaten alınmamıştır.
- Yolcu gelmedi: kapora iade edilmez. Şoföre ne ödeneceğine admin karar verir (K-88'deki nakit iş gelmedi ekranı genişletilir, en çok kapora kadar).

**Ön yüz**
- Arama sonucunda kart fiyatı (110 €). Ödeme adımında iki seçenek, hibrit varsayılan seçili: "Hibrit: %10 indirimli 100 € — 25 € şimdi kartla, 75 € araçta şoföre nakit (EUR)" ve "Tamamı kartla: 110 €".
- Rezervasyon detayı, onay SMS'i ve WhatsApp şablonlarında "Araçta şoföre ödenecek: 75 €". Şoför iş kartında "Nakit tahsil: 75 €" (müşterinin ödediği toplam ve kart fiyatı gösterilmez).

### 3.3 Otel/villa partner portalı (K-96) — sıra 3

**Ticari model (kullanıcı kararı)**
- Otel misafirden 110 €'yu (kendi payı dahil) **kendisi nakit tahsil eder**, sistemde **kart fiyatıyla** (normal fiyat x 1,10) **tamamını kartla** öder. Örnek: normal 100 €, otel kartla 110 € öder, misafire 121 € gösterilir.
- Otel payı varsayılan **%10** (otel kart fiyatı üzerine), admin otel bazında değiştirir, rezervasyonda dondurulur. Platform otele para ödemez; otel kendi payını misafirden alır.
- Şoför hakedişi normal fiyattan (%75), her kanalda aynı.

**Kimlik ve yetki**
- `UserKind.PARTNER`. Giriş **e-posta + parola, 2FA yok** (kullanıcı kararı). Personel girişindeki kaba kuvvet kilidi (K-64) ve oturum çerezi kuralları uygulanır.
- Roller: `partner_manager` (personel ekler, tüm otel rezervasyonları, dökümler), `partner_reception` (arar, rezervasyon yapar, kendi yaptıklarını görür). Her işlemde yapan kullanıcı kaydedilir.
- Hesap yalnızca admin tarafından açılır (otel kaydı + ilk yönetici; yönetici kendi personelini ekler).

**Veri**
- `partners` (ad, tür `otel`/`villa`, `markup_rate`, iletişim, fatura bilgileri, durum).
- `partner_users` (partner, kullanıcı, rol).
- `bookings`: `partner_id`, `partner_user_id`, `partner_markup_rate`, `partner_sale_amount` (misafirin gördüğü fiyat; yalnızca otele gösterilir).

**Akış**
- `partners.getawaytransfers.com` (geliştirmede `partners.localhost`), `driver.` ile aynı Host ayrımı (K-90), ayrı çerez adı.
- Arama → iki fiyat: "Bize ödeyeceğiniz: 110 €" ve "Misafir fiyatı: 121 € (kazancınız 11 €)". **Müşteri Görünümü** anahtarı tek tuşla yalnızca "121 €" gösterir (ekranda net fiyat ve kazanç gizlenir; seçim tarayıcıda hatırlanır).
- Misafir telefonu zorunlu (şoför kartı, WhatsApp, maskeli arama misafire gider). Misafir hesabı telefonla otomatik oluşur (admin manuel rezervasyondaki gibi, doğrulanmamış).
- Ödeme otelin kartıyla PayTR; iptal K-14 ile otelin kartına iade.
- Yönetici ekranı: rezervasyon listesi, aylık döküm (otelin ödediği, misafire sattığı, kazancı), personel yönetimi.
- Admin: Partnerler ekranı (oluştur, oran, durum, kullanıcılar), rezervasyon listesinde kanal filtresi.

### 3.4 Havalimanı buluşma noktası (K-97) — sıra 4

- Uber'in bölge → terminal → numaralı/harfli buluşma noktası modeli. `meeting_guides`'a `meeting_point_lat/lng`, `meeting_point_label` (12 dil, ör. "Gelen yolcu çıkışı, Kapı 8 önü"), `driver_wait_note` eklenir.
- 10 havalimanı (AYT, GZP, DLM, BJV, IST, SAW, ESB, ADB, NAV, ASR) için terminal bazında koordinat ve metin seed'i hazırlanır (kamu bilgisinden; admin düzeltir). **Fotoğrafsız başlanır**, fotoğraflar sonra admin'den eklenir.
- Müşteri (web ve mobil): uçuş inince ya da "İndim" deyince buluşma kartı; haritada buluşma pini, kendi konumu ve şoförün canlı konumu, adım adım metin, "Buluşma noktasındayım" düğmesi (şoföre bildirim).
- Şoför: tam ekran isim tabelası (yolcu adı + rezervasyon kodunun son 4 hanesi, büyük punto, yatay), buluşma noktası pini ve navigasyon.

### 3.5 Dönüş kuponu (K-98) — sıra 5

- Tetik: her **tek yön transfer** (dönüşü olmayan) onaylandıktan 3 saat sonra (`return_coupon_delay_hours`).
- Kupon: tek kullanımlık %5, müşteriye bağlı, ilk transfer tarihinden **30 gün** sonrasına kadar geçerli. Ters rota hazır doldurulmuş bağlantı.
- Dağıtım (kullanıcı kararı): kupon **rezervasyon onay sayfasında ve rezervasyon detayında** gösterilir. Pazarlama onayı (`consents.pazarlama`) olan müşteriye ayrıca e-posta ve WhatsApp (pazarlama şablonu) gider; onaysız müşteriye ileti gitmez. Rezervasyonda isteğe bağlı onay kutusu eklenir. Canlıda İYS kaydı gerekir.
- Veri: `coupons` (kod, tür, oran, müşteri, kaynak rezervasyon, `valid_until`, `max_uses=1`), `coupon_redemptions`. Rezervasyonda `coupon_id`, `discount_amount` dondurulur. İndirim normal fiyattan düşer; kart farkı indirimli fiyat üzerine hesaplanır. Şoför hakedişi indirimden etkilenmez (indirim platform payından karşılanır).

### 3.6 Boş dönüş önceliği (K-99) — sıra 6

**Kullanıcının tarif ettiği model:** sabit ilan yok. Yeni bir rezervasyonun alışı, bir şoförün yolcu indireceği yer ve saate yakınsa ve iş şoförün kendi bölgesine gidiyorsa, iş **önce o şoföre yarım hakedişle** sunulur.

- Uygun kaynak iş: varışı şoförün ili dışında **veya** havalimanında **veya** şoförün bölgesinden 30 km'den uzak.
- Eşleşme: yeni alış, kaynak işin bırakış noktasına **15 km** içinde ve tahmini varıştan **30–120 dk** sonra; yeni işin bırakışı şoförün çalıştığı ilçeye ya da ile 30 km içinde. Değerler admin ayarı.
- Şoför önceden onay verir: kaynak iş atanınca "Dönüşünü yarım hakedişle doldurmamıza izin verir misin?" sorulur. Onaylayan şoföre eşleşen iş **otomatik atanır**; onay yoksa normal havuz.
- Müşteriye **indirim yok**, rezervasyon normal akışta oluşur. Yarım hakedişten kalan fark platformun olur.
- Yalnızca **tamamı kartla** ödenmiş işlere uygulanır (hibritte şoför nakdi ve fiyatı görürdü).
- Şoför hakedişi: normal hakedişin %50'si (`driver_ledger.kind = empty_leg` ya da hakediş oranı alanı), şoför iş kartında "Boş dönüş: X €".
- Veri: `empty_leg_optins` (kaynak bacak, şoför, pencere, bırakış noktası, durum), `booking_legs.empty_leg_source_leg_id`.

## 4. Sıralama ve teslim

Her modül ayrı karar, ayrı migration, ayrı PR: (1) 3.1, (2) 3.2, (3) 3.3, (4) 3.4, (5) 3.5, (6) 3.6. K-53'e göre 3.1, 3.2, 3.3 ve 3.6 "büyük/riskli" (ödeme, kimlik, kişisel veri, migration): `code-reviewer` + `qa-tester`.

## 5. Hukukçu ve muhasebeciye gidenler (canlıya engel)

1. **Kart fiyatı / nakitte indirim:** 5464 s. Kanun m.17 kartla ödemede ek ücreti yasaklıyor; "nakitte indirim" gösterimi de bazı yorumlarda aynı kapsamda. Kullanıcının kurgusu (kart fiyatı ana fiyat, hibritte %10 indirim) uygun mu? Özellik ayarla kapatılabilir yapılır.
2. **Faturalama:** platform yalnızca %25'i faturalar, şoför %75'i kendisi belgeler (acente modeli). Doğru mu, şoförün hangi belgeyi kesmesi gerekir, platform takip etmeli mi?
3. **U-ETDS:** yolcu kimlik verisinin saklama süresi; 2 saat / 1 saat kuralının güncel durumu; TÜRSAB'ın ayrı bir bildirim yükümlülüğü var mı?
4. **Otel kanalı:** otelin misafirden nakit tahsil edip platforma kartla ödemesi ve %10 payın faturalanması.
5. **Dönüş kuponu:** ticari ileti, İYS kaydı.

## 6. Uygulayıcıya bırakılanlar

Ekran yerleşimleri (Impeccable ve `DESIGN.md` kurallarıyla), alan adları ve kısıtların ayrıntısı, ARQ görev sıklıkları, sahte sağlayıcılar, test kapsamı.
