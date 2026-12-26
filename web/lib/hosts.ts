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
 *
 * K-96: otel/villa partner paneli aynı yöntemle üçüncü alan adında yayımlanır (`PARTNER_HOST`, geliştirmede
 * `partners.localhost`; iç yolu `/otel`).
 */

export type Site = "main" | "driver" | "partner";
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

export function partnerHostname(env: HostEnv = process.env): string | null {
  const configured = hostnameOf(env.PARTNER_HOST);
  if (configured) return configured;
  return env.NODE_ENV === "production" ? null : "partners.localhost";
}

function siteOfHostname(name: string, env: HostEnv): Site {
  if (name && name === driverHostname(env)) return "driver";
  if (name && name === partnerHostname(env)) return "partner";
  return "main";
}

/** İstek hangi siteye geldi? (`Host` yalnızca site seçimi içindir; kimlik/CSRF kararı vermez.) */
export function siteOf(headers: Headers, env: HostEnv = process.env): Site {
  return siteOfHostname(hostnameOf(headers.get("host")), env);
}

/** `Origin` başlığının ait olduğu site; başlık yoksa ya da bozuksa null. Karar sabit yapılandırmadan çıkar. */
export function siteOfOrigin(origin: string | null | undefined, env: HostEnv = process.env): Site | null {
  if (!origin) return null;
  try {
    return siteOfHostname(new URL(origin).hostname.toLowerCase(), env);
  } catch {
    return null;
  }
}

/** Otel panelinin sayfa yolları (içeride `/otel` altına yeniden yazılır). */
export const PARTNER_PAGES: readonly string[] = [
  "/", "/yeni", "/rezervasyonlar", "/rezervasyon", "/dokum", "/personel", "/hesap", "/odeme-sonucu",
];

/** Panel sitelerinin uygulama içindeki klasör öneki. */
export const PANEL_PREFIX = { driver: "/surucu", partner: "/otel" } as const;

export function isInternalPath(pathname: string, prefix: string): boolean {
  return pathname === prefix || pathname.startsWith(`${prefix}/`);
}

/** Sürücü panelinin ana bilgisayardaki sayfa yolları (içeride `/surucu` altına yeniden yazılır). */
export const DRIVER_PAGES: readonly string[] = ["/", "/basvuru", "/panel", "/hakedis", "/belgeler", "/hesap"];
