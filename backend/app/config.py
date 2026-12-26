"""Uygulama ayarları. Ortam değişkenleri GETAWAY_ önekiyle okunur (.env.example)."""

from __future__ import annotations

import ipaddress
from decimal import Decimal
from pathlib import Path
from typing import Literal
from functools import lru_cache
from urllib.parse import parse_qs, unquote, urlsplit

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Yalnızca geliştirme ve test için. Üretimde bu değerlerle uygulama açılmaz.
_DEV_JWT_SECRET = "dev-only-jwt-secret-change-me-0123456789"
_DEV_FERNET_KEY = "Z2V0YXdheS1kZXYtb25seS1maWVsZC1rZXktMDAwMDA="
_DEV_BLIND_INDEX_KEY = "dev-only-blind-index-key"
# docker-compose.yml ile aynı yerel değerler (yalnızca geliştirme).
_DEV_DB_PASSWORD = "getaway"
_DEV_REDIS_PASSWORD = "getaway-redis"

# Sahte ödeme sayfası, /docs ve dev_code gibi geliştirme kolaylıkları yalnızca bu ortamlarda açılır.
DEV_ENVS = frozenset({"dev", "test"})
_MIN_SECRET_BYTES = 32
_DB_SSLMODES = frozenset({"require", "verify-ca", "verify-full"})
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "0.0.0.0", "::1", "[::1]"})


def _is_public_https(url: str) -> bool:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and bool(host) and host not in _LOCAL_HOSTS and not host.endswith(".localhost")


_PRIVATE_NETS = tuple(ipaddress.ip_network(n) for n in
                      ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "fc00::/7", "::1/128"))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_prefix="GETAWAY_", extra="ignore"
    )

    # Bilinmeyen değer (ör. "production", "Prod") açılışta reddedilir (INF-01).
    env: Literal["dev", "test", "prod"] = "dev"
    database_url: str = f"postgresql+psycopg://getaway:{_DEV_DB_PASSWORD}@localhost:5432/getaway"
    redis_url: str = f"redis://:{_DEV_REDIS_PASSWORD}@localhost:6379/0"
    # 8081/8082: mobil uygulamanın web önizlemesi (müşteri / sürücü), yalnızca geliştirme.
    cors_origins: list[str] = [
        "http://localhost:3000",
        "http://localhost:3001",
        "http://localhost:8081",
        "http://localhost:8082",
    ]

    jwt_secret: str = _DEV_JWT_SECRET
    jwt_access_minutes: int = 30
    jwt_refresh_days: int = 30
    # K-90: sürücü web panelinin oturumu (mutlak ömür; yenileme uzatmaz). Mobil sürücü uygulaması jwt_refresh_days.
    driver_web_session_days: int = 14
    # K-91: anlık çağırma mevzuat gereği kapalıdır. Yalnızca eski anlık iş akışının testleri ve mevzuat değişirse
    # yeniden açabilmek için ortam değişkeni (GETAWAY_ALLOW_INSTANT_BOOKINGS); arayüzden değiştirilemez.
    allow_instant_bookings: bool = False
    jwt_mfa_minutes: int = 5
    # SEC-WEB-1: yöneticinin verdiği geçici parola (personel, otel) bu süre içinde kullanılmazsa geçersiz olur.
    temp_password_days: int = 7
    # AUTH-08: personel oturumunun mutlak ömrü (yenileme uzatmaz). Müşteri ve sürücüde jwt_refresh_days.
    staff_session_hours: int = 12
    # AUTH-08: döndürülmüş refresh jetonu bu süreden sonra tekrar gelirse oturum ailesi iptal edilir.
    # Pencere içinde (BFF'nin paralel istekleri aynı jetonla yenilemesi) yalnızca 401 döner, oturum düşmez.
    refresh_reuse_grace_seconds: int = 10

    # AUTH-05: istemci IP başlığına (cf-connecting-ip, x-forwarded-for) yalnızca soket adresi bu CIDR
    # listesindeyse güvenilir. Boş (varsayılan): başlıklar yok sayılır, doğrudan soket IP'si kullanılır.
    # Üretimde Cloudflare aralıkları ve BFF/reverse proxy adresleri yazılır (JSON liste).
    trusted_proxies: list[str] = []

    # Alan düzeyi şifreleme (yasal_ve_guvenlik.md). Üretimde anahtarlar KMS'ten gelir.
    field_encryption_keys: str = _DEV_FERNET_KEY
    blind_index_key: str = _DEV_BLIND_INDEX_KEY

    otp_length: int = 6
    otp_ttl_seconds: int = 300
    otp_max_attempts: int = 5
    otp_max_per_hour: int = 5
    # AUTH-04 (SMS pompalama): IP başına ve tüm sistem için saatlik OTP isteği sınırı.
    # REV-A-1: IP sayacında IPv6 adresi /64 önekine indirilir (IPv4 tam adres).
    otp_max_per_ip_per_hour: int = 10
    # REV-A-1: küresel eşik ALARM eşiğidir (saatte bir ERROR log), istekleri reddetmez.
    otp_global_max_per_hour: int = 100
    # REV-A-1: küresel sert tavan; aşılınca herkes 429 alır (yalnızca maliyet felaketi freni).
    otp_global_hard_limit_per_hour: int = 2000

    # AUTH-01 / REV-A-4: personel girişinde deneme sınırı (parola + 2FA hataları birlikte sayılır).
    # staff_login_max_failures (hesap, IP öneki) çiftine uygulanır (Redis); hesap genelinde kilit
    # staff_login_account_max_failures eşiğinde. Redis erişilemezse hesap geneli eski eşiğe (çift eşiği) düşer.
    staff_login_max_failures: int = 10
    staff_login_account_max_failures: int = 50
    staff_login_window_minutes: int = 15
    staff_lockout_minutes: int = 15
    # MFA ara jetonu başına en fazla TOTP denemesi; sonra jeton geçersiz olur.
    staff_mfa_max_attempts: int = 5

    sms_provider: str = "console"
    netgsm_usercode: str = ""
    netgsm_password: str = ""
    netgsm_header: str = ""

    # K-92: uygulama bildirimi alamayan müşteriye WhatsApp (Netgsm WhatsApp Business API), teslim edilemezse SMS.
    # "off": WhatsApp kapalı, doğrudan SMS. "console": geliştirme ve test (gönderim bellekte). "netgsm": canlı.
    # Kimlik bilgisi SMS ile aynı Netgsm hesabıdır (GETAWAY_NETGSM_USERCODE/PASSWORD).
    whatsapp_provider: Literal["off", "console", "netgsm"] = "off"
    # Hesapta birden fazla WhatsApp numarası varsa gönderen numara (ör. 90850XXXXXXX); boşsa hesabın varsayılanı.
    netgsm_whatsapp_from: str = ""
    # Meta'da onaylı şablon dilleri (virgüllü). Müşterinin dili listede yoksa İngilizce şablon kullanılır.
    whatsapp_template_languages: str = "tr,en,de,ru,es,fr,it,pt,ar,zh,ja,ko"
    # Netgsm teslim bildirimi adresi: /api/v1/webhooks/netgsm/whatsapp/{gizli}. Gizli boşsa uç kapalıdır.
    whatsapp_webhook_secret: str = ""
    # WhatsApp iletisi bu süre içinde "teslim edildi" olmazsa aynı içerik SMS ile gider (yolcu veri dolaşımı kapalı
    # inmiş olabilir; SMS hücresel ağdan ulaşır). Teslim edilemedi bildirimi gelirse SMS hemen gider.
    whatsapp_sms_fallback_minutes: int = 5
    # K-102: uygulama push'u bu sürede onaylamazsa aynı içerik WhatsApp (olmazsa SMS) ile gider.
    push_ack_minutes: int = 5

    # K-92 maskeli arama: Netgsm Netsantral çağrı bağlama (linkup). İki taraf da santral numarasını görür.
    # "off": arama düğmeleri gizli. "console": geliştirme ve test. "netgsm": canlı.
    call_provider: Literal["off", "console", "netgsm"] = "off"
    # Netsantral API kullanıcısı (boşsa GETAWAY_NETGSM_USERCODE) ve parolası (boşsa GETAWAY_NETGSM_PASSWORD).
    netsantral_username: str = ""
    netsantral_password: str = ""
    # İki tarafta görünen santral numarası (ör. 850XXXXXXX).
    netsantral_trunk: str = ""
    netsantral_ring_timeout: int = 30
    # Arama düğmesi alıştan kaç dakika önce açılır; yolculuk bitince kapanır.
    call_window_before_minutes: int = 180
    # Aynı iş için bir tarafın saatte en fazla kaç arama başlatabileceği (kötüye kullanım sınırı).
    call_max_per_hour: int = 6

    # Mobil bildirim: "console" (geliştirme) veya "fcm" (Firebase Cloud Messaging HTTP v1).
    # Servis hesabı JSON'u repo dışında durur; yalnızca dosya yolu verilir.
    push_provider: Literal["console", "fcm"] = "console"
    fcm_credentials_file: str = ""

    # K-58 (2026-11-10 kullanıcı kararı): haritayla ilgili her şey Google; yedek yol yok.
    # Karayolu rotası ve mesafe: "google" (Routes API). "haversine" yalnızca otomatik testlerde (GETAWAY_ENV=test).
    routing_provider: str = "google"
    google_routes_api_key: str = ""
    # Adres arama: "google" (Places API New). "fake" yalnızca otomatik testlerde. Anahtar yalnızca backend'de durur.
    places_provider: str = "google"
    google_maps_api_key: str = ""
    # Adres araması ücretli bir servise gider; IP başına dakikalık sınır.
    places_rate_limit_per_minute: int = 60
    # MON-03: kimliksiz fiyat teklifi ve rota önizlemesi ücretli Routes API'ye gider; IP başına ve
    # tüm istemciler için toplam dakikalık sınır (önizleme ile teklif aynı sayacı paylaşır).
    quotes_rate_limit_per_minute: int = 60
    quotes_global_rate_limit_per_minute: int = 1200
    # MON-12: sürücü `approach` rotası; sürücü başına dakikalık Routes API çağrısı ve yakın konum önbelleği.
    approach_rate_limit_per_minute: int = 10
    approach_cache_seconds: int = 60
    # K-61: ücretli yanıtların Redis önbelleği (saniye). 0 önbelleği kapatır.
    routes_cache_seconds: int = 24 * 3600
    places_autocomplete_cache_seconds: int = 3600
    # Adres ayrıntısı varsayılan olarak önbelleğe alınmaz: Google'da arama oturumu ayrıntı çağrısıyla kapanır
    # ve o oturumdaki arama istekleri ücretsiz sayılır; ayrıntıyı önbellekten vermek oturumu açık bırakıp
    # aramaları tek tek ücretlendirebilir. Admin'deki kullanım sayılarıyla ölçülmeden açılmaz.
    places_details_cache_seconds: int = 0
    # Kendi popüler yer listemizden bu kadar sonuç çıktıysa ve sorgu kısaysa Google'a gidilmez.
    popular_places_enough: int = 3
    popular_places_short_query: int = 4
    # Bir adres ancak bu kadar farklı kişi (IP) seçtiyse admin'de aday olarak görünür.
    popular_candidate_min_picks: int = 2
    # Adres jetonunun geçerliliği (adres seçiminden rezervasyona kadar).
    place_token_hours: int = 6
    # API-09: teklif ve rezervasyonda alış zamanı en fazla bu kadar gün ileri olabilir.
    booking_max_advance_days: int = 365
    # Haversine yedeğinde kuş uçuşu mesafeyi karayoluna yaklaştırmak için.
    haversine_road_factor: Decimal = Decimal("1.30")
    # Verilen koordinat seçilen bölgenin merkezine en fazla bu kadar uzak olabilir.
    region_max_radius_km: Decimal = Decimal("40")

    # K-60: uçuş takibi. "aerodatabox" (RapidAPI anahtarı) veya "off" (takip kapalı, akış etkilenmez).
    flight_provider: Literal["aerodatabox", "off"] = "off"
    aerodatabox_api_key: str = ""
    # Havalimanından alışta uçuş, alıştan bu kadar saat önce sorgulanmaya başlar.
    flight_track_hours_before: int = 4
    # Sorgu aralığı; alışa 1 saatten az kalınca kısa aralık. Uçuş indiyse/iptalse sorgu durur.
    flight_poll_minutes: int = 45
    flight_poll_near_minutes: int = 15
    # Ücretli API için günlük üst sınır (ücretsiz plan ayda ~200 sorgu).
    flight_daily_call_limit: int = 60
    # K-61: aynı uçuş (numara, gün, havalimanı) bu süre içinde yeniden sorulmaz; aynı uçuştaki
    # rezervasyonlar tek sorguyu paylaşır. 0 paylaşımı kapatır.
    flight_cache_minutes: int = 10
    # Uçuş başına en fazla sorgu; art arda bu kadar "bulunamadı" gelirse sorgu durur (yanlış numara).
    flight_max_checks: int = 14
    flight_max_misses: int = 3
    # Tahmini iniş bu kadar dakika değişince sürücüye bildirim gider.
    flight_notify_shift_minutes: int = 15
    # Müşteriye yumuşak rötar bildirimi: tahmini iniş planlanandan bu kadar dakika geç görünürse bir kez gider.
    # Yalnızca gelen uçuş takip edildiği için müşteri zaten yoldadır; metin "değişebilir" der, söz vermez.
    flight_customer_delay_minutes: int = 30

    # K-94 U-ETDS (tarifesiz/arızi yolcu taşımacılığı) bildirimi, şirketin U-ETDS kurum kullanıcısıyla.
    # "off": bildirim yok. "fake": yalnızca testler (bellekte). "soap": canlı web servisi. Kullanıcı ve parola
    # yalnızca ortam değişkeninden; parola loga ve hata iletisine yazılmaz.
    uetds_provider: Literal["off", "fake", "soap"] = "off"
    uetds_username: str = ""
    uetds_password: SecretStr = SecretStr("")
    uetds_endpoint: str = ""

    # K-62 sohbet çevirisi: "google" (Cloud Translation Basic), "fake" (yalnızca testler), "off" (kapalı).
    translation_provider: Literal["google", "fake", "off"] = "off"
    translation_api_key: str = ""
    # Günlük çeviri karakter sınırı (maliyet tavanı; dolunca mesajlar çevrilmeden gider).
    translation_daily_char_limit: int = 200_000
    # K-62 bahşiş üst sınırı (rezervasyon para birimine göre).
    tip_max_eur: Decimal = Decimal("100")
    tip_max_try: Decimal = Decimal("4000")
    # K-62 girişsiz takip bağlantısı son alıştan bu kadar saat sonra kapanır; IP başına dakikalık sınır.
    share_link_hours_after: int = 12
    track_rate_limit_per_minute: int = 60
    # K-62 sürücü kartı alıştan bu kadar saat önce gönderilir (daha geç atanırsa atanınca).
    driver_card_hours_before: int = 24

    # K-83 e-posta: "console" (geliştirme/test; gönderilmez, loglanır) veya "smtp" (üretim; STARTTLS ya da
    # SMTPS zorunlu). Parola repoda değil, ortam değişkeninde.
    email_provider: Literal["console", "smtp"] = "console"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_use_ssl: bool = False  # True: SMTPS (465); False: STARTTLS (587)
    # K-83 olay bildirimi: alıcılar (JSON liste) ve aynı olay için en kısa yeniden bildirim aralığı.
    incident_alert_emails: list[str] = []
    incident_alert_min_interval_minutes: int = 60
    # Bildirim e-postasındaki "Olayı aç" bağlantısı (admin paneli kök adresi).
    public_admin_url: str = "http://localhost:3001"
    # K-83 istemci hata raporu (web, admin, mobil): IP başına 10 dakikalık sınır.
    client_error_rate_limit_per_10min: int = 30
    client_error_global_rate_limit_per_10min: int = 600
    # K-83 log biçimi: "json" (üretim; tek satır JSON) veya "text" (geliştirme).
    log_format: Literal["json", "text"] = "text"

    payment_provider: str = "fake"
    paytr_merchant_id: str = ""
    paytr_merchant_key: str = ""
    paytr_merchant_salt: str = ""
    paytr_test_mode: bool = True
    public_web_url: str = "http://localhost:3000"
    # K-96: otel/villa partner panelinin adresi (aynı Next uygulaması, ayrı alan adı).
    public_partner_url: str = "http://partners.localhost:3000"

    storage_dir: str = "var/storage"
    # Belge depolama: "local" (disk, storage_dir) veya "s3" (Türkiye'de S3 uyumlu depo). İki durumda da dosyalar
    # uygulama anahtarıyla şifrelenerek yazılır; depo sağlayıcısı içeriği göremez.
    storage_provider: Literal["local", "s3"] = "local"
    s3_endpoint_url: str = ""
    s3_bucket: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_region: str = "us-east-1"
    # API-07: belge yükleme ucunun gövde üst sınırı (10 MB dosya + multipart payı); akış sırasında uygulanır.
    document_upload_max_body_bytes: int = 12 * 1024 * 1024
    # API-07: sürücü (ve aktif araçları) başına pencere içinde yüklenebilecek belge sayısı. Onaysız sürücü
    # yalnızca başvuru belgelerini (K-78: 5 sürücü + 7 araç = 12 tür) ve birkaç yeniden yüklemeyi yapabilir.
    document_quota_window_days: int = 30
    document_quota_unapproved: int = 20
    document_quota_approved: int = 30
    # REV-B-7: yukarıdaki kotalar reddedilen belgeleri saymaz (operasyonun reddi sürücüyü kilitlemesin);
    # reddedilen ve geri çekilenler dahil tüm yüklemeler için ayrı, geniş üst sınır (disk şişirmesine karşı).
    document_quota_including_rejected: int = 40

    # K-15: tam iade garantisi hukuki teyit gelene kadar satışa kapalı.
    guarantee_enabled: bool = False
    guarantee_fee_eur: Decimal = Decimal("10")

    # Anlık eşleştirmede teklifin geçerlilik süresi.
    dispatch_offer_seconds: int = 60

    # K-49: sürücü yolculuğu yalnızca varışa bu mesafedeyken bitirebilir. Varış yalnızca ilçe olarak
    # biliniyorsa (adres koordinatı yok) ilçe merkezine daha geniş yarıçap uygulanır.
    trip_finish_radius_m: int = 500
    trip_finish_region_radius_m: int = 3000
    # K-63 kanıtlı bekleme: ücretsiz bekleme (havalimanı uçuş inişinden/alış saatinden, diğer alış saatinden
    # ya da varıştan, hangisi geçse), "yolcu gelmedi" için alışa en çok uzaklık, uçuştan çıkış süresi,
    # çıkış önerisinde pay.
    no_show_wait_airport_minutes: int = 60
    no_show_wait_minutes: int = 15
    # K-104: Plus paketinde daha uzun ücretsiz bekleme.
    plus_wait_airport_minutes: int = 90
    plus_wait_minutes: int = 30
    no_show_radius_m: int = 300
    airport_exit_minutes: int = 30
    departure_buffer_minutes: int = 10
    # Sürücü havuzunda ve teklifte alış/varış noktası bu kadar metre kırpılarak gösterilir (adres gizliliği).
    job_preview_trim_m: int = 400

    # BIZ-02 (F1-8): yolculuk adımlarının zaman ve konum makullüğü.
    # "Yola çıktım" en erken alıştan bu kadar dakika önce, "Yolcu alındı" en erken bu toleransla kabul edilir.
    trip_depart_window_minutes: int = 180
    trip_start_early_minutes: int = 30
    # Sürücü "bitti" demeden önce "başladı"dan bu yana planlanan sürenin en az bu oranı geçmeli.
    trip_min_duration_ratio: float = 0.25
    # Bu oranın altında biten sürücü bitirişi kabul edilir ama erken bitiş olarak denetim kaydına yazılır.
    trip_early_finish_ratio: float = 0.5
    # Son konum örneğinden bitiş konumuna gerekli hız bu değeri aşarsa bitiş reddedilir (konum sıçraması).
    trip_max_speed_kmh: int = 160
    trip_location_jump_slack_m: int = 300

    # RT-03/04/05 (F1-16): canlı takip WebSocket'i.
    ws_auth_timeout_seconds: float = 5
    ws_first_message_max_bytes: int = 4096
    ws_poll_seconds: float = 3
    ws_revalidate_seconds: float = 30
    ws_max_lifetime_seconds: int = 4 * 3600
    ws_max_per_session: int = 3
    ws_max_per_booking: int = 5
    ws_max_total: int = 2000
    # REV-B-3: kimliği henüz doğrulanmamış bağlantılar ayrı, küçük bir havuzdadır (toplamı tüketemez) ve
    # IP başına sınırlıdır. `ws_max_total` yalnızca kimliği doğrulanmış bağlantıları sayar.
    ws_max_pending: int = 200
    ws_max_pending_per_ip: int = 10
    # REV-B-4: WebSocket'in DB/Redis işleri HTTP uçlarıyla ortak varsayılan iş parçacığı havuzunu tüketmesin.
    ws_thread_limit: int = 8
    # Canlı konum Redis istemcisi zaman aşımları (saniye).
    redis_socket_timeout_seconds: float = 1

    @field_validator("trusted_proxies")
    @classmethod
    def _valid_cidrs(cls, v: list[str]) -> list[str]:
        # Hatalı CIDR açılışta reddedilir; sessizce "hiçbir şeye güvenme"ye düşmesin.
        for cidr in v:
            net = ipaddress.ip_network(cidr.strip(), strict=False)
            # SEC-AUTH-10: geniş ağ herkesin istemci IP başlığı uydurmasına izin verir. Özel ağlar (RFC 1918,
            # ULA) iç ağ için yeterince geniş olabilir; diğer ağlar dar olmalı (IPv4 /24, IPv6 /64).
            private = any(net.subnet_of(p) for p in _PRIVATE_NETS if p.version == net.version)
            if (private and net.prefixlen < (8 if net.version == 4 else 7)) or \
                    (not private and net.prefixlen < (24 if net.version == 4 else 64)):
                raise ValueError("güvenilir proxy ağı çok geniş (GETAWAY_TRUSTED_PROXIES)")
        return [c.strip() for c in v]

    @model_validator(mode="after")
    def _no_dev_secrets_in_prod(self) -> "Settings":
        if self.env == "prod":
            dev_values = {
                "jwt_secret": _DEV_JWT_SECRET,
                "field_encryption_keys": _DEV_FERNET_KEY,
                "blind_index_key": _DEV_BLIND_INDEX_KEY,
            }
            leaked = [k for k, v in dev_values.items() if getattr(self, k) in (v, "")]
            # Rotasyon listesi (virgüllü): geliştirme anahtarı hangi sırada olursa olsun reddedilir.
            if "field_encryption_keys" not in leaked and _DEV_FERNET_KEY in {
                k.strip() for k in self.field_encryption_keys.split(",")
            }:
                leaked.append("field_encryption_keys")
            if leaked:
                raise ValueError(f"üretimde geliştirme anahtarı kullanılamaz: {leaked}")
            if self.payment_provider == "fake":
                raise ValueError("üretimde sahte ödeme sağlayıcısı kullanılamaz")
            if self.places_provider == "fake":
                raise ValueError("üretimde sahte adres sağlayıcısı kullanılamaz")
            if self.push_provider == "console":
                raise ValueError("üretimde push sağlayıcısı fcm olmalı")
            self._prod_checks()
        # Sahte adres ve kuş uçuşu rota yalnızca otomatik testlerde; geliştirme ve canlıda Google zorunlu.
        if self.env != "test":
            if self.places_provider != "google" or self.routing_provider != "google":
                raise ValueError("adres ve rota sağlayıcısı Google olmalı (GETAWAY_PLACES_PROVIDER, GETAWAY_ROUTING_PROVIDER)")
            if not self.google_maps_api_key:
                raise ValueError("GETAWAY_GOOGLE_MAPS_API_KEY tanımlı değil (Places ve Routes API)")
        if self.storage_provider == "s3":
            empty = [k for k in ("s3_endpoint_url", "s3_bucket", "s3_access_key", "s3_secret_key", "s3_region")
                     if not getattr(self, k)]
            if empty:
                raise ValueError(f"storage_provider=s3 için alanlar boş olamaz: {empty}")
            if self.env == "prod" and not self.s3_endpoint_url.startswith("https://"):
                raise ValueError("üretimde S3 adresi https:// olmalı (GETAWAY_S3_ENDPOINT_URL)")
        if self.push_provider == "fcm" and not Path(self.fcm_credentials_file or "").is_file():
            raise ValueError("push_provider=fcm için GETAWAY_FCM_CREDENTIALS_FILE geçerli bir dosya olmalı")
        return self

    def _prod_checks(self) -> None:
        """INF-02 ve RT-01: geliştirme varsayılanlarıyla üretimde açılmayı engeller.
        Hata iletileri değer içermez, yalnızca alan adını söyler."""
        if self.sms_provider == "console":
            raise ValueError("üretimde konsol SMS sağlayıcısı kullanılamaz (GETAWAY_SMS_PROVIDER)")
        if self.sms_provider == "netgsm" and not (self.netgsm_usercode and self.netgsm_password and self.netgsm_header):
            raise ValueError("Netgsm seçiliyken kullanıcı kodu, parola ve başlık boş olamaz (GETAWAY_NETGSM_*)")
        if self.whatsapp_provider == "console":
            raise ValueError("üretimde konsol WhatsApp sağlayıcısı kullanılamaz (GETAWAY_WHATSAPP_PROVIDER)")
        if self.whatsapp_provider == "netgsm" and len(self.whatsapp_webhook_secret.encode("utf-8")) < 24:
            raise ValueError("WhatsApp açıkken teslim bildirimi gizli değeri en az 24 bayt olmalı "
                             "(GETAWAY_WHATSAPP_WEBHOOK_SECRET)")
        if self.uetds_provider == "fake":
            raise ValueError("üretimde sahte U-ETDS sağlayıcısı kullanılamaz (GETAWAY_UETDS_PROVIDER)")
        if self.uetds_provider == "soap" and not (
                self.uetds_username and self.uetds_password.get_secret_value() and self.uetds_endpoint):
            raise ValueError("U-ETDS açıkken kullanıcı, parola ve servis adresi boş olamaz "
                             "(GETAWAY_UETDS_USERNAME, GETAWAY_UETDS_PASSWORD, GETAWAY_UETDS_ENDPOINT)")
        if self.uetds_provider == "soap" and not self.uetds_endpoint.startswith("https://"):
            raise ValueError("üretimde U-ETDS servis adresi https:// olmalı (GETAWAY_UETDS_ENDPOINT)")
        if self.call_provider == "console":
            raise ValueError("üretimde konsol arama sağlayıcısı kullanılamaz (GETAWAY_CALL_PROVIDER)")
        if self.call_provider == "netgsm" and not self.netsantral_trunk:
            raise ValueError("maskeli arama açıkken santral numarası boş olamaz (GETAWAY_NETSANTRAL_TRUNK)")
        if self.paytr_test_mode:
            raise ValueError("üretimde PayTR test modu kapalı olmalı (GETAWAY_PAYTR_TEST_MODE=false)")
        if self.payment_provider == "paytr":
            empty = [k for k in ("paytr_merchant_id", "paytr_merchant_key", "paytr_merchant_salt") if not getattr(self, k)]
            if empty:
                raise ValueError(f"PayTR seçiliyken merchant alanları boş olamaz: {empty}")
        for name in ("jwt_secret", "blind_index_key"):
            if len(getattr(self, name).encode("utf-8")) < _MIN_SECRET_BYTES:
                raise ValueError(f"{name} en az {_MIN_SECRET_BYTES} bayt olmalı")

        db = urlsplit(self.database_url)
        sslmode = (parse_qs(db.query).get("sslmode") or [""])[-1]
        db_password = unquote(db.password or "")
        if not db_password or db_password == _DEV_DB_PASSWORD:
            raise ValueError("üretimde veritabanı adresi geliştirme kimlik bilgisi ya da parolasız olamaz (GETAWAY_DATABASE_URL)")
        if sslmode not in _DB_SSLMODES:
            raise ValueError("üretimde veritabanı bağlantısı sslmode=verify-full (en az require) olmalı (GETAWAY_DATABASE_URL)")

        redis = urlsplit(self.redis_url)
        redis_password = unquote(redis.password or "")
        if redis.scheme != "rediss":
            raise ValueError("üretimde Redis adresi TLS'li (rediss://) olmalı (GETAWAY_REDIS_URL)")
        if not redis_password or redis_password == _DEV_REDIS_PASSWORD:
            raise ValueError("üretimde Redis adresi parola içermeli, geliştirme parolası olamaz (GETAWAY_REDIS_URL)")

        if not self.cors_origins or not all(_is_public_https(o) for o in self.cors_origins):
            raise ValueError("üretimde CORS kaynakları yalnızca https:// ve localhost dışı olmalı (GETAWAY_CORS_ORIGINS)")
        if not _is_public_https(self.public_web_url):
            raise ValueError("üretimde public_web_url https:// ve localhost dışı olmalı (GETAWAY_PUBLIC_WEB_URL)")
        if not _is_public_https(self.public_partner_url):
            raise ValueError("üretimde public_partner_url https:// ve localhost dışı olmalı (GETAWAY_PUBLIC_PARTNER_URL)")
        # K-83: hata bildirimi üretimde gerçekten birine ulaşmalı.
        if self.email_provider != "smtp" or not (self.smtp_host and self.smtp_from):
            raise ValueError("üretimde e-posta sağlayıcısı smtp olmalı, sunucu ve gönderen tanımlı olmalı "
                             "(GETAWAY_EMAIL_PROVIDER, GETAWAY_SMTP_HOST, GETAWAY_SMTP_FROM)")
        if self.log_format != "json":
            raise ValueError("üretimde log biçimi json olmalı (GETAWAY_LOG_FORMAT=json; uvicorn --no-access-log)")
        if not self.incident_alert_emails:
            raise ValueError("üretimde olay bildirimi alıcısı boş olamaz (GETAWAY_INCIDENT_ALERT_EMAILS)")
        if not _is_public_https(self.public_admin_url):
            raise ValueError("üretimde public_admin_url https:// ve localhost dışı olmalı (GETAWAY_PUBLIC_ADMIN_URL)")
        # REV-A-2: liste boşsa backend BFF'nin ilettiği istemci IP'sini yok sayar; BFF arkasında tüm
        # kullanıcılar tek IP'ye (BFF) düşer ve IP başına sınırlar herkesi birlikte keser.
        if not self.trusted_proxies:
            raise ValueError("üretimde güvenilir proxy listesi boş olamaz: BFF arkasında tüm kullanıcılar tek IP'ye "
                             "düşer; BFF/reverse proxy adreslerini yazın (GETAWAY_TRUSTED_PROXIES, "
                             "docs/security/client-ip.md)")


@lru_cache
def get_settings() -> Settings:
    return Settings()
