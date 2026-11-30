/**
 * K-90: admin paneli yalnızca kendi alan adında (ör. `admin.getawaytransfers.com`) yanıt verir.
 *
 * - `ADMIN_HOST` ana bilgisayar adıdır (port olmadan). Üretimde tanımsızsa panel hiçbir adreste sunulmaz
 *   (kapalı başarısızlık; `ALLOWED_ORIGINS` ile aynı yaklaşım). Geliştirmede tanımsızsa her ana bilgisayar kabul edilir.
 * - Bu, Caddy'nin alan adına göre yönlendirmesine ek bir derin savunmadır: kaynak sunucuya yanlış `Host` ile gelen
 *   (başka bir alan adı, doğrudan IP, iç ağdan gelen istek) bir istek yönetim paneline ulaşamaz.
 * - `Host` yalnızca hangi sitenin sunulacağını seçer; kimlik ya da CSRF kararı vermez (WEB-03: sabit köken listesi).
 */

export type HostEnv = Record<string, string | undefined>;

export function hostnameOf(host: string | null | undefined): string {
  const v = (host ?? "").trim().toLowerCase();
  if (v.startsWith("[")) return v.slice(0, v.indexOf("]") + 1);
  return v.split(":")[0];
}

/** İstek için `Host` denetimi (yalnızca hangi sitenin sunulacağı; kimlik/CSRF kararı değil). */
export function requestHostAllowed(headers: Headers, env: HostEnv = process.env): boolean {
  return adminHostAllowed(headers.get("host"), env);
}

export function adminHostAllowed(host: string | null | undefined, env: HostEnv = process.env): boolean {
  const configured = hostnameOf(env.ADMIN_HOST);
  if (configured) return hostnameOf(host) === configured;
  return env.NODE_ENV !== "production";
}
