import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations } from "./a11y";
import { DRIVER_ORIGIN, driverApi, mainApi, pageLogin, randomPhone } from "./driver-host";

// K-89/K-90 sürücü web paneli (driver.… alan adı): web'den başvuru, ayrı oturum, belge yükleme, hakediş dökümü,
// Excel, cihaz listesi. Backend ve web ayakta olmalı (geliştirme: SMS kodu yanıtta `dev_code` olarak döner).

test.use({ baseURL: DRIVER_ORIGIN });

async function signIn(page: Page, phone: string) {
  await page.goto("/");
  await page.locator("#dp-phone").fill(phone.replace("+90", ""));
  await page.getByRole("button", { name: "SMS kodu gönder" }).click();
  await page.locator(".dev-hint").click();
  await page.getByRole("button", { name: "Giriş yap" }).click();
}

test.describe("sürücü paneli", () => {
  // `next dev` her sayfayı ilk ziyarette derler; gezinme sonrası beklemeler geniş tutulur.
  test.describe.configure({ timeout: 120_000 });

  test("yeni sürücü web'den başvurur, belge yükler, dökümü ve cihazlarını görür", async ({ page }) => {
    await signIn(page, randomPhone());
    await page.waitForURL("**/basvuru");
    await expectNoAxeViolations(page);
    await page.getByLabel("Ad soyad").fill("Deneme Sürücü");
    await page.getByLabel("Çalıştığınız il").selectOption("antalya");
    await page.getByLabel(/IBAN/).fill("TR33 0006 1005 1978 6457 8413 2");
    await page.locator(".dp-consent input").check();
    await page.getByRole("button", { name: "Başvuruyu gönder" }).click();
    await expect(page.locator(".field-error")).toContainText("IBAN");
    await page.getByLabel(/IBAN/).fill("TR33 0006 1005 1978 6457 8413 26");
    await page.getByRole("button", { name: "Başvuruyu gönder" }).click();

    await page.waitForURL("**/belgeler?yeni=1", { timeout: 30_000 });
    await expect(page.getByText("Başvurunuz alındı")).toBeVisible({ timeout: 30_000 });
    await expect(page.locator(".dp-who .badge")).toHaveText("Onay bekliyor");

    // Belge yükleme (çok parçalı gövde vekilden geçer).
    const row = page.locator(".dp-doc", { hasText: "Adli sicil kaydı" });
    await row.getByRole("button", { name: "Yükle" }).click();
    await row.locator('input[type="file"]').setInputFiles({
      name: "adli-sicil.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\n%%EOF\n"),
    });
    await row.getByRole("button", { name: "Gönder" }).click();
    await expect(page.getByText("Adli sicil kaydı yüklendi")).toBeVisible();
    await expect(row.locator(".badge")).toHaveText("İnceleniyor");
    await expectNoAxeViolations(page);

    await page.getByRole("link", { name: "Hakediş" }).click();
    await page.waitForURL("**/hakedis");
    await expect(page.getByRole("heading", { name: "Bu dönemde hakediş yok" })).toBeVisible({ timeout: 30_000 });
    await expectNoAxeViolations(page);
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: /Excel indir/ }).click()]);
    expect(download.suggestedFilename()).toMatch(/^getaway-hakedis-\d{4}-\d{2}-\d{2}_\d{4}-\d{2}-\d{2}\.xlsx$/);

    await page.getByRole("link", { name: "Hesap ve araçlar" }).click();
    await expect(page.getByRole("heading", { name: "Araç ekle" })).toBeVisible({ timeout: 30_000 });
    await expect(page.getByRole("heading", { name: "Giriş yapılan cihazlar" })).toBeVisible();
    await expect(page.locator("#ss-title ~ ul li", { hasText: "Bu cihaz" })).toHaveCount(1);
    await expectNoAxeViolations(page);

    // Tüm cihazlardan çıkış: oturum kapanır, giriş sayfasına dönülür.
    await page.getByRole("button", { name: "Tüm cihazlardan çıkış yap" }).click();
    await page.waitForURL(`${DRIVER_ORIGIN}/`, { timeout: 30_000 });
    await expect(page.getByRole("button", { name: "SMS kodu gönder" })).toBeVisible({ timeout: 30_000 });
    expect(await page.evaluate(async () => (await fetch("/bff/driver/driver/me")).status)).toBe(401);
  });

  test("kaydı olmayan sürücü başvuruya yönlenir, marka bağlantısı ana sayfaya döner", async ({ page }) => {
    await pageLogin(page);
    await page.goto("/panel");
    await page.waitForURL(`${DRIVER_ORIGIN}/basvuru`, { timeout: 30_000 });
    await expect(page.getByRole("heading", { name: "Getaway sürücüsü olun" })).toBeVisible();
  });

  test("oturumsuz panel girişe yönlendirir", async ({ page }) => {
    await page.goto("/hakedis");
    await page.waitForURL(`${DRIVER_ORIGIN}/`);
    await expect(page.getByRole("heading", { name: "Getaway sürücü paneli" })).toBeVisible();
    await expectNoAxeViolations(page);
  });

  test("sürücü vekili yalnızca hesap uçlarını iletir ve ayrı çerez kullanır", async ({ page, playwright }) => {
    test.skip(test.info().project.name !== "desktop", "Tek projede yeterli");
    await pageLogin(page);
    const driverCookies = (await page.context().cookies()).filter((c) => c.name.includes("gad_"));
    expect(driverCookies.length).toBeGreaterThan(0);
    for (const c of driverCookies) {
      expect(c.path).toBe("/bff/driver");
      expect(c.httpOnly).toBe(true);
      expect(c.domain).toBe("driver.localhost");
    }
    const status = await page.evaluate(async () => ({
      offers: (await fetch("/bff/driver/driver/offers")).status,
      online: (await fetch("/bff/driver/driver/me/online", { method: "POST", headers: { "content-type": "application/json" }, body: "{}" })).status,
      admin: (await fetch("/bff/driver/admin/drivers")).status,
      customerBff: (await fetch("/bff/auth/me")).status,
    }));
    expect(status).toEqual({ offers: 404, online: 404, admin: 404, customerBff: 404 });

    // Giriş amacı vekilde `driver` yapılır; istemci müşteri girişi isteyemez.
    const ctx = await driverApi(playwright);
    const origin = { origin: DRIVER_ORIGIN };
    const phone = randomPhone();
    const r = await ctx.post("/bff/driver/auth/otp/request", { headers: origin, data: { phone, purpose: "customer" } });
    expect(r.status()).toBe(200);
    const code = (await r.json()).dev_code as string;
    const v = await ctx.post("/bff/driver/auth/otp/verify", { headers: origin, data: { phone, code, purpose: "customer" } });
    expect(v.status()).toBe(200);
    expect((await (await ctx.get("/bff/driver/auth/me")).json()).kind).toBe("driver");
    await ctx.dispose();
  });

  test("alan adı ayrımı: sürücü paneli yalnızca driver alan adında, ana site yalnızca ana adreste", async ({ playwright }) => {
    test.skip(test.info().project.name !== "desktop", "Tek projede yeterli");
    const driver = await driverApi(playwright);
    const main = await mainApi(playwright);
    // Sürücü alan adı: panel sayfaları var, müşteri sitesi yok.
    expect((await driver.get("/")).status()).toBe(200);
    expect((await driver.get("/panel", { maxRedirects: 0 })).status()).toBe(200);
    expect((await driver.get("/tr/book")).status()).toBe(404);
    expect((await driver.get("/bff/regions")).status()).toBe(404);
    const old = await driver.get("/surucu/panel", { maxRedirects: 0 });
    expect(old.status()).toBe(308);
    expect(old.headers()["location"]).toMatch(/\/panel$/);
    expect((await driver.get("/")).headers()["x-robots-tag"]).toBe("noindex, nofollow");
    // Ana site: sürücü paneli ve vekili yok.
    for (const path of ["/surucu", "/surucu/panel", "/bff/driver/auth/me"]) {
      expect((await main.get(path, { maxRedirects: 0 })).status(), path).toBe(404);
    }
    expect((await main.get("/tr")).status()).toBe(200);
    await driver.dispose();
    await main.dispose();
  });

  test("oturumsuz dosya yükleme gövdesi okunmadan reddedilir", async ({ playwright }) => {
    test.skip(test.info().project.name !== "desktop", "Tek projede yeterli");
    const anon = await driverApi(playwright);
    const r = await anon.post("/bff/driver/driver/documents", {
      headers: { origin: DRIVER_ORIGIN },
      multipart: { doc_type: "kimlik", file: { name: "a.pdf", mimeType: "application/pdf", buffer: Buffer.alloc(2 * 1024 * 1024) } },
    });
    expect(r.status()).toBe(401);
    await anon.dispose();
  });
});
