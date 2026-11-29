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
   Güvenlik duvarı: SSH yalnızca sizin IP'nizden; 80/443 yalnızca [Cloudflare IP aralıklarından](https://www.cloudflare.com/ips/).
2. **Kod:** `git clone` ile `/opt/getaway` altına alınır.
3. **Gizli değerler:** `cd deploy && sh init-secrets.sh` (veritabanı/Redis parolaları ve uygulama anahtarları
   rastgele üretilir; ekrana yazılmaz). API ve işçi en az yetkili `getaway_app` rolüyle bağlanır; tablo sahibi rolün
   adresi yalnızca `.env.migrate` içindedir (DB-01). Uygulama üretimde sahip ya da superuser rolle açılmayı reddeder. Ardından `.env.prod` içindeki boş sağlayıcı alanlarını (PayTR, Netgsm, Google,
   AeroDataBox, SMTP, olay e-postası) doldurun. `cp env.web.example .env.web`, `cp env.admin.example .env.admin`.
4. **İç TLS:** `sudo sh gen-internal-certs.sh` (veritabanı ve Redis sertifikaları).
5. **Cloudflare Origin sertifikası:** Cloudflare > SSL/TLS > Origin Server > Create Certificate
   (`getawaytransfers.com`, `*.getawaytransfers.com`, `getawaytransfer.com`, `*.getawaytransfer.com`).
   Sertifika `certs/origin/origin.pem`, anahtar `certs/origin/origin.key` olarak kaydedilir. SSL/TLS modu **Full (strict)**.
6. **FCM:** Firebase servis hesabı JSON'u `secrets/app/firebase-service-account.json`.
7. **DNS (Cloudflare, proxy açık):** `@`, `www`, `admin`, `api` → sunucu IP'si (A kaydı). `getawaytransfer.com` için de
   aynı ya da Cloudflare yönlendirme kuralı. Turhost'tan gelen park NS kayıtları (`www`, `ns1`, `test`, `track` vb.) silinir.
8. **Başlat:** `docker compose -f docker-compose.prod.yml up -d --build`. `migrate` şemayı günceller, sonra `api` ve
   `worker` açılır. İlk admin: `docker compose -f docker-compose.prod.yml run --rm api python -m app.cli seed` ve
   `... python -m app.cli create-admin --email <şirket e-postası>`.
9. **Zero Trust:** Cloudflare > Zero Trust > Access > Applications: `admin.getawaytransfers.com`, yalnızca şirket e-postaları.

## Güncelleme

```bash
git pull
docker compose -f docker-compose.prod.yml up -d --build
```

`migrate` her güncellemede yeni migration'ları uygular. Geri alma: önceki commit'e dönüp aynı komut (migration'lar
tek yönlü olabilir; veritabanı değişikliği içeren sürümden önce yedek alın).

## Yedekleme ve geri yükleme

- `backup.sh`: veritabanı dökümü (`pg_dump -Fc`) ve belge deposu; `KEEP_DAYS` (14) günden eskiler silinir.
  `AGE_RECIPIENT` ile şifreleme ve `OFFSITE_CMD` ile sunucu dışı kopya (Türkiye'de S3 uyumlu depo) önerilir.
  Cron: `15 3 * * * /opt/getaway/deploy/backup.sh >> /var/log/getaway-backup.log 2>&1`.
- `restore.sh <db-dökümü> [depo-arşivi]`: onay ister, api/worker'ı durdurur, geri yükler, yeniden başlatır.
- Ayda bir geri yükleme staging'de denenir.

## İzleme

- `docker compose -f docker-compose.prod.yml ps`: `api` ve `worker` sağlık durumu (`healthy`).
- İşçi: `docker compose -f docker-compose.prod.yml exec worker python -m app.cli worker-health` dakikalık ve saatlik
  işlerin son başarı zamanını yazar; eşik aşılırsa çıkış kodu 1 ve konteyner `unhealthy` olur. Dışarıdan bir uptime
  izleyici (ör. UptimeRobot) `https://api.getawaytransfers.com/health` adresini yoklar.
- Olaylar: backend hataları admin "Olaylar" ekranına düşer ve `GETAWAY_INCIDENT_ALERT_EMAILS` adreslerine e-posta gider.

## Staging

Aynı dosyalar ikinci, küçük bir sunucuda (2 vCPU / 4 GB yeterli) kullanılır:

- Alan adları `staging.getawaytransfers.com`, `staging-admin.`, `staging-api.`; `Caddyfile` ve `.env.*` adresleri buna göre.
- `.env.prod` aynı denetimlerle (`GETAWAY_ENV=prod`) çalışır; PayTR için **ayrı bir test mağazası** ve gerçek SMS yerine
  yalnızca ekip numaraları kullanılır. Gerçek müşteri verisi staging'e kopyalanmaz.
- Staging'i yalnızca ekip açsın: Cloudflare Zero Trust ile üç alan adı da kısıtlanır.
