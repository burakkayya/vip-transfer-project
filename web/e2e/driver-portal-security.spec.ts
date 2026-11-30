import { request as httpRequest } from "node:http";
import { expect, test, type APIRequestContext } from "@playwright/test";

// K-89 sürücü web paneli güvenlik testleri: köken (CSRF), çapraz site, yol atlatma, izin listesi, çerez bayrakları,
// CSP ve önbellek başlıkları, gövde sınırı, başka sürücünün belgesi (IDOR), dosya türü sahteciliği, XSS.
// Backend ve web ayakta olmalı; SMS kodu yanıtta `dev_code` olarak döner (yalnızca geliştirme/test).

const ORIGIN = "http://localhost:3000";

function randomPhone(): string {
  return `+9053${Math.floor(10_000_000 + Math.random() * 89_999_999)}`;
}

/** Sürücü vekiliyle giriş yapıp kayıt açar; oturum çerezleri `ctx` içinde kalır. */
async function driverSession(ctx: APIRequestContext, name = "Güvenlik Testi"): Promise<void> {
  const phone = randomPhone();
  const r = await ctx.post("/bff/driver/auth/otp/request", { headers: { origin: ORIGIN }, data: { phone } });
  expect(r.status()).toBe(200);
  const code = (await r.json()).dev_code as string;
  expect((await ctx.post("/bff/driver/auth/otp/verify", { headers: { origin: ORIGIN }, data: { phone, code } })).status()).toBe(200);
  const reg = await ctx.post("/bff/driver/driver/register", { headers: { origin: ORIGIN }, data: { full_name: name, operating_province: "antalya" } });
  expect(reg.status()).toBe(201);
}

function rawGet(baseURL: string, path: string, headers: Record<string, string> = {}): Promise<{ status: number; body: string }> {
  const base = new URL(baseURL);
  return new Promise((resolve, reject) => {
    const req = httpRequest({ host: base.hostname, port: base.port, path, method: "GET", headers, agent: false }, (res) => {
      let body = "";
      res.setEncoding("utf8");
      res.on("data", (c) => (body += c));
      res.on("end", () => resolve({ status: res.statusCode ?? 0, body }));
    });
    req.on("error", reject);
    req.setTimeout(60_000, () => req.destroy(new Error("timeout")));
    req.end();
  });
}

// Geçerli 1x1 PNG (küçük resim üretimi gerçek görüntü ister).
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=", "base64");

test.describe("sürücü paneli güvenliği", () => {
  test.describe.configure({ timeout: 120_000 });
  test.beforeEach(({}, info) => test.skip(info.project.name !== "desktop", "HTTP testleri tek projede koşar"));

  test("durum değiştiren istek köken olmadan veya yabancı kökenle reddedilir (CSRF)", async ({ playwright, baseURL }) => {
    const ctx = await playwright.request.newContext({ baseURL });
    await driverSession(ctx);
    const variants: Record<string, string>[] = [{}, { origin: "https://evil.example" }, { origin: "null" }, { origin: `${ORIGIN}.evil.example` }];
    for (const headers of variants) {
      const r = await ctx.put("/bff/driver/driver/me/contact", { headers, data: { whatsapp_phone: null, operating_province: "mugla" } });
      expect(r.status(), JSON.stringify(headers)).toBe(403);
    }
    // Çok parçalı yükleme de köken denetiminden geçer.
    const up = await ctx.post("/bff/driver/driver/documents", {
      headers: { origin: "https://evil.example" },
      multipart: { doc_type: "adli_sicil", file: { name: "a.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\n%%EOF") } },
    });
    expect(up.status()).toBe(403);
    // Çapraz siteden gelen GET de reddedilir (Excel indirme denetim kaydı yazar).
    const x = await ctx.get("/bff/driver/driver/statement.xlsx", { headers: { "sec-fetch-site": "cross-site" } });
    expect(x.status()).toBe(403);
    await ctx.dispose();
  });

  test("sürücü vekili yol atlatmayı ve izin dışı uçları backend'e iletmez", async ({ baseURL }) => {
    for (const path of [
      "/bff/driver/driver/..%2Fadmin%2Fusers",
      "/bff/driver/driver/%2e%2e/admin/drivers",
      "/bff/driver/driver/me%3Fx%3D1",
      "/bff/driver/driver/documents/..%2F..%2Fadmin",
    ]) {
      const r = await rawGet(baseURL!, path, { accept: "application/json" });
      expect([400, 404], `${path} -> ${r.status} ${r.body.slice(0, 120)}`).toContain(r.status);
    }
    for (const path of ["driver/offers", "driver/trips", "driver/jobs", "driver/plan", "admin/drivers", "me/bookings", "track/abc"]) {
      const r = await rawGet(baseURL!, `/bff/driver/${path}`, { accept: "application/json" });
      expect(r.status, path).toBe(404);
    }
  });

  test("oturum çerezleri httpOnly, SameSite=Lax ve /bff/driver yoluyla sınırlı", async ({ page }) => {
    const ctx = page.context();
    const phone = randomPhone();
    const r = await ctx.request.post("/bff/driver/auth/otp/request", { headers: { origin: ORIGIN }, data: { phone } });
    const code = (await r.json()).dev_code as string;
    const v = await ctx.request.post("/bff/driver/auth/otp/verify", { headers: { origin: ORIGIN }, data: { phone, code } });
    expect(await v.json()).toEqual({ ok: true }); // jetonlar yanıt gövdesinde dönmez
    const cookies = (await ctx.cookies()).filter((c) => c.name.includes("gad_"));
    expect(cookies.map((c) => c.name.replace("__Secure-", "")).sort()).toEqual(["gad_at", "gad_rt"]);
    for (const c of cookies) {
      expect(c.httpOnly, c.name).toBe(true);
      expect(c.sameSite, c.name).toBe("Lax");
      expect(c.path, c.name).toBe("/bff/driver");
    }
    // Sürücü jetonu müşteri vekiline gitmez: müşteri tarafında oturum yok.
    expect((await ctx.request.get("/bff/auth/me")).status()).toBe(401);
    // JavaScript jetonu göremez.
    await page.goto("/surucu");
    expect(await page.evaluate(() => document.cookie)).not.toContain("gad_");
  });

  test("panel sayfaları nonce'lı CSP, noindex ve no-store taşır; döküm dosyası önbelleğe girmez", async ({ playwright, baseURL }) => {
    const ctx = await playwright.request.newContext({ baseURL });
    const page = await ctx.get("/surucu");
    expect(page.status()).toBe(200);
    const csp = page.headers()["content-security-policy"] ?? "";
    expect(csp).toMatch(/script-src[^;]*'nonce-/);
    expect(csp).not.toMatch(/script-src[^;]*'unsafe-inline'/);
    expect(csp).toContain("frame-ancestors");
    expect(page.headers()["cache-control"]).toContain("no-store");
    expect(await page.text()).toMatch(/<meta name="robots" content="noindex, nofollow"/);
    // Dil yönlendirmesi sürücü paneline uygulanmaz.
    expect(page.url()).toMatch(/\/surucu$/);

    await driverSession(ctx);
    const x = await ctx.get("/bff/driver/driver/statement.xlsx");
    expect(x.status()).toBe(200);
    expect(x.headers()["cache-control"]).toBe("no-store");
    expect(x.headers()["content-disposition"]).toMatch(/^attachment; filename="getaway-hakedis-[\d-]+_[\d-]+\.xlsx"$/);
    const j = await ctx.get("/bff/driver/driver/statement");
    expect(j.headers()["cache-control"]).toBe("no-store");
    await ctx.dispose();
  });

  test("gövde sınırları: JSON uçlarında 16 KB, oturumsuz yüklemede gövde okunmaz", async ({ playwright, baseURL }) => {
    const ctx = await playwright.request.newContext({ baseURL });
    await driverSession(ctx);
    const big = await ctx.put("/bff/driver/driver/me/contact", {
      headers: { origin: ORIGIN, "content-type": "application/json" },
      data: JSON.stringify({ whatsapp_phone: "x".repeat(20_000) }),
    });
    expect(big.status()).toBe(413);
    const anon = await playwright.request.newContext({ baseURL });
    const up = await anon.post("/bff/driver/driver/me/photo", {
      headers: { origin: ORIGIN },
      multipart: { file: { name: "p.png", mimeType: "image/png", buffer: Buffer.alloc(3 * 1024 * 1024) } },
    });
    expect(up.status()).toBe(401);
    await anon.dispose();
    await ctx.dispose();
  });

  test("başka sürücünün belgesi görülemez ve geri çekilemez (IDOR)", async ({ playwright, baseURL }) => {
    const a = await playwright.request.newContext({ baseURL });
    const b = await playwright.request.newContext({ baseURL });
    await driverSession(a, "Sürücü A");
    await driverSession(b, "Sürücü B");
    const plate = `07 ${String.fromCharCode(65 + Math.floor(Math.random() * 26))}${String.fromCharCode(65 + Math.floor(Math.random() * 26))}Z ${Math.floor(1000 + Math.random() * 8999)}`;
    const veh = await a.post("/bff/driver/driver/vehicles", {
      headers: { origin: ORIGIN },
      data: { plate, vehicle_type_code: "minivan", brand: "Mercedes", model: "Vito", capacity: 6 },
    });
    expect(veh.status()).toBe(201);
    const vehicleId = (await veh.json()).id as string;
    const doc = await a.post("/bff/driver/driver/documents", {
      headers: { origin: ORIGIN },
      multipart: { doc_type: "arac_foto_dis", vehicle_id: vehicleId, file: { name: "d.png", mimeType: "image/png", buffer: PNG } },
    });
    expect(doc.status()).toBe(201);
    const docId = (await doc.json()).id as string;

    expect((await b.get(`/bff/driver/driver/documents/${docId}/file`)).status()).toBe(404);
    expect((await b.delete(`/bff/driver/driver/documents/${docId}`, { headers: { origin: ORIGIN } })).status()).toBe(404);
    expect((await b.patch(`/bff/driver/driver/vehicles/${vehicleId}`, { headers: { origin: ORIGIN }, data: { color: "Kırmızı" } })).status()).toBe(404);
    // B'nin listesinde A'nın belgesi yok; B, A'nın aracına belge yükleyemez.
    const list = (await (await b.get("/bff/driver/driver/documents")).json()) as { id: string }[];
    expect(list.some((d) => d.id === docId)).toBe(false);
    const foreign = await b.post("/bff/driver/driver/documents", {
      headers: { origin: ORIGIN },
      multipart: { doc_type: "arac_ruhsati", vehicle_id: vehicleId, file: { name: "r.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\n%%EOF") } },
    });
    expect(foreign.status()).toBe(404);
    // Sahibi kendi fotoğrafını görür.
    expect((await a.get(`/bff/driver/driver/documents/${docId}/file`)).status()).toBe(200);
    await a.dispose();
    await b.dispose();
  });

  test("dosya türü sahteciliği reddedilir", async ({ playwright, baseURL }) => {
    const ctx = await playwright.request.newContext({ baseURL });
    await driverSession(ctx);
    const cases = [
      { name: "x.pdf", mimeType: "application/pdf", buffer: Buffer.from("MZ\x90\x00 bu bir exe") },
      { name: "x.html", mimeType: "text/html", buffer: Buffer.from("<script>alert(1)</script>") },
      { name: "x.svg", mimeType: "image/svg+xml", buffer: Buffer.from("<svg onload=alert(1)>") },
    ];
    for (const file of cases) {
      const r = await ctx.post("/bff/driver/driver/documents", { headers: { origin: ORIGIN }, multipart: { doc_type: "adli_sicil", file } });
      expect(r.status(), file.name).toBe(400);
      expect((await r.json()).error.code).toBe("invalid_file_type");
    }
    await ctx.dispose();
  });

  test("sürücü adındaki HTML metin olarak gösterilir (XSS)", async ({ page }) => {
    const ctx = page.context();
    const phone = randomPhone();
    const r = await ctx.request.post("/bff/driver/auth/otp/request", { headers: { origin: ORIGIN }, data: { phone } });
    const code = (await r.json()).dev_code as string;
    await ctx.request.post("/bff/driver/auth/otp/verify", { headers: { origin: ORIGIN }, data: { phone, code } });
    const payload = `<img src=x onerror="window.__xss=1">`;
    expect((await ctx.request.post("/bff/driver/driver/register", { headers: { origin: ORIGIN }, data: { full_name: payload, operating_province: "antalya" } })).status()).toBe(201);
    let dialog = false;
    page.on("dialog", (d) => { dialog = true; void d.dismiss(); });
    await page.goto("/surucu/panel");
    await expect(page.locator(".dp-who-name")).toHaveText(payload, { timeout: 30_000 });
    expect(await page.evaluate(() => (window as unknown as { __xss?: number }).__xss)).toBeUndefined();
    expect(await page.locator(".dp-who img").count()).toBe(0);
    expect(dialog).toBe(false);
  });
});
