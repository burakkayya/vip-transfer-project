# İş Modeli

## Genel yapı

getawaytransfers.com, müşteriye transfer hizmeti satan bir platformdur. Sürücüler ve araçlar, belgeleri onaylanmış bağımsız iş ortaklarıdır. Müşteri fiyatı ve ödemeyi platform üzerinden yapar; sürücü payı otomatik hesaplanıp aktarılır.

Uber'den farkı: taksimetre yoktur, fiyat önceden hesaplanır ve ödeme rezervasyon anında alınır.

## Roller

| Rol | Açıklama |
|---|---|
| Müşteri | Web veya mobil üzerinden rezervasyon yapar, OTP ile üye olur |
| Sürücü | Mobil uygulama üzerinden kayıt olur, belgeleri onaylanır, iş kabul eder |
| Admin | Yönetim paneli. İlk etapta tüm yetkilere sahip kullanıcılar |

## Sürücü kuralları

- Sürücü kaydında tüm belgeler (TÜRSAB ilgili belgeler, sürücü belgesi, yetki belgesi vb.) yüklenir ve admin tarafından onaylanır.
- Belge süresi dolduğunda sürücü otomatik olarak pasif duruma geçer.
- Her sürücünün bir veya birden fazla aracı olabilir, araç da belgeleriyle onaylanır.
- Sürücü, yalnızca geçerli belgeleri olduğunda iş alabilir.

## Komisyon

- Oran `commission_rules` tablosunda tanımlıdır.
- Genel, bölge veya araç tipi bazında farklı oran tanımlanabilir.
- Oranın değişmesi mevcut rezervasyonları etkilemez, yalnızca yeni rezervasyonlara uygulanır.
- Genel oran %25 (K-95; önce %20, K-75). Örnek: 60 € normal fiyat, 15 € komisyon, 45 € sürücü payı.
- Paketler (K-104): **Standart** 60 €: 15 € kapora kartla, 45 € araçta şoföre nakit. **Plus** 66 €: tamamı kartla; sürücü payı yine 45 €, fark platformda kalır. Telefonu +90 olan müşteri iki pakette de TL karşılığını öder (K-105).
- Otel kanalı (K-96): otel Plus fiyatını kartla öder, misafire kendi payıyla (varsayılan %10) satar.
- Bahşiş toplam fiyata eklenir; komisyon bahşiş dahil toplamdan alınır (K-75).

## Eşleştirme

- Anlık çağırma yoktur (K-91): mevzuat gereği rezervasyon alış saatinden en az 2 saat önce yapılır (K-94). Eski anlık eşleştirme kodu (uygun sürücülere teklif, ilk kabul eden atanır) durur ama kapalıdır.
- Planlı: müşteri en az 2 saat sonrasına rezervasyon yapar, admin veya otomatik kural ile sürücü atanır ya da iş havuzundan sürücü alır.
- Sürücüye yalnızca karşılama için gerekli bilgiler (ad, uçuş numarası, karşılama noktası) gösterilir.

## Bölge

- İstanbul, Ankara, İzmir, Antalya, Muğla ve Kapadokya (Nevşehir, Kayseri) illerinin tüm ilçeleri (K-75).
- Havalimanları: Antalya (AYT), Gazipaşa-Alanya (GZP), Dalaman (DLM), Milas-Bodrum (BJV), İstanbul (IST), Sabiha Gökçen (SAW), Ankara Esenboğa (ESB), İzmir Adnan Menderes (ADB), Nevşehir Kapadokya (NAV), Kayseri Erkilet (ASR).
- Şehirlerarası transfer (hizmet verilen iller arası) dahildir.

## Araç

- Araçlar günlük kiralanabilir (MVP kapsamı için bkz. mvp_plani.md).
- Araç tipine göre fiyat çarpanı uygulanır.
