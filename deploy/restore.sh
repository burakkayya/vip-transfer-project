#!/usr/bin/env bash
# Yedekten geri yükleme (DB-12). Kullanım:
#   AGE_IDENTITY=/guvenli/yer/anahtar.txt ./restore.sh db-20261201T031500Z.dump.age [storage-....tar.gz.age]
# DİKKAT: mevcut veritabanının üzerine yazar. Önce staging'de deneyin. Hata olsa da servisler yeniden başlatılır.
set -eu
cd "$(dirname "$0")"
DB_FILE=$1
STORE_FILE=${2:-}
: "${AGE_IDENTITY:?AGE_IDENTITY (age özel anahtar dosyası) tanımlı değil}"
COMPOSE="docker compose -f docker-compose.prod.yml"

printf "Veritabanı %s ile değiştirilecek. Devam için 'evet' yazın: " "$DB_FILE"
read -r ans
[ "$ans" = "evet" ] || { echo "iptal"; exit 1; }

decrypt() { # .age uzantılıysa çözer, değilse olduğu gibi akıtır
  case "$1" in
    *.age) age -d -i "$AGE_IDENTITY" "$1" ;;
    *) cat "$1" ;;
  esac
}

restart() { $COMPOSE up -d; }
trap restart EXIT

$COMPOSE stop api worker web admin
# pg_restore bazı uyarılarda sıfır dışı döner; sonuç ayrıca bildirilir, betik servisleri yine de açar.
if decrypt "$DB_FILE" | $COMPOSE exec -T db sh -c 'PGPASSWORD="$(cat /run/secrets/db_password)" pg_restore -U getaway -d getaway --clean --if-exists'; then
  echo "veritabanı geri yüklendi"
else
  echo "UYARI: pg_restore hata/uyarı bildirdi; çıktıyı inceleyin" >&2
fi
if [ -n "$STORE_FILE" ]; then
  decrypt "$STORE_FILE" | $COMPOSE run --rm -T --entrypoint tar api -C /app/var -xzf -
  echo "belge deposu geri yüklendi"
fi
