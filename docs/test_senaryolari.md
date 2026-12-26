# Ekrandan test senaryoları

Tüm akışlar geliştirme ortamında, VS Code içinden, gerçek SMS, ödeme veya Google anahtarı olmadan denenebilir.

## Hazırlık (bir kez)

1. Docker Desktop açık olsun.
2. VS Code: `Ctrl+Shift+P` → **Tasks: Run Task** → **Getaway: Veritabanı ve Redis (Docker)**.
3. **Getaway: Veritabanını hazırla (migration + seed + demo)**. Bölgeler, araç tipleri, fiyat kuralları, iki onaylı demo sürücü ve EUR/TRY kuru yüklenir.
4. **Getaway: Tümünü başlat**. Backend, iş kuyruğu, web, admin ve iki mobil önizleme ayrı terminallerde açılır.

Ekranları VS Code içinde açmak için: `Ctrl+Shift+P` → **Simple Browser: Show** → adresi yazın. Birden çok adres için komutu tekrarlayın; sekmeleri yan yana bölebilirsiniz (ör. solda müşteri, sağda sürücü).

| Ekran | Adres |
|---|---|
| Müşteri web sitesi | http://localhost:3000 |
| Admin paneli | http://localhost:3001 |
| Mobil müşteri (telefon çerçeveli önizleme) | http://localhost:8081 |
| Mobil sürücü (telefon çerçeveli önizleme) | http://localhost:8082 |
| API belgeleri | http://localhost:8000/docs |

### Android emülatörü

Mobil uygulamaları gerçek Android ortamında görmek için: **Getaway: Android emülatörünü aç** → **Getaway: Mobil müşteri (Android emülatör)** ve/veya **Getaway: Mobil sürücü (Android emülatör)**. Senaryolardaki 8081/8082 adımları emülatörde de aynen yapılabilir.

Kullanıcı klasörü adında Türkçe karakter varsa (ör. `C:UsersMelisa Özel Kaya`) Android SDK ve AVD bu yola kurulamaz; o makinede SDK `C:AndroidSdk`, AVD `C:Androidavd` altındadır (Android 15, `getaway_pixel7`). Komut satırından: `ANDROID_AVD_HOME=C:Androidavd C:AndroidSdkemulatoremulator.exe -avd getaway_pixel7`, ardından `mobile` içinde `ANDROID_HOME=C:AndroidSdk GETAWAY_API_URL=http://10.0.2.2:8000 npx expo start --android --port 8083`.

#### Sürücü geliştirme derlemesi (arka plan konumu için)

Expo Go arka plan konumunu desteklemez; sürücü uygulaması kendi geliştirme derlemesiyle (`com.getawaytransfers.driver`, `expo-dev-client`) çalıştırılır. Bu makinede Windows'un 260 karakter yol sınırı ve Türkçe karakterli kullanıcı yolu nedeniyle yerel derleme kısa klasörde yapılır:

1. `mobile` klasörünü `node_modules`, `android` ve `.expo` hariç `C:\g\m` klasörüne kopyalayın, orada `npm ci` ve `APP_VARIANT=driver npx expo prebuild --platform android --clean --no-install`.
2. `C:\g\m\android\app\build.gradle` sonuna CMake ara klasörünü kısaltan blok ekleyin: `android { externalNativeBuild { cmake { buildStagingDirectory "C:/c" } } }`.
3. Ortam: `JAVA_HOME=C:\PROGRA~2\Java\JDK-17~1\jdk-17`, `ANDROID_HOME=C:\Android\Sdk`, `GRADLE_USER_HOME=C:\Android\gradle`, `TMP=TEMP=C:\Android\tmp` ve `JAVA_TOOL_OPTIONS=-Djdk.net.unixdomain.tmpdir=C:/Android/tmp` (Java geçici yolundaki "Ö" karakteri "loopback connection" hatası verir).
4. `cd C:\g\m\android && gradlew.bat app:assembleDebug -PreactNativeDevServerPort=8084 -PreactNativeArchitectures=x86_64` (ilk derleme ~30 dk), `adb install -r app\build\outputs\apk\debug\app-debug.apk`.
5. JavaScript çalışma klasöründen sunulur: `mobile` içinde `APP_VARIANT=driver GETAWAY_API_URL=http://10.0.2.2:8000 npx expo start --dev-client --port 8084`; uygulamayı `getawaydriver://expo-development-client/?url=http%3A%2F%2F10.0.2.2%3A8084` adresiyle açın (127.0.0.1 ile geliştirme istemcisi WebSocket hatası veriyor).
6. Emülatör konumu: `adb emu geo fix <boylam> <enlem>` (ör. havalimanı `30.8015 36.9002`, Kemer `30.5605 36.6003`). Yerel kod değişmedikçe yeniden derleme gerekmez.

### iOS testi

Windows'ta iOS simülatörü yoktur (Xcode yalnızca macOS). Gerçek iOS uygulaması GitHub Actions'ın Mac makinesinde test edilir:

- **iOS simülatör iş akışı** (`.github/workflows/ios-simulator.yml`): Mac'te backend (PostGIS, Redis, sahte SMS/ödeme, demo sürücüler) kurulur, müşteri ve sürücü uygulamaları Release olarak simülatör için derlenir, simülatör Türkçe ve Antalya Havalimanı konumunda açılır, `.maestro/ios` akışları sırayla çalışır: sürücü girişi ve GO, müşteri girişi, Antalya Havalimanı → Kemer anlık rezervasyon ve sahte ödeme, sürücünün anlık işi "İş havuzu" kartından açıp kabulü, karşılama tabelası, yola çıkış, müşterinin canlı takibi, sürücü kazanç ve belgeler. Ekran görüntüleri (`screens/`, m01-m16 müşteri, s01-s10 sürücü), simülatör videosu (asıl ve telefonda izlenebilir küçük kopya `simulator-kucuk.mp4`), uygulama ve backend günlüğü `ios-simulator-sonuc` yapıtındadır; başarısız akışta `HATA-<akış>.png` ve Maestro'nun gördüğü ağaç (`-agac.json`) eklenir. Cihaz iPhone 17 Pro'ya sabittir (sahte ödeme sayfası Safari'de açıldığı için dokunuşlar koordinatla). 2026-11-10: beş akış geçiyor.
- Çalıştırma: GitHub'da Actions → "iOS simülatör" → Run workflow, ya da `gh workflow run ios-simulator.yml --ref <dal>`; `ci/ios-*` dallarına gönderimde kendiliğinden çalışır. Her PR'da çalışmaz (derleme ~35-50 dk; depo herkese açık olduğundan dakika sınırı yok). Uygulama kodu değişmediyse derleme önbellekten gelir.
- Apple Developer hesabı gerekmez (simülatör derlemesi imzasızdır). Push bildirimi (APNs) bu yolla doğrulanamaz.
- 2026-11-15 (K-77): iş akışı iki dili paralel koşar. `tr` uçtan uca testtir; `en` simülatörü İngilizce açar, müşteri akışlarının İngilizce kopyalarını (`.maestro/ios/en/`) çalıştırır ve temiz durum çubuğuyla (9:41, tam pil) tam çözünürlüklü (1206×2622) İngilizce reklam görüntüleri üretir (`ios-simulator-sonuc-en`). Sürücü uygulaması her iki koşuda da Türkçedir.
- Web reklam görüntüleri: `scripts/ui-shots` içinde `node promo-web.js --out ../../reklam-gorselleri/web --phone 7700900123` (İngilizce; masaüstü 3840×2160, telefon 1170×2532; telefonla giriş yapılırsa onay, rezervasyonlarım ve rezervasyon detayı da çekilir). Çıktı klasörü `.gitignore`'dadır.
- 2026-11-10'dan itibaren akışlar serbest adres (Antalya Havalimanı → **Kemer Marina**, Google Places), yol rotası (Google Routes), iOS'ta da Google Haritalar ve canlı etkinlik (Dynamic Island `s11`/`m17`, bildirim merkezi `s12`/`m18`) ekran görüntülerini de alır.

### Android testi (yerel emülatör)

- SDK ve AVD `C:\Android` altında (`getaway_pixel7`). Emülatör: `ANDROID_AVD_HOME=C:\Androidvd C:\Android\Sdk\emulator\emulator.exe -avd getaway_pixel7`.
- Müşteri ve sürücü Expo Go'da çalışır: `mobile` içinde `GETAWAY_API_URL=http://10.0.2.2:8000 npx expo start --go --port 8083` (müşteri) ve aynı komut `APP_VARIANT=driver` ile `--port 8084` (sürücü); uygulama `adb shell am start -a android.intent.action.VIEW -d exp://10.0.2.2:8083` ile açılır. Expo Go'nun "son açılanlar" listesinden açmak `ExpoApplication` yerel modül hatası verebilir (Expo Go'ya özgü), doğrudan adresle açılır.
- Emülatör dili `adb root` sonrası `adb shell "setprop persist.sys.locale ar-SA; setprop ctl.restart zygote"` ile değişir (Arapça sağdan sola denemesi); geri almak için `en-US`.
- 2026-11-15: İngilizce müşteri akışı uçtan uca (giriş, Antalya Airport → Kemer Marina, araç, bilgiler, sahte ödeme, "Confirmed"), sürücü girişi, iş havuzu ve kabul (müşteride "Driver assigned", sürücü kartı, rehber), Arapça sağdan sola ana ekran ve araç seçimi denendi.

### Android testi (GitHub Actions)

- **Android emülatör iş akışı** (`.github/workflows/android-emulator.yml`): Linux makinede backend (PostGIS ve Redis servisleri, sahte SMS/ödeme, demo sürücüler) kurulur, iki uygulama sürüm APK'sı olarak derlenir (`GETAWAY_API_URL=http://10.0.2.2:8000`, yalnız bu test için düz HTTP izni `GETAWAY_ANDROID_CLEARTEXT=1`), API 34 Pixel 7 emülatörü Türkçe ve Antalya Havalimanı konumunda açılır, `.maestro/android` akışları sırayla çalışır (iOS ile aynı senaryo; ödeme sayfası tarayıcıda onaylanamazsa betik sahte ödemeyi backend üzerinden tamamlar). Ekran kaydı 170 sn'lik parçalarla alınıp birleştirilir.
- Çıktı `android-emulator-sonuc` yapıtında: `screens/`, `emulator.mp4` ve telefonda izlenebilir `emulator-kucuk.mp4`, `app.log` (logcat), `backend.log`, `ozet.txt`.
- Çalıştırma: Actions → "Android emülatör" → Run workflow, ya da `ci/android-*` / `ci/ios-*` dallarına gönderim. Betik: `.github/scripts/android-flows.sh`.
- İki mobil iş akışı da depo gizli değişkenlerini ister: `GETAWAY_GOOGLE_MAPS_API_KEY` (backend Places ve Routes), `GETAWAY_GOOGLE_MAPS_IOS_KEY`, `GETAWAY_GOOGLE_MAPS_ANDROID_KEY`. Eksikse ilk adım açık hata verir.

Bu makinede ayrıca iki ücretsiz yol var:

1. **Safari motoruyla iPhone görünümü (otomatik, kurulumsuz):** `scripts/ui-shots` içinde `node mobile.js --out after --ios --locales tr` ve `node driver.js --out after --ios`. Ekranlar WebKit ile iPhone 15 ölçüsünde, dokunmatik ve iOS Safari kimliğiyle çekilir (`docs/ui-review/screenshots/after/mobile-ios/`). Yerleşim, yazı tipi, güvenli alan ve Safari'ye özgü web sorunlarını yakalar. Yerel iOS bileşenlerini (Apple/Google harita, arka plan konumu, push, iOS tarih seçici) göstermez.
2. **Gerçek iPhone'da Expo Go (elle):** iPhone'a App Store'dan Expo Go kurulur, bilgisayarla aynı Wi-Fi'ye bağlanır. `mobile` içinde `GETAWAY_API_URL=http://<bilgisayarın-yerel-IP'si>:8000 npx expo start --port 8083` çalıştırılır, terminaldeki QR kodu iPhone kamerasıyla okutulur. Expo Go yalnızca projedeki SDK sürümünü destekliyorsa açılır. Sürücüde arka plan konumu ve push Expo Go'da çalışmaz; onlar için Mac veya EAS ile iOS geliştirme derlemesi ve Apple Developer hesabı gerekir.

Not: İnternette önerilen `npx expo export:snack` diye bir Expo komutu yoktur. Expo Snack'e elle yüklemek de bu proje için uygun değildir: kod Expo sunucularına gider, buluttaki iOS önizlemesi bilgisayardaki API'ye (localhost:8000) ulaşamaz ve giriş adımından ileri gidilemez.

### Haritalar

- **Web rezervasyon sayfası** (`/tr/book?from=ayt&to=kemer`): geniş ekranda solda harita, ortada araçlar, sağda özet. 1280 px altında harita üstte tam genişlik, 960 px altında tek sütun (harita 260 px). Rota seçilir seçilmez alış (daire) ve varış (kare) kesikli çizgiyle; fiyatlar gelince Google'ın gerçek karayolu rotası düz siyah çizgiyle çizilir, sol üstte "61 km, yaklaşık 63 dk". Tarayıcı anahtarı yoksa veya reddedilirse harita alanında rota özeti ve "Harita şu an gösterilemiyor" notu çıkar; rezervasyon etkilenmez.
- **Mobil rezervasyon** (emülatör/telefon): rota adımında seçilen noktalar kesikli çizgiyle, araç seçiminde gerçek rota düz çizgiyle görünür. Web önizlemesi (8081) stilize SVG harita göstermeye devam eder.

## Test hesapları ve kolaylıklar

| Rol | Giriş |
|---|---|
| Müşteri | Herhangi bir telefon numarası. SMS kodu ekranda sarı kutuda görünür (yalnızca geliştirme), tıklayınca alana dolar. |
| Demo sürücü 1 | +90 530 000 00 01, Mehmet Demir, Minivan (Vito), 07GA001 |
| Demo sürücü 2 | +90 530 000 00 02, Ayşe Kaya, VIP Van (V-Class), 48GA002 |
| Admin | Proje sahibinin e-postası (repoya yazılmaz). Parola repoya yazılmaz, sohbette iletilen geçici parola kullanılır (2026-10-31'de sıfırlandı, 2FA yeniden kuruldu). İlk girişte doğrulama uygulamasıyla (Google/Microsoft Authenticator) QR okutulur, sonra **Parolamı değiştir**. |
| Admin (yerel yedek hesap) | admin@getawaytransfers.com (yerel; `.local` uzantısı e-posta doğrulamasında reddedilir). Yalnızca yerel veritabanında; parola repoya yazılmaz, proje ayağa kaldırıldığında sohbette verilir. İlk girişte 2FA QR'ı okutulur. Yeni makinede: `cd backend` → `.venv\Scripts\python -c "..."` ile `auth.create_staff_user` (ya da `python -m app.cli create-admin --email ...`, parolayı sorar). |

**Giriş bilgileri sunumu:** Proje her ayağa kaldırıldığında (Claude oturumunda) müşteri, sürücü ve admin giriş bilgileri, adresleriyle birlikte, sohbette özet tablo olarak verilir. Parolalar bu dosyaya ve repoya yazılmaz.

**Onaylı sürücü:** `seed-demo` iki sürücüyü onaylı (durum Onaylı, araç Aktif) yükler; yukarıdaki iki demo sürücü ile mobil sürücü uygulamasında (8082) doğrudan giriş yapılır, SMS kodu ekranda görünür. Yeni sürücü başvurusu onayı için senaryo 7.

- **Adres araması:** Google anahtarı yokken örnek yerler kullanılır: Antalya Havalimanı, Kaleiçi, Lara, Rixos Downtown, Belek, Side, Kleopatra Plajı (Alanya), Kemer Marina, Kaş, Kalkan, Bodrum Marina, Turgutreis, Ölüdeniz, Fethiye, Göcek, Marmaris, Dalyan; K-75 yeni iller: İstanbul Havalimanı, Sabiha Gökçen, Esenboğa, İzmir Adnan Menderes, Kapadokya Havalimanı, Kayseri Havalimanı, Sultanahmet, Taksim, Kızılay, Alsancak, Alaçatı, Göreme, Ürgüp, Erciyes; Trabzon (hizmet dışı).
- **Ödeme:** iFrame içinde sahte ödeme sayfası açılır, **Ödemeyi onayla** veya **Reddet** seçilir.
- **Önizlemeleri `CI=1` ile başlatmayın:** Metro bu modda dosya değişikliklerini izlemez, önizleme eski kodla çalışır (ör. sürücü planlı işleri havuzda görmez). Kod değiştiyse `npm run web` / `npm run web:driver` süreçlerini `CI` olmadan yeniden başlatın.
- **Planlı iş sürücüye teklif olarak düşmez:** ödeme sonrası teklif yalnızca anlık işte gönderilir; planlı iş uygun sürücülerin **İş havuzu**nda görünür (K-47). İş kuyruğu işçisi (`arq app.worker.WorkerSettings`) çökerse teklif süresi dolumu ve ödenmeyen iptali durur; `backend` altında yeniden başlatın.
- **Harita:** Web önizlemesi (8081/8082) `mobile/.env.local` içinde `EXPO_PUBLIC_GOOGLE_MAPS_BROWSER_KEY` (web sitesinin tarayıcı anahtarı) varsa gerçek Google haritası gösterir (rota, alış dairesi, varış karesi, sürücü). Anahtar yoksa veya Google reddederse stilize SVG haritaya döner. Anahtar eklenince önizleme yeniden başlatılır.
- **Konum:** Sürücü önizlemesinde GPS yoksa yolculuk ekranında **Geliştirme: konum gönder** düğmesi alış noktası çevresinde konum yollar.

## Senaryolar

### 1. Adresle rezervasyon ve ödeme (web)
1. http://localhost:3000 → **Nereden**: "antalya hav" yazın, **Antalya Havalimanı (AYT)** seçin.
2. **Nereye**: "belek" yazın, **Belek Turizm Merkezi** seçin. Alanın altında "Fiyat Serik bölgesine göre hesaplanır" görünür.
3. Tarihi en az 2 saat sonraya ayarlayın (daha yakın saat seçilemez, bkz. senaryo 4) → **Fiyatları göster**.
4. Araç seçin → yolcu adı, isteğe bağlı uçuş no (TK1234) → **Yolcu bilgileri**nde her yolcu için ad, soyad, uyruk, cinsiyet ve T.C./pasaport no (ör. Türk yolcu `10000000146`, yabancı yolcu `C01X00T47`; ayrıntı senaryo 4b) → **Devam**.
5. Telefon girin → sarı kutudaki koda tıklayın → **Doğrula**.
6. İki onay kutusunu işaretleyin → **Rezervasyonu oluştur ve öde** → sahte sayfada **Ödemeyi onayla**.
7. Beklenen: "Rezervasyonunuz onaylandı", durum **Onaylandı**.

Ana sayfa ek kontrolleri (B-W1):
- Adres alanı klavyeyle: "antalya hav" yazın, **↓** ve **Enter**; öneri seçilir ve "Fiyat … bölgesine göre hesaplanır" görünür.
- Adres seçmeden **Fiyatları göster**: düğme artık soluk değildir; basınca "Sizi nereden alacağımızı seçin." uyarısı çıkar ve imleç **Nereden** alanına gider. Aynısı `/book` sayfasındaki rota formunda da geçerlidir.
- **Tek yön / Gidiş-dönüş** seçicisinde ok tuşları seçimi değiştirir. Yolcu ve bagaj **−/+** düğmelerinin ekran okuyucu adı "Yolcu sayısını azalt" gibidir.
- İşletim sisteminde "hareketi azalt" açıkken sayfa kaydırılmadan tüm bölümler görünür; kapalıyken giriş sahnesi oynar, "Nasıl çalışır" rayı görününce çizilir, Vito görününce yola girer.

Rezervasyon sihirbazı ek kontrolleri (B-W2):
- Adım göstergesi oturumsuz kullanıcıda dört adımdır (**Araç, Bilgiler, Doğrulama, Onay**) ve telefon doğrulandıktan sonra da dört kalır; oturumla gelen kullanıcı üç adım görür. Telefonda (dar ekran) yalnızca etkin adımın adı yazılır.
- Her adımda **Geri** başlığın sağındadır; **Rotayı değiştir** sonrası **Vazgeç, araçlara dön** önceki rotaya döner.
- **Bilgiler**: ad boşken **Devam** → "Yolcunun adını ve soyadını yazın." ve imleç ad alanına gider. Uçuş numarasına `TK` yazıp **Devam** → alanın altında "Uçuş numarası geçersiz…"; düzeltince kaybolur (`TK12`, `TK1234` geçerlidir).
- **Bilgiler, yolcu kimlikleri (K-94)**: yalnızca yolcu adı yazılıp **Devam** → ilk eksik alan 1. yolcunun cinsiyetidir, imleç oraya gider ve altında "Cinsiyeti seçin." yazar; 2. yolcuda "Adı yazın." ve "Kimlik numarasını yazın." görünür. Geçersiz T.C. no (`12345678901`) → "T.C. kimlik numarası geçersiz. 11 haneyi kontrol edin."; yabancı uyrukta kısa numara (`AB1`) → "Pasaport numarası 5-20 harf ve rakamdan oluşmalı.". Sunucu bir yolcuyu reddederse sihirbaz Bilgiler adımına döner ve o yolcunun alanı işaretlenir.
- **Onay**: üç kutu işaretsiz gelir; ilk ikisi işaretlenene kadar ödeme düğmesi kapalıdır ve yanında nedeni yazar. Kampanya kutusu isteğe bağlıdır. Kartın üstünde iptal kademeleri yazar (48 saat ve üzeri %100, 24-48 saat %50, 24 saatten az iade yok).
- Backend kapalıyken (veya ağ kesikken) araç adımında "Sunucuya ulaşılamadı…" ve **Tekrar dene** görünür; adres aramasında da aynı.

SMS doğrulama ek kontrolleri (B-W3; `/book` Doğrulama adımı ve oturumsuz `/account`, `/data-request`):
- Oturum denetlenirken kısa süre "Oturum denetleniyor…" görünür, boş ekran kalmaz.
- Telefon alanının başında seçili ülkenin kodu (ör. **+90**) yazar; ülke değişince değişir. Numara ülke kodu olmadan yazılır; yine de `+90 532…` yazılırsa kod ikinci kez eklenmez.
- **Kod gönder** her zaman basılabilir; çok kısa numarada alanın altında "Telefon numarasını kontrol edin." çıkar ve imleç alana döner. İstek sürerken düğme "Gönderiliyor…" yazar.
- Kod adımında "Kodu **+90 …** numarasına gönderdik." yazar ve imleç kod alanındadır. Yanlış kod (`000000`) → alanın altında "Kod hatalı veya süresi dolmuş.", imleç koda döner; numara değişmez.
- **Kodu tekrar gönder** ilk gönderimden sonra 45 saniye "… sn sonra tekrar gönderebilirsiniz" diye sayar; süre dolunca basılır ve "Yeni kodu … numarasına gönderdik." yazar, sayaç yeniden başlar.
- **Numarayı değiştir** telefon adımına döner; yazılan numara alanda kalır.
- Türkiye seçiliyken `+49 151 …` yazılırsa kod Almanya numarasına gider ve **Numarayı değiştir** sonrası ülke **Deutschland (+49)** görünür (para birimi de numaraya göre euro olur, K-105). `(+90) 532 …`, `0090 532 …` ve `90 532 123 45 67` aynı numaraya (+90 532…) gider. Listede olmayan bir kod (`+81 …`) alan hatası verir.

### 2. Serbest adres ve gerçek noktaya göre fiyat (K-58)
1. Mobil veya web rezervasyonda **Nereye** alanına ilçe değil, gerçek bir adres yazın: "Kemer Marina", "Rixos Sungate", "Atatürk Caddesi Konyaaltı". Google Places sonuçları "başlık, adres" biçiminde gelir (backend `GETAWAY_PLACES_PROVIDER=google`, anahtar `backend/.env`).
2. Antalya Havalimanı → **Kalkan** ve ardından → **Kaş Merkez**: ikisi aynı ilçede olsa da mesafe ve fiyat farklıdır (gerçek noktalar arası karayolu); fiyat 5'in katıdır.
3. Rota adımında (fiyat istenmeden önce, `POST /routes/preview`), araç seçiminde ve rezervasyon detayında harita rotası web, iOS ve Android'de düz/kesikli çizgi değil, yolları izleyen çizgidir (Google Routes). iOS ve Android'de harita Google Haritalar'dır; anahtarsız derlemede harita yerine "Google Haritalar anahtarı bu derlemede tanımlı değil." uyarısı çıkar.
4. **Taksim**: "Bu adres hizmet alanımızın dışında" hatası.

### 3. Planlı işte manuel atama ve yolculuk (admin + sürücü + müşteri)
1. Admin → **Eşleştirme**: Senaryo 1'deki iş listede → **Sürücü seç** → Mehmet Demir → **Ata**.
2. Müşteri web → **Rezervasyonlarım** → rezervasyon: sürücü adı, araç ve plaka görünür.
3. Sürücü önizleme (8082) → demo sürücü 1 ile giriş → **Yaklaşan işler** → işe dokunun.
4. **Yola çıktım** → **Geliştirme: konum gönder** (birkaç kez).
5. Müşteri web veya mobil (8081) rezervasyon detayı: "Canlı takip" kutusu ve konum bağlantısı görünür (web 5 sn, mobil WebSocket).
   - Telefonda veya Android emülatöründe (Expo Go) iki ekranın üstündeki harita gerçek haritadır: alış (daire) ile varış (kare) arasındaki rota çizgisi ve sürücü işaretçisi (halka) görünür. Sürücü ekranında işaretçi sürücünün son paylaştığı konumdur. Web önizlemesi (8081/8082) stilize SVG haritayı göstermeye devam eder. Örnek görüntüler: `docs/ui-review/screenshots/after/mobile/android-map-*.png`.
6. Sürücü: **Vardım** → **Yolcu alındı** → **Tamamlandı**. Müşteri tarafında zaman çizelgesi ilerler, sonuç **Tamamlandı**.
7. Sürücü → **Kazanç**: hakediş "Ödeme bekliyor" olarak görünür.
8. U-ETDS: atamadan sonra admin rezervasyon detayında bacak satırında **U-ETDS** rozeti görünür (alış 2 saat içine girince "Gönderildi"); sürücü T.C. no, hata ve yeniden deneme için senaryo 4c.

### 4. Anlık çağırma yok, en az 2 saat önceden rezervasyon (K-91, K-94)
1. Web: http://localhost:3000/tr → **Alış tarihi ve saati** alanının altında "Anlık çağırma yapılamaz: rezervasyon, alış saatinden en az 2 saat önce yapılmalıdır." notu görünür. Saati şimdiden 20 dakika sonraya ayarlayın: alanın altında kırmızı "Alış saati en erken … olabilir." çıkar, **Fiyatları göster** ile ilerlenemez. 2 saat 15 dakika sonrası seçilince hata kalkar.
2. Rezervasyon sihirbazı: bilgiler adımında "Hemen al" seçeneği yoktur. Adres çubuğuna eski bir bağlantıyla yakın saat verilirse (`/tr/book?from=ayt&to=kemer&at=<30 dk sonrası>`) araç adımında "Seçtiğiniz alış saati çok yakın…" uyarısı ve **Alış saatini değiştir** düğmesi çıkar, araç kartları gösterilmez.
3. Sihirbaz açıkken süre dolarsa (alış saati 2 saatin altına düşerse) onayda rezervasyon reddedilir, müşteri saat seçimine döner ve nedeni görür.
4. Mobil müşteri (8081): **Ne zaman?** altında yalnızca tarih/saat seçici vardır (Şimdi/Sonra seçici yok); kural notu görünür, çok yakın saat seçilince kırmızı uyarı çıkar ve **Fiyatları göster** pasif olur.
5. Admin: **Yeni rezervasyon**'da "Tür" seçimi yoktur; alış zamanının altında "Anlık çağırma yok: en az 2 saat sonrası" yazar, yakın saatte "En erken … olabilir" hatası çıkar.
6. API: `GET /api/v1/booking-rules` → `{"min_lead_hours":2,"daily_min_lead_hours":24,"instant_allowed":false}`. Admin > Ayarlar'da `scheduled_min_lead_hours` 2-72 arasında kabul edilir (1 reddedilir); 2'den büyük değer web, mobil ve admin'de kural notuna yansır.
7. Eski anlık teklif akışı (sürücüye teklif kartı) yalnızca `GETAWAY_ALLOW_INSTANT_BOOKINGS=true` ile açılır (geliştirme ve test); canlıda kapalıdır.

### 4b. Yolcu kimlik formu (K-94)
1. Web: alış saatini 2 saatten sonraya seçip araç ve bilgiler adımına gelin. **Yolcu bilgileri** bölümünde yolcu sayısı kadar satır vardır: ad, soyad, uyruk (ülke listesi), cinsiyet (E/K) ve kimlik. Uyruk Türkiye ise T.C. kimlik no istenir (geçerli örnek: `10000000146`; sağlama toplamı yanlış numara alan hatası verir), diğer uyruklarda pasaport no istenir (5-20 karakter, örnek: `C01X00T47`).
2. Alanlar boşken ilerlenemez; hata alanın altında okunur. Doğru girince rezervasyon onaylanır; yolcu sayısı artırılınca yeni satır açılır.
3. Mobil müşteri (8081) ve admin **Yeni rezervasyon** (transfer ve günlük kiralama) aynı alanları ister; admin günlük girişinde de en az 2 saat ön süre uygulanır.
4. Rezervasyon detayında ve admin rezervasyon sayfasında kimlik numarası maskeli görünür (ilk ve son hane dışında yıldız).
5. Veri talebi dökümünde (admin, KVKK) yolcu kimliği maskeli + cinsiyet olarak yer alır; müşteri anonimleştirilince yolcu kayıtları silinir.

### 4c. U-ETDS durumu, sürücü T.C. no ve yeniden deneme (K-94)
Hazırlık: backend `.env` içinde `GETAWAY_UETDS_PROVIDER=fake` (sahte sağlayıcı, dış istek yok; `off` bildirimi kapatır, `soap` gerçek servistir ve kurum hesabı ister).
1. Admin (3001) > Sürücüler > bir sürücü > **T.C. kimlik no** alanına geçerli numara girin (örnek `10000000146`); kayıttan sonra alan maskeli görünür.
2. Planlı bir rezervasyona o sürücüyü atayın; alış saati 2 saat içine girince (veya `uetds_submit_before_minutes` ayarını büyütünce) dakikalık iş bacak satırında **U-ETDS** rozetini "Gönderildi" yapar.
3. Sürücüyü değiştirin: eski sefer iptal edilir, yeni sürücüyle yeniden bildirilir. Sürücüyü bırakırsanız açık sefer iptal edilir.
4. Sürücünün T.C. no'sunu boş bırakıp atama yapın: rozet "Hata" olur ve yalnızca bu durumda (ops/admin rolü) **Yeniden dene** düğmesi görünür; numarayı girip düğmeye basınca bildirim yeniden gider. "Reddedildi" durumu aynı atamayla otomatik denenmez; bacak başka sürücü ya da araca atanırsa yeniden denenir. Sürücü bırakıldıktan sonra açık seferin iptali reddedilirse rozet "Atanmamış" değil "Hata" olur ve **Yeniden dene** görünür. Yolcu kimlik listesi eksik eski rezervasyonda hata "Yolcu kimlik bilgileri eksik" yazar.
5. Alıştan 3 saat önce hâlâ sürücüsüz bacak için admin'e bir kez alarm gelir (`unassigned_alarm_hours`, Ayarlar).
6. Admin > Ayarlar: `uetds_submit_before_minutes` (60-1440), `unassigned_alarm_hours` (2-24) ve `scheduled_min_lead_hours` (2-72) etiketli görünür.

### 4d. Yolcu kimliği düzeltme ve sonucu belirsiz U-ETDS bildirimi (K-94)
1. Admin (3001, ops/admin) > bir rezervasyon > yolcu listesi > **Kimlikleri düzelt**. Kayıtlı numara maskeli yazar; numara boş bırakılırsa korunur, uyruk değişirse yeni numara istenir. **Kaydet** → "Yolcu kimlikleri kaydedildi." Yalnızca değişen yolcular gönderilir.
2. Bildirilmiş bir seferde düzeltme yapılınca mesaj "U-ETDS bildirimi yeni bilgilerle yeniden gönderilecek." der; dakikalık iş eski seferi kapatıp yenisini açar. Alış saati geçmiş ve bildirilmiş seferde kimlik kaydedilir ama yeniden bildirim yapılmaz.
3. Sefer açma isteğinin yanıtı alınamazsa rozet "Hata", açıklama "Yanıt alınamadı; sefer açılmış olabilir…" olur ve **Yeniden dene** çıkmaz. U-ETDS ekranına bakıp **Kontrol sonucunu gir**: açık sefer varsa referansını yazıp **Bu seferi kapat** (kapatılır, iş sürüyorsa yenisi açılır), yoksa **Açık sefer yok** (yeni sefer açılır).
4. Başka işin referansı, kayıtlı olandan farklı referans ya da bitmiş yolculuk için referans girilirse kayıt değişmez, nedeni yazılır.

### 5. İptal ve iade
1. 48 saatten uzak bir rezervasyonda **Rezervasyonu iptal et** → "%100 iade" önizlemesi → **İptali onayla**.

   Rezervasyon detayı ek kontrolleri (B-W6; `/bookings/<kod>`):
   - Açılırken önce "Oturum denetleniyor…", sonra "Rezervasyon bilgileri yükleniyor…" görünür; boş ekran kalmaz. Backend kapalıyken "Sunucuya ulaşılamadı…" ve **Tekrar dene**.
   - Başlık kartında kod, durum rozeti ve "Toplam tutar" (API'nin tutarı, tek satır). Bilgi kartında etiketler yazılı: Yolcu, Not, Rezervasyon tarihi; adres satırı "Adres".
   - **Rezervasyonu iptal et** → panel açılır ve odak panel başlığına gider. Panelde "İade tutarı" (API'nin önizlemesi, ör. ₺4.190,00), "Şimdi iptal ederseniz iade oranı %100." ve K-14 kademeleri birebir ("…48 saat veya daha önce iptalde %100, 24-48 saat kala %50 iade yapılır; 24 saatten az kala iade yapılmaz.") + "İptal ve iade politikası" bağlantısı. Ödeme alınmamış rezervasyonda "Bu rezervasyon için ödeme alınmadı, iade yapılmaz."
   - Kırmızı **İptali onayla** ile çerçeveli **Vazgeç** aynı boyuttadır. **Vazgeç** paneli kapatır, odak **Rezervasyonu iptal et**'e döner. Onaylanınca yeşil "Rezervasyon iptal edildi." duyurulur ve odak ona gider; rozet "İptal edildi" olur, `?paid=1` ile gelinmişse "Rezervasyonunuz onaylandı" kutusu kalkar. Çift tıklama tek istek gönderir.
   - Geçersiz kod (`/tr/bookings/ZZZZZZ`, durum 404) veya başkasına ait/olmayan kod: "Rezervasyon bulunamadı" + "Bu koda ait rezervasyon bulunamadı." + **Rezervasyonlarım** / **Yeni rezervasyon** (yeniden deneme yok).
   - Canlı takip (sürücü yoldayken, 5 sn yoklama): konum tazeyken yeşil kutu, nabızlı nokta, "Son güncelleme: SS:DD:ss" ve **Haritada aç**. Backend durdurulursa veya sürücü konum göndermeyi bırakırsa (konum zamanı değişmez) yaklaşık 15 sn sonra kutu kehribara döner (istek asılı kalsa da): "Konum güncellenemiyor", son güncelleme saati yerinde, bağlantı "Son bilinen konumu haritada aç", nokta nabızsız, **Yenile** düğmesi. Backend açılınca kendiliğinden yeşile döner.
   - Rezervasyonlarım (`/tr/bookings`) oturum denetlenirken boş değil, "Oturum denetleniyor…" gösterir.
   - Rezervasyonlarım kod alanı (B-W8): altında "GA ile başlayan 8 karakter; onay SMS'inizde yazar." yazar. "GA12" yazıp **Bul**'a basın (veya oturumsuzken alandan çıkın): "Rezervasyon kodu GA ile başlar ve 8 karakterdir (ör. GA7K3P9Q)." ve odak alana döner. "ga-7k3p 9q" yapıştırılınca "GA7K3P9Q" olur. Girişliyken alan boşken **Bul** → "Rezervasyon kodunu girin.". Alandan **Bul** düğmesine Tab ile geçmek hata göstermez (düğme kaymaz). Rezervasyonu olmayan hesapta "Henüz rezervasyonunuz yok." başlıklı boş durum ve **Yeni rezervasyon**; rezervasyonu olan hesapta "Rezervasyonlarınız" başlıklı liste.
   - Sayfa açılırken konum hiç alınamazsa kutu "Sürücü konumu şu an alınamıyor" değil, kehribar "Konum güncellenemiyor" + **Yenile** gösterir.
   - Rezervasyonlarım listesi alınamazsa (backend kapalı) "Henüz rezervasyonunuz yok" yerine "Sunucuya ulaşılamadı…" + **Tekrar dene**; oturum düşmüşse giriş formu "Oturumunuz sona erdi…" notuyla gelir. Liste satırında güzergâh "Antalya Havalimanı (AYT) → Kemer" biçimindedir.
   - Rezervasyon sihirbazında oturum denetimi ağ hatası verirse adım göstergesi yerine "Sunucuya ulaşılamadı…" + **Tekrar dene** çıkar; **Devam et** müşteriyi doğrulama adımına göndermez, hatayı formda gösterir. Onay adımında oturum düşerse doğrulama adımı "Oturumunuz sona erdi…" ile açılır. Onay adımındaki yasal bağlantılar ekran okuyucuda "(yeni sekmede açılır)" der; ödeme düğmesi kapalıyken nedeni düğmeye bağlıdır.
   - İptal onayında ağ hatası olursa kırmızı uyarı panelin içinde, **İptali onayla** düğmesinin hemen üstünde görünür.
2. 24 saatten yakın bir rezervasyon için admin → **Rezervasyonlar** → detay → İptal bölümünde gerekçe yazın, iade oranını boş bırakın: %0 uygulanır. Oranı 100 yazarak operasyonel iptal (tam iade) deneyin.
3. Admin → **Ödemeler ve iadeler**: iade kayıtları.
4. **Başlamış yolculuğun iptali (K-57):** sürücü **Yolcu alındı** dedikten sonra admin rezervasyon detayında düğme **Yolculuğu iptal et** olur; onay penceresi sürücüye bildirim gideceğini söyler. İptal edilince sürücünün yolculuğu kapanır, müşteri tarafında durum "İptal" olur.
5. **Elle para iadesi (K-57):** tamamlanmış (veya kısmen iade edilmiş) bir rezervasyonda admin detayında **Para iadesi** kartı kalan iade edilebilir tutarı gösterir. Tutar + gerekçe → **İade et** (veya **Tamamı**). Ödeme "Kısmi iade" / "İade edildi" olur; kalandan fazlası yazılırsa düğme kapalıdır, API "iade tutarı kalan iade edilebilir tutarı aşıyor" der. Destek rolü bu kartı görmez.
6. **Hakediş iptali (K-57):** tamamlanmış rezervasyonun detayında **Sürücü hakedişleri** tablosunda **Hakedişi iptal et** → gerekçe. Durum "İptal" olur, sürücünün **Kazanç** ekranında bekleyen tutar düşer. Aynı işlem **Sürücü hakedişleri** sayfasında her satırda da var (rezervasyon kodu bağlantılı). Ödeme kaydı oluşturulmuş ("Ödeme kaydında") veya ödenmiş hakedişte düğme yoktur, API `ledger_in_payout` / `ledger_paid` döner. İptal ederken "Bekleyen sürücü hakedişlerini de iptal et" kutusu da aynı işi yapar.

### 6. Başarısız ödeme
1. Ödeme ekranında sahte sayfada **Reddet** → "Ödeme tamamlanamadı. Kart bilgilerinizi kontrol edip…" (kırmızı uyarı; tutar ve özet yerinde kalır) → siyah **Tekrar dene** → **Ödemeyi onayla**.

Ödeme ekranı ek kontrolleri (B-W4; `/bookings/<kod>/pay`):
- Açılırken önce "Oturum denetleniyor…", sonra "Rezervasyon bilgileri yükleniyor…", ardından "Güvenli ödeme sayfası hazırlanıyor…" görünür; boş ekran kalmaz.
- Özet kartında ödenecek tutar (API'nin tutarı, tek satır), rezervasyon kodu, güzergâh ve alış tarihi; altında kilit simgesiyle kart bilgisi notu ve saat simgesiyle "Ödemeyi {tarih saat} (Türkiye saati) öncesinde tamamlayın; ödenmeyen rezervasyon iptal edilir." yazar (zaman API'nin `payment_due_at` değeri: oluşturma + admin ayarı `pending_payment_minutes`, admin girişinde elle verilen süre).
- Sahte ödeme sayfası açıkken üstünde "Ödemeniz bekleniyor. Onaylandığında bu sayfa kendiliğinden ilerler." yazar; bu sırada **Tekrar dene** düğmesi yoktur (açık ödeme sayfası sıfırlanmaz).
- Backend kapalıyken (veya ağ kesikken) sayfa "Sunucuya ulaşılamadı…" ve **Tekrar dene** gösterir; backend açılıp düğmeye basınca ödeme sayfası gelir.
- Sahte sayfada **Ödemeyi onayla** sonrası bildirim gecikirse "Ödemeniz onaylanıyor…" görünür (sayfa yoklamaya devam eder, onay gelince detaya geçer). 75 saniye içinde onay gelmezse sarı uyarı ile **Durumu yenile** ve **Ödemeye dön** çıkar; **Ödemeye dön** adresten `result`'ı kaldırıp yeni ödeme sayfası açar. Denemek için: tarayıcıda `/tr/bookings/<ödeme bekleyen kod>/pay?result=ok` açın.
- Ödeme sayfası açıkken backend durdurulursa (veya istek asılı kalırsa) birkaç saniye sonra "Otomatik güncelleme durdu…" ve **Durumu yenile** görünür; ödeme sayfası kapanmaz.
- Ödeme sayfası açıkken oturum düşerse (ör. başka sekmede çıkış yapılırsa) ödeme sayfası yerinde kalır; üstünde "Oturumunuz sona erdi. Ödemeyi tamamladıysanız durumu, yeniden giriş yaptıktan sonra görürsünüz." ve **Yeniden giriş yap** çıkar. Basıp giriş yapınca yeni ödeme sayfası açılmaz: "Önceki ödemenizin sonucu denetleniyor…" ve **Ödemeye dön** görünür; ödeme onaylanınca detaya geçilir (K-45). Ödeme sayfası açık değilken oturum düşerse SMS girişi "Oturumunuz sona erdi…" notuyla gelir.
- Hesabım (B-W9): yeni hesapta "Kampanya ve fırsat iletileri almak istiyorum." kutusu işaretsizdir. İşaretleyince "Tercihiniz kaydedildi. Kampanya iletileri açık.", kaldırınca "… kapalı." görünür; sayfa yenilenince seçim korunur. Backend kapalıyken kutuya basılırsa kutu değişmez ve onay kartında "Tercihiniz kaydedilemedi. …" çıkar. Profil yüklenirken "Hesap bilgileriniz yükleniyor…"; **Kaydet** sırasında "Kaydediliyor…", sonra "Kaydedildi.". Kutuya basınca kayıt sürerken kartta "Kaydediliyor…" görünür, kutu soluklaşır ve ikinci basış bir şey göndermez. E-posta alanına "ad-ornek.com" yazıp **Kaydet** → "E-posta adresini kontrol edin (ör. ad@ornek.com)." ve kayıt gönderilmez.
- Yasal sayfalar (B-W11–14, `/tr/legal/cancellation`, `privacy`, `distance-sales`, `cookies`): başlığın hemen altında "Bu metin taslaktır ve hukuki onay bekliyor." ve "Sürüm 1.0". İptal sayfasında üç kademe gri bir blokta ayrı satırlar. KVKK metninde başlığın altında beş bölüm bağlantısı; birine tıklayınca bölüm başlığı üst bilginin altında görünür. Yazdır (Ctrl+P) önizlemesinde üst bilgi, alt bilgi ve bölüm bağlantıları yok, taslak notu var.
- 404 (B-W15, `/tr/bu-sayfa-yok` veya `/tr/legal/olmayan`): "404", açıklama ve **Ana sayfaya dön**, **Rezervasyonlarım**, **Rezervasyon** bağlantıları; tarayıcı sekmesinde "404 | Getaway Transfers".
- Veri talebi (B-W10, `/tr/data-request`): "Talep türü" altında üç seçenek görünür ve hiçbiri seçili değildir. Seçmeden **Talebi gönder** → "Talep türünü seçin." ve odak ilk seçeneğe. Bir tür seçip gönderin: düğme "Gönderiliyor…" olur, sonra "Talebiniz alındı. Son tarih: …" ve talep "Taleplerim" listesinde "Açık" rozetiyle görünür; seçim ve not temizlenir. "Verilerimin silinmesi" seçilip gönderilince önce "Silme talebini onaylayın" paneli çıkar (talep henüz gitmez): **Vazgeç** paneli kapatır, **Silme talebini gönder** talebi gönderir. Sonuç mesajı, yeni tür seçince veya nota yazınca kalkar. Talebi olmayan hesapta "Henüz bir talebiniz yok."; backend kapalıyken listede "Sunucuya ulaşılamadı…" + **Tekrar dene** (form yine kullanılabilir).
- İnternet kesikken ödeme, detay, Rezervasyonlarım, Hesabım sayfaları SMS girişi değil "Sunucuya ulaşılamadı…" ve **Tekrar dene** gösterir; bağlantı gelince **Tekrar dene** ile sayfa açılır ve odak sayfa başlığına gider. Sunucu 15 sn içinde yanıt vermezse aynı hata çıkar.
- Ödeme sayfası 45 sn içinde açılamazsa önce rezervasyon yeniden okunur: ödenmişse detaya geçilir, değilse "Ödeme sayfası zamanında açılamadı…" + **Tekrar dene**. Onay adımında rezervasyon oluşturma 45 sn içinde yanıt vermezse ödeme düğmesi kapanır ve "…oluşmuş olabilir. Yeniden göndermeden önce Rezervasyonlarım'a bakın." + **Rezervasyonlarım** bağlantısı çıkar.
- Var olmayan veya başkasına ait kodun ödeme adresi "Rezervasyon bulunamadı" + **Rezervasyonlarım** / **Yeni rezervasyon** gösterir.
- **Tekrar dene**'ye çift tıklamak tek bir ödeme sayfası açar.
- İptal edilmiş bir rezervasyonun ödeme adresi açılırsa "Bu rezervasyon iptal edildi" ile **Yeni rezervasyon** ve **Rezervasyonu görüntüle** görünür; ödenmiş rezervasyonda "Ödemeniz alındı…" yazar ve detaya geçilir.

Ödeme sonucu geçiş ekranı (B-W5; `/booking/payment-result`):
- Sahte sağlayıcıda **Ödemeyi onayla** veya **Reddet** sonrası sayfa kısa süre "Ödeme sonucu alınıyor…" (başlık "Ödeme") gösterir, sonra ödeme ekranına döner; boş sayfa görünmez.
- Adresi doğrudan açmak (`/tr/booking/payment-result?status=ok`) bekleyen rezervasyon yoksa Rezervasyonlarım'a, varsa ilgili rezervasyonun ödeme ekranına götürür.
- Yönlendirme 8 saniyeden uzun sürerse (ağı yavaşlatın) "Yönlendirme beklenenden uzun sürüyor…" notu ve "Rezervasyonlarım" bağlantısı çıkar. Dört dilde (tr, en, de, ru) denenebilir.

### 7. Yeni sürücü başvurusu ve belge onayı
1. Sürücü önizleme → çıkış → yeni bir numarayla giriş → **Sürücü kaydı** formu: ad, WhatsApp (isteğe bağlı), çalıştığı il (zorunlu).
2. **Belgeler** → **Sürücü detayları**: İletişim ve bölge kartında WhatsApp ve il değiştirilip **Kaydet**. Kişisel belgeler: kimlik kartı, ehliyet, adli sicil, D2, TÜRSAB. Satıra dokunun; süreli belgede önce son geçerlilik tarihi (GG.AA.YYYY) girilir, sonra **Dosya seç ve gönder** (PDF/JPEG/PNG). Satır "İnceleniyor" olur.
3. **Araç detayları**: **Araç ekle** ile aracı ekleyin; dört fotoğraf kutusuna (dış görünüm, ön koltuklar, arka koltuklar, bagaj) JPEG/PNG yükleyin, küçük resim görünür; ruhsat, muayene (tarihli) ve sigorta (tarihli) yükleyin. PDF fotoğraf olarak reddedilir.
4. Admin → **Sürücüler** (Başvuru) → sürücü: "Sürücü detayları" ve "Araç detayları" bölümleri. Belgeleri **Görüntüle**, **Onayla** (süreli belgede tarih dolu gelir; adli sicil, ruhsat ve fotoğraflarda tarih gerekmez) → aracı **Aktif**, sürücüyü **Onayla**.
5. Sürücü ana ekranında durum **Onaylı** olur, çevrimiçi anahtarı görünür.
6. Admin → **Belge takibi**: süresi yaklaşan belgeler burada listelenir.

### 8. Hakediş ve banka dosyası
1. Senaryo 3 tamamlandıktan sonra admin → **Sürücü hakedişleri** → **Ödeme kayıtlarını oluştur**.
2. **Banka dosyası (CSV)** indirin → kayıtta dekont no yazıp **Ödendi**.
3. Sürücü → **Kazanç**: kayıt **Ödendi** olur.

### 9. KVKK veri talebi
1. Müşteri web → **Hesabım** → **Veri talep formu** → "Verilerimin silinmesi" → gönder.
2. Admin → **KVKK veri talepleri** → **İşleme al** → **Tamamla**. Silme için admin → **Müşteriler** → **Verileri sil** (aktif rezervasyonu olmayan müşteride).
3. **Erişim talebi (K-87):** müşteri "Verilerime erişim" talebi gönderir. Admin → **KVKK veri talepleri** satırında (ya da **Müşteriler** listesinde) **Veri dökümü** → `getaway-veri-dokumu-….json` iner: ad, telefon, e-posta, rezervasyonlar ve adresler, ödemeler, mesajlar maskesiz görünür; sürücü adı ve telefonu yoktur. Admin → **Denetim kayıtları**'nda `customer.export` satırı. Operasyon ve destek rolünde ve silinmiş müşteride düğme görünmez.

### 10. Roller ve 2FA
1. Admin → **Kullanıcılar ve roller** → yalnızca "Muhasebe" rolüyle kullanıcı oluşturun (geçici parola).
2. Gizli pencerede http://localhost:3001 → yeni kullanıcıyla giriş, QR kurulumu → **Parolamı değiştir** ekranı "Hesabınız geçici bir parolayla açıldı" notuyla açılır; menü boştur, başka sayfaya gidilemez (K-86).
3. Geçici parola ve yeni parolayı (en az 12 karakter) girin → panel yeniden yüklenir, menüde yalnızca finans ekranları görünür.
   - Geçici parola 7 gün geçerlidir. Süresi dolunca giriş "Geçici parolanın süresi doldu" der; admin aynı sayfada **Parola ver** ile yenisini belirler, açık oturumlar kapanır (K-106).
4. Admin → **Denetim kayıtları**: giriş, oluşturma, parola değişikliği ve belge görüntüleme kayıtları.

### 11. Fiyat kuralı sürümleme
1. Bir rezervasyonun tutarını not edin.
2. Admin → **Fiyatlandırma** → Minivan için km fiyatı 1,30 olan yeni kural ekleyin.
3. Web'de aynı rotada yeni fiyat yükselir; eski rezervasyonun tutarı değişmez.
4. Gidiş-dönüş indirimi varsayılan olarak %5'tir (K-30). Web'de gidiş-dönüş seçip toplamın iki tek yönün toplamından %5 az (5'in katına yuvarlı) olduğunu kontrol edin. Admin → Fiyatlandırma'dan değiştirilebilir.

### 12. Para birimi
1. Giriş yapmadan fiyat alın (site dili Türkçe olsa da, ülke Türkiye seçilse de): fiyatlar **euro** (K-105).
2. Bilgiler adımından sonra **+90** ile başlayan numarayla girin: onay adımında iki paket de, özet kutusu ve toplam da **TL** olur; Standart'ta "araçta nakit" de TL yazar. Araç adımına dönünce fiyatlar TL kalır. Kur TCMB'den saatlik otomatik gelir (admin → Döviz kuru, K-33). Tüm fiyatlar 5'in katıdır (K-32).
3. Çıkış yapıp başka ülke koduyla (+49, +44...) girin: her yer euro. Profilde ülkeyi Türkiye yapmak para birimini değiştirmez.
4. Aynı adımları mobil uygulamada ve günlük kiralamada deneyin.

### 13. Dil
1. Web üst menüden dili değiştirin (şu an TR, EN, DE, RU; hedef on dil, K-34). Mobil müşteri uygulaması cihaz (tarayıcı) diline göre açılır.

### 14. Uber tarzı akış: havuz, navigasyon, bildirim, sohbet, bitirme (mobil)

Hazırlık: emülatörde müşteri Expo Go'da (8083), sürücü geliştirme derlemesinde (`com.getawaytransfers.driver`, Metro 8084). Ayrıntı: "Android emülatörü".

1. Müşteri: AYT → Kemer, **Planla**, yarın; araç seç, öde. Rezervasyon detayı "Sürücü aranıyor".
2. Sürücü (onaylı demo sürücü, çevrimdışı da olur): ana ekranda **İş havuzu** listesinde iş görünür (kazanç, zaman, km, "Planlı"). Anlık işlerde önce **GO** gerekir; size gönderilmiş anlık teklif üstte geri sayımlı koyu kartta çıkar.
3. İşe dokunun: **iş ayrıntısı** açılır. Haritada rota uçları kırpılmış, yolcu yalnızca baş harfle, adres yok; mesafe, süre, yolcu/bagaj, "Size N km". **Reddet** işi havuzunuzdan kaldırır; **Kabul et** yolculuk ekranını açar. Aynı işi başka sürücü sonra açarsa "Bu iş artık havuzda değil" görür.
4. Müşteri tarafında bildirim: "Sürücünüz belli oldu" (ad, araç, plaka). Detayda sürücü kartı ve **Sürücüye yaz**.
5. Sürücü yolculuk ekranı: üstte "Alışa N dk · X km" kapsülü, haritada sürücüden alış noktasına rota. **Alışa yol tarifi** (veya sağ üst navigasyon düğmesi) Google Haritalar'da yol tarifini açar. **Yola çıktım** → müşteriye "Sürücünüz yola çıktı. Tahmini varış N dk". İlk kez "Konum izni: Her zaman" istenir; verilirse bildirim çubuğunda "Yolculuk sürüyor" görünür ve uygulamadan çıkılsa da konum paylaşılır.
6. Emülatörde GPS yerine **Geliştirme: hedefe yakın konum** düğmesi alış noktasının yakınına konum yollar → müşteriye bir kez "Sürücünüz yaklaşıyor". (İlk tahmin 12 dk'dan uzunsa 10 dk kala "Sürücünüz 10 dk uzakta" da gelir.) Müşteri detayında "Sürücünüz ~N dk uzakta".
7. **Vardım** → müşteriye "Sürücünüz geldi". **Yolcu alındı** → hedef varışa döner, yol tarifi düğmesi **Varışa yol tarifi** olur, müşteriye "Yolculuğunuz başladı".
8. **Yolculuğu bitir** varışa uzakken kapalıdır ve altında "Varışa 42 km. 3 km içinde bitirebilirsiniz" yazar (adres koordinatı varsa 500 m). **Geliştirme: hedefe yakın konum** → düğme açılır → bitir. Müşteriye "Yolculuk tamamlandı".
9. Alternatif: yolcu araçtayken müşteri **Yolculuğu bitir** → "Yolculuk tamamlandı sayılır, iade yapılmaz" onayı → tamamlanır; sürücüye "Yolcu yolculuğu bitirdi".
10. Sohbet: iki taraf da hazır cevap veya serbest metin gönderir; karşı tarafa "… yazdı" bildirimi gelir (sohbet açıkken gelmez), okunmamış sayısı düğmede kırmızı rozet. Son mesajın altında "Okundu". Yolculuk bitince sohbet yalnızca okunur.
11. Müşteri atanmış işi iptal ederse sürücüye "Yolculuk iptal edildi" bildirimi gider.

Not: uygulama tamamen kapalıyken bildirim için FCM gerekir (açık konu); uygulama açık veya sürücüde yolculuk sürerken bildirimler yerel olarak gelir.
### 15. Admin'in manuel rezervasyonu (WhatsApp, telefon; K-54)

Hazırlık: admin paneli (3001), operasyon yetkili personel. Müşteri web sitesi (3000) ödeme bağlantısı için açık olmalı.

1. **Müşteriler → Müşteri ekle**: telefon (+49...), ad soyad, ülke, dil. Para birimini telefon belirler: +90 ise TRY, diğerleri EUR (K-105). Aynı numara yeniden eklenirse "Bu numarayla kayıtlı müşteri var" ve **Mevcut müşteriyi kullan**.
2. **Rezervasyonlar → Yeni rezervasyon**: telefonu yazıp **Müşteriyi bul**. Kayıt yoksa aynı ekranda müşteri eklenir ve seçilir; kartta "Henüz SMS koduyla giriş yapmadı".
3. Alış zamanı (en az 2 saat sonra; "Tür" seçimi yok, anlık çağırma yok), isteğe bağlı dönüş. Alış ve varış için **Adres veya otel ara** (öneri listesinden seçilir, bölge altta yazar) ya da **İlçe / havalimanı seç**; adres notu sürücüye gider.
4. **Fiyatları hesapla**: her araç tipi fiyatıyla listelenir, kapasiteyi aşanlar "Kapasite yetmiyor" ile seçilemez. Yolculuk bilgisi değişirse "fiyatları yeniden hesaplayın" uyarısı çıkar ve oluştur düğmesi kapanır.
5. İsteğe bağlı **Fiyatı değiştir**: yeni toplam ve gerekçe (gerekçesiz oluşturulamaz).
6. Kanal (WhatsApp vb.), yolcu adı, dil; **Yolcu bilgileri**nde her yolcu için ad, soyad, uyruk, cinsiyet ve T.C./pasaport no (K-94, senaryo 4b; günlük kiralamada da). **Ödeme**: (a) **Ödeme bağlantısı gönder**, süre 2-72 saat (alıştan en geç 2 saat öncesine kısalır), SMS kutusu; (b) **Ödeme alındı**: yöntem (havale, nakit, POS) ve dekont no.
7. KVKK/mesafeli satış onayı kutusu işaretlenmeden oluşturulamaz. **Rezervasyonu oluştur** → kod, son ödeme zamanı, kopyalanabilir ödeme bağlantısı ve WhatsApp metni. (a)'da müşteriye ödeme bağlantılı SMS gider (geliştirmede backend konsolunda), (b)'de rezervasyon hemen **Onaylandı** olur ve yalnızca onay SMS'i gider.
8. Ödeme bağlantısı: müşteri `http://localhost:3000/{dil}/bookings/{kod}/pay` adresini açar, aynı telefonla SMS koduyla girer, kartla öder → rezervasyon onaylanır; müşteri artık doğrulanmış görünür.
9. Rezervasyon detayı **Kaynak ve ödeme**: "Admin girişi · WhatsApp", son ödeme, fiyat değişikliği ve gerekçe, metni kopyala, **Ödeme SMS'ini yeniden gönder**, **Elle tahsilat** (tutar sabit, onay penceresi). Ödemeler tablosunda "Elle tahsilat · Havale / EFT" ve dekont no.
10. Ödeme süresi dolan ve ödenmeyen rezervasyon saatlik görevde "ödeme süresi doldu" ile iptal olur (genel 30 dk değil, rezervasyondaki süre).
11. Elle tahsil edilmiş rezervasyon iptal edilirse iade **Beklemede** kalır; muhasebe **Ödemeler ve iadeler**de **Elle iade yapıldı** ile dekont bilgisini girip kapatır, ödeme "İade edildi" olur.
12. Liste: **Kaynak = Admin girişi** filtresi ve "Admin · WhatsApp" sütunu.
### 16. Web'de yolculuk araçları ve admin şikâyet incelemesi (K-55)

Hazırlık: müşterinin web'den açtığı ve ödediği bir rezervasyon; sürücü uygulamasında iş kabul edilmiş olmalı.

1. Müşteri `http://localhost:3000/tr/bookings/{kod}` sayfasını açar. Sürücü atanınca sürücü kartının altında **Sürücüye yaz** çıkar; sürücü mesaj yazdıysa düğmede kırmızı sayı rozeti.
2. **Sürücüye yaz** → "{ad} ile mesajlaşma" paneli. Hazır cevaplar (Geliyorum, Bagajları alıyorum, Kapıdayım, Neredesiniz?) tek dokunuşla gider; serbest metin Enter ile gönderilir (Shift+Enter yeni satır). Son mesajın altında karşı taraf okuyunca "Okundu". Sürücüye bildirim gider.
3. Sürücü **Yola çıktım** deyince sayfa en geç 20 sn içinde yenilenir; kartta siyah satır "Sürücünüz ~N dk uzakta", **Vardım** sonrası "Sürücünüz alış noktasında", **Yolcu alındı** sonrası "Varışa ~N dk".
4. Yolcu araçtayken **Yolculuğu bitir** → "Yolculuk tamamlandı sayılır. Sabit fiyat değişmez ve iade yapılmaz." **Vazgeç** paneli kapatır; onaylayınca "Yolculuğunuz tamamlandı", durum **Tamamlandı**, sohbet düğmesi **Mesajları gör** (salt okunur). Sürücüye "Yolcu yolculuğu bitirdi".
5. Telefonda (390 px) sohbet paneli taşma yapmaz, yazma alanı ve **Gönder** alt alta.
6. Admin **Müşteri bitirişleri**: yolculuğu müşterinin bitirdiği bacaklar; "Süre (gerçek / plan)" ve planın yarısından kısa bitenlerde **Erken**. **Yalnızca erken bitenler** filtresi.
7. Koda tıklayıp rezervasyon detayı → **Müşteri–sürücü mesajları**: gerekçe (en az 5 karakter) yazılmadan **Mesajları göster** kapalı; gerekçeyle açılınca yazışma sürücü/müşteri adıyla ve okundu zamanıyla görünür, "Bu görüntüleme denetim kaydına yazıldı". **Denetim kayıtları**nda `booking.chat_view` ve gerekçe. Muhasebe rolü bu sayfaları görmez.

### 18. Yolculuk durumu canlı etkinliği (K-59; iOS ve Android derlemesi, Expo Go'da yok)
1. Müşteri rezervasyonu ödedikten sonra rezervasyon ekranı açılır (etkinlik alışa 90 dk kala başlar): iOS'ta Dynamic Island'da ve kilit ekranında "Sürücü aranıyor", Android'de bildirim çekmecesinde kaydırılamayan "Sürücü aranıyor" bildirimi görünür.
2. Sürücü kabul edince "Sürücü atandı · Mehmet · 07GA001 · Mercedes-Benz Vito", yola çıkınca "Sürücü yolda · 8 dk", varınca "Sürücü vardı · Geldi", yolcu alınınca "Yolculuktasınız · 40 dk"; ilerleme çubuğu her aşamada dolar.
3. Sürücü uygulamasında aynı anda "Yeni iş atandı", "Alışa gidiyorsunuz · 12 dk", "Alış noktasındasınız · Yolcu: Test Y.", "Yolcu araçta → Kemer" görünür (kilit ekranında tam ad ve tam adres yok).
4. Yolculuk bitince "Tamamlandı" 15 dk kalır (Android'de artık kaydırılabilir); iptalde hemen kalkar. Bildirime dokununca ilgili ekran açılır.
5. Otomatik: iOS iş akışı `s11/s12` (sürücü) ve `m17/m18` (müşteri) ekran görüntülerini, Android iş akışı `s12`, `m18` görüntülerini alır.

### 17. Uygulama kapalıyken bildirim (FCM, K-56; Android geliştirme derlemesi)
1. `backend/.env`: `GETAWAY_PUSH_PROVIDER=fcm`, `GETAWAY_FCM_CREDENTIALS_FILE=<servis hesabı JSON yolu>`; `mobile/.env.local`: `GETAWAY_GOOGLE_SERVICES_FILE=<google-services.json yolu>`. Backend'i yeniden başlatın; mobil için `expo prebuild` + derleme gerekir (Expo Go uzak push almaz).
2. Sürücü uygulamasında giriş yapın (bildirim izni verin). Beklenen: backend log'unda `POST /driver/me/push-token 204`.
3. Uygulamayı arka plana alın veya kapatın; müşteri web'den sürücüye mesaj yazsın (senaryo 16).
4. Beklenen: "Yolcu yazdı" bildirimi tek kez gelir; dokununca sohbet açılır. Uygulama açıkken aynı mesaj ikinci bildirim olarak çıkmaz.
5. Çıkış yapın, tekrar mesaj gönderin. Beklenen: bildirim gelmez.

### 19. Buluşma deneyimi (K-62)

1. Web'de ya da mobilde rezervasyon bilgileri adımında "Ekstralar" altından çocuk koltuğu seçin ve "Yolda market molası"nı işaretleyin. Sürücü iş havuzunda ve yolculuk ekranında bunları görür.
2. Sürücü uygulamasında Belgeler sekmesindeki "Sürücü kartım" kartından fotoğraf yükleyin ve dilleri seçin; araç eklerken renk girin. Müşteri rezervasyon detayında sürücünün fotoğrafını, aracın rengini ve konuştuğu dilleri görür.
3. Havalimanı alışında, alışa 12 saatten az kala müşteri "İndim", "Bagajdayım", "Çıkıyorum"a dokunur; sürücü her birini bildirim olarak ve yolculuk ekranında görür. Durum geri alınamaz.
4. "Buluşma noktasına yol tarifi" açılır: adımlar müşterinin dilindedir. Uçuş inince ya da "İndim" ya da sürücü "Vardım" deyince müşteriye rehber bildirimi bir kez gelir.
5. "Karşılayan yakınınızla paylaşın" bağlantısı oluşturulur; bağlantı gizli pencerede giriş olmadan açılır, adres, telefon ve yolcu adı görünmez. "Paylaşımı kapat" sonrası bağlantı "artık geçerli değil" der.
6. Çeviri açıkken (`GETAWAY_TRANSLATION_PROVIDER=google` ve anahtar) Almanca rezervasyonda müşterinin mesajı sürücüye Türkçe, sürücününki müşteriye Almanca gelir; altında aslı görünür. Sürücü Almanca konuşuyorsa çeviri yapılmaz.
7. Yolculuk bitince rezervasyon detayında yıldız ve bahşiş kartı çıkar. Bahşiş seçilirse ödeme sayfası açılır; ödenince sürücü "Bahşiş" bildirimi alır, Kazanç'ta komisyonu (%25) düşülmüş ayrı satır görünür (K-75).

### 20. Sürücü araçları (K-63; sürücü uygulaması)

1. Atanmış işi açın: "En geç HH:MM'de yola çıkın" kartı konumunuza göre görünür; geç kaldıysanız "Hemen yola çıkın" yazar.
2. Yolcu kartında yolcu, bagaj, çocuk koltuğu, dil ve müşteri notu tek kartta görünür.
3. "Yola çıktım" ve "Vardım" deyin: bekleme sayacı başlar, ücretsiz beklemenin bittiği saat yazar. Süre dolmadan "Yolcu gelmedi" kapalıdır.
4. Yolcu bu sırada durum bildirir ya da yazarsa bekleme 15 dk uzar. Uçuş takibi kapalıyken uçuşlu havalimanı alışında "Yolcu gelmedi" "operasyonla iletişime geçin" der. Süre dolunca, alış noktasındayken "Yolcu gelmedi" → onay: yolculuk tamamlanır, Kazanç'a hakediş eklenir, müşteriye "Sizi bulamadık" bildirimi gider. Admin rezervasyon detayında "vardi" ve "gelmedi" olaylarının konumu görünür.
5. Ana sayfadaki "Günlük plan": bugün/yarın işleri, tahmini kazanç ve varış bölgesinden dönüş işi önerileri. Akşam 20:00'de ertesi gün işi olan sürücüye özet bildirimi gelir; bildirime dokununca plan açılır.

### 21. Güvenlik sertleştirmesi akışları (2026-11-14)

1. **Silme talebi (senaryo 9'un devamı):** admin silme türündeki talebi **Tamamla** dediğinde anonimleştirme zorunlu çalışır; aktif rezervasyonu olan müşteride talep tamamlanamaz. Sonrasında müşteri adı, telefonu, yolcu adı, notlar ve iptal gerekçeleri anonimdir.
2. **Personel girişi:** aynı hesapta 10 hatalı parola → 15 dk kilit (aynı IP önekinden). 2FA adımında 5 hatalı kod → MFA jetonu geçersiz, baştan giriş. Aynı TOTP kodu ikinci kez kabul edilmez.
3. **2FA sıfırlama:** admin bir personelin 2FA'sını sıfırlayınca o personelin açık oturumları kapanır; yeniden girişte QR kurulumu ister.
4. **Askıdaki sürücü:** admin sürücüyü askıya alınca üzerindeki başlamamış işler havuza döner; sürücü uygulamasında iş ve yolcu verisi 403 döner, yalnızca başlamış yolculuğunu tamamlayabilir.
5. **Yolculuk zamanı:** sürücü alış saatinden 180 dk'dan erken **Yola çıktım**, 30 dk'dan erken **Yolcu alındı** diyemez; planlanan sürenin dörtte birinden kısa sürede bitiremez. Takılan işte operasyon **Zorla ilerlet** (en az 10 karakter gerekçe) kullanır; denetim kaydı `booking_leg.force_advance`.
6. **Belirsiz iade:** sağlayıcı yanıt vermeyen iade "Belirsiz" görünür. Yalnızca admin, PayTR panelinden kontrol ettikten sonra **Gerçekleşmedi, yeniden dene** ya da **Gerçekleşmiş, tamamlandı işaretle** der; diğer roller "admin'e iletin" notunu görür.
7. **Belge yükleme:** aynı türde ikinci bekleyen belge yüklenemez (409); sürücü bekleyen belgesini geri çekip yenisini yükler. 30 günde kota aşılırsa `document_quota_exceeded` hatası döner.
8. **Mobil geçersiz bağlantı:** `getaway://booking/..%2Fx` gibi bir bağlantı "Bağlantı geçersiz" ekranını açar, API isteği gitmez. `?pay=1` içeren derin bağlantı ödeme sayfasını kendiliğinden açmaz.
9. **Mobil çıkış:** sürücü yolculuk sürerken çıkış yaparsa "Yolculuk sürüyor" bildirimi kalkar ve konum paylaşımı durur.
10. **Hız sınırları:** fiyat teklifi IP başına dakikada 60, SMS kodu IP başına saatte 10; aşılınca 429.
11. **Reddedilen ödeme ve otomatik iade (K-74):** PayTR bildirimi tutar ya da para birimi denetimine takılırsa çekilen tutar otomatik iade edilir; admin Finans > İadeler'de "otomatik iade: reddedilen ödeme bildirimi" satırını görür. İade tamamlandıysa müşteri yeniden **Öde** diyebilir. İade başarısızsa rezervasyon "ödeme bekliyor" durumunda kalır, müşteri 409 `payment_under_review` alır ve süre dolsa da iptal olmaz; muhasebe **Yeniden dene** der ya da admin PayTR panelinde iadeyi doğrulayıp **Tamamlandı işaretle** der. Bahşiş ödemesinde de aynı denetim ve iade uygulanır.
12. **Web ve admin BFF:** başka kökenden gelen POST 403 alır; üretimde `ALLOWED_ORIGINS` tanımsızsa giriş dahil tüm yazma istekleri 403 döner. Admin'de `/bookings/abc` ya da `/drivers/..%2Fx` "Sayfa bulunamadı" gösterir. Üretimde çerez adları `__Secure-ga_at`, `__Secure-ga_rt` (admin `__Secure-gaa_*`); eski çerezli oturum ilk istekte yeni ada taşınır.
13. **SMS kodu sınırı (2026-11-20):** aynı numaraya bir saatte 6. kod istendiğinde web ve mobil "Çok fazla deneme yapıldı. N dakika sonra tekrar deneyin." der (N, ilk kodun bir saati dolana kadar kalan dakika); yanıtta `Retry-After` başlığı vardır.
14. **Sohbette okundu (2026-11-20):** sohbeti yalnızca açmak (GET) mesajları okundu yapmaz; web ve mobil sohbet ekranı okunmamış mesaj varsa `POST …/messages/read` çağırır, karşı tarafta "okundu" görünür. Admin işi başka sürücüye atarsa yeni sürücü sohbet ekranında önceki yazışmayı görmez, müşteri tümünü görür.

### 24. Uygulamasız müşteri: WhatsApp/SMS bildirimi, maskeli arama, destek hattı (K-92)

Geliştirmede sağlayıcılar kapalıdır; denemek için backend'i `GETAWAY_WHATSAPP_PROVIDER=console`, `GETAWAY_CALL_PROVIDER=console`, `GETAWAY_WHATSAPP_WEBHOOK_SECRET=<en az 24 karakter>` ile başlatın (iletiler ve aramalar backend konsoluna yazılır, gerçek gönderim olmaz).

1. Admin > **Ayarlar > Destek hatları**: `support_whatsapp` = `+90 532 000 11 22`, `support_phone`, `support_hours` (boş = 7/24), `driver_ops_whatsapp`. Yanlış numara "uluslararası biçimde olmalı" hatası verir; boş bırakılan kanal hiçbir yerde görünmez.
2. Web alt bilgisi: **WhatsApp destek** ve **Destek hattı** bağlantıları (wa.me ve tel:) ve çalışma saati. Rezervasyon ve takip sayfasının altında **Yardıma mı ihtiyacınız var?** kartı. Mobil müşteri: rezervasyon ekranının altında aynı kart, **Profil**'de WhatsApp ve telefon satırları.
3. Uygulamasız müşteri (web'den rezervasyon, mobilde giriş yok): sürücü işi kabul edince backend konsolunda `WhatsApp (console) -> ***1234: gt_driver_assigned/<dil>` görünür. WhatsApp kapalıysa aynı içerik SMS olarak gider (sürücü adı, plaka, rezervasyon bağlantısı, "Yardım: ..." satırı). 5 dakika içinde teslim bildirimi gelmezse işçi aynı içeriği bir kez SMS ile yineler. Mobil uygulamaya giriş yapmış müşteri yalnızca push alır.
4. Maskeli arama: alıştan 3 saatten fazla varken rezervasyon sayfası "Sürücünüzü … itibarıyla buradan arayabilirsiniz" yazar. Pencere açılınca **Sürücünüzü arayın** → "Telefonunuz birazdan çalacak…" (konsolda `Arama (console): ***müşteri -> ***sürücü`). Sürücü uygulamasında yolculuk ekranında **Yolcuyu ara** (önce sürücünün telefonu çalar). Saatte 6 denemeden sonra "çok fazla arama" uyarısı; yolculuk bitince düğme kalkar.
5. Sürücü uygulaması yolculuk ve Profil ekranlarında, sürücü web panelinin Özet sayfasında **Operasyon hattı** kartı.

## Otomatik testler

- **Güvenlik testleri (2026-11-14):** backend tam süit 422 test (`tests/test_*phase1*.py`, `test_phase2_*.py`, `test_review_*.py`, `test_payments_hardening.py` dahil). Mobil 108 test (`routeParams`, `signout`, `tracking-task`, `urlPolicy`, `app-config`, `liveSocket`, `booking-deeplink`). Web `npx playwright test bff-hardening csp-fallback`, admin `npx playwright test e2e/security.spec.ts --project=desktop --no-deps` (giriş ve backend gerekmez). CI güvenlik taraması: `.github/workflows/security.yml` (gitleaks, bandit, pip-audit, npm audit, CodeQL). Kontrol listesi: `docs/security/checklist.md`.
- **GitHub CI** (`.github/workflows/ci.yml`): her PR'da backend pytest, mobil tsc + jest + lint, web ve admin tsc + lint, kök betik testleri ve token uyumu otomatik koşar. Playwright testleri CI'da yoktur, yerelde çalıştırılır.
- **Lint taban çizgisi**: `node scripts/lint-baseline.mjs <web|admin|mobile>`. İhlal sayısı `scripts/lint-baseline.json` değerini aşarsa başarısız olur; ihlal giderildiyse aynı dosyadaki sayı düşürülür.
- **Getaway: Backend testleri**: iş kuralları, API, adres ve ilçe çözümleme, ödeme, eşleştirme ve WebSocket. Tam süit 918 test (2026-12-25; K-94 U-ETDS ve yolcu kimlikleri `tests/test_k94_uetds.py`, `tests/test_k94_uetds_corrections.py`), yaklaşık 12 dk: `cd backend && GETAWAY_TEST_DATABASE_URL=postgresql+psycopg://getaway:getaway@127.0.0.1:5432/getaway_test .venv/Scripts/python -m pytest -q`.
- **Web ön süre ve yolcu kimlikleri (K-94)**: `cd web && npx playwright test lead-time book --workers=1` (2 saatlik kural notu ve engel, sihirbazda yakın saat uyarısı; yolcu satırları, eksik alan adları ve ilk alana odak, geçersiz T.C./pasaport, sunucu reddinde yolcunun işaretlenmesi, yolcu başına bir kimlik gönderimi).
- **Getaway: Tip denetimi (web, admin, mobil)**.
- **Web ve admin Playwright + axe** (`web`: `npm run test:e2e` 3000'de; `admin`: `npm run test:e2e` 3001'de çalışan sunucuya karşı). Admin testleri için yerelde ayrı bir e2e admin hesabı kullanılır; e-posta, parola ve TOTP sırrı yalnızca git'e girmeyen `admin/.env.e2e.local` dosyasındadır (`ADMIN_E2E_EMAIL`, `ADMIN_E2E_PASSWORD`, `ADMIN_E2E_TOTP_SECRET`; sır ilk girişte otomatik yazılır). Değerler yoksa oturum isteyen testler atlanır. Admin manuel rezervasyon akışı: `cd admin && npx playwright test manual-booking --workers=1`; şikâyet incelemesi: `npx playwright test trip-review --workers=1`; web yolculuk araçları: `cd web && npx playwright test trip-tools --workers=1` (müşteri ekleme, fiyat, oluşturma, elle tahsilat, axe).
- **Lint**: `npm run lint` (`web`, `admin`, `mobile`). Taban çizgisindeki bilinen ihlaller nedeniyle sıfırdan farklı çıkış beklenir (web 0/0, admin 0 hata/2 uyarı, mobil 5/1; `docs/ui-review/lint-taban.md`); sayılar artmamalıdır.
- **Web ortak dosyalar** (`cd web && npx playwright test shared`, iki proje): üst bilgide axe ihlali yok, eşleşmeyen adres (`/tr/yok`) yerel 404 çizer (`html[lang=tr]`, `h1` "404", durum 404, üst bilgi ve "Ana sayfaya dön"), Tab ile odaklanan düğmede 2 px lake siyah halka, yer tutucunun gerçek zemine karşı WCAG kontrastı dinlenme ve üzerine gelme halinde ≥ 4,5 (ana sayfa adres alanı, rezervasyon kodu alanı), 390 px'te açık mobil menü Esc ile kapanır ve odak menü düğmesine döner, hareket azaltmada adım çizgisi dolu. Geliştirme sunucusunda kararlı sonuç için `--workers=1`.
- **Mobil birim testleri**: `cd mobile && npm test` (jest-expo + React Native Testing Library; 177 test, yolcu kimlik formu ve web dosya yükleme biçimi dahil).
- **Kök betik testleri**: `node --test "scripts/*.test.mjs"` (renk tokenı üreticisi, 5 test). Token kaynağı ile üretilmiş dosyaların uyumu: `node scripts/sync-tokens.mjs --check`.
- **Ekran görüntüsü ve axe betikleri**: `scripts/ui-shots` (`npm ci`, sonra `node web.js --out after` vb.; ayrıntı `scripts/ui-shots/README.md`). Geliştirme veritabanında rezervasyon ve sahte ödeme oluşturur.

## Yeni iller, komisyon ve bahşiş (K-75, K-95)

1. Web ana sayfasında "Hizmet verdiğimiz havalimanları" listesinde 10 havalimanı (IST, SAW, ESB, ADB, NAV, ASR dahil) görünür; alt bilgide yeni havalimanları ve rotalar (ör. İstanbul Havalimanı → Sultanahmet) vardır. Mobil ana ekranda üstteki hap "7 ilde hizmet" der, havalimanı satırlarında il adı doğrudur.
2. Rezervasyonda "Sabiha" → "Taksim" seçilir: fiyat gelir (km başına 1,10 €, minivan çarpanı, 5'in katı). "Göreme" Nevşehir Merkez, "Erciyes" Develi, "Alaçatı" Çeşme ilçesine bağlanır. "Trabzon" "hizmet alanımızın dışında" hatası verir.
3. Ödeme ve tamamlama sonrası admin Finans > Hakedişler'de komisyon normal fiyatın %25'idir (60 € işte 15 € komisyon, 45 € sürücü; Plus'ta sürücü payı değişmez). Eski rezervasyonlar kendi oranıyla kalır.
4. Yolculuk bitince puan kartında bahşiş seçilir (ör. 10 €), sahte ödeme sayfasında **Ödemeyi onayla**: sayfa "Sürücünüze bahşiş" başlıklı dönüş ekranından rezervasyon detayının puan bölümüne döner, "10 € bahşiş toplamınıza eklendi … Yeni toplam: …" yazar. Sürücüye "Bahşiş: 7,50 EUR … Komisyon düşülerek Kazanç'a eklendi" bildirimi gider; hakedişte bahşiş satırı 10 € brüt, 2,50 € komisyon, 7,50 € net.
5. Bahşiş sayfasında **Reddet** seçilirse puan bölümünde "Bahşiş ödemesi tamamlanmadı…" uyarısı ve yeniden **Bahşişi öde** düğmesi çıkar.
6. Admin (operasyon) **Katalog → Buluşma rehberi**: listede her havalimanı (yeni altı dahil) için rehber, adım sayısı, fotoğraf sayısı ve eksik diller görünür. **Düzenle** ile adım metni değiştirilir (Türkçe ve İngilizce açık, diğer on dil "Diğer diller" altında, K-77), adım taşınır/silinir, **Kaydet**. Kayıtlı adımda **Fotoğraf ekle** ile JPEG/PNG/WebP yüklenir, önizleme çıkar; **Fotoğrafı kaldır** + Kaydet fotoğrafı siler. **Gizle** rehberi müşteriden gizler (önizleme admin'de görünmeye devam eder).

## Kısa yolculuk ve on iki dil (K-76, K-77)

1. Rezervasyonda "Taksim" → "Sultanahmet" (birkaç km), ülke Almanya: her araçta en az **60 €** görünür, rezervasyon devam eder (hata yok). Gidiş-dönüş seçilince toplam **60 €** olur (indirim 30 € tabanının altına indirmez). +90 numarayla giriş yapınca aynı fiyatların TL karşılığı görünür (K-105).
2. Ana sayfada SSS "Fiyat nasıl hesaplanır?" cevabında kısa yolculuklarda en düşük ücretin 60 € olduğu yazar (12 dilde).
3. Üst bardaki dil seçicide 12 dil kendi adıyla listelenir (Türkçe, English, Deutsch, Español, Русский, Français, العربية, 简体中文, 日本語, Italiano, Português, 한국어); seçilen dilde sayfa yenilenir ve seçim hatırlanır.
4. **العربية** seçilince sayfa sağdan sola akar: logo sağda, menü solda, metinler sağa yaslı, düğmelerdeki oklar sola bakar, Latin harfli rota adları ("Antalya Havalimanı → Kemer") soldan sağa okunur; fiyat ve saatler Batı rakamıyla yazılır; telefon alanı soldan sağa kalır. Yatay kaydırma çıkmaz (telefon genişliğinde de).
5. **日本語 / 简体中文 / 한국어** seçilince metinler sistem yazı tipiyle düzgün görünür, başlıklarda harfler üst üste binmez.
6. Ülkeye göre açılış (canlıda CDN başlığıyla; yerelde başlık elle verilerek denenir): `curl -sI -H "x-country-code: SA" http://localhost:3000/` → `location: /ar`; `DE` → `/de`, `BR` → `/pt`, `NL` → `/en` (desteklenmeyen dil). Türkiye'den Almanca tarayıcıyla (`x-country-code: TR`, `accept-language: de`) → `/de`, Felemenkçe tarayıcıyla → `/en`. Dil seçiciyle seçim yapılmışsa (`NEXT_LOCALE` çerezi) ülke dikkate alınmaz.
7. Yasal sayfalarda Türkçe dışındaki dillerde "Türkçe sürüm bağlayıcıdır" notu görünür.
8. Mobil müşteri uygulaması telefonun dilinde açılır (12 dil); telefon dili desteklenmiyorsa (ör. Felemenkçe, bölge Belçika) Fransızca, bölge de desteklenmiyorsa İngilizce. Telefon dili Arapçayken uygulama sağdan sola açılır, geri okları sağa bakar. Sürücü uygulaması her zaman Türkçedir; sürücü profilinde 12 dil seçilebilir.
9. Admin **Yeni rezervasyon**ta müşteri dili listesinde 12 dil vardır; seçilen dilde SMS ve WhatsApp paylaşım metni üretilir (ör. İspanyolca "Hola …, se ha creado su reserva").

## Şoförlü günlük kiralama (K-29, K-79)

1. **Web:** menüde **Günlük kiralama** (`/tr/daily`). Başlangıç noktası (ör. Kemer'de bir otel), ilk gün saati (en az 24 saat sonra; daha yakın tarih alan hatası verir), gün sayısı (1-14), paket (Tam gün / Yarım gün), yolcu ve bagaj, ardından **Fiyatları göster**. Her araçta "€… / gün · Günde 10 saat · 200 km" ve toplam görünür (+90 telefonla giriş yapıldıysa TRY, yoksa EUR; K-105). Tam gün fiyatları EUR'da Minivan 250, VIP Van 275, Minibüs 300, VIP Minibüs 375 (K-82). Listenin altında ve onay özetinde "Günlük fiyatlara günde 200 km'ye kadar yol dahildir." yazar (yarım günde 120 km).
2. Araç, yolcu adı ve gün planı notu, **Yolcu bilgileri** (her yolcu için ad, soyad, uyruk, cinsiyet, T.C./pasaport no; K-94, senaryo 4b), SMS doğrulama; onay ekranında K-14 iptal metni ve aşım ücreti bilgisi, **Rezervasyonu oluştur ve öde**. Ödeme sayfasında satırlar "1. gün", "2. gün" diye görünür.
3. Rezervasyon detayında "Günlük kiralama · N gün · Tam gün", günlük sınırlar ve her gün ayrı yolculuk kartı.
4. **Mobil müşteri:** ana sayfada **Günlük şoförlü araç** kartı, aynı adımlar (yolcu kimlik formu dahil); rezervasyon ekranına geçer, ödeme açılır.
5. **Sürücü:** iş havuzunda "Günlük" rozeti, "Günlük kiralama · 10 sa / 200 km", varış "Gün boyu, müşteriyle"; iş detayında "GÜNLÜK İŞ". Kabulden sonra yolculuk ekranında **Gün planı** notu. Sürücü günü asgari süreden önce bitiremez (`trip_too_short`); müşteri **Yolculuğu bitir** ile günü dilediği an bitirebilir. Bitiş yeri serbesttir.
6. **İptal:** 3 günlük kiralamada 1. gün 24 saatten yakınsa iade önizlemesi 1. gün %0, 2. gün %50, 3. gün %100 toplamını gösterir.
7. **Admin:** Fiyatlandırma, **Günlük kiralama fiyatları** (yeni sürüm ekle, kapat; yalnızca admin). Rezervasyonlarda **Hizmet: Günlük kiralama** filtresi; detayda paket, gün ve aşım bilgisi.
8. **Tek gün iptali (K-80):** ödenmiş 3 günlük kiralamanın detayında her başlamamış günün kartında **Bu günü iptal et**; panel o günün iade tutarını gösterir, **Günü iptal et** ile yalnızca o gün iptal olur ("3. gün iptal edildi. İade: …"), kart "İptal" rozetiyle kalır. Son açık günde bağlantı görünmez (tam iptal kullanılır). Mobilde aynı bağlantı onay penceresiyle.
9. **SMS:** ödeme sonrası onay SMS'i "Gunluk kiralama rezervasyonunuz onaylandi. Kod: …, 3 gun, ilk gun …" yazar ("Kemer > Kemer" yok).
10. **Admin manuel günlük:** **Yeni rezervasyon** → müşteri → **Hizmet: Günlük kiralama**; ilk gün, gün sayısı, paket, başlangıç noktası, **Fiyatları hesapla** (her araçta günlük fiyat ve sınırlar), ödeme bağlantısı ya da elle tahsilat. Paylaşım metninde günler "1) tarih otel" diye listelenir.
11. **Admin günler kartı:** rezervasyon detayında **Günlük kiralama: günler** tablosu (durum, süre, sürücünün km'si, aşım bilgisi). **Uygun sürücüleri getir** → sürücü ve araç → **N günü ata** (bütün açık günler tek sürücüye; bir gün uygun değilse hiçbiri). **Tek gün iptali** (gün, gerekçe, isteğe bağlı iade oranı; politika iadesi önizlenir).
12. **Dinlenme:** günlük kiralama günü atanmış sürücü, gün bitiminden 9 saat içinde başlayan transferi iş havuzunda görmez (`daily_rest_hours`).
13. **Sürücü gün sonu km:** günlük işte yolculuk başladıktan sonra yolculuk ekranında **Gün sonu km** kartı; km girilip **Km'yi kaydet** ("Kaydedildi: 268 km."); gün bittikten sonra 24 saat içinde güncellenebilir. Admin günler tablosunda km ve aşım görünür.

## Popüler yerler ve API kullanımı (K-61)

1. Admin'de (operasyon rolü) **Katalog → Popüler yerler** açılır. "Yeni yer" ile ad, açıklama, bölge ve konum girilip kaydedilir (ör. üç otel: "Rixos ...").
2. Web ya da mobil rezervasyonda adres alanına adın ilk 3 harfi yazılır: kayıtlı yerler ilk sırada görünür. Yazmaya devam edilince (4+ karakter) tam arama sonuçları da eklenir.
3. Listeden kayıtlı yer seçilir; fiyat teklifi normal akışla gelir.
4. Bir oteli ya da mekânı en az iki farklı müşteri ücretli aramadan seçince aynı sayfadaki "Adaylar" tablosunda görünür (ev ve sokak adresleri sayılmaz). "Listeye al" ad, açıklama ve isteğe bağlı konumu sorar ve yeri listeye ekler; "Gizle" adayı kaldırır.
5. Yer "Kapat" ile pasifleştirilince aramada görünmez. Konumu başka ilçede olan ya da havalimanı bölgesine bağlanan yer kaydedilmez, hata mesajı en yakın ilçeyi söyler.
6. Sayfanın altındaki "Ücretli servis kullanımı" tablosunda gün gün rota, adres arama, adres seçimi ve uçuş için ücretli ve ücretsiz (önbellek + liste) istek sayıları görünür. Aynı rota için ikinci fiyat teklifinde "ücretsiz" sayısı artar.

## Uçuş takibi (K-60)

Ön koşul: backend `.env`'de `GETAWAY_FLIGHT_PROVIDER=aerodatabox` ve anahtar, ARQ işçisi çalışıyor.

1. Havalimanından alışlı, alışı 4 saatten yakın bir rezervasyonda gerçek bir uçuş numarası girin (ör. o gün AYT'ye inen bir sefer), ödeyin, sürücüyle kabul edin.
2. En geç bir dakika içinde sürücü yolculuk ekranındaki Rota kartında "TK1234 · Zamanında/Rötarlı/Havada · tahmini iniş HH:MM" görünür.
3. Müşteri rezervasyon detayında (web ve mobil) uçuşun yanında "Tahmini iniş HH:MM", inince "İndi · HH:MM".
4. Admin rezervasyon detayında Uçuş sütununda durum ve saat.
5. Yanlış uçuş numarasında üç sorgudan sonra sürücüde ve admin'de "Uçuş bulunamadı" görünür, sorgu durur.
6. Tahmini iniş 15 dk ve üzeri kayarsa sürücüye "Uçuş saati değişti" bildirimi, inişte "Uçuş indi" bildirimi gelir.
7. Başka bir sürücünün **iş teklifi** kartında (kabul öncesi) uçuş etiketi "Uçuş · Rötarlı · tahmini iniş HH:MM" görünür; uçuş numarası yazmaz. Uçuş henüz sorgulanmadıysa yalnızca "Uçuş var".
8. Gelen uçuşun tahmini inişi planlanandan 30 dk ve üzeri geç görünürse **müşteriye** bir kez "Uçuşunuzu takip ediyoruz … bu saat değişebilir. Sürücünüz … sizi bekleyecek." bildirimi gelir (rezervasyon dilinde, uçuş numarasız). 20 dk gecikmede, erken inişte veya iptalde gelmez.

## Sürücüye nakit ödeme (K-84)

1. Admin → **Yeni rezervasyon** → tek yön transfer → 5. Ödeme: **Yolcu sürücüye nakit öder** → oluştur. Rezervasyon "Onaylandı"; paylaşım metninde "Ödemeyi yolculukta sürücünüze nakit olarak yapacaksınız". Gidiş-dönüş veya günlükte seçenek pasif.
2. Müşteri web ve mobil rezervasyon detayında toplamın altında "Ödemeyi yolculukta sürücünüze nakit yapacaksınız." yazar.
3. Sürücü iş kartında "Nakit tahsil: €110" etiketi; kabulden sonra yolculuk ekranında "Yolcudan nakit alın".
4. Yolculuk bitince sürücü Kazanç ekranında "Şirkete ödenecek" kartı (şirket payı) görünür; hakediş geçmişine bu iş eklenmez.
5. Admin → Finans → **Sürücü hakedişleri** → "Sürücüden alınacak": satır açık; dekont no yazıp **Ödendi** → kapanır, sürücünün kartından düşer. Dekontsuz kapatılamaz. Yolcu ödemeden ayrıldıysa **Nakit alınmadı** (gerekçe zorunlu) → kayıt iptal, ödeme "iade edildi", bekleyen fatura iptal.
6. Nakit rezervasyonda müşteri iptal ekranında iade tutarı 0 görünür.

## K-81 iyileştirmeleri (2026-11-21)

1. **Fiyat değiştirme sınırı:** operasyon personeliyle Rezervasyonlar > Yeni rezervasyon; fiyatları hesaplayıp "Fiyatı değiştir"de sistem fiyatının yarısından düşük tutar girin. Beklenen: alan altında kırmızı "İzin verilen aralık … yalnızca admin girebilir", gönder düğmesi pasif. Admin rolüyle aynı tutar kabul edilir.
2. **Görev ayrılığı:** aynı formda fiyatı değiştirip "Ödeme alındı" seçin. Beklenen: "ödeme alındı kaydını siz giremezsiniz" uyarısı. Fiyatı değiştirilmiş rezervasyonun detayında elle tahsilatı başka bir operasyon personeli kaydeder; dekont/makbuz/slip numarası boşken düğme pasif.
3. **İncelemedeki ödemeler:** Finans > Ödemeler ve iadeler sayfasının başında tutarı tutmayan bildirimler ve iade durumları listelenir; iade tamamlanınca satır düşer.
4. **Sürücü fotoğrafı:** sürücü uygulamasında Belgeler > Sürücü kartım'dan fotoğraf yükleyin; "onay bekliyor" yazar ve müşteri kartında fotoğraf görünmez. Admin Sürücüler > sürücü > Profil fotoğrafı'ndan onaylayınca müşteride görünür; gerekçeyle reddedince sürücü gerekçeyi görür.
5. **Bahşiş iadesi:** bahşişli tamamlanmış rezervasyonun admin detayında Ödemeler tablosunda "Bahşişi iade et". Beklenen: iade tamamlandı, bahşiş hakedişi iptal, müşteri ekranında "Bahşişiniz iade edildi".
6. **Bütün günleri kabul et:** ödenmiş ve atanmamış çok günlük kiralamayı sürücü havuzunda açın; "Bütün günleri kabul et (N gün)" bütün günleri aynı araçla alır. Bir gün takvime uymuyorsa hiçbiri alınmaz ve uygun olmayan gün numaraları yazılır. Müşteriye tek "sürücünüz belli oldu" bildirimi gider.
7. **Rezervasyonlarım:** 20'den çok rezervasyonu olan müşteride listenin altında "Daha fazla göster".
8. **Veri talebi geri çekme:** Veri talebi sayfasında açık talepte "Geri çek"; durum "Geri çekildi" olur. İşleme alınmış talepte düğme yoktur.
9. **Onay adımı özeti (telefon):** rezervasyon sihirbazının onay adımında güzergâh, tarih ve araç en üstte görünür.
10. **Noktalı yol:** `/tr/a.b` adresi boş sayfa değil 404 sayfasını gösterir.
11. **Çıkış uyarısı (mobil):** internet kapalıyken çıkış yapın; "Çıkış yapıldı … sunucuya ulaşılamadı" uyarısı görünür, yerel oturum kapanır.
12. **Hazır olma:** `curl http://127.0.0.1:8000/ready` → `{"status":"ready",...}`; `X-Forwarded-For` başlığıyla 404.

## Olaylar, yolculuk geçmişi ve saklama (K-83)

Admin ve operasyon rolüyle (destek ve muhasebe bu ekranları görmez).

1. **Olay listesi:** Sistem > Olaylar. Beklenen: çözülmemiş olaylar seviye, kaynak (sunucu, zamanlanmış iş, web, admin, müşteri/sürücü uygulaması), tekrar sayısı ve son görülme ile listelenir; menüde açık olay sayısı rozeti (kritik varsa kırmızı).
2. **Olay ayrıntısı:** bir olaya tıklayın. Beklenen: teknik ayrıntı (kod konumu ya da maskelenmiş hata metni), son tekrarların senaryosu (kullanıcı türü, platform, sürüm, istek yolu şablonu, ilgili rezervasyon bağlantısı, istek kimliği). Telefon ve e-posta `[telefon]`, `[e-posta]` olarak görünür.
3. **İnceleme ve çözüm:** "İncelemeye al" → "Olay incelemeye alındı." "Çözüldü" not yazılmadan pasif; en az 5 karakterlik notla çözülür. Aynı hata tekrar ederse olay yeniden açılır ve e-posta gider.
4. **E-posta:** geliştirmede e-posta gönderilmez, backend logunda `E-posta (console)` satırı görünür. Alıcılar `GETAWAY_INCIDENT_ALERT_EMAILS` ile verilir; aynı olay saatte en fazla bir kez bildirilir.
5. **Hata kodu:** beklenmeyen bir sunucu hatasında yanıt gövdesinde `error.request_id` döner; aynı kimlik olay ayrıntısında "İstek kimliği" sütununda aranabilir.
6. **Yolculuk geçmişi:** Rezervasyonlar > bir rezervasyon > "Yolculuk geçmişi". Gerekçe 5 karakterden kısayken "Geçmişi göster" pasif. Açınca: rezervasyon oluşturma (platformuyla), ödeme sayfası ve sonucu, sürücü teklifleri, atama, sürücü adımları (varış ve bitişte koordinat; harita servisine gönderilmez), mesaj gönderimi (metin yok), bildirimler, varsa olaylar; zaman sırasıyla. Açılış Denetim kayıtları'nda `booking.timeline_view` olarak görünür.
7. **Uygulama hatası:** web, admin ya da mobil uygulamada yakalanmamış bir JavaScript hatası Olaylar'da "Uygulama/tarayıcı hatası" olarak, uyarı seviyesinde ve `kaynak: kod (ekran şablonu)` başlığıyla görünür; ileti yalnızca teknik ayrıntıdadır, e-posta gitmez (sayfa başına en fazla 5, mobilde oturum başına 10 rapor).
8. **Saklama:** günlük görev (`retention.purge`) 2 yıldan eski geçmişi ve denetim kaydını siler, 180 günden eski olay konumlarını boşaltır. Doğrulama: `backend/tests/test_k83_observability.py::test_retention_purge_deletes_and_clears_location`.

### 22. Kur ve nakit işte yolcu gelmedi (K-88)

1. **Kur:** admin (muhasebe) → **Döviz kuru**: tabloda "Efektif satış" ve "Döviz alış" sütunları; worker çalışıyorsa TCMB kaydı iki kurla gelir. Elle eklemede iki alan zorunludur; alış satıştan büyükse "alış kuru satış kurundan büyük olamaz" hatası.
2. +90 numaralı müşteriyle giriş yapıp fiyat alın: TL tutar euro fiyat x efektif satış kuru (5'e yuvarlı).
3. **Hakediş:** EUR bir işi tamamlayın → admin → **Sürücü hakedişleri**: TL karşılık döviz alış kuruyla hesaplanır.
4. **Nakit işte yolcu gelmedi:** nakit (sürücüye ödenecek) manuel rezervasyonda sürücü "Vardım", bekleme süresi sonunda "Yolcu gelmedi" der. Admin (operasyon) → **Nakit iş, gelmedi**: kayıt "Karar bekleyenler"de; sürücü payı görünür. Gerekçe (en az 10 karakter) ve tutar girip **Öde** → sürücü hakedişine eklenir (pay aşılırsa hata). Ya da **Ödeme yok**. Karar verilen kayıt "Karar verilenler"e geçer; ikinci karar verilemez. Destek rolü karar veremez.

### 23. Sürücü web paneli (K-89, K-90)

**Adres:** sürücü paneli `http://driver.localhost:3000` (Chrome/Edge `*.localhost`'u yerel makineye kendisi çözer; Safari ve bazı sistemlerde çözülmezse hosts dosyasına `127.0.0.1 driver.localhost` eklenir). Ana adreste (`localhost:3000`) sürücü paneli ve `/surucu` yoktur (404). Aşağıdaki yollar `driver.localhost:3000` altındadır.

1. http://driver.localhost:3000 → yeni bir numara yazın (ör. 532 418 77 51), **SMS kodu gönder**, sarı kutudaki kod → **Giriş yap**. Kayıt yoksa **Başvuru** formu açılır: ad soyad, il, (isteğe bağlı) WhatsApp, TÜRSAB no, IBAN; aydınlatma metni onayı → **Başvuruyu gönder**. Belgeler sayfası "Başvurunuz alındı" notuyla açılır, durum "Onay bekliyor".
2. **Belgeler:** bir belgede **Yükle** → PDF/JPEG/PNG seçin (süreli belgelerde son geçerlilik tarihi) → **Gönder**; durum "İnceleniyor". İncelemedeki belge **Geri çek** ile kaldırılır. **Araç belgeleri** sekmesi araç eklenmeden "Önce aracınızı ekleyin" der.
3. **Hesap ve araçlar:** WhatsApp ve il kaydı, konuşulan diller, profil fotoğrafı (onaya düşer), araç ekleme (plaka 07 ABC 123 biçimi) ve renk.
4. Demo sürücü 1 (+90 530 000 00 01) ile girin → **Özet**: bekleyen/ödenen hakediş, şirkete borç, yapılacaklar, araç. **Hakediş**: Bu ay / Geçen ay / Son 3 ay / Bu yıl ya da tarih aralığı; tabloda iş bazında döküm, ödemeler (dekont), nakit işler. **Excel indir** `getaway-hakedis-<başlangıç>_<bitiş>.xlsx` (Özet, Hakedişler, Ödemeler, Nakit işler sayfaları). **PDF olarak kaydet** yazdırma penceresini açar; önizlemede yalnızca döküm görünür (yatay A4).
5. **Çıkış** → giriş sayfası. Aynı tarayıcıda müşteri oturumu varsa etkilenmez (ayrı alan adı ve çerez).
5a. **Hesap ve araçlar > Giriş yapılan cihazlar:** bu cihaz "Bu cihaz" etiketiyle görünür. Aynı numarayla başka bir tarayıcıdan (ya da mobil sürücü uygulamasından) girin: numaraya "hesabiniza yeni bir cihazdan giris yapildi" SMS'i gider (geliştirmede backend konsolunda); ilk girişte ve tanınan cihazda SMS gitmez. İlk tarayıcıda listede iki cihaz görünür; **Oturumu kapat** ikinci cihazı düşürür, **Tüm cihazlardan çıkış yap** bu oturumu da kapatıp giriş sayfasına döner. Web oturumu 14 gün, mobil 30 gün sürer.
6. Panelde iş teklifi, yolculuk ve konum yoktur; bunlar Getaway Sürücü uygulamasındadır.

### 25. Standart ve Plus paketi (K-104)

1. Web'de ya da uygulamada bir güzergâh seçin. Araç adımından sonra iki paket görünür, **Standart** seçili gelir. Standart'ta "şimdi kartla" (%25) ve "araçta nakit" tutarı yazar, Plus'ta %10 yüksek tek tutar yazar. +90 telefonda iki paket de TL, diğerlerinde ikisi de eurodur (K-105).
2. Standart ile ödeyin: karttan yalnızca kapora çekilir. Şoför uygulamasında iş kartında alınacak nakit görünür; yolculuk bitince Kazanç'ta ödenecek hakediş oluşmaz (şoför payını nakit almıştır).
3. Plus ile ödeyin, alışa 25 saat varken iptal önizlemesini açın: %100. Standart'ta aynı saatte %50.
4. Günlük kiralama, Standart: nakdin tamamı ilk gün alınır, bütün günler tek şoföre atanır. İlk gün "Yolcu alındı" dendikten sonra müşteri iptal etmek isterse "bize ulaşın" uyarısı çıkar. Admin bir günü iptal edince rezervasyon sayfasında o günün nakdinin hangi şoförde olduğu ve müşteriye geri verilmesi gerektiği yazar.
5. Admin **Ayarlar**'dan paketleri kapatın: site tek fiyata döner.

### 26. Dönüş kuponu ve özür kuponu (K-98, K-102)

1. Tek yön transferi ödeyin. Onaydan 3 saat sonra (iş kuyruğu çalışırken) onay sayfasında ve rezervasyon detayında %5 kupon kodu ve ters güzergâh bağlantısı görünür.
2. Bağlantıyla yeni rezervasyon yapın: indirim uygulanır, şoförün kazancı değişmez. Kod ikinci kez kabul edilmez.
3. Admin rezervasyonu **bizim kaynaklı** diye iptal etsin: iade %100, müşteriye haber ve %5 özür kuponu gider. **Müşteri istedi** seçilirse normal kademe uygulanır, kupon verilmez.

### 27. Değişiklik, tek yolculuk iptali, ek yolcu, aşım (K-103)

1. Admin rezervasyon detayında tarih, saat, adres ya da aracı değiştirin: kaydetmeden önce fiyat farkı görünür. Fark istenirse müşteride **Ek ödeme** kartı çıkar, ödenir.
2. Gidiş-dönüş rezervasyonda yalnızca dönüşü iptal edin: iade dönüşün saatine göre hesaplanır, indirim kesintisi ayrı satırda yazar. Ödenmiş fark varsa yalnızca o yolculuğun payı iade edilir.
3. Şoför uygulamasında kişi sayısını artırın: araca sığıyorsa müşteriye kimlik formu düşer. Sığmıyorsa admin'e bildirim gelir.
4. Günlük kiralamada gün sonu kilometresini dahil olandan fazla girin: admin **Ek ödemeler**'de onaylar, müşteri öder, şoförün payı Kazanç'a eklenir.

### 28. Şoför ve operasyon uyarıları (K-101)

1. İşi alan şoför alışa 90 dakika kala yola çıkmazsa hatırlatma alır; 45 dakika kala admin **Olaylar**'da alarm görünür; alış saati geçince müşteriye "sürücünüz gecikiyor" gider.
2. Yola çıkmış işte şoför **Sorun yaşıyorum** der. Admin rezervasyonda bildirimi görür, başka şoför atar; yolcu araçtaysa kalan yol ve kazanç paylaşımı girilir. Müşteri "ek ücret ödemezsiniz" haberi alır.
3. Alışa 24 saatten fazla varken **İşi bırak** işi havuza döndürür; daha azsa personele istek gider.

### 29. Havalimanı buluşma noktası (K-97)

1. Admin **Buluşma rehberi**nde havalimanı noktaları "Kontrol edilmedi" başlar ve müşteride görünmez. Konumu kontrol edip onaylayın.
2. Müşteri rezervasyon detayında haritada iğneyi ve yol tarifini görür, **Buluşma noktasındayım** der; şoföre bildirim gider. Şoför tam ekran isim tabelasını açar.

### 30. Boş dönüş (K-99)

1. İl dışına ya da havalimanına giden, Plus ile ödenmiş işte şoför ayrıntı ekranında boş dönüş onayını açar ve yaşadığı ilçeyi seçer.
2. Bırakış noktasına 15 km içinde, varıştan 30-120 dakika sonra başlayan ve o yöne giden Plus iş ödenince havuza düşmeden bu şoföre atanır, hakediş yarımdır.
3. Onayı geri çekin: ilçe silinir, atanmış iş kalır.

### 31. Otel paneli (K-96)

1. Admin **Partner oteller** → otel ve yönetici hesabı açın; geçici parola bir kez görünür.
2. `http://partners.localhost:3000` → geçici parolayla girin, yeni parola belirleyin. **Yeni rezervasyon**da "bize ödeyeceğiniz" ve "misafir fiyatı" ayrı görünür; **Müşteri görünümü** açıkken yalnızca misafir fiyatı kalır.
3. Sahte kartla ödeyin. Misafire onay SMS'i gider; misafir kendi numarasıyla girince rezervasyonu ve otelin adını görür, tutar, ödeme ve iptal görmez.
4. Yönetici resepsiyon hesabı ekler; resepsiyon yalnızca kendi rezervasyonlarını görür. Aylık döküm toplamları gösterir.
5. Admin oteli kapatınca açık oturumlar hemen düşer.

### 32. İnternetsiz kullanım ve bildirim yedeği (K-102)

1. Uygulamada yaklaşan rezervasyon varken uçak modunu açıp uygulamayı yeniden başlatın: plaka, adres ve buluşma tarifi "Çevrimdışı, son güncelleme" notuyla görünür. Çıkış yapınca kayıt silinir.
2. Şoför internetsizken **Vardım** der: basış saklanır, bağlantı gelince gönderilir ve bekleme o andan sayılır.
3. Uygulaması olan müşterinin telefonu kapalıyken "sürücünüz geldi" olayı oluşturun: 5 dakika sonra aynı metin WhatsApp/SMS konsoluna düşer.

## Biten yolculukta yolcu bilgisi (K-106)

1. Şoför uygulamasında yolculuğu bitirin: yolcu adı ve adres görünmeye devam eder (unutulan eşya için).
2. Planlanan bitişten 24 saat sonra ya da iptalden hemen sonra aynı yolculukta ad "A***" olur; adres, not, uçuş no ve yazışma kalkar, kazanç kalır.
3. Admin'de bir rezervasyonu açın; **Denetim kayıtları**nda `booking.view` satırı görünür (aynı kişi için saatte bir).
