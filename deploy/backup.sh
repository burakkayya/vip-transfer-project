#!/usr/bin/env bash
# Günlük yedek (DB-12): veritabanı dökümü ve belge deposu, age ile ŞİFRELİ (kişisel veri içerir;
# docs/yasal_ve_guvenlik.md). Cron örneği (sunucuda):
#   15 3 * * * AGE_RECIPIENT=age1... /opt/getaway/deploy/backup.sh >> /var/log/getaway-backup.log 2>&1
# AGE_RECIPIENT zorunludur (yoksa betik durur; düz döküm yazılmaz). Özel anahtar sunucuda TUTULMAZ.
# Yedekler BACKUP_DIR altında tutulur, KEEP_DAYS günden eskiler silinir. Sunucu dışı kopya için OFFSITE_CMD
# (ör. Türkiye'deki S3 uyumlu depoya `rclone copy "$BACKUP_DIR" remote:getaway-backups`).
# Not: GETAWAY_STORAGE_PROVIDER=s3 ise belgeler sağlayıcıda durur; o depoda sürümleme açılmalıdır (yerel dizin boş).
set -euo pipefail
cd "$(dirname "$0")"
: "${AGE_RECIPIENT:?AGE_RECIPIENT tanımlı değil: yedekler şifresiz yazılmaz}"
command -v age >/dev/null || { echo "age kurulu değil (apt install age)"; exit 1; }
BACKUP_DIR=${BACKUP_DIR:-/var/backups/getaway}
KEEP_DAYS=${KEEP_DAYS:-14}
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p "$BACKUP_DIR"
umask 077
COMPOSE="docker compose -f docker-compose.prod.yml"

# Döküm doğrudan şifreleyiciye akar; düz metin diske hiç yazılmaz.
$COMPOSE exec -T db sh -c 'PGPASSWORD="$(cat /run/secrets/db_password)" pg_dump -U getaway -Fc getaway' | age -r "$AGE_RECIPIENT" -o "$BACKUP_DIR/db-$STAMP.dump.age"
$COMPOSE exec -T api tar -C /app/var -czf - storage | age -r "$AGE_RECIPIENT" -o "$BACKUP_DIR/storage-$STAMP.tar.gz.age"
# Boş ya da çok küçük döküm başarısız sayılır (eski yedekler bu durumda silinmez).
if [ "$(stat -c %s "$BACKUP_DIR/db-$STAMP.dump.age")" -lt 1024 ]; then
  echo "HATA: veritabanı dökümü beklenenden küçük; yedek geçersiz" >&2
  exit 1
fi

if [ -n "${OFFSITE_CMD:-}" ]; then
  sh -c "$OFFSITE_CMD"
fi

find "$BACKUP_DIR" -type f -name 'db-*.age' -mtime +"$KEEP_DAYS" -delete
find "$BACKUP_DIR" -type f -name 'storage-*.age' -mtime +"$KEEP_DAYS" -delete
echo "yedek tamam: $STAMP"
