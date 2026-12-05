import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations } from "./a11y";
import { bookingAwaitingPayment } from "./session";

// K-92: destek hattı (alt bilgi, rezervasyon sayfası) ve maskeli arama ("Sürücünüzü arayın").
// Destek numaraları admin ayarıdır; burada BFF yanıtı taklit edilir. Arama santral üzerinden yapılır, sayfa yalnızca
// isteği gönderir ve müşteriye telefonunun çalacağını söyler.

test.describe.configure({ timeout: 60_000 });
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

type Json = Record<string, unknown>;
const SUPPORT = { phone: "+902420001122", whatsapp: "+905320001122", whatsapp_url: "https://wa.me/905320001122", hours: null };
const DRIVER = { first_name: "Mehmet", vehicle: "Mercedes Vito", plate: "07 GA 001" };

async function mockSupport(page: Page, body: Json = SUPPORT) {
  await page.route("**/bff/support", (route) => route.fulfill({ json: body }));
}

/** Rezervasyonu sürücüsü atanmış gösterir; `call` arama penceresini belirler. */
async function assigned(page: Page, code: string, call: { available: boolean; opensAt?: string }) {
  await page.route(`**/bff/me/bookings/${code}`, async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const res = await route.fetch();
    const body = (await res.json()) as Json & { legs: Json[] };
    await route.fulfill({
      response: res,
      json: {
        ...body,
        status: "atandi",
        legs: body.legs.map((l) => ({
          ...l, status: "atandi", driver: DRIVER, call_available: call.available, call_opens_at: call.opensAt ?? new Date().toISOString(),
        })),
      },
    });
  });
}

test("booking-rules gibi destek ucu girişsiz okunur", async ({ request }) => {
  const r = await request.get("/bff/support");
  expect(r.status()).toBe(200);
  const body = (await r.json()) as Json;
  expect(Object.keys(body).sort()).toEqual(["hours", "phone", "whatsapp", "whatsapp_url"]);
});

test("alt bilgide WhatsApp ve telefon destek hattı görünür", async ({ page }) => {
  await mockSupport(page);
  await page.goto("/en");
  const footer = page.locator("footer");
  const wa = footer.getByRole("link", { name: /WhatsApp support/ });
  await expect(wa).toHaveAttribute("href", "https://wa.me/905320001122", { timeout: 30_000 });
  await expect(wa).toHaveAttribute("target", "_blank");
  await expect(footer.getByRole("link", { name: /Support line/ })).toHaveAttribute("href", "tel:+902420001122");
  await expect(footer).toContainText("Available 24/7");
});

test("destek hattı girilmemişse hiçbir yerde gösterilmez", async ({ page }) => {
  await mockSupport(page, { phone: null, whatsapp: null, whatsapp_url: null, hours: null });
  await page.goto("/en");
  await expect(page.locator("footer")).toContainText("@");
  await expect(page.locator("footer").getByText("WhatsApp support")).toHaveCount(0);
});

test("rezervasyon sayfasında destek kartı ve sürücüyü arama", async ({ page }) => {
  const code = await bookingAwaitingPayment(page);
  await mockSupport(page, { ...SUPPORT, hours: "08:00-24:00" });
  await assigned(page, code, { available: true });
  const calls: Json[] = [];
  await page.route(`**/bff/me/bookings/${code}/call`, async (route) => {
    calls.push(route.request().postDataJSON() as Json);
    await route.fulfill({ json: { status: "calling", leg_id: "x" } });
  });
  await page.goto(`/en/bookings/${code}`);

  const card = page.locator(".support-card");
  await expect(card).toContainText("Need help?", { timeout: 30_000 });
  await expect(card).toContainText("Opening hours: 08:00-24:00 (Türkiye time)");
  await expect(card.getByRole("link", { name: /Message us on WhatsApp/ })).toHaveAttribute("href", SUPPORT.whatsapp_url);
  await expect(card.getByRole("link", { name: /Call us/ })).toHaveAttribute("href", "tel:+902420001122");

  const button = page.getByRole("button", { name: "Call your driver" });
  await expect(button).toBeVisible();
  await expect(page.getByText("Your number is not shown to the driver")).toBeVisible();
  await expectNoAxeViolations(page, { include: ".booking-detail" });
  await button.click();
  await expect(page.getByText("Your phone will ring shortly")).toBeVisible();
  expect(calls).toHaveLength(1);
  expect(calls[0]).toHaveProperty("leg_id");
  await expect(button).toHaveCount(0); // bir dakika içinde yeniden aranmaz; yerine durum metni
});

test("arama penceresi açılmadan önce açılış saati yazar", async ({ page }) => {
  const code = await bookingAwaitingPayment(page);
  await mockSupport(page);
  const opensAt = new Date(Date.now() + 3 * 3600_000).toISOString();
  await assigned(page, code, { available: false, opensAt });
  await page.goto(`/tr/bookings/${code}`);
  await expect(page.locator(".call-note")).toContainText("itibarıyla buradan arayabilirsiniz", { timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Sürücünüzü arayın" })).toHaveCount(0);
});

test("arama başlatılamazsa nedeni söylenir", async ({ page }) => {
  const code = await bookingAwaitingPayment(page);
  await mockSupport(page);
  await assigned(page, code, { available: true });
  await page.route(`**/bff/me/bookings/${code}/call`, (route) =>
    route.fulfill({ status: 429, json: { error: { code: "call_rate_limited", message: "x" } } }));
  await page.goto(`/de/bookings/${code}`);
  await page.getByRole("button", { name: "Fahrer anrufen" }).click({ timeout: 30_000 });
  await expect(page.locator(".driver-call [role=alert]")).toContainText("Zu viele Anrufversuche");
  await expect(page.getByRole("button", { name: "Fahrer anrufen" })).toBeEnabled();
});
