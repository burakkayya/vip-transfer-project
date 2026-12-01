import { expect, test } from "@playwright/test";
import { expectNoAxeViolations } from "./a11y";
import { gotoStable } from "./nav";

// K-91: mevzuat gereği anlık çağırma yok; rezervasyon alış saatinden en az 1 saat önce yapılır.
// Müşteri bunu formda görür, uygunsuz saat seçemez ve sunucu reddederse neden açıkça söylenir.

/** Türkiye saatiyle `m` dakika sonrası, `datetime-local` biçiminde. */
function istanbulIn(m: number): string {
  const f = new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Europe/Istanbul", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  });
  return f.format(new Date(Date.now() + m * 60_000)).replace(" ", "T");
}

test("booking rules endpoint states a one hour minimum and no instant pick-up", async ({ request }) => {
  const r = await request.get("/bff/booking-rules");
  expect(r.status()).toBe(200);
  expect(await r.json()).toEqual({ min_lead_hours: 1, daily_min_lead_hours: 24, instant_allowed: false });
});

test("trip form states the rule and blocks a pick-up inside the first hour", async ({ page }) => {
  test.setTimeout(90_000);
  await gotoStable(page, "/en/book");
  const at = page.locator("#at");
  await expect(at).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("On-demand pick-ups are not available", { exact: false })).toBeVisible();
  await expect(page.getByText("at least 1 hour before pick-up")).toBeVisible();
  // Seçilebilen en erken saat şimdi + 1 saatten önce olamaz.
  await expect.poll(async () => ((await at.getAttribute("min")) ?? "") >= istanbulIn(59)).toBe(true);

  await at.fill(istanbulIn(20));
  const err = page.locator("#at-error");
  await expect(err).toBeVisible();
  await expect(err).toContainText("The earliest pick-up time is");
  await expect(at).toHaveAttribute("aria-invalid", "true");
  expect(await at.evaluate((el: HTMLInputElement) => el.validity.rangeUnderflow)).toBe(true); // tarayıcı gönderimi de engeller

  await at.fill(istanbulIn(150));
  await expect(err).toHaveCount(0);
  expect(await at.evaluate((el: HTMLInputElement) => el.validity.rangeUnderflow)).toBe(false);
  await expectNoAxeViolations(page);
});

test("the notice is translated (Turkish)", async ({ page }) => {
  await gotoStable(page, "/tr/book");
  await expect(page.locator("#at")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Anlık çağırma yapılamaz: rezervasyon, alış saatinden en az 1 saat önce yapılmalıdır.")).toBeVisible();
  await page.locator("#at").fill(istanbulIn(10));
  await expect(page.locator("#at-error")).toContainText("Alış saati en erken");
});

test("wizard has no instant pick-up option", async ({ page }) => {
  test.setTimeout(90_000);
  await gotoStable(page, `/en/book?from=ayt&to=kemer&at=${istanbulIn(60 * 24 * 5).slice(0, 11)}10:00`);
  await expect(page.locator(".vehicle-card .price").first()).toBeVisible({ timeout: 30_000 });
  await page.locator(".vehicle-card:not([disabled])").first().click();
  await expect(page.locator("#name")).toBeVisible();
  await expect(page.locator("#instant")).toHaveCount(0);
  await expect(page.getByText("Pick me up now", { exact: false })).toHaveCount(0);
});

test("wizard explains a too-soon pick-up and sends the customer back to choose another time", async ({ page }) => {
  test.setTimeout(90_000);
  await page.route("**/bff/quotes", (route) =>
    route.fulfill({
      status: 400, contentType: "application/json",
      body: JSON.stringify({ error: { code: "lead_time_too_short", message: "x", details: { hours: 1, earliest: new Date().toISOString() } } }),
    }));
  await gotoStable(page, `/en/book?from=ayt&to=kemer&at=${istanbulIn(30)}`);
  const alert = page.locator(".alert", { hasText: "The pick-up time you chose is too soon" });
  await expect(alert).toBeVisible({ timeout: 30_000 });
  await expect(alert).toContainText("at least 1 hour before pick-up");
  await expect(page.locator(".vehicle-list")).toBeHidden();
  await expectNoAxeViolations(page);
  await alert.getByRole("button", { name: "Change pick-up time" }).click();
  await expect(page.locator("#at")).toBeVisible();
});
