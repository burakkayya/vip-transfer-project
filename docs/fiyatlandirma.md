# Fiyatlandırma

## Temel formül

```
ham_fiyat = mesafe_km x 1,10 x araç_tipi_çarpanı
ham_fiyat = max(ham_fiyat, 60)          # minimum 60 €
indirimli = ham_fiyat - gidiş_dönüş_indirimi (varsa)
indirimli = max(indirimli, 60 x bacak_sayısı)   # K-76: kısa yolculuk reddedilmez, 60 €'ya yükseltilir
fiyat = 5'in katına yukarı yuvarlama(indirimli)
```

Kısa yolculuk (K-76): VIP transferde kısa mesafe km'den fiyatlanmaz. 60 €'nun altında kalan her yolculuk 60 €
olur ve rezervasyon kabul edilir; gidiş-dönüşte indirim bacak başına 60 € tabanının altına inemez.

Örnek: 167,30 → 170 €. Minimum fiyat 60 € olduğu için yuvarlama ile çakışmaz.

## Parametreler

| Parametre | Değer | Değiştirilebilir |
|---|---|---|
| Km birim fiyatı | 1,10 € | Evet (`pricing_rules`) |
| Minimum ücret | 60 € (2026-11-28) | Evet |
| Yuvarlama adımı | 5 | Evet |
| Gidiş-dönüş indirimi | %5 (K-30), yüzde veya sabit tutar olarak değiştirilebilir | Evet (`round_trip_discounts`) |
| Araç tipi çarpanı | Minivan 1,30, VIP van 1,60, minibüs 2,00, VIP minibüs 2,40 (K-88, kesin) | Evet (`vehicle_types`) |

## Adres ve ilçe (K-28, K-58)

- Müşteri alış ve bırakış adresini serbestçe arar: otel, cadde ve kapı numarası, mahalle, marina, havalimanı (yalnızca ilçe değil). Sağlayıcı yalnızca Google Places API (New); koordinat imzalı adres jetonundan gelir, istemcinin gönderdiği ham koordinat yok sayılır.
- Backend, seçilen adresin ilçesini (`administrative_area_level_2`) bulur ve hizmet bölgesine eşler. Havalimanı olarak işaretli yerler 8 km içindeki havalimanı bölgesine eşlenir. İlçe adı gelmezse en yakın ilçe merkezi seçilir.
- Hizmet verilen yedi il (İstanbul, Ankara, İzmir, Antalya, Muğla, Nevşehir, Kayseri; K-75) dışındaki adresler reddedilir (`region_not_served`).
- Backend çözdüğü bölge ve koordinatı imzalı bir **adres jetonu** ile döner. Fiyat teklifi bu jetonla istenir, böylece istemci ilçeyi değiştirip fiyatı düşüremez.
- Havalimanı veya ilçe doğrudan da seçilebilir (adres araması olmadan, bölge merkezi kullanılır).

## Mesafe (K-58)

- Fiyat mesafesi, müşterinin seçtiği **gerçek alış ve bırakış noktaları** arasındaki karayolu mesafesidir (2026-11-10'dan önce farklı ilçeler arasında ilçe merkezleri kullanılıyordu). Aynı ilçedeki iki farklı otel farklı fiyat alabilir. Yalnızca ilçe veya havalimanı seçilirse o bölgenin merkezi kullanılır. 300 m'den yakın noktalar aynı yer sayılır.
- Fiyat yine 5'in katına yukarı yuvarlanır (K-32); km değeri ekranda bir ondalıkla gösterilir.
- Karayolu mesafesi ve rota çizgisi yalnızca Google Routes API'den gelir; yedek yoktur (Google'a ulaşılamazsa teklif "mesafe hesaplanamadı" hatası verir). Aynı iki nokta için sonuç 10 dakika süreç belleğinde tutulur: rota adımındaki önizleme (`POST /routes/preview`, girişsiz, IP başına dakikalık sınır) ve araç tiplerinin teklifleri Routes API'ye tek çağrıyla gider.
- Google'a yalnızca koordinat gönderilir. Adres aramasında kullanıcının yazdığı metin gider, kimlik bilgisi gitmez.
- Gerçek adres ve koordinat sürücünün navigasyonu için rezervasyonda saklanır.
- Hesaplanan mesafe ve fiyat rezervasyonla birlikte kaydedilir (`quoted_price`, `distance_km`).

## Şoförlü günlük kiralama (K-29, K-79)

- Fiyat araç tipi başına sürümlü `daily_rates` tablosundan gelir (EUR); admin Fiyatlandırma sayfasında yeni sürüm ekler, rezervasyon hesaplandığı sürümü dondurur.
- Toplam = gün fiyatı × gün sayısı (1-14). Gün fiyatı 5'in katına yukarı yuvarlanır; TRY'de transferle aynı kur ve yuvarlama adımı. Gidiş-dönüş indirimi ve en düşük ücret kuralı günlükte uygulanmaz.

| Araç | Tam gün (10 sa / 200 km) | Yarım gün (5 sa / 120 km) | Aşım saati | Aşım km |
|---|---|---|---|---|
| Standart Vito (Minivan) | 250 € | 100 € | 20 € | 0,80 € |
| VIP Vito (VIP Van) | 275 € | 130 € | 25 € | 1,00 € |
| Standart Sprinter (Minibüs) | 300 € | 150 € | 30 € | 1,20 € |
| VIP Sprinter (VIP Minibüs) | 375 € | 185 € | 35 € | 1,40 € |

Tam gün fiyatları kesindir (K-82, 2026-11-21); günde 200 km'ye kadar yol fiyata dahildir ve müşteriye araç listesinde ve özette "Günlük fiyatlara günde 200 km'ye kadar yol dahildir." notuyla gösterilir. Yarım gün fiyatları ve aşım ücretleri hâlâ K-79 tahminidir; aşım ücreti bilgi amaçlıdır, otomatik tahsil edilmez. İptal iadesi her güne kendi başlangıcına göre K-14 kademesiyle hesaplanır; tek bir gün de iptal edilebilir, o zaman yalnızca o günün payı aynı kuralla iade edilir (K-80). Aşım tutarı = aşım saati (başladı-bitti süresinden paket saati düşülüp tam saate yukarı yuvarlanır) × saat ücreti + aşım km (sürücünün girdiği km - paket km) × km ücreti; admin'de gün bazında bilgi olarak görünür.

## Para birimi

Tek ölçüt müşterinin giriş yaptığı telefonun ülke kodudur (K-105). Site dili, ülke seçimi ve profildeki ülke etkilemez.

| Müşteri | Gösterilen ve tahsil edilen para birimi |
|---|---|
| Telefonu +90 ile başlayan | TRY (Standart'ta kapora ve şoföre nakit, Plus'ta tamamı) |
| Telefonu başka ülke koduyla başlayan | EUR |
| Henüz giriş yapmamış ziyaretçi | EUR; +90 ile giriş yapınca fiyatlar TRY olur |
| Otel paneli (K-96) | EUR |

Ödeme sağlayıcısı müşteriye gösterilen para biriminde tahsilat yapar. Şirket hesabına geçiş ayrıntısı için bkz. odeme.md.

## İptal ve iade

| Kalkışa kalan süre | İade oranı |
|---|---|
| 48 saat ve üzeri | %100 |
| 24 ile 48 saat arası | %50 |
| 24 saatten az | %0 |

- Politika rezervasyon anında dondurulur. Sonradan yapılan değişiklikler mevcut rezervasyonları etkilemez.
- İade tutarı `bookings` üzerindeki politikaya göre hesaplanır.
- İade, PayTR iade API'si ile yapılır. Her iade `refunds` tablosunda kayıt altına alınır.

## Tam iade garantisi (ürün)

- Rezervasyona isteğe bağlı ek kalem olarak eklenir. Ücret 5 € veya 10 € gibi 5'in katıdır.
- Garanti seçilirse iptal politikası devre dışı kalır ve tam iade yapılır.
- Garanti ücreti iade edilmez, iade yalnızca yolculuk fiyatı üzerinden hesaplanır.
- Hukuki yapı doğrulanmadan satışa açılmaz (bkz. yasal_ve_guvenlik.md).
- Muhasebe karşılığı (gelir mi, prim mi) muhasebeci ile netleştirilir.

## Kur (K-88)

+90 telefonlu müşterinin (K-105) TL fiyatı euro fiyatın TCMB efektif satış kuruyla çevrilmesiyle bulunur ve rezervasyonda dondurulur. EUR işlerde sürücü hakedişi işin bittiği andaki TCMB döviz alış kuruyla TL'ye çevrilir. Kurlar her gün TCMB'den otomatik alınır.
