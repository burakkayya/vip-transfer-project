#!/usr/bin/env bash
# Günlük yedek (DB-12): veritabanı dökümü ve belge deposu, age ile ŞİFRELİ (kişisel veri içerir;
# docs/yasal_ve_guvenlik.md). Otomatik çalıştırma: deploy/systemd/getaway-backup.timer (her gün 03:15;
# kurulum deploy/README.md "Yedekleme"). Ayarlar /etc/getaway/backup.env (örnek: backup.env.example).
# AGE_RECIPIENT zorunludur (yoksa betik durur; düz döküm yazılmaz). Özel anahtar sunucuda TUTULMAZ.
# Yedekler BACKUP_DIR altında tutulur, KEEP_DAYS günden eskiler silinir. Sunucu dışı kopya için OFFSITE_CMD
# (ör. Türkiye'deki S3 uyumlu depoya `rclone copy "$BACKUP_DIR" remote:getaway-backups`).
# BACKUP_PING_URL verilirse başarıda bu adres, hatada "<adres>/fail" çağrılır (izleme aracı uyarır).
# Not: GETAWAY_STORAGE_PROVIDER=s3 ise belgeler sağlayıcıda durur; o depoda sürümleme açılmalıdır (yerel dizin boş).
set -euo pipefail
cd "$(dirname "$0")"

ping_monitor() {
  [ -n "${BACKUP_PING_URL:-}" ] || return 0
  curl -fsS -m 10 --retry 3 -o /dev/null "$BACKUP_PING_URL$1" || echo "uyarı: izleme adresine ulaşılamadı" >&2
}
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
BACKUP_DIR=${BACKUP_DIR:-/var/backups/getaway}
# Sıfırdan farklı her çıkışta (ön koşul, döküm, sunucu dışı kopya) yarım dosyalar silinir ve /fail bildirilir.
on_exit() {
  local rc=$?
  [ "$rc" -eq 0 ] && return 0
  rm -f "$BACKUP_DIR"/*-"$STAMP".*.partial
  echo "HATA: yedek başarısız (çıkış kodu $rc)" >&2
  ping_monitor /fail
}
trap on_exit EXIT

[ -n "${AGE_RECIPIENT:-}" ] || { echo "AGE_RECIPIENT tanımlı değil: yedekler şifresiz yazılmaz" >&2; exit 1; }
command -v age >/dev/null || { echo "age kurulu değil (apt install age)" >&2; exit 1; }
KEEP_DAYS=${KEEP_DAYS:-14}
umask 077
mkdir -p "$BACKUP_DIR"
# Aynı anda iki yedek çalışmaz (elle çalıştırma ile zamanlayıcı çakışırsa ikincisi sessizce çıkar). Kilit yedek
# dizininin dışında (sunucu dışına kopyalanmasın).
exec 9>"${BACKUP_LOCK:-/run/getaway-backup.lock}"
flock -n 9 || { echo "başka bir yedek sürüyor; bu çalışma atlandı" >&2; trap - EXIT; exit 0; }
DB="db-$STAMP.dump.age"
FILES="storage-$STAMP.tar.gz.age"
COMPOSE="docker compose -f docker-compose.prod.yml"

# Döküm doğrudan şifreleyiciye akar; düz metin diske hiç yazılmaz. Dosyalar önce .partial adıyla yazılır, yalnızca
# başarıda gerçek adını alır (yarım dosya sunucu dışına kopyalanmaz, geri yüklemede seçilmez).
$COMPOSE exec -T db sh -c 'PGPASSWORD="$(cat /run/secrets/db_password)" pg_dump -U getaway -Fc getaway' | age -r "$AGE_RECIPIENT" -o "$BACKUP_DIR/$DB.partial"
$COMPOSE exec -T api tar -C /app/var -czf - storage | age -r "$AGE_RECIPIENT" -o "$BACKUP_DIR/$FILES.partial"
# Boş ya da çok küçük döküm başarısız sayılır (eski yedekler bu durumda silinmez).
if [ "$(stat -c %s "$BACKUP_DIR/$DB.partial")" -lt 1024 ]; then
  echo "HATA: veritabanı dökümü beklenenden küçük; yedek geçersiz" >&2
  exit 1
fi
mv "$BACKUP_DIR/$DB.partial" "$BACKUP_DIR/$DB"
mv "$BACKUP_DIR/$FILES.partial" "$BACKUP_DIR/$FILES"
# Sağlama değerleri: geri yüklemeden önce dosyanın bozulmadığı/değişmediği doğrulanır (sha256sum -c).
( cd "$BACKUP_DIR" && sha256sum "$DB" "$FILES" > "sha256-$STAMP.txt" )

if [ -n "${OFFSITE_CMD:-}" ]; then
  sh -c "$OFFSITE_CMD"
fi

find "$BACKUP_DIR" -type f \( -name 'db-*.age' -o -name 'storage-*.age' -o -name 'sha256-*.txt' \) \
  -mtime +"$KEEP_DAYS" -delete
echo "yedek tamam: $STAMP"
ping_monitor ""
