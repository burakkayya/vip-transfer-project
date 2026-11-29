#!/usr/bin/env sh
# Günlük yedek (DB-12): veritabanı dökümü ve belge deposu. Cron örneği (sunucuda):
#   15 3 * * * /opt/getaway/deploy/backup.sh >> /var/log/getaway-backup.log 2>&1
# Yedekler BACKUP_DIR altında tutulur ve KEEP_DAYS günden eski olanlar silinir. Sunucu dışına kopya için
# OFFSITE_CMD tanımlanır (ör. Türkiye'deki S3 uyumlu depoya `rclone copy`). Dökümler AGE_RECIPIENT tanımlıysa
# age ile şifrelenir (önerilir: kişisel veri içerir).
set -eu
cd "$(dirname "$0")"
BACKUP_DIR=${BACKUP_DIR:-/var/backups/getaway}
KEEP_DAYS=${KEEP_DAYS:-14}
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p "$BACKUP_DIR"
umask 077

DB_FILE="$BACKUP_DIR/db-$STAMP.dump"
docker compose -f docker-compose.prod.yml exec -T db pg_dump -U getaway -Fc getaway > "$DB_FILE"
STORE_FILE="$BACKUP_DIR/storage-$STAMP.tar.gz"
docker compose -f docker-compose.prod.yml exec -T api tar -C /app/var -czf - storage > "$STORE_FILE"

if [ -n "${AGE_RECIPIENT:-}" ]; then
  for f in "$DB_FILE" "$STORE_FILE"; do
    age -r "$AGE_RECIPIENT" -o "$f.age" "$f" && rm -f -- "$f"
  done
fi

if [ -n "${OFFSITE_CMD:-}" ]; then
  sh -c "$OFFSITE_CMD"
fi

find "$BACKUP_DIR" -type f -name 'db-*' -mtime +"$KEEP_DAYS" -delete
find "$BACKUP_DIR" -type f -name 'storage-*' -mtime +"$KEEP_DAYS" -delete
echo "yedek tamam: $STAMP"
