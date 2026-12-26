/**
 * Backend vekili (BFF) çekirdeği. Müşteri (`/bff/*`), sürücü (`/bff/driver/*`, K-89) ve otel paneli (`/bff/partner/*`, K-96) aynı katmanları
 * kullanır, yalnızca yapılandırmaları ayrıdır:
 * - Erişim ve yenileme jetonları httpOnly çerezde tutulur, JavaScript'e açılmaz. Her vekilin kendi çerez adı ve
 *   yolu vardır (`ga_*` Path=/bff, `gad_*` Path=/bff/driver); sürücü jetonu müşteri isteklerine gitmez.
 * - Yalnızca izin listesindeki uçlar iletilir (WEB-01 yol doğrulaması).
 * - Durum değiştiren isteklerde Origin sabit listeyle (ALLOWED_ORIGINS) denetlenir (CSRF, WEB-03);
 *   çapraz siteden gelen her istek Sec-Fetch-Site ile reddedilir (WEB-07).
 */
import { NextRequest, NextResponse } from "next/server";
import { resolveBffPath } from "@/lib/bffPath";
import { bffCookieNames, cookieSecure } from "@/lib/bffCookies";
import { shareRefresh } from "@/lib/bffRefresh";
import { fetchSiteAllowed, isAllowedOrigin, originConfig, type OriginConfig } from "@/lib/bffGuard";
import { clientIpConfig, upstreamIpHeaders } from "@/lib/clientIp";
import { requestIdFor } from "@/lib/requestId";
import { siteOf, siteOfOrigin, type Site } from "@/lib/hosts";

export type BffConfig = {
  /** Çerez öneki: müşteri `ga`, sürücü `gad`. */
  cookieBase: string;
  /** Çerez yolu: `/bff` ya da `/bff/driver`. */
  cookiePath: string;
  /** Yenileme çerezinin ömrü (gün) = sunucudaki oturum ömrü. Her yenilemede baştan başlar; süresi dolan oturumu
   *  sunucu reddeder. Varsayılan 30. */
  sessionDays?: number;
  allowed: RegExp[];
  /** İstemci uygulama başlığı (`x-client-app`, K-83). */
  clientApp: string;
  /** Yol başına gövde üst sınırı (bayt). Varsayılan 64 KB. */
  maxBody?: (path: string) => number;
  /** Giriş isteğinin gövdesini değiştirir (ör. sürücü vekilinde amaç her zaman `driver`). Hata için null. */
  rewriteLogin?: (body: Record<string, unknown>) => Record<string, unknown> | null;
  /** Giriş sonrası oturum sahibi bu türde değilse jetonlar yazılmaz (403). */
  sessionKind?: string;
  /** Bu vekil hangi sitede çalışır (ana site, sürücü paneli, otel paneli). Diğerlerinde 404 döner (K-90, K-96). */
  site: Site;
  /** Jeton dönen giriş yolu. Varsayılan `auth/otp/verify`; otel panelinde e-posta ve parola girişi. */
  loginPath?: string;
};

const API_URL = (process.env.GETAWAY_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
// REV-A-3 / REV-B-1: istemci IP kaynağı açıkça seçilir (BFF_CLIENT_IP_SOURCE, BFF_TRUSTED_HOPS);
// istemcinin yazdığı IP başlıkları aynen aktarılmaz. docs/security/client-ip.md
const IP_CONFIG = clientIpConfig();
const SECURE_COOKIES = cookieSecure();
const REFRESH_DAYS = 30;
/** SEC-WEB-2: varsayılan istek gövdesi üst sınırı (en büyük JSON gövde: rezervasyon ve hata raporu, birkaç KB). */
export const DEFAULT_MAX_BODY = 64 * 1024;

// WEB-03: durum değiştiren isteklerde Origin sabit listeyle (ALLOWED_ORIGINS) tam eşleşir; Host başlıklarına bakılmaz.
// İlk istekte okunur (build sırasında modül değerlendirilirken değil).
let originsCache: OriginConfig | null = null;
function origins(): OriginConfig {
  if (!originsCache) {
    originsCache = originConfig();
    if (originsCache.mode === "deny") {
      console.error("[bff] ALLOWED_ORIGINS tanımsız: üretimde durum değiştiren tüm istekler 403 ile reddedilir.");
    }
  }
  return originsCache;
}

type Tokens = { access_token: string; refresh_token: string; expires_in: number };
type Params = { params: Promise<{ path: string[] }> };

function errorResponse(status: number, code: string, message: string) {
  return NextResponse.json({ error: { code, message, details: {} } }, { status });
}

/** Gövdeyi akış sırasında sınırla okur (content-length'siz, parçalı isteklerde de); sınır aşılırsa null. */
async function readLimited(req: NextRequest, max: number): Promise<Uint8Array | null> {
  if (!req.body) return new Uint8Array(0);
  const reader = req.body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > max) {
      await reader.cancel().catch(() => undefined);
      return null;
    }
    chunks.push(value);
  }
  const all = new Uint8Array(size);
  let offset = 0;
  for (const c of chunks) {
    all.set(c, offset);
    offset += c.byteLength;
  }
  return all;
}

/** İkili aktarılan yanıt türleri: fotoğraflar ve indirilen dosyalar (Excel). Metne çevrilirse bozulur. */
function isBinary(type: string): boolean {
  return type.startsWith("image/") || type.startsWith("application/vnd.openxmlformats") || type === "application/pdf";
}

async function relay(upstream: Response): Promise<NextResponse> {
  const type = upstream.headers.get("content-type") ?? "application/json";
  const binary = isBinary(type);
  const body = upstream.status === 204 ? null : binary ? await upstream.arrayBuffer() : await upstream.text();
  const headers: Record<string, string> = { "content-type": type };
  const requestId = upstream.headers.get("x-request-id");
  if (requestId) headers["x-request-id"] = requestId;
  const disposition = upstream.headers.get("content-disposition");
  if (disposition?.startsWith("attachment")) headers["content-disposition"] = disposition;
  // SEC-WEB-3: JSON yanıtları ve indirilen dosyalar (kişisel veri) hiçbir ara önbellekte tutulmaz; görseller kısa
  // süre özel önbellekte.
  headers["cache-control"] = type.startsWith("image/")
    ? upstream.headers.get("cache-control") ?? "private, max-age=300"
    : "no-store";
  return new NextResponse(body, { status: upstream.status, headers });
}

/** Fiyatı oturumdaki telefona göre değişen, girişsiz de açık uçlar (K-105). */
const PRICED_PATHS = new Set(["quotes", "daily-quotes"]);

export function createBffHandler(cfg: BffConfig) {
  // WEB-08: üretimde `__Secure-` önekli adlar; eski öneksiz adlar bir kez okunup taşınır (lib/bffCookies.ts).
  const COOKIES = bffCookieNames(cfg.cookieBase);
  const AT = COOKIES.at;
  const RT = COOKIES.rt;

  function cookieOptions(maxAge: number) {
    return { httpOnly: true, secure: SECURE_COOKIES, sameSite: "lax" as const, path: cfg.cookiePath, maxAge };
  }

  /** Önek öncesi adlarla yazılmış çerezleri siler (WEB-08 geçişi). Geliştirmede eski ad yoktur. */
  function clearLegacy(req: NextRequest, res: NextResponse) {
    for (const name of [COOKIES.legacyAt, COOKIES.legacyRt]) {
      if (name && req.cookies.has(name)) res.cookies.set(name, "", cookieOptions(0));
    }
  }

  function setTokens(req: NextRequest, res: NextResponse, t: Tokens) {
    res.cookies.set(AT, t.access_token, cookieOptions(t.expires_in));
    res.cookies.set(RT, t.refresh_token, cookieOptions((cfg.sessionDays ?? REFRESH_DAYS) * 86400));
    clearLegacy(req, res);
  }

  function clearTokens(req: NextRequest, res: NextResponse) {
    res.cookies.set(AT, "", cookieOptions(0));
    res.cookies.set(RT, "", cookieOptions(0));
    clearLegacy(req, res);
  }

  /**
   * Yenileme jetonu: önce yeni (önekli) ad, yoksa önceki sürümün öneksiz adı. Eski erişim jetonu bilerek okunmaz:
   * böylece eski çerezli ilk istekte yenileme yapılır, jetonlar yeni adla yazılır, eski çerezler silinir.
   */
  function readRefreshToken(req: NextRequest): string | undefined {
    return req.cookies.get(RT)?.value ?? (COOKIES.legacyRt ? req.cookies.get(COOKIES.legacyRt)?.value : undefined);
  }

  function upstreamHeaders(req: NextRequest, token?: string): Record<string, string> {
    const headers: Record<string, string> = { accept: "application/json, image/*, application/octet-stream" };
    const contentType = req.headers.get("content-type");
    if (contentType) headers["content-type"] = contentType;
    const ua = req.headers.get("user-agent");
    if (ua) headers["user-agent"] = ua;
    Object.assign(headers, upstreamIpHeaders((name) => req.headers.get(name), IP_CONFIG));
    // K-83: istek kimliği ve platform (backend log, olay ve yolculuk geçmişi).
    headers["x-request-id"] = requestIdFor(req, req.headers.get("x-request-id"));
    headers["x-client-platform"] = "web";
    headers["x-client-app"] = cfg.clientApp;
    if (token) headers.authorization = `Bearer ${token}`;
    return headers;
  }

  async function callApi(req: NextRequest, upstream: URL, body: BodyInit | undefined, token?: string) {
    return fetch(upstream, { method: req.method, headers: upstreamHeaders(req, token), body, cache: "no-store" });
  }

  /** Yeni jetonlar; oturum reddedildiyse null, sunucuya ulaşılamadıysa "unavailable". */
  async function refresh(req: NextRequest, refreshToken: string): Promise<Tokens | "unavailable" | null> {
    return shareRefresh(refreshToken, () => requestRefresh(req, refreshToken)).catch(() => "unavailable" as const);
  }

  async function requestRefresh(req: NextRequest, refreshToken: string): Promise<Tokens | null> {
    const res = await fetch(`${API_URL}/api/v1/auth/refresh`, {
      method: "POST",
      headers: { "content-type": "application/json", ...upstreamIpHeaders((name) => req.headers.get(name), IP_CONFIG) },
      body: JSON.stringify({ refresh_token: refreshToken }),
      cache: "no-store",
    });
    if (res.status >= 500 || res.status === 429) throw new Error(`refresh ${res.status}`);
    return res.ok ? ((await res.json()) as Tokens) : null;
  }

  /** Giriş: amaç yeniden yazılır, jetonlar çereze yazılır ve yanıtta tarayıcıya dönmez. */
  async function login(req: NextRequest, target: URL, raw: Uint8Array): Promise<NextResponse> {
    let body: BodyInit = raw as unknown as BodyInit;
    if (cfg.rewriteLogin) {
      let parsed: unknown;
      try {
        parsed = JSON.parse(new TextDecoder().decode(raw));
      } catch {
        return errorResponse(400, "bad_request", "invalid body");
      }
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return errorResponse(400, "bad_request", "invalid body");
      const next = cfg.rewriteLogin(parsed as Record<string, unknown>);
      if (!next) return errorResponse(400, "bad_request", "invalid body");
      body = JSON.stringify(next);
    }
    const upstream = await callApi(req, target, body);
    if (!upstream.ok) return relay(upstream);
    const tokens = (await upstream.json()) as Tokens;
    if (cfg.sessionKind) {
      const me = await fetch(`${API_URL}/api/v1/auth/me`, { headers: upstreamHeaders(req, tokens.access_token), cache: "no-store" });
      const kind = me.ok ? ((await me.json()) as { kind?: string }).kind : undefined;
      if (kind !== cfg.sessionKind) {
        // Açılan oturum sunucuda da kapatılır (yetim yenileme jetonu kalmasın).
        await fetch(`${API_URL}/api/v1/auth/logout`, {
          method: "POST", headers: { ...upstreamHeaders(req, tokens.access_token), "content-type": "application/json" },
          body: "{}", cache: "no-store",
        }).catch(() => undefined);
        return errorResponse(403, "wrong_account_kind", "account kind not allowed");
      }
    }
    const res = NextResponse.json({ ok: true });
    setTokens(req, res, tokens);
    return res;
  }

  return async function handle(req: NextRequest, { params }: Params) {
    // K-90: her vekil yalnızca kendi alan adında yanıt verir.
    if (siteOf(req.headers) !== cfg.site) return errorResponse(404, "not_found", "not found");
    // Yol çözülmüş parçalarla denetlenir ve yeniden kodlanır (WEB-01); reddedilen istek backend'e gitmez.
    const resolved = resolveBffPath((await params).path, cfg.allowed, API_URL, req.nextUrl.search);
    if (!resolved.ok) {
      return resolved.status === 400
        ? errorResponse(400, "bad_path", "invalid path")
        : errorResponse(404, "not_found", "not found");
    }
    const { path, upstream: target } = resolved;
    // WEB-07: bazı GET'ler yan etkili (sohbet GET'i mesajları okundu işaretler) ve çerez SameSite=Lax; çapraz
    // siteden gelen istek her yöntemde reddedilir.
    if (!fetchSiteAllowed(req.headers.get("sec-fetch-site"))) {
      return errorResponse(403, "forbidden", "cross-site request");
    }
    // K-90: köken listede olsa bile vekilin kendi alan adına ait olmalı (paneller ve ana site birbirine istek atamaz).
    const origin = req.headers.get("origin");
    if (req.method !== "GET" && (!isAllowedOrigin(origin, origins()) || siteOfOrigin(origin) !== cfg.site)) {
      return errorResponse(403, "forbidden", "origin not allowed");
    }

    // SEC-WEB-2: gövde sınırı; büyük istekler bellek tüketmesin. Dosya yükleme uçlarının sınırı ayrıdır.
    const max = cfg.maxBody?.(path) ?? DEFAULT_MAX_BODY;
    if (Number(req.headers.get("content-length") ?? 0) > max) return errorResponse(413, "payload_too_large", "body too large");
    // Varsayılandan büyük gövde kabul eden uçlar (dosya yükleme) yalnızca oturumlu istekte okunur: oturumsuz
    // istemci megabaytlık gövdelerle vekil belleğini dolduramaz.
    if (max > DEFAULT_MAX_BODY && !req.cookies.get(AT)?.value && !readRefreshToken(req)) {
      return errorResponse(401, "unauthorized", "login required");
    }
    const raw = req.method === "GET" ? undefined : await readLimited(req, max);
    if (raw === null) return errorResponse(413, "payload_too_large", "body too large");

    if (path === (cfg.loginPath ?? "auth/otp/verify")) return login(req, target, raw ?? new Uint8Array(0));
    if (path === "auth/otp/request" && cfg.rewriteLogin) {
      let parsed: unknown;
      try {
        parsed = JSON.parse(new TextDecoder().decode(raw ?? new Uint8Array(0)));
      } catch {
        return errorResponse(400, "bad_request", "invalid body");
      }
      const next = parsed && typeof parsed === "object" && !Array.isArray(parsed) ? cfg.rewriteLogin(parsed as Record<string, unknown>) : null;
      if (!next) return errorResponse(400, "bad_request", "invalid body");
      return relay(await callApi(req, target, JSON.stringify(next)));
    }

    const body = raw as unknown as BodyInit | undefined;
    let access = req.cookies.get(AT)?.value;
    const refreshToken = readRefreshToken(req);
    let renewed: Tokens | null = null;

    if (!access && refreshToken) {
      const result = await refresh(req, refreshToken);
      renewed = result === "unavailable" ? null : result;
      access = renewed?.access_token;
      if (result === "unavailable" && PRICED_PATHS.has(path)) return errorResponse(503, "unavailable", "session service unavailable");
      if (!renewed && PRICED_PATHS.has(path)) {
        // K-105: fiyat oturuma bağlıdır. Oturum açılamadıysa sessizce euro dönülmez; çerez silinir, istemci bir kez
        // yeniden dener ve oturumsuz (euro) fiyatı açıkça alır.
        const res = errorResponse(401, "unauthorized", "session expired");
        clearTokens(req, res);
        return res;
      }
    }

    let upstream = await callApi(req, target, body, access);
    if (upstream.status === 401 && refreshToken && !renewed) {
      const result = await refresh(req, refreshToken);
      renewed = result === "unavailable" ? null : result;
      if (renewed) upstream = await callApi(req, target, body, renewed.access_token);
    }

    const res = await relay(upstream);
    if (path === "auth/logout" || (path === "auth/logout-all" && upstream.ok) || (upstream.status === 401 && (refreshToken || access))) {
      clearTokens(req, res);
    } else if (renewed) {
      setTokens(req, res, renewed);
    }
    return res;
  };
}
