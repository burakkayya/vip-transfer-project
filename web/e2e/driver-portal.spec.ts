import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations } from "./a11y";

// K-89 sürücü web paneli: web'den başvuru, ayrı oturum, belge yükleme, hakediş dökümü ve Excel. Backend ve web
// ayakta olmalı (geliştirme: SMS kodu yanıtta `dev_code` olarak döner).

function randomPhone(): string {
  return `53${Math.floor(10_000_000 + Math.random() * 89_999_999)}`;
}

async function signIn(page: Page, phone: string) {
  await page.goto("/surucu");
  await page.locator("#dp-phone").fill(phone);
  await page.getByRole("button", { name: "SMS kodu gönder" }).click();
  await page.locator(".dev-hint").click();
  await page.getByRole("button", { name: "Giriş yap" }).click();
}

test.describe("sürücü paneli", () => {
  // `next dev` her sayfayı ilk ziyarette derler; gezinme sonrası beklemeler geniş tutulur.
  test.describe.configure({ timeout: 120_000 });
  test("yeni sürücü web'den başvurur, belge yükler, dökümü görür", async ({ page }) => {
    await signIn(page, randomPhone());
    await page.waitForURL("**/surucu/basvuru");
    await expectNoAxeViolations(page);
    await page.getByLabel("Ad soyad").fill("Deneme Sürücü");
    await page.getByLabel("Çalıştığınız il").selectOption("antalya");
    await page.getByLabel(/IBAN/).fill("TR33 0006 1005 1978 6457 8413 2");
    await page.locator(".dp-consent input").check();
    await page.getByRole("button", { name: "Başvuruyu gönder" }).click();
    await expect(page.locator(".field-error")).toContainText("IBAN");
    await page.getByLabel(/IBAN/).fill("TR33 0006 1005 1978 6457 8413 26");
    await page.getByRole("button", { name: "Başvuruyu gönder" }).click();

    await page.waitForURL("**/surucu/belgeler?yeni=1", { timeout: 30_000 });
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
    await expect(page.getByRole("heading", { name: "Bu dönemde hakediş yok" })).toBeVisible({ timeout: 30_000 });
    await expectNoAxeViolations(page);
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: /Excel indir/ }).click()]);
    expect(download.suggestedFilename()).toMatch(/^getaway-hakedis-\d{4}-\d{2}-\d{2}_\d{4}-\d{2}-\d{2}\.xlsx$/);

    await page.getByRole("link", { name: "Hesap ve araçlar" }).click();
    await expect(page.getByRole("heading", { name: "Araç ekle" })).toBeVisible({ timeout: 30_000 });
    await expectNoAxeViolations(page);

    await page.getByRole("button", { name: "Çıkış" }).click();
    await page.waitForURL("**/surucu");
    await expect(page.getByRole("button", { name: "SMS kodu gönder" })).toBeVisible({ timeout: 30_000 });
  });

  test("sürücü vekili yalnızca hesap uçlarını iletir ve ayrı çerez kullanır", async ({ page, request }) => {
    test.skip(test.info().project.name !== "desktop", "Tek projede yeterli");
    await signIn(page, randomPhone());
    await page.waitForURL("**/surucu/basvuru");
    const cookies = await page.context().cookies();
    const driverCookies = cookies.filter((c) => c.name.includes("gad_"));
    expect(driverCookies.length).toBeGreaterThan(0);
    for (const c of driverCookies) {
      expect(c.path).toBe("/bff/driver");
      expect(c.httpOnly).toBe(true);
    }
    const status = await page.evaluate(async () => ({
      offers: (await fetch("/bff/driver/driver/offers")).status,
      online: (await fetch("/bff/driver/driver/me/online", { method: "POST", headers: { "content-type": "application/json" }, body: "{}" })).status,
      admin: (await fetch("/bff/driver/admin/drivers")).status,
      customerSeesDriver: (await fetch("/bff/auth/me")).status,
    }));
    expect(status).toEqual({ offers: 404, online: 404, admin: 404, customerSeesDriver: 401 });

    // Giriş amacı vekilde `driver` yapılır; istemci müşteri girişi isteyemez.
    const origin = { origin: "http://localhost:3000" };
    const phone = `+90${randomPhone()}`;
    const r = await request.post("/bff/driver/auth/otp/request", { headers: origin, data: { phone, purpose: "customer" } });
    expect(r.status()).toBe(200);
    const code = (await r.json()).dev_code as string;
    const v = await request.post("/bff/driver/auth/otp/verify", { headers: origin, data: { phone, code, purpose: "customer" } });
    expect(v.status()).toBe(200);
    expect((await (await request.get("/bff/driver/auth/me")).json()).kind).toBe("driver");

  });

  test("oturumsuz dosya yükleme gövdesi okunmadan reddedilir", async ({ playwright, baseURL }) => {
    test.skip(test.info().project.name !== "desktop", "Tek projede yeterli");
    const anon = await playwright.request.newContext({ baseURL });
    const r = await anon.post("/bff/driver/driver/documents", {
      headers: { origin: "http://localhost:3000" },
      multipart: { doc_type: "kimlik", file: { name: "a.pdf", mimeType: "application/pdf", buffer: Buffer.alloc(2 * 1024 * 1024) } },
    });
    expect(r.status()).toBe(401);
    await anon.dispose();
  });

  test("oturumsuz panel girişe yönlendirir", async ({ page }) => {
    await page.goto("/surucu/hakedis");
    await page.waitForURL("**/surucu");
    await expect(page.getByRole("heading", { name: "Getaway sürücü paneli" })).toBeVisible();
    await expectNoAxeViolations(page);
  });
});
