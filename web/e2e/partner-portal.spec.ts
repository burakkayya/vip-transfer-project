import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations } from "./a11y";

// K-96 otel paneli (partners.… alan adı). Otel hesabını yalnızca admin açar; bu yüzden API yanıtları taklit edilir,
// kurallar (yetki, tutar, iptal) backend testlerindedir (tests/test_k96_partners.py). Burada ekranlar denenir.

const ORIGIN = process.env.PARTNER_URL ?? "http://partners.localhost:3000";
test.use({ baseURL: ORIGIN });

const ME = { id: "u1", partner_name: "Deniz Otel", partner_kind: "hotel", role: "manager", full_name: "Ayşe Yönetici", markup_rate: "0.1000" };
const BOOKING = {
  booking_code: "GATEST01", status: "onaylandi", created_at: "2030-05-01T09:00:00Z", created_by: "Mert Resepsiyon",
  payment_due_at: null, guest_name: "Anna Smith", guest_phone: "+447700900123", vehicle_name: "VIP Van",
  passenger_count: 2, luggage_count: 2, is_round_trip: false, note: null, cost: "105.00", sale_price: "116.00",
  earning: "11.00", refunded: "0.00", currency: "EUR", cancellable: true,
  legs: [{
    id: "l1", leg_order: 1, status: "bekliyor", pickup_region: { id: 1, name: "Antalya Havalimanı" },
    dropoff_region: { id: 2, name: "Kemer" }, pickup_address: null, dropoff_address: null,
    pickup_at: "2030-05-03T14:30:00Z", flight: null, driver: null,
  }],
};
const STATEMENT = {
  month: "2030-05",
  rows: [{
    booking_code: "GATEST01", status: "onaylandi", paid_at: "2030-05-01T09:05:00Z", pickup_at: "2030-05-03T14:30:00Z",
    route: "Antalya Havalimanı → Kemer", guest_name: "Anna Smith", created_by: "Mert Resepsiyon",
    paid: "105.00", sold: "116.00", earning: "11.00", currency: "EUR",
  }],
  totals: [{ currency: "EUR", paid: "105.00", sold: "116.00", earning: "11.00" }],
};

async function signedIn(page: Page, role: "manager" | "reception" = "manager") {
  await page.route("**/bff/partner/partner/**", (route) => {
    const path = new URL(route.request().url()).pathname.replace("/bff/partner/partner/", "");
    const json =
      path === "me" ? { ...ME, role }
      : path === "statement" ? STATEMENT
      : path === "bookings" ? [BOOKING]
      : path.startsWith("bookings/") ? BOOKING
      : path === "users" ? [{ id: "u1", full_name: ME.full_name, email: "a@example.com", role: "manager", active: true, last_login_at: null }]
      : null;
    return json ? route.fulfill({ json }) : route.fulfill({ status: 404, json: { error: { code: "not_found", message: "-" } } });
  });
}

test.describe("otel paneli", () => {
  test.describe.configure({ timeout: 120_000 });
  test.afterEach(({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));

  test("giriş ekranı açılır, yanlış parola anlaşılır hata verir", async ({ page }) => {
    await page.route("**/bff/partner/auth/partner/login", (route) =>
      route.fulfill({ status: 401, json: { error: { code: "invalid_credentials", message: "e-posta veya parola hatalı" } } }));
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Giriş yap" })).toBeVisible({ timeout: 60_000 });
    await expectNoAxeViolations(page);
    await page.getByLabel("E-posta").fill("a@example.com");
    await page.getByLabel("Parola").fill("yanlis-parola");
    await page.getByRole("button", { name: "Giriş yap" }).click();
    await expect(page.getByRole("alert").filter({ hasText: /parola/i })).toBeVisible();
  });

  test("Müşteri Görünümü açıkken ekranda otelin ödediği tutar ve kazanç kalmaz", async ({ page }) => {
    await signedIn(page);
    await page.goto("/rezervasyon?kod=GATEST01");
    await expect(page.getByText("Bize ödeyeceğiniz")).toBeVisible({ timeout: 60_000 });
    await expectNoAxeViolations(page);
    await page.getByRole("switch", { name: "Müşteri Görünümü" }).check();
    await expect(page.getByText("€116")).toBeVisible();
    await expect(page.getByText("Bize ödeyeceğiniz")).toHaveCount(0);
    await expect(page.locator("main")).not.toContainText("105");
    await expect(page.locator("main")).not.toContainText("kazanc");
  });

  for (const [path, heading] of [["/yeni", "Yeni transfer"], ["/rezervasyonlar", "Rezervasyonlar"], ["/dokum", "Aylık döküm"], ["/personel", "Personel"], ["/hesap", "Hesap"]] as const) {
    test(`${path} açılır, erişilebilirlik ihlali ve yatay taşma yok`, async ({ page }) => {
      await signedIn(page);
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible({ timeout: 60_000 });
      await expect(page.getByText("Deniz Otel").first()).toBeVisible();
      await expectNoAxeViolations(page);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    });
  }

  test("resepsiyon personel sayfasının bağlantısını görmez", async ({ page }) => {
    await signedIn(page, "reception");
    await page.goto("/rezervasyonlar");
    await expect(page.getByRole("link", { name: "Anna Smith" })).toBeVisible({ timeout: 60_000 });
    await expect(page.getByRole("link", { name: "Personel" })).toHaveCount(0);
  });
});
