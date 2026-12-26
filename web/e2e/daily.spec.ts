import { expect, test } from "@playwright/test";
import tr from "../messages/tr.json";
import { expectNoAxeViolations } from "./a11y";
import { login, loginOnScreen, turkishMobile, warmUp } from "./session";

// K-29 / K-79 şoförlü günlük kiralama sihirbazı (`/daily`). Fiyatlar API'den gelir; burada teklif yanıtı sahte
// verilir, istemcinin fiyatı hesaplamadığı ve tekil/çoğul gün metinleri sınanır.

test.describe.configure({ timeout: 60_000 });
test.beforeAll(async ({ browser }, info) => warmUp(browser, info, ["/tr/daily", "/en/daily"]));

const QUOTE = {
  vehicle_type_code: "minivan", package: "tam", days: 1, hours_per_day: 10, km_per_day: 250, day_price: "170.00",
  price: "170.00", total: "170.00", currency: "EUR", extra_hour_price: "20.00", extra_km_price: "0.80",
  schedule: [{ day: 1, start_at: "2030-01-02T06:00:00Z", price: "170.00" }],
  packages: [
    { code: "standard", total: "170.00", card_amount: "42.50", cash_amount: "127.50", plan_fee: "0.00", discount: "0.00", currency: "EUR" },
    { code: "plus", total: "187.00", card_amount: "187.00", cash_amount: "0.00", plan_fee: "17.00", discount: "0.00", currency: "EUR" },
  ],
};

test("plan step has no axe violations and the menu links to it", async ({ page }) => {
  await page.goto("/tr");
  // Dar ekranda bağlantı menü panelindedir.
  const menu = page.getByRole("button", { name: tr.nav.menu });
  if (await menu.isVisible()) await menu.click();
  await page.getByRole("link", { name: tr.nav.daily }).locator("visible=true").first().click();
  await expect(page).toHaveURL(/\/tr\/daily$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(tr.daily.title);
  await expectNoAxeViolations(page, { include: "main" });
});

test("submitting without a start point shows a field error, not the label", async ({ page }) => {
  await page.goto("/tr/daily");
  await page.getByRole("button", { name: tr.daily.showPrices }).click();
  await expect(page.locator("#daily-start")).toBeFocused();
  await expect(page.getByText(tr.daily.startRequired)).toBeVisible();
});

test("package is a radio group with arrow key navigation", async ({ page }) => {
  await page.goto("/tr/daily");
  const full = page.getByRole("radio", { name: tr.daily.full });
  const half = page.getByRole("radio", { name: tr.daily.half });
  await expect(full).toHaveAttribute("aria-checked", "true");
  await full.focus();
  await page.keyboard.press("ArrowRight");
  await expect(half).toHaveAttribute("aria-checked", "true");
  await expect(half).toBeFocused();
});

test("vehicle step shows API prices and singular day text", async ({ page }) => {
  await page.route("**/bff/daily-quotes", (route) => route.fulfill({ json: QUOTE }));
  await page.goto("/en/daily");
  await page.locator("#daily-start").click();
  await page.locator("#daily-start").pressSequentially("Kemer", { delay: 40 });
  await page.locator("[role=listbox] [role=option]").first().click();
  await page.locator("#daily-days").selectOption("1");
  await page.getByRole("button", { name: "Show prices" }).click();
  const card = page.locator(".vehicle-card").first();
  await expect(card).toContainText("€170.00");
  await expect(card).toContainText("Total for 1 day");
  await expect(page.locator(".wizard-summary")).toContainText("1 day · Full day");
});

test("390 px has no horizontal overflow", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/tr/daily");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

test("daily booking sends one identity per passenger", async ({ page }) => {
  test.setTimeout(120_000);
  await login(page);
  await page.route("**/bff/daily-quotes", (route) => route.fulfill({ json: QUOTE }));
  // Oluşturma isteği yakalanır ve sahte hatayla kapatılır (gerçek rezervasyon açılmaz).
  await page.route("**/bff/me/daily-bookings", (route) =>
    route.fulfill({ status: 400, json: { error: { code: "price_changed", message: "x" } } }));
  await page.goto("/tr/daily");
  await page.locator("#daily-start").click();
  await page.locator("#daily-start").pressSequentially("Kemer", { delay: 40 });
  await page.locator("[role=listbox] [role=option]").first().click();
  await page.getByRole("button", { name: tr.daily.showPrices }).click();
  await page.locator(".vehicle-card:not([disabled])").first().click();
  await page.fill("#daily-name", "Test Yolcu");
  // İlk satır yolcu adından dolar; uyruk tr yerelinde TR.
  await expect(page.locator("#daily-p-1-first")).toHaveValue("Test");
  await page.selectOption("#daily-p-1-gender", "E");
  await page.fill("#daily-p-1-id", "10000000146");
  await page.fill("#daily-p-2-first", "Max");
  await page.fill("#daily-p-2-last", "Muster");
  await page.selectOption("#daily-p-2-nat", "DE");
  await page.selectOption("#daily-p-2-gender", "E");
  await page.fill("#daily-p-2-id", "c01x 00t47");
  await page.locator("form.wizard-step button[type=submit]").click();
  await expect(page.locator(".confirm-total")).toBeVisible({ timeout: 30_000 });
  const boxes = page.locator(".wizard-step .check input[type=checkbox]");
  await boxes.nth(0).check();
  await boxes.nth(1).check();
  const create = page.waitForRequest((r) => r.url().endsWith("/bff/me/daily-bookings") && r.method() === "POST");
  await page.locator("button.btn.primary.big").click();
  const body = (await create).postDataJSON();
  expect(body.passenger_count).toBe(2);
  expect(body.passengers).toEqual([
    { first_name: "Test", last_name: "Yolcu", nationality: "TR", gender: "E", id_number: "10000000146" },
    { first_name: "Max", last_name: "Muster", nationality: "DE", gender: "E", id_number: "C01X00T47" },
  ]);
});

test("a +90 phone turns the daily price into lira after the SMS login", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto("/tr/daily");
  await page.locator("#daily-start").click();
  await page.locator("#daily-start").pressSequentially("Kemer", { delay: 40 });
  await page.locator("[role=listbox] [role=option]").first().click();
  await page.getByRole("button", { name: tr.daily.showPrices }).click();
  await expect(page.locator(".vehicle-card").first()).toContainText("€");
  await page.locator(".vehicle-card:not([disabled])").first().click();
  await page.fill("#daily-name", "Test Yolcu");
  await page.selectOption("#daily-p-1-gender", "E");
  await page.fill("#daily-p-1-id", "10000000146");
  await page.fill("#daily-p-2-first", "Ayse");
  await page.fill("#daily-p-2-last", "Deneme");
  await page.selectOption("#daily-p-2-gender", "K");
  await page.fill("#daily-p-2-id", "20000000046");
  await page.locator("form.wizard-step button[type=submit]").click();
  await loginOnScreen(page, turkishMobile().e164);
  await expect(page.locator(".confirm-total")).toContainText("₺", { timeout: 30_000 });
  await expect(page.locator(".price-box")).toContainText("₺");
  await expect(page.locator(".price-box")).not.toContainText("€");
});
