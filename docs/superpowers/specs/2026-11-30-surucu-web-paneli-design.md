# Sürücü web paneli (K-89) — kısa tasarım

## Amaç

Sürücüler hesap işlerini masaüstünden de yapabilsin; muhasebeleri için hakediş dökümünü indirebilsin. Esin: Uber
ve Bolt sürücü portalları. İş alma, konum ve yolculuk adımları yalnızca mobil uygulamada kalır.

## Kapsam

- **Başvuru:** web'den yeni sürücü kaydı (SMS kodu ile giriş, ardından ad, il, WhatsApp, TÜRSAB no, IBAN).
- **Panel özeti:** hesap durumu, eksik ve süresi yaklaşan/dolan belgeler, bekleyen ve ödenen hakediş.
- **Hakediş:** tarih aralığı filtresi, iş bazında döküm (tür, brüt, komisyon, net, TL karşılık, durum), yapılan
  ödemeler (tarih, tutar, dekont), şirkete borç (nakit işler). **Excel (.xlsx)** indirme ve **PDF** (yazdırılabilir
  döküm sayfası, tarayıcının "PDF olarak kaydet" özelliği).
- **Belgeler:** sürücü ve araç belgeleri, yükleme (PDF/JPEG/PNG, 10 MB), geçerlilik tarihi, durum, bekleyen belgeyi
  geri çekme, süresi yaklaşan/dolan uyarıları, araç fotoğrafları.
- **Hesap ve araçlar:** telefon (salt okunur), WhatsApp, il, konuşulan diller, profil fotoğrafı, araç ekleme ve renk.

Kapsam dışı: iş alma, yolculuk, konum, sohbet; IBAN değişikliği (destekle, mevcut kural); çoklu dil (panel Türkçe).

## Yaklaşımlar

1. **Mevcut web sitesinde ayrı bölüm (seçilen):** `/surucu` altında kendi kök düzeniyle, dil yönlendirmesi dışında;
   ayrı BFF ucu `/bff/driver/*`, ayrı çerezler (`gad_*`, `Path=/bff/driver`). Tek dağıtım, mevcut güvenlik
   katmanları (köken denetimi, yol doğrulama, CSP) yeniden kullanılır.
2. Ayrı Next uygulaması (alt alan adı): yalıtım güçlü ama dağıtım, CSP ve bakım iki katına çıkar.
3. Admin paneline sürücü rolü: personel oturumu ve 2FA modeline uymaz, riskli.

## Kararlar (benim çağrılarım)

- Panel yalnızca Türkçe (sürücüler Türkiye'de).
- PDF sunucuda üretilmez (yeni bağımlılık ve Türkçe font gömme gerekir); döküm sayfası yazdırmaya uygun tasarlanır.
  Excel standart kütüphaneyle (zipfile) üretilen gerçek .xlsx dosyasıdır.
- Askıdaki/pasif sürücü hakediş dökümünü ve ödemelerini görebilir (kendi parası, muhasebe ihtiyacı).
- Sürücü BFF'si yalnızca hesap uçlarını iletir; teklif, yolculuk, konum ve çevrimiçi olma uçları kapalı.
  Giriş isteğinde amaç BFF tarafından her zaman `driver` yapılır.
- Tarih aralığı en çok 366 gün; Excel ve döküm aynı veriden.
