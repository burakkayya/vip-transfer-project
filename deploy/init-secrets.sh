#!/usr/bin/env sh
# Sunucuda bir kez: veritabanı ve Redis parolalarını ve uygulama anahtarlarını rastgele üretir.
# Parolalar deploy/secrets/ altına yazılır (repoya girmez). Uygulama anahtarları ekrana yazdırılmaz;
# deploy/.env.prod dosyasının sonuna eklenir (dosya yoksa şablondan kopyalanır). Var olan değerlere dokunmaz.
set -eu
cd "$(dirname "$0")"
umask 077
mkdir -p secrets/app

gen() { python3 -c "import secrets; print(secrets.token_urlsafe($1))"; }

[ -f secrets/db_password ] || gen 32 > secrets/db_password
[ -f secrets/redis_password ] || gen 32 > secrets/redis_password
[ -f secrets/db_app_password ] || gen 32 > secrets/db_app_password

[ -f .env.prod ] || cp env.prod.example .env.prod
add() { # $1 = anahtar, $2 = değer; anahtar zaten doluysa eklemez
  if ! grep -q "^$1=." .env.prod; then
    sed -i "/^$1=/d" .env.prod
    printf "%s=%s\n" "$1" "$2" >> .env.prod
  fi
}
DBP=$(cat secrets/db_password)
APP=$(cat secrets/db_app_password)
RP=$(cat secrets/redis_password)
# DB-01: api ve worker en az yetkili uygulama rolüyle; migrate tablo sahibi rolle (.env.migrate).
add GETAWAY_DATABASE_URL "postgresql+psycopg://getaway_app:${APP}@db:5432/getaway?sslmode=verify-full&sslrootcert=/certs/ca.crt"
if [ ! -f .env.migrate ]; then
  printf "GETAWAY_DATABASE_URL=postgresql+psycopg://getaway:%s@db:5432/getaway?sslmode=verify-full&sslrootcert=/certs/ca.crt
GETAWAY_APP_DB_USER=getaway_app
GETAWAY_APP_DB_PASSWORD=%s
" "$DBP" "$APP" > .env.migrate
fi
add GETAWAY_REDIS_URL "rediss://:${RP}@redis:6380/0?ssl_ca_certs=/certs/ca.crt"
add GETAWAY_JWT_SECRET "$(gen 48)"
add GETAWAY_BLIND_INDEX_KEY "$(gen 48)"
add GETAWAY_FIELD_ENCRYPTION_KEYS "$(python3 -c 'import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
echo "gizli değerler hazır: secrets/, .env.prod ve .env.migrate (içeriği yazdırılmadı)"
