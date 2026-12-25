# Gerçek hayat senaryoları

Müşterinin ve şoförün başına gelebilecek durumlar ve sistemin **bugün** gerçekten ne yaptığı. Kod okunarak yazıldı; istenen değil, var olan davranış anlatılır. İlk yazımda bulunan 22 boşluk ve henüz yapılmamış 5 özellik 2026-12-25'te geliştirildi (K-95, K-96, K-97, K-98, K-99, K-101, K-102, K-103, K-104). Kurallar otomatik testlerle denendi, gerçek telefonda tek tek denenmedi.

Etiketler:

- **Çalışıyor**: yazılımda hazır.
- **Kurulum bekliyor**: yazılım hazır, dış hizmet açılınca çalışır (SMS ve WhatsApp hattı, canlı kart ödemesi, uçuş verisi, arama hattı). Tek istisna iPhone'da telefon bildirimidir: hesabın yanında yazılım işi de ister, o zamana kadar iPhone kullanan müşteri haberleri WhatsApp ya da SMS ile alır.

## Rezervasyon ve ödeme

### 1. Müşteri yarım saat sonrasına araç istiyor [Çalışıyor]
- Müşteri: Fiyat göremez, "en az 2 saat önce" uyarısı alır.
- Sistem: Yasal kural. Site, uygulama ve yönetim paneli için aynıdır. Günlük kiralamada süre 24 saattir.

### 2. Müşteri kaydolmadan rezervasyon yapmak istiyor [Kurulum bekliyor]
- Müşteri: Telefonuna gelen SMS koduyla girer, parola yoktur.
- Sistem: Kodsuz misafir rezervasyonu yoktur. Gerçek SMS hattı açılmadan canlıda kimse giriş yapamaz.

### 3. Müşteri ödeme sayfasını açtı, ödemeden çıktı [Çalışıyor]
- Müşteri: 30 dakika içinde dönüp aynı ödemeye devam edebilir.
- Sistem: 30 dakika dolunca rezervasyon kendiliğinden iptal olur. Şoföre iş düşmez.

### 4. Kart reddedildi [Kurulum bekliyor]
- Müşteri: Süre dolmadan yeniden dener.
- Sistem: Ödeme gelmeden rezervasyon onaylanmaz.

### 5. Para çekildi ama tam o anda internet koptu [Kurulum bekliyor]
- Müşteri: Rezervasyonlarım sayfasını açınca sonucu görür. Onay gecikirse "Ödemeniz onaylanıyor" yazar.
- Sistem: Onayı müşterinin telefonundan değil doğrudan ödeme kuruluşundan alır, internet kopması rezervasyonu bozmaz.

### 6. Ödeme, süre dolup rezervasyon iptal olduktan sonra geldi [Kurulum bekliyor]
- Müşteri: Paranın tamamı iade edilir, yeni rezervasyon yapması gerekir.
- Sistem: İadeyi kendiliğinden başlatır. Aynı anda iki ayrı ödeme sayfası açılmaz, çift çekim önlenir.

### 7. Müşteri siteden değil WhatsApp'tan ya da telefonla rezervasyon istiyor [Çalışıyor]
- Müşteri: SMS ile ödeme bağlantısı alır (SMS hattı açılınca).
- Şoför: İşi diğerleriyle aynı görür. Nakit seçildiyse tahsil edeceği tutar ekranda yazar.
- Sistem: Rezervasyonu personel panelden girer. Tutarın tamamını nakit almak yalnızca bu yolla mümkündür. Telefon rezervasyonunda paket seçimi yoktur, tek fiyat uygulanır.

### 8. Müşteri tarihi, saati ya da adresi değiştirmek istiyor [Çalışıyor]
- Müşteri: Değiştir düğmesi yoktur. Tam iade süresi geçmediyse iptal edip yeniden rezervasyon yapar, geçtiyse bize ulaşır.
- Şoför: Yeni saati ve adresi bildirimle öğrenir. Yeni saate uymuyorsa iş ondan alınır.
- Sistem: Personel panelden tarih, saat, adres ve araç değiştirir, fiyat farkını görür. İsterse farkı müşteriye ödeme bağlantısıyla gönderir. Şoför yola çıktıktan sonra yalnızca araç tipi ve kişi sayısı değişebilir; kişi sayısı azaltılamaz.

### 9. Müşteri yolcunun adını veya kimlik numarasını yanlış yazdı [Çalışıyor]
- Müşteri: Kendisi düzeltemez, bize yazar.
- Sistem: Personel panelden düzeltir. Yolculuk devlete (U-ETDS) bildirilmişse yeni listeyle yeniden bildirilir; devlet bağlantısı henüz canlı değil.

### 10. Müşteri kendisi için değil başkası için rezervasyon yaptı [Çalışıyor]
- Müşteri: Yolcunun adını yazar, takip bağlantısını yolcuyla paylaşır.
- Yolcu: Bağlantıdan şoförü, aracı ve konumu giriş yapmadan izler.
- Sistem: Bildirimler rezervasyonu yapan kişiye gider, yolcunun telefonuna gitmez.

## Müşteri yalnızca siteyi kullanıyor

### 11. Siteden rezervasyon yaptı, uygulamayı indirmedi [Kurulum bekliyor]
- Müşteri: Önemli haberler WhatsApp'tan gelir: şoför belli oldu, yola çıktı, geldi, uçak rötarlı, şoför mesaj yazdı, sizi bulamadık.
- Sistem: WhatsApp 5 dakikada teslim edilmezse aynı metni SMS atar. WhatsApp kapalıysa doğrudan SMS gider.

### 12. Uygulamasız müşterinin almadığı bildirimler [Çalışıyor]
- Müşteri: "10 dakika kaldı", "yaklaşıyor", "yolculuk başladı" ve "bitti" mesajı gelmez. Bunları site sayfasında görür.
- Sistem: Fazla mesaj atmamak için bilerek böyledir.

### 13. Uygulaması yok, şoförü canlı izlemek istiyor [Çalışıyor]
- Müşteri: Rezervasyon sayfasında haritayı, plakayı ve kalan süreyi görür. Mesaj yazar, iptal eder, puan verir.
- Sistem: Site ile uygulama bu konuda aynı işi yapar. Tek fark: site kapalıyken kendisi ses çıkarmaz.

### 14. Bağlantıya tıkladı ama oturumu kapanmış [Çalışıyor]
- Müşteri: Yeniden SMS koduyla girer.
- Sistem: Güvenlik için bağlantı giriş ister. Yurt dışı hattı kapalı yolcu kod alamazsa sayfayı açamaz.

## İnternet yok

### 15. Android uygulaması var ama telefonda internet yok [Kurulum bekliyor]
- Müşteri: Bildirim 5 dakika içinde telefona ulaşmazsa aynı haber WhatsApp ile, olmazsa SMS ile gelir.
- Şoför: Müşterinin çevrimdışı olduğunu göremez.
- Sistem: Telefon bildirimi aldığını kendiliğinden onaylar, onay gelmezse yedek mesaj gider.

### 16. iPhone uygulaması var, internet yok [Kurulum bekliyor]
- Müşteri: Önemli haberler WhatsApp ile, olmazsa SMS ile gelir.
- Sistem: iPhone uygulaması henüz telefon bildirimi almıyor, bu müşteri uygulamasız sayılır. iPhone bildirimi için Apple hesabının yanında bir yazılım adımı da gerekir.

### 17. Müşteri uçaktan indi, uygulamayı internetsiz açtı [Çalışıyor]
- Müşteri: Yaklaşan yolculuğunu görür: plaka, şoförün adı, saat, adres ve buluşma tarifi. Ekranda bilginin ne zaman kaydedildiği yazar.
- Sistem: Bilgiyi telefonda şifreli saklar. Yolculuk bitince ve çıkış yapınca siler.

### 18. Müşteri internetsizken mesaj yazdı [Çalışıyor]
- Müşteri: Hata görür, yazdığı metin silinmez. İnternet gelince kendisi yeniden gönderir.
- Sistem: Mesaj kendiliğinden sonradan gönderilmez.

### 19. Şoför tünelde ya da çekmeyen yerde [Çalışıyor]
- Müşteri: Haritada son konum kalır. Sitede 15 saniye sonra "Konum güncellenemiyor" yazar.
- Şoför: Oturumu düşmez, sinyal gelince konum paylaşımı sürer.
- Sistem: Arada kaçan konumlar sonradan tamamlanmaz, gerek de yoktur.

### 20. Şoför alış noktasında ama internet yok, "Vardım" diyemiyor [Çalışıyor]
- Müşteri: "Şoförünüz geldi" haberini internet gelince alır.
- Şoför: "Vardım"a basar, uygulama basışı saklar ve bağlantı gelince kendisi gönderir.
- Sistem: Bekleme süresini basıldığı andan değil, haberin bize ulaştığı andan sayar. Böylece müşterinin süresi haksız yere kısalmaz.

### 21. Şoför işi internetsiz açtı [Çalışıyor]
- Şoför: Atanmış işinin adresini, yolcu adını ve isim tabelasını internetsiz de görür.
- Sistem: Bilgi telefonda şifreli durur, iş bitince silinir.

### 22. Şoförün telefonunun şarjı bitti [Çalışıyor]
- Müşteri: Konum donar, yolculuk ekranda açık kalır.
- Şoför: Başka telefondan girip devam edebilir.
- Sistem: Personel, gerekçe yazarak yolculuğu panelden ilerletip bitirebilir.

### 23. Şoför konum iznini kapattı [Çalışıyor]
- Müşteri: Canlı takip çalışmaz.
- Şoför: Kırmızı uyarı görür. Yolculuğu bitiremez, "Yolcu gelmedi" diyemez.
- Sistem: Bu iki adım için konum şarttır.

## Uçuş

### 24. Uçak gecikti [Kurulum bekliyor]
- Müşteri: 30 dakika ve üstü rötarda "Uçuşunuzu takip ediyoruz, şoförünüz bekleyecek" mesajı alır. Ek ücret ödemez.
- Şoför: 15 dakika ve üstü her kaymada yeni iniş saatini görür.
- Sistem: Bekleme süresi yeni inişe göre sayılır. Rezervasyondaki alış saati değişmez.

### 25. Uçak erken indi [Kurulum bekliyor]
- Müşteri: Erken inişe özel mesaj almaz. Buluşma tarifi hazırsa o gelir.
- Şoför: İndi bildirimi alır. Yolcuyu planlanan saatten önce alabilir.
- Sistem: Şoför o an uzaktaysa yolcu bekler, şoförün erken gelmesi garanti değildir.

### 26. Uçuş iptal oldu [Kurulum bekliyor]
- Müşteri: Haber alır ve iki seçenek görür: yeni saat seçmek ya da yeni uçuş numarasını yazmak. Yeni tarih en çok 14 gün sonrası olabilir. Tam iade seçeneği sunulmaz.
- Şoför: Bildirim alır. "Yolcu gelmedi" diyemez.
- Sistem: Müşteri kendisi iptal ederse normal iade kademesi geçerlidir. Personel oranı yükseltebilir.

### 27. Uçak başka şehre indirildi [Kurulum bekliyor]
- Müşteri: "Uçuşunuz yönlendirildi, ekibimiz sizinle iletişime geçecek" haberini alır.
- Şoför: Bildirim alır.
- Sistem: Personele acil alarm düşer. Yeni planı personel yapar.

### 28. Müşteri uçuş numarasını yanlış yazdı [Kurulum bekliyor]
- Şoför: "Uçuş bulunamadı, yolcuyla teyit edin" görür.
- Sistem: Üç denemeden sonra aramayı bırakır. Şoför "Yolcu gelmedi" diyemez, personel karar verir.

### 29. Müşteri uçuş numarası yazmadı, uçağı da gecikti [Çalışıyor]
- Müşteri: Rezervasyonda uçuş numarası yazmazsa rötarı takip edemeyeceğimiz uyarısını görür. Numarayı sonradan ekleyebilir, bir gün önce hatırlatma alır.
- Şoför: Rötarı bilemez. Ücretsiz bekleme dolunca "Yolcu gelmedi" diyebilir.
- Sistem: Uçuş numarası isteğe bağlı kalır, risk artık müşteriye açıkça söylenir.

### 30. Uçak indi, pasaport kuyruğu ya da bagaj uzun sürdü [Çalışıyor]
- Müşteri: "İndim", "Bagajdayım", "Çıkıyorum" düğmelerine basar.
- Şoför: Anında bildirim alır.
- Sistem: Havalimanında ücretsiz bekleme Standart pakette 60, Plus pakette 90 dakikadır. Yolcu şoför geldikten sonra durum bildirir ya da yazarsa en az 15 dakika daha tanınır.

### 31. Büyük rötar şoförün sonraki işine çarpıyor [Kurulum bekliyor]
- Şoför: "Sonraki işinize yetişemeyebilirsiniz" uyarısı alır.
- Sistem: Aynı anda personele alarm düşer. İşi kendiliğinden başkasına vermez, kararı personel verir.

## Buluşma

### 32. Şoför geldi, yolcu ortada yok [Çalışıyor]
- Müşteri: "Şoförünüz geldi" haberi alır. Gelmezse "Sizi bulamadık" mesajı gider, para iade edilmez.
- Şoför: Bekleme sayacını görür. Süre dolunca "Yolcu gelmedi"ye basar.
- Sistem: Havalimanında 60, diğer yerlerde 15 dakika bekletir. Plus pakette bu süreler 90 ve 30 dakikadır. Şoför gerçekten alış noktasındaysa kabul eder, konumu kanıt olarak saklar.

### 33. Uçuş takibi kapalıyken havalimanında yolcu gelmedi [Kurulum bekliyor]
- Şoför: Uçuş numarası girilmiş işte düğme açılmaz, personeli arar.
- Sistem: İnişi doğrulayamadığı için kararı personele bırakır. Uçuş verisi açılana kadar bu işlerin hepsinde böyledir.

### 34. Yolcu ve şoför birbirini bulamıyor [Kurulum bekliyor]
- Müşteri: Mesaj yazar, buluşma tarifine bakar, alışa 3 saat kala açılan aramayı kullanır.
- Şoför: Tam ekran isim tabelası gösterir, mesaj yazar, arar.
- Sistem: Arama şirket hattından geçer, iki taraf birbirinin numarasını görmez. Mesajlaşma çalışıyor, arama hattı henüz kurulmadı.

### 35. Yolcu ile şoför aynı dili konuşmuyor [Kurulum bekliyor]
- Sistem: Mesajlar iki tarafın diline çevrilebilir, ancak çeviri hizmeti kapalı. Şu an mesaj yazıldığı dilde gider.

### 36. Yolcu yanlış araca binmek üzere [Çalışıyor]
- Müşteri: Şoförün adını, fotoğrafını, plakayı ve araç rengini karşılaştırır.
- Şoför: Yolcunun adını tabelada gösterir.
- Sistem: Binişte kod sorulmaz, eşleşme göze ve isme dayanır.

### 37. Rezervasyondan fazla kişi ya da bavul geldi [Çalışıyor]
- Şoför: Uygulamada kişi sayısını bildirir. Yolcunun kimlik bilgisini kendisi giremez.
- Müşteri: Araca sığıyorsa ek ücret ödemez, eksik yolcunun bilgisini gelen formdan kendisi girer.
- Sistem: Sığmıyorsa personel büyük araç atar, fark varsa müşteriye ödeme bağlantısı gönderir. Alıştan sonra eklenen yolcu U-ETDS'ye yeniden bildirilmez. Fazla bavul için ayrı akış yoktur, personel aranır.

## Şoför kaynaklı sorunlar

### 38. Hiçbir şoför işi almadı [Çalışıyor]
- Müşteri: Kendisine otomatik mesaj gitmez.
- Sistem: Alışa 12 ve 3 saat kala personele alarm düşer. Personel elle şoför atar. Kimse bulunamazsa iptal eder; müşteri tam iadesini ve %5 özür kuponunu alır.

### 39. Şoför geç kalıyor ya da hiç yola çıkmadı [Çalışıyor]
- Şoför: Alışa 90 dakika kala yola çıkmadıysa hatırlatma alır.
- Müşteri: Alış saati geçtiyse "şoförünüz gecikiyor" haberini alır.
- Sistem: Alışa 45 dakika kala hâlâ yola çıkılmadıysa personele alarm verir. Süreler panelden ayarlanır.

### 40. Şoför kabul ettiği işe gidemeyecek [Çalışıyor]
- Şoför: Alışa 24 saatten fazla varsa gerekçe yazıp işi kendisi bırakır. Daha az kaldıysa personele istek gönderir.
- Müşteri: Yeni şoför atanınca onun bilgileri gelir.
- Sistem: Bırakılan işi havuza döndürür ve uygun şoförlere duyurur.

### 41. Şoför müşteriye giderken aracı bozuldu [Çalışıyor]
- Şoför: "Sorun yaşıyorum" düğmesine basar.
- Müşteri: Yeni şoförün adını ve plakasını alır, haritada izler.
- Sistem: Personele anında alarm düşer. Personel yoldaki işi başka şoföre verir; eski şoförün diğer işleri etkilenmez.

### 42. Araç, yolcu içindeyken bozuldu [Çalışıyor]
- Müşteri: Ek ücret ödemez, yeni araçla yoluna devam eder.
- Şoför: "Sorun yaşıyorum"a basar. Kalan yolu yeni şoför tamamlar.
- Sistem: Kazancın iki şoför arasında nasıl bölüneceğini personel yazar.

### 43. Personel işi başka şoföre verdi [Çalışıyor]
- Müşteri: Yeni şoförün adını ve plakasını alır.
- Şoför: Eski şoföre "bu iş artık sizde değil" bildirimi gider.

### 44. İki şoför aynı işe aynı anda bastı [Çalışıyor]
- Şoför: İlk basan alır, diğeri "iş başka şoföre atandı" görür.
- Sistem: Aynı iş iki kişiye verilmez.

### 45. Şoförün ehliyeti ya da belgesi doldu [Çalışıyor]
- Şoför: 30 gün önceden uyarı görür. Süre dolunca yeni iş alamaz.
- Müşteri: Yeni şoför belli olunca haber alır.
- Sistem: Başlamamış işlerini havuza döndürür, diğer şoförlere yeniden sunar. Yolcu araçtaysa o yolculuk sürer.

### 46. Aracın sigortası ya da muayenesi doldu [Çalışıyor]
- Şoför: 30 ve 7 gün önce uyarı alır. Süre dolunca o araçla yeni iş alamaz.
- Sistem: O araçla atanmış, başlamamış işleri havuza döndürür.

## Yolculuk sırasında ve sonrasında

### 47. Müşteri yolda inmek istedi [Çalışıyor]
- Müşteri: "Yolculuğu bitir"e basar. İade yoktur.
- Şoför: Bildirim alır, kazancının tamamını alır. Standart pakette kalan nakdi yolcudan alır.

### 48. Şoför varmadan "Bitir"e bastı [Çalışıyor]
- Şoför: Varışa 500 metre kala düğme açılır.
- Sistem: Gerçekçi olmayan kısa süreyi ve konum oynamasını reddeder. Erken bitişleri işaretler.

### 49. Şoför yolculuğu bitirmeyi unuttu [Çalışıyor]
- Şoför: Tahmini varıştan 30 dakika sonra "bitirmeyi unuttunuz mu" hatırlatması alır.
- Müşteri: Ekranda yolculuk sürüyor görünür. Kendisi bitirebilir.
- Sistem: 2 saat sonra personele alarm verir. Yolculuğu kendiliğinden kapatmaz.

### 50. Müşteri eşyasını araçta unuttu [Çalışıyor]
- Müşteri: Yolculuk bitince şoförle yazışma kapanır, destek hattına ulaşır.
- Sistem: Kayıp eşya ekranı yoktur. Personel, rezervasyondan şoförü bulur.

### 51. Müşteri puan ve bahşiş vermek istiyor [Çalışıyor]
- Müşteri: 14 gün içinde puan verir, isterse kartla 1-100 € bahşiş bırakır.
- Şoför: Yıldızı ve bahşişi görür. Yazılı yorumu yalnızca personel görür.
- Sistem: Bahşişten de %25 komisyon kesilir.

### 52. Müşteri şikâyet etti [Çalışıyor]
- Sistem: Personel adım saatlerini, varış ve bitiş konumunu, yazışmayı görür. Sohbet 30 gün saklanır.

## İptal ve iade

### 53. Müşteri iptal ediyor [Çalışıyor]
- Müşteri: Standart pakette 48 saatten önce %100, 24-48 saat arası %50, 24 saatten az kala %0. Plus pakette 24 saate kadar %100, sonrası %0. Oran kartla ödenen tutara uygulanır, tutarı onaydan önce görür.
- Şoför: İşin iptal olduğunu bildirimle öğrenir. Kazanç oluşmaz.

### 54. Şoför yola çıktıktan sonra müşteri iptal etmek istiyor [Çalışıyor]
- Müşteri: "Bu rezervasyon artık iptal edilemez" görür.
- Sistem: Bu aşamada yalnızca personel iptal edebilir.

### 55. Rezervasyonu biz iptal ettik [Kurulum bekliyor]
- Müşteri: İptal haberini ve iade tutarını alır. Sorun bizdeyse iade %100 olur ve %5 özür kuponu (180 gün) verilir. Müşteri istediği için iptal edildiyse normal kademe geçerlidir, kupon verilmez.
- Şoför: Bildirim alır.
- Sistem: Personel iptali kimin istediğini seçer. Haber WhatsApp ya da SMS hattı açılınca uygulamasız müşteriye de ulaşır.

### 56. İade ödeme kuruluşunda takıldı [Kurulum bekliyor]
- Müşteri: Rezervasyon iptal görünür, para gecikir.
- Sistem: Personele alarm verir. Aynı iadeyi kendiliğinden ikinci kez yapmaz, sonucu personel doğrular.

## Gidiş-dönüş ve günlük kiralama

### 57. Gidiş-dönüş aldı, yalnızca dönüşü iptal etmek istiyor [Çalışıyor]
- Müşteri: Yalnızca dönüşü iptal eder. İade, dönüşün kendi saatine göre hesaplanır.
- Sistem: Gidiş-dönüş indirimi bozulduğu için indirim payını iadeden düşer ve bunu onaydan önce gösterir. Kalan yolculuğun şoförü tek yön fiyatından kazanır.

### 58. Gidişte yolcu gelmedi, dönüş ne olacak [Çalışıyor]
- Müşteri: Dönüş yolculuğu geçerli kalır.
- Sistem: Gidiş ve dönüş ayrı işlerdir, ayrı şoförlere gidebilir.

### 59. Üç günlük kiralamanın bir gününü iptal etti [Çalışıyor]
- Müşteri: Yalnızca o gün iptal olur. İade o günün başlangıcına göre hesaplanır, diğer günler sürer.
- Şoför: O gün için iptal bildirimi alır.

### 60. Günlük kiralamada süre ya da kilometre aşıldı [Kurulum bekliyor]
- Şoför: Gün sonunda kilometreyi yazar. Müşteri ödeyince kendi payı kazancına eklenir.
- Müşteri: Personel onaylarsa ödeme bağlantısı alır.
- Sistem: Aşımı hesaplar, personel onaylamadan müşteriden para istemez.

## Şoförün iş alması ve kazancı

### 61. Yeni bir iş geldi [Çalışıyor]
- Şoför: Aracına, belgesine ve takvimine uyan yeni iş havuza düşünce telefonuna bildirim gelir. iPhone kullanan şoföre bildirim henüz gitmez.
- Sistem: 23:00-07:00 arasında acil olmayan işi sabah duyurur.

### 62. Şoför uygun olmadığı işi görmek istiyor [Çalışıyor]
- Şoför: Yalnızca aracına, belgelerine ve takvimine uyan işleri görür.
- Sistem: Aynı saate yakın ikinci işi vermez.

### 63. Şoför işten önce yolcu hakkında ne görür [Çalışıyor]
- Şoför: Kabul etmeden önce ilçe, saat, kişi sayısı ve kazancını görür. Tam adres ve ad, işi alınca açılır. Yolcunun telefon numarası hiç gösterilmez.

### 64. Nakit işte yolcu gelmedi [Çalışıyor]
- Şoför: Para almadığı için kazanç yazılmaz.
- Sistem: Şoföre ödeme yapılıp yapılmayacağına personel karar verir. Standart pakette kapora iade edilmez, şoföre en çok bu kapora kadar ödenir. Günlük kiralamada nakit ilk gün verildiyse karar gerekmez, para şoförde kalır.

### 65. Şoför parasını ne zaman alır [Çalışıyor]
- Şoför: Yolculuk bitince kazancı "bekleyen" olarak görünür.
- Sistem: Şirket ödemeyi toplu banka dosyasıyla yapar. Aynı gün otomatik ödeme yoktur.

## Boş dönüş, paketler, otel paneli ve kupon

### 66. Şoför yolcuyu bıraktı, boş dönecek: bugün [Çalışıyor]
- Şoför: Günlük planında, işin bittiği bölgeden kalkan ve 20 dakika ile 4 saat sonra başlayan en çok 5 iş önerilir. İsterse kendisi kabul eder, tam kazancını alır.
- Müşteri: Bir fark görmez, fiyat aynıdır.

### 67. Boş dönüşe otomatik iş atama [Çalışıyor]
- Şoför: O iş için önceden onay verir ve yaşadığı ilçeyi seçer. Bıraktığı yere 15 km içinde, varıştan 30-120 dakika sonra başlayan ve ilçesi yönüne giden iş ona yarım kazançla otomatik atanır. Onayını geri çekince ilçe bilgisi silinir, atanmış işi kalır.
- Müşteri: İndirim almaz, fark görmez.
- Sistem: Yalnızca Plus paketle ödenmiş işlerde geçerlidir.

### 68. %25 kapora kartla, kalanı şoföre nakit [Kurulum bekliyor]
- Müşteri: İki paketten birini seçer. Standart: %25 kapora kartla, kalanı araçta nakit. Plus: tamamı kartla, %10 fazla; karşılığında 24 saate kadar tam iade ve daha uzun ücretsiz bekleme. Telefonu +90 ise tutarlar TL, değilse euro (K-105).
- Şoför: Alacağı nakdi ekranda görür. Günlük kiralamada nakdin tamamını ilk gün alır.
- Sistem: Günlük kiralamada nakit alındıktan sonra müşteri siteden iptal edemez, bize ulaşır. Canlı kart ödemesi, hukukçu ve muhasebeci onayı bekliyor.

### 69. Otel misafiri için resepsiyon rezervasyon yapıyor [Kurulum bekliyor]
- Otel: Kendi panelinden misafiri için rezervasyon yapar ve Plus fiyatını kartla öder. Misafire söyleyeceği fiyatı (%10 otel payı dahil) ekranda görür.
- Misafir: Onay mesajı alır ve şoförünü izler. Fiyat görmez, ödeme ve iptal yapamaz.
- Sistem: Otel hesabını yalnızca yönetici açar. Panel Türkçedir ve yalnızca transfer içindir. Canlıda `partners.` alan adı kurulmalıdır.

### 70. Havalimanında numaralı buluşma noktası [Çalışıyor]
- Müşteri: Haritada numaralı buluşma noktasını ve yol tarifini görür, "Buluşma noktasındayım"a basar.
- Şoför: Yolcunun noktada olduğunu bildirimle öğrenir.
- Sistem: 10 havalimanının noktaları hazır girildi ama konumlar yaklaşık olabilir. Personel panelde kontrol edip onaylamadan müşteriye görünmez; bugün hepsi onay bekliyor.

### 71. Tek yön müşterisine dönüş indirimi [Çalışıyor]
- Müşteri: Onaydan 3 saat sonra 30 gün geçerli, tek kullanımlık %5 dönüş kuponu alır. Kuponu onay sayfasında ve rezervasyonunda görür.
- Sistem: Mesajı yalnızca pazarlama izni verene gönderir. İndirim bizim payımızdan düşer, şoförün kazancı değişmez. Otel ve telefon rezervasyonuna kupon verilmez.

## Canlıya çıkmadan önce

1. **Dış hesaplar.** SMS ve WhatsApp hattı, canlı kart ödemesi, uçuş verisi ve arama hattı açılmalı.
2. **Hukukçu ve muhasebeci onayı.** Standart ve Plus paketi, otel paneli, kupon mesajı ve yenilenen yasal metinler onay bekliyor.
3. **Buluşma noktaları.** 10 havalimanının noktası panelde tek tek kontrol edilip onaylanmalı; onaylanmadan müşteri göremez.
4. **iPhone bildirimi.** Apple hesabı ve küçük bir yazılım işi gerekiyor. iPhone kullanan şoföre bugün yeni iş bildirimi gitmez.
5. **Devlet bildirimi (U-ETDS).** Şirket hesabı ve gerçek bağlantı testi bekliyor.
6. **Otel alan adı.** `partners.getawaytransfers.com` kaydı ve sunucu ayarları yapılmalı.
