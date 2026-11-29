#!/usr/bin/env sh
# Yedekten geri yükleme (DB-12). Kullanım: ./restore.sh db-20261201T031500Z.dump [storage-....tar.gz]
# DİKKAT: mevcut veritabanının üzerine yazar. Önce staging'de deneyin; üretimde api/worker durdurulur.
set -eu
cd "$(dirname "$0")"
DB_FILE=$1
STORE_FILE=${2:-}
printf "Veritabanı %s ile değiştirilecek. Devam için 'evet' yazın: " "$DB_FILE"
read -r ans
[ "$ans" = "evet" ] || { echo "iptal"; exit 1; }

docker compose -f docker-compose.prod.yml stop api worker web admin
docker compose -f docker-compose.prod.yml exec -T db pg_restore -U getaway -d getaway --clean --if-exists < "$DB_FILE"
if [ -n "$STORE_FILE" ]; then
  docker compose -f docker-compose.prod.yml run --rm -T --entrypoint tar api -C /app/var -xzf - < "$STORE_FILE"
fi
docker compose -f docker-compose.prod.yml up -d
echo "geri yükleme tamam"
