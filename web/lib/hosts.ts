/**
 * K-90: müşteri sitesi ve sürücü paneli ayrı alan adlarında yayımlanır (getawaytransfers.com ve
 * driver.getawaytransfers.com); aynı Next uygulaması `Host` başlığına göre hangisini sunacağını seçer.
 *
 * - `DRIVER_HOST` (ör. `driver.getawaytransfers.com`) sürücü panelinin ana bilgisayar adıdır.
 * - Geliştirmede tanımsızsa `driver.localhost` kullanılır (`*.localhost` tarayıcıda yerel makineye çözülür).
 * - Üretimde tanımsızsa sürücü paneli hiçbir adreste sunulmaz (kapalı başarısızlık); ana sitede `/surucu` yoktur.
 *
 * `Host` yalnızca hangi sitenin sunulacağını seçer; kimlik ya da CSRF kararı vermez (köken denetimi sabit
 * `ALLOWED_ORIGINS` listesiyle yapılır, WEB-03). Caddy `Host` başlığını değiştirmeden iletir.
 */

export type HostEnv = Record<string, string | undefined>;

/** `Host` başlığından ana bilgisayar adı (port ve IPv6 köşeli ayraçlar olmadan, küçük harf). */
export function hostnameOf(host: string | null | undefined): string {
  const v = (host ?? "").trim().toLowerCase();
  if (v.startsWith("[")) return v.slice(0, v.indexOf("]") + 1); // IPv6 köşeli ayraçlı: [::1]:3000
  return v.split(":")[0];
}

export function driverHostname(env: HostEnv = process.env): string | null {
  const configured = hostnameOf(env.DRIVER_HOST);
  if (configured) return configured;
  return env.NODE_ENV === "production" ? null : "driver.localhost";
}

export function isDriverHost(host: string | null | undefined, env: HostEnv = process.env): boolean {
  const driver = driverHostname(env);
  return driver !== null && hostnameOf(host) === driver;
}

/** İstek sürücü alan adına mı geldi? (`Host` yalnızca site seçimi içindir; kimlik/CSRF kararı vermez.) */
export function onDriverHost(headers: Headers, env: HostEnv = process.env): boolean {
  return isDriverHost(headers.get("host"), env);
}

/**
 * `Origin` başlığı sürücü alan adının kökeni mi? İki vekil tek `ALLOWED_ORIGINS` listesini paylaşır; liste doğru
 * kökeni kabul etse de sürücü vekili yalnızca sürücü kökenini, müşteri vekili sürücü kökenini hiç kabul etmez
 * (alan adları arası istek her iki yönde reddedilir). Karar yine sabit yapılandırmadan çıkar, `Host`'tan değil.
 */
export function originOnDriverHost(origin: string | null | undefined, env: HostEnv = process.env): boolean {
  if (!origin) return false;
  try {
    const driver = driverHostname(env);
    return driver !== null && new URL(origin).hostname.toLowerCase() === driver;
  } catch {
    return false;
  }
}

/** Sürücü panelinin ana bilgisayardaki sayfa yolları (içeride `/surucu` altına yeniden yazılır). */
export const DRIVER_PAGES: readonly string[] = ["/", "/basvuru", "/panel", "/hakedis", "/belgeler", "/hesap"];

/** Uygulama içindeki gerçek klasör öneki; kullanıcıya görünen adreste yer almaz. */
export const DRIVER_INTERNAL_PREFIX = "/surucu";

export function isInternalDriverPath(pathname: string): boolean {
  return pathname === DRIVER_INTERNAL_PREFIX || pathname.startsWith(`${DRIVER_INTERNAL_PREFIX}/`);
}

/** Sürücü ana bilgisayarında görünen yoldan iç yola: `/panel` → `/surucu/panel`, `/` → `/surucu`. */
export function toInternalDriverPath(pathname: string): string {
  return pathname === "/" ? DRIVER_INTERNAL_PREFIX : `${DRIVER_INTERNAL_PREFIX}${pathname}`;
}
