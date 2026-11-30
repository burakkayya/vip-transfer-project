import { expect, type APIRequestContext, type Page, type PlaywrightWorkerArgs } from "@playwright/test";

type Pw = PlaywrightWorkerArgs["playwright"];

// K-90: sürücü paneli kendi alan adında (`driver.localhost`) yayımlanır. Chromium `*.localhost`'u yerel makineye
// kendisi çözer; Node tarafındaki istek bağlamları (APIRequestContext) çözemez, bu yüzden bağlantı `localhost`'a
// kurulur ve `Host` başlığı sürücü adresi olarak yazılır.

export const MAIN_ORIGIN = process.env.WEB_URL ?? "http://localhost:3000";
export const DRIVER_ORIGIN = process.env.DRIVER_URL ?? "http://driver.localhost:3000";
export const DRIVER_HOST = new URL(DRIVER_ORIGIN).host;

/** Ana siteye bağlanan ama `Host: driver.localhost:3000` gönderen istek bağlamı. */
export async function driverApi(playwright: Pw): Promise<APIRequestContext> {
  return playwright.request.newContext({ baseURL: MAIN_ORIGIN, extraHTTPHeaders: { host: DRIVER_HOST } });
}

/** Ana site bağlamı: Host başlığı ana siteyi gösterir (karşılaştırma için). */
export async function mainApi(playwright: Pw): Promise<APIRequestContext> {
  return playwright.request.newContext({ baseURL: MAIN_ORIGIN });
}

export function randomPhone(): string {
  return `+9053${Math.floor(10_000_000 + Math.random() * 89_999_999)}`;
}

/** Sürücü vekilinden SMS kodu isteyip doğrular; çerezler `ctx` içinde kalır (Host-override bağlamı). */
export async function apiLogin(ctx: APIRequestContext, phone = randomPhone()): Promise<string> {
  const headers = { origin: DRIVER_ORIGIN };
  const r = await ctx.post("/bff/driver/auth/otp/request", { headers, data: { phone } });
  expect(r.status()).toBe(200);
  const code = (await r.json()).dev_code as string;
  const v = await ctx.post("/bff/driver/auth/otp/verify", { headers, data: { phone, code } });
  expect(v.status()).toBe(200);
  return phone;
}

/** Tarayıcı sayfasında (sürücü alan adı) aynı kökenden giriş: çerezler tarayıcı bağlamına yazılır. */
export async function pageLogin(page: Page, phone = randomPhone()): Promise<string> {
  await page.goto(`${DRIVER_ORIGIN}/`);
  const result = await page.evaluate(async (p) => {
    const post = async (path: string, body: unknown) => {
      const res = await fetch(`/bff/driver/${path}`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
      return { status: res.status, json: await res.json().catch(() => null) };
    };
    const req = await post("auth/otp/request", { phone: p });
    const ver = await post("auth/otp/verify", { phone: p, code: req.json.dev_code });
    return { req: req.status, ver: ver.status };
  }, phone);
  expect(result).toEqual({ req: 200, ver: 200 });
  return phone;
}
