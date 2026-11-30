#!/usr/bin/env sh
# İç TLS: veritabanı ve Redis için özel bir CA ve sunucu sertifikaları üretir (yalnızca sunucuda, bir kez).
# Backend bağlantıları bu CA'ya güvenir: GETAWAY_DATABASE_URL ...?sslmode=verify-full&sslrootcert=/certs/ca.crt,
# GETAWAY_REDIS_URL rediss://...@redis:6380/0?ssl_ca_certs=/certs/ca.crt
# Çıktı: deploy/certs/internal/ (repoya girmez, .gitignore).
set -eu
cd "$(dirname "$0")"
OUT=certs/internal
mkdir -p "$OUT/db" "$OUT/redis"

if [ ! -f "$OUT/ca.key" ]; then
  openssl genrsa -out "$OUT/ca.key" 4096
  openssl req -x509 -new -key "$OUT/ca.key" -sha256 -days 3650 -subj "/CN=getaway-internal-ca" -out "$OUT/ca.crt"
fi

issue() { # $1 = hizmet adı (db | redis)
  name=$1
  openssl genrsa -out "$OUT/$name/server.key" 2048
  openssl req -new -key "$OUT/$name/server.key" -subj "/CN=$name" -out "$OUT/$name/server.csr"
  printf "subjectAltName=DNS:%s,DNS:localhost\nextendedKeyUsage=serverAuth\n" "$name" > "$OUT/$name/ext.cnf"
  openssl x509 -req -in "$OUT/$name/server.csr" -CA "$OUT/ca.crt" -CAkey "$OUT/ca.key" -CAcreateserial \
    -out "$OUT/$name/server.crt" -days 825 -sha256 -extfile "$OUT/$name/ext.cnf"
  cp "$OUT/ca.crt" "$OUT/$name/ca.crt"
}
issue db
issue redis

# SEC-INF-5: Postgres yalnızca TLS'li ve parolalı (scram) bağlantı kabul eder; yerel soket bakım için açık.
cat > "$OUT/db/pg_hba.conf" <<'HBA'
local   all   all                 scram-sha-256
hostssl all   all   0.0.0.0/0     scram-sha-256
hostssl all   all   ::/0          scram-sha-256
HBA
chmod 644 "$OUT/db/pg_hba.conf"

# Postgres anahtarı 0600 ve postgres kullanıcısına ait olmalı (imajda uid 999).
chmod 600 "$OUT/db/server.key"
chown 999:999 "$OUT/db/server.key" "$OUT/db/server.crt" 2>/dev/null || echo "uyarı: db anahtarının sahibi 999 yapılamadı (sudo ile çalıştırın)"
# Redis imajında kullanıcı uid 999.
chown 999:999 "$OUT/redis/server.key" || echo "uyarı: redis anahtarının sahibi 999 yapılamadı (sudo ile çalıştırın)"
chmod 640 "$OUT/redis/server.key"

# Redis ayrıcalık düşürerek (redis kullanıcısı, imajın kendi setpriv yöntemi) çalışır; parola yapılandırma
# dosyasından okunur, süreç argümanlarında görünmez.
cat > "$OUT/redis/start-redis.sh" <<'SH'
set -eu
umask 077
printf 'requirepass "%s"\n' "$(cat /run/secrets/redis_password)" > /run/redis/redis-auth.conf
chown redis:redis /data /run/redis/redis-auth.conf
exec setpriv --reuid redis --regid redis --clear-groups redis-server /run/redis/redis-auth.conf \
  --port 0 --tls-port 6380 --dir /data --appendonly yes --maxmemory 512mb --maxmemory-policy noeviction \
  --tls-cert-file /certs/server.crt --tls-key-file /certs/server.key --tls-ca-cert-file /certs/ca.crt \
  --tls-auth-clients no
SH
# Sağlık denetimi parolayı ortam değişkeniyle verir (`-a` ps çıktısında görünürdü).
cat > "$OUT/redis/ping-redis.sh" <<'SH'
REDISCLI_AUTH="$(cat /run/secrets/redis_password)" redis-cli --tls --cacert /certs/ca.crt -h localhost -p 6380 ping | grep -q PONG
SH
# SEC-INF-11: CA anahtarı sunucuda bırakılmaz; şirket kasasına alınıp buradan silinmeli (yenilemede geri getirilir).
echo "iç sertifikalar hazır: $OUT. ÖNEMLİ: $OUT/ca.key dosyasını kasaya alıp sunucudan silin; sertifikalar 825 gün geçerli."
