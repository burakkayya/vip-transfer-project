# Canlı ve staging kurulumu (tek sunucu, Docker Compose)

Bu klasör sunucuya kurulum için gereken her şeyi içerir. Gizli değerler hiçbir zaman repoya yazılmaz:
`.env.prod`, `.env.web`, `.env.admin`, `secrets/` ve `certs/` git dışındadır (`.gitignore`).

## Bileşenler

| Hizmet | Ne yapar | Dışarı açık mı |
|---|---|---|
| `caddy` | HTTPS sonlandırma, alan adlarına göre yönlendirme | Evet (80, 443; yalnızca Cloudflare IP'lerine) |
| `web` | Müşteri sitesi (Next.js) | Hayır |
| `admin` | Admin paneli (Next.js) | Hayır (Cloudflare Zero Trust önde) |
| `api` | Backend (FastAPI) | Hayır (Caddy üzerinden `api.`) |
| `worker` | Zamanlanmış işler (ARQ): kur, uçuş takibi, ödenmeyen iptal, teklif süresi, imha | Hayır |
| `migrate` | Her sürümde bir kez `alembic upgrade head` (tablo sahibi rol), ardından uygulama rolü yetkileri | Hayır |
| `db` | PostgreSQL + PostGIS (iç TLS) | Hayır |
| `redis` | Redis (iç TLS, parola, AOF) | Hayır |

## İlk kurulum

1. **Sunucu:** Türkiye'de bir VPS/VDS, Ubuntu 24.04, en az 4 vCPU / 8 GB. Docker Engine ve Compose eklentisi kurulur.
   Güvenlik duvarı: SSH yalnızca sizin IP'nizden. **Docker'ın açtığı portlar UFW kurallarını atlar**; 80/443 kısıtı
   `DOCKER-USER` zincirine yazılır (yalnızca [Cloudflare IP aralıkları](https://www.cloudflare.com/ips/)), ör.
   `iptables -I DOCKER-USER -i eth0 -p tcp -m multiport --dports 80,443 -j DROP` ve her Cloudflare aralığı için önüne
   `-s <aralık> -j RETURN`. Asıl koruma 5. adımdaki Authenticated Origin Pulls'tur (güvenlik duvarı ek katman).
2. **Kod:** `git clone` ile `/opt/getaway` altına alınır.
3. **Gizli değerler:** `cd deploy && sh init-secrets.sh` (veritabanı/Redis parolaları ve uygulama anahtarları
   rastgele üretilir; ekrana yazılmaz). API ve işçi en az yetkili `getaway_app` rolüyle bağlanır; tablo sahibi rolün
   adresi yalnızca `.env.migrate` içindedir (DB-01). Uygulama üretimde sahip ya da superuser rolle açılmayı reddeder. Ardından `.env.prod` içindeki boş sağlayıcı alanlarını (PayTR, Netgsm, Google,
   AeroDataBox, SMTP, olay e-postası) doldurun. `cp env.web.example .env.web`, `cp env.admin.example .env.admin`.
4. **İç TLS:** `sudo sh gen-internal-certs.sh` (veritabanı ve Redis sertifikaları).
5. **Cloudflare Origin sertifikası ve Authenticated Origin Pulls:** Cloudflare > SSL/TLS > Origin Server > Create
   Certificate (`getawaytransfers.com`, `*.getawaytransfers.com`, `getawaytransfer.com`, `*.getawaytransfer.com`).
   Sertifika `certs/origin/origin.pem`, anahtar `certs/origin/origin.key` (`sudo chown root:root` ve
   `sudo chmod 600`; Caddy ek yetkisiz çalıştığı için başka kullanıcıya ait 0600 dosyayı okuyamaz). SSL/TLS modu **Full (strict)**.
   SSL/TLS > Origin Server > **Authenticated Origin Pulls: Açık** ve **alan adı başına (per-hostname) kendi istemci
   sertifikamızla** (SEC-INF-2): Cloudflare'in ortak sertifikası her Cloudflare hesabında aynıdır, başka bir zone
   üzerinden gelen bağlantıyı ayırt etmez. Kendi CA'mızla bir istemci sertifikası üretilir, Cloudflare'e yüklenip
   dört alan adına bağlanır (K-90: `driver.` beşinci ana bilgisayar olarak aynı şekilde bağlanır); CA sertifikası `certs/origin/cloudflare-origin-pull-ca.pem` adıyla kaydedilir (Caddy
   yalnızca ona güvenir). Böylece sunucu IP'sine doğrudan ya da başka bir Cloudflare hesabından gelen istek Zero
   Trust'ı atlayamaz ve sahte `cf-connecting-ip` gönderemez. Ek katman: admin BFF'nin önünde Access JWT
   (`Cf-Access-Jwt-Assertion`) doğrulaması planlanmıştır (docs/acik_konular.md).
   Admin ve personel API uçları `api.` alan adından dışarıya kapalıdır (Caddy 404); admin paneli backend'e iç ağdan gider.
6. **FCM:** Firebase servis hesabı JSON'u `secrets/app/firebase-service-account.json`; konteyner kullanıcısı (uid 10001)
   okuyabilmeli: `chown 10001 secrets/app/firebase-service-account.json && chmod 400 ...`.
7. **DNS (Cloudflare, proxy açık):** `@`, `www`, `admin`, `driver`, `partners`, `api` → sunucu IP'si (A kaydı). `getawaytransfer.com` için de
   aynı ya da Cloudflare yönlendirme kuralı. Turhost'tan gelen park NS kayıtları (`www`, `ns1`, `test`, `track` vb.) silinir.
8. **Başlat:** `docker compose -f docker-compose.prod.yml up -d --build`. `migrate` şemayı günceller, sonra `api` ve
   `worker` açılır. İlk admin: `docker compose -f docker-compose.prod.yml run --rm api python -m app.cli seed` ve
   `... python -m app.cli create-admin --email <şirket e-postası>`.
9. **Sürücü paneli alan adı (K-90):** `driver.getawaytransfers.com` aynı `web` konteynerine gider; ayrı derleme yoktur.
   `.env.web` içinde `DRIVER_HOST=driver.getawaytransfers.com` ve `ALLOWED_ORIGINS` listesinde `https://driver.getawaytransfers.com`
   olmalıdır; `.env.admin` içinde `ADMIN_HOST=admin.getawaytransfers.com`. İkisi de üretimde tanımsızsa ilgili panel
   hiçbir adreste açılmaz (kapalı başarısızlık). Sürücü çerezleri yalnızca `driver.` ana bilgisayarına yazılır
   (`Domain` yok); müşteri ve admin oturumlarıyla paylaşılmaz. Origin sertifikası `*.getawaytransfers.com` kapsadığı için
   yeni sertifika gerekmez; Authenticated Origin Pulls yalnızca `driver.` ana bilgisayarına da bağlanmalıdır.
   `DRIVER_HOST` ve `ADMIN_HOST` çalışma anında (`env_file`) okunur; imajın derlemesinde tanımlı olmaları gerekmez.
   Yayından önce bir kez doğrulayın: `curl -H 'Host: admin.getawaytransfers.com' …` 200, yabancı `Host` 404 vermeli.
   **Otel paneli (K-96):** `partners.getawaytransfers.com` aynı biçimde çalışır: `.env.web` içinde `PARTNER_HOST` ve
   `ALLOWED_ORIGINS` listesinde `https://partners.getawaytransfers.com`, `.env.prod` içinde `GETAWAY_PUBLIC_PARTNER_URL`.
   Authenticated Origin Pulls bu ana bilgisayara da bağlanmalıdır. Otel hesabı admin panelindeki Partner oteller ekranından açılır.
10. **Zero Trust:** Cloudflare > Zero Trust > Access > Applications: `admin.getawaytransfers.com`, yalnızca şirket e-postaları.

## Güncelleme

```bash
git pull
docker compose -f docker-compose.prod.yml up -d --build
```

`migrate` her güncellemede yeni migration'ları uygular. Geri alma: önceki commit'e dönüp aynı komut (migration'lar
tek yönlü olabilir; veritabanı değişikliği içeren sürümden önce yedek alın).

## Yedekleme ve geri yükleme

- `backup.sh`: veritabanı dökümü (`pg_dump -Fc`) ve belge deposu, **age ile şifreli** (`AGE_RECIPIENT` zorunlu; döküm
  diske düz yazılmaz). `KEEP_DAYS` (14) günden eskiler silinir; `OFFSITE_CMD` ile sunucu dışı kopya (Türkiye'de S3
  uyumlu depo). age özel anahtarı sunucuda tutulmaz (şirket parola kasası). Her yedeğin yanına `sha256-*.txt`
  yazılır; aynı anda iki yedek çalışmaz.
- **Otomatik yedek (her gün 03:15, systemd):**
  ```sh
  sudo install -d -m 700 /etc/getaway
  sudo install -m 600 deploy/backup.env.example /etc/getaway/backup.env   # AGE_RECIPIENT, OFFSITE_CMD, BACKUP_PING_URL doldurulur
  sudo apt install -y age rclone
  sudo cp deploy/systemd/getaway-backup.{service,timer} /etc/systemd/system/
  sudo systemctl daemon-reload && sudo systemctl enable --now getaway-backup.timer
  sudo systemctl start getaway-backup.service && journalctl -u getaway-backup -n 20   # ilk yedeği elle deneyin
  systemctl list-timers getaway-backup.timer                                         # sonraki çalışma
  ```
  Repo `/opt/getaway` dışında ise servis dosyasındaki `ExecStart` yolu düzeltilir. `BACKUP_PING_URL` için bir
  izleme aracında günlük "push" denetimi açılır; yedek hata verirse ya da hiç çalışmazsa uyarı gelir.
- **Anahtarların yedeği:** `.env.prod` (özellikle `GETAWAY_FIELD_ENCRYPTION_KEYS`, `GETAWAY_BLIND_INDEX_KEY`,
  `GETAWAY_JWT_SECRET`), `.env.migrate` ve `secrets/` olmadan şifreli alanlar ve belgeler **geri getirilemez**.
  Kurulumdan hemen sonra bunların bir kopyası şirket parola kasasına (sunucu dışına) konur.
- `GETAWAY_STORAGE_PROVIDER=s3` ise belgeler sağlayıcıda durur; o depoda nesne sürümleme açılır (yerel tar boş kalır).
- `restore.sh <db-dökümü.age> [depo-arşivi.age]` (`AGE_IDENTITY` ile): onay ister, api/worker'ı durdurur, geri
  yükler, hata olsa da servisleri yeniden başlatır.
- **Geri yüklemeden sonra (SEC-INF-12, KVKK):** yedek tarihinden sonra tamamlanan silme talepleri yeniden uygulanır
  (denetim kaydında `customer.anonymize` / `data_request.complete`; admin > Veri talepleri). Yedek dosyalarının
  sağlama değerleri (`sha256sum`) ayrı bir yerde tutulur; sunucu dışı depoda yaşam döngüsü kuralıyla 14 günden eski
  yedekler silinir (SEC-DATA-3), S3 belge deposunda eski sürümler en çok 30 gün tutulur.
- **İç CA (SEC-INF-11):** `certs/internal/ca.key` sertifikalar üretildikten sonra kasaya alınıp sunucudan silinir.
  Sunucu sertifikaları 825 gün geçerlidir; bitişten bir ay önce `gen-internal-certs.sh` CA anahtarı geri getirilerek
  yeniden çalıştırılır (takvime yazın).
- Ayda bir geri yükleme staging'de denenir.

## İzleme

- `docker compose -f docker-compose.prod.yml ps`: `api` ve `worker` sağlık durumu (`healthy`).
- İşçi: `docker compose -f docker-compose.prod.yml exec worker python -m app.cli worker-health` dakikalık işin son
  başarı zamanını yazar; 5 dakikayı aşarsa çıkış kodu 1 ve konteyner `unhealthy` olur. Kur ve uçuş gibi dış sağlayıcıya
  bağlı işler ayrı izlenir (son başarı anahtarları; hatalar olay e-postasıyla).
- Loglar: konteyner logları boyut sınırlı döner (20 MB x 5); Caddy erişim günlüğü yazmaz (K-83: gerçek yol ve IP
  loglanmaz). Dışarıdan bir uptime
  izleyici (ör. UptimeRobot) `https://api.getawaytransfers.com/health` adresini yoklar.
- Olaylar: backend hataları admin "Olaylar" ekranına düşer ve `GETAWAY_INCIDENT_ALERT_EMAILS` adreslerine e-posta gider.

## Geliştirme tüneli (SEC-INF-3)

`dev-api.getawaytransfers.com` tüneli yalnızca PayTR testi sırasında açılır ve iş bitince kapatılır. Açıkken
yerel geliştirme backend'i (test OTP kodu, sahte ödeme, API belgeleri) internete açıktır; yerel veritabanına gerçek
kişisel veri girilmez. Cloudflare Zero Trust'ta `dev-api.` için bir Access uygulaması tanımlanır (yalnızca ekip
e-postaları), PayTR bildirim yolu (`/api/v1/payments/paytr/callback`) için yalnızca bypass kuralı. Canlıya
geçince tünel ve DNS kaydı silinir; `~/.cloudflared/cert.pem` zone yetkisi verdiği için korunur ya da iptal edilir.

## Staging

Aynı dosyalar ikinci, küçük bir sunucuda (2 vCPU / 4 GB yeterli) kullanılır:

- Alan adları `staging.getawaytransfers.com`, `staging-admin.`, `staging-api.`; `Caddyfile` ve `.env.*` adresleri buna göre.
- `.env.prod` aynı denetimlerle (`GETAWAY_ENV=prod`) çalışır; PayTR için **ayrı bir test mağazası** ve gerçek SMS yerine
  yalnızca ekip numaraları kullanılır. Gerçek müşteri verisi staging'e kopyalanmaz.
- Staging'i yalnızca ekip açsın: Cloudflare Zero Trust ile üç alan adı da kısıtlanır.
