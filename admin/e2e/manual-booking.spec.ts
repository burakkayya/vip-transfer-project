import { expect, test } from "@playwright/test";
import { expectNoAxeViolations } from "./a11y";
import { hasCredentials, SKIP_MESSAGE } from "./session";

/** Türkiye saatiyle `datetime-local` değeri (gün sonra, saat 10:00). */
function localDate(daysAhead: number): string {
  const d = new Date(Date.now() + daysAhead * 86_400_000);
  const day = new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Istanbul" }).format(d);
  return `${day}T10:00`;
}

// K-54: WhatsApp'tan gelen müşteri için admin girişiyle rezervasyon, ödeme bağlantısı ve elle tahsilat.
test("admin manuel rezervasyon: müşteri ekle, fiyat, oluştur, elle tahsilat", async ({ page }) => {
  test.skip(!hasCredentials(), SKIP_MESSAGE);
  test.setTimeout(90_000);
  const phone = `+49151${Math.floor(1_000_000 + Math.random() * 8_999_999)}`;

  await page.goto("/bookings/new");
  await expect(page.getByRole("heading", { level: 1, name: "Yeni rezervasyon (admin girişi)" })).toBeVisible();
  await expectNoAxeViolations(page);

  // 1. Müşteri yok → ekle ve seç
  await page.getByLabel("Telefon (tam numara)").fill(phone);
  await page.getByRole("button", { name: "Müşteriyi bul" }).click();
  await expect(page.getByText("Bu numarayla müşteri yok")).toBeVisible();
  await page.getByLabel("Ad soyad").fill("Hans Müller");
  await page.getByLabel("Ülke", { exact: false }).first().selectOption("DE");
  await page.getByRole("button", { name: "Müşteriyi ekle ve seç" }).click();
  await expect(page.getByText("Henüz SMS koduyla giriş yapmadı")).toBeVisible();

  // 2. Yolculuk: ilçe/havalimanı seçimi
  await page.getByLabel("Alış zamanı (Türkiye saati)").fill(localDate(3));
  for (const [name, index] of [["Alış noktası", 1], ["Varış noktası", 4]] as const) {
    const group = page.getByRole("group", { name });
    await group.getByLabel("İlçe / havalimanı seç").check();
    await group.getByLabel("İlçe veya havalimanı").selectOption({ index });
  }

  // 3. Fiyat
  await page.getByRole("button", { name: "Fiyatları hesapla" }).click();
  const vehicles = page.getByRole("radiogroup", { name: "Araç tipi" });
  await expect(vehicles.getByRole("radio").first()).toBeVisible();
  await vehicles.getByRole("radio", { disabled: false }).first().check();

  // 4. K-94: yolcu sayısı kadar kimlik (1. yolcu ad/soyad yolcu adından dolar, uyruk müşterinin ülkesi)
  const passengers = [
    { first: "Hans", last: "Müller", gender: "Erkek", id: "C01X00T47" },
    { first: "Anna", last: "Müller", gender: "Kadın", id: "C01X00T48" },
  ];
  for (const [i, p] of passengers.entries()) {
    const row = page.getByRole("group", { name: `${i + 1}. yolcu` });
    await row.getByLabel("Ad", { exact: true }).fill(p.first);
    await row.getByLabel("Soyad", { exact: true }).fill(p.last);
    await row.getByLabel("Cinsiyet").selectOption({ label: p.gender });
    await row.getByLabel(/^Pasaport no/).fill(p.id);
  }

  // 6. Onay ve oluştur (ödeme bağlantısı, SMS)
  await page.getByLabel(/KVKK aydınlatma metni/).check();
  await page.getByRole("button", { name: "Rezervasyonu oluştur", exact: true }).click();

  const heading = page.getByRole("heading", { level: 1, name: /Rezervasyon oluşturuldu: GA/ });
  await expect(heading).toBeVisible();
  const code = (await heading.innerText()).split(": ")[1].trim();
  await expect(page.getByLabel(/Ödeme bağlantısı/)).toHaveValue(new RegExp(`/bookings/${code}/pay$`));
  await expect(page.getByLabel("WhatsApp'a yapıştırılacak metin")).toHaveValue(new RegExp(code));
  await expectNoAxeViolations(page);

  // Detay: kaynak, paylaşım metni, elle tahsilat
  await page.getByRole("link", { name: "Detaya git" }).click();
  // Geliştirme sunucusunda sayfa ilk açılışta derlenir.
  await expect(page.getByRole("heading", { level: 1, name: `Rezervasyon ${code}` })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Admin girişi · WhatsApp")).toBeVisible();
  // K-94: bacak kartında U-ETDS rozeti (sağlayıcı kapalı/bekliyor/atanmamış fark etmez) ve maskeli yolcu kimlikleri
  await expect(page.getByRole("columnheader", { name: "U-ETDS" })).toBeVisible();
  await expect(page.getByTestId("uetds-1").locator(".badge")).toBeVisible();

  // K-94: yolcu kimliği düzeltme. Boş numara kayıtlıyı korur; uyruk değişince yeni numara istenir.
  await page.getByRole("button", { name: "Kimlikleri düzelt" }).click();
  const second = page.getByRole("group", { name: "2. yolcu" });
  await expect(second.getByText("Boş bırakılırsa ******T48 korunur")).toBeVisible();
  await expectNoAxeViolations(page);
  await second.getByLabel("Uyruk").selectOption("TR");
  await page.getByRole("button", { name: "Kaydet", exact: true }).click();
  await expect(second.getByText("Kimlik numarasını yazın.")).toBeVisible();
  await second.getByLabel("Uyruk").selectOption("DE");
  // Hata iletisi ipucunun yerine geçer; dar ekranda sayfa yatay taşmaz.
  await second.getByLabel(/^Pasaport no/).fill("A");
  await page.getByRole("button", { name: "Kaydet", exact: true }).click();
  await expect(second.getByText(/^Pasaport numarası 5-20/)).toBeVisible();
  await expect(second.getByText(/^Boş bırakılırsa/)).toHaveCount(0);
  const desktop = page.viewportSize()!;
  await page.setViewportSize({ width: 375, height: 812 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await page.setViewportSize(desktop);
  await second.getByLabel("Soyad", { exact: true }).fill("Mueller");
  await second.getByLabel(/^Pasaport no/).fill("c01x00t99");
  await page.getByRole("button", { name: "Kaydet", exact: true }).click();
  await expect(page.getByText(/^Yolcu kimlikleri kaydedildi/)).toBeVisible();
  await expect(page.getByRole("cell", { name: "Anna Mueller" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "******T99" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "******T47" })).toBeVisible();

  // K-94: sonucu belirsiz bildirim. Durum yanıtta taklit edilir; "Yeniden dene" çıkmaz, kontrol sonucu istenir.
  const detail = /\/admin\/bookings\/[0-9a-f-]{36}$/;
  let resolved: unknown = null;
  await page.route(detail, async (route) => {
    const res = await route.fetch();
    const json = await res.json();
    if (!resolved) json.uetds[0] = { ...json.uetds[0], status: "hata", error: "sonuc_belirsiz", trip_ref: null, resolvable: true };
    await route.fulfill({ response: res, json });
  });
  await page.route(/\/uetds\/resolve$/, async (route) => {
    resolved = route.request().postDataJSON();
    await route.fulfill({ json: { leg_id: "x", status: "hata" } });
  });
  await page.reload();
  const uetds = page.getByTestId("uetds-1");
  await expect(uetds.getByText(/sefer açılmış olabilir/)).toBeVisible({ timeout: 30_000 });
  await expect(uetds.getByRole("button", { name: /yeniden dene/i })).toHaveCount(0);
  await uetds.getByRole("button", { name: /kontrol sonucunu gir/ }).click();
  await expectNoAxeViolations(page);
  await uetds.getByLabel(/açık seferin referans no/).fill("998877");
  await uetds.getByRole("button", { name: "Bu seferi kapat" }).click();
  await expect.poll(() => resolved).toEqual({ trip_ref: "998877" });
  await expect(uetds.getByText(/sefer açılmış olabilir/)).toHaveCount(0);
  await page.unrouteAll({ behavior: "wait" });

  await page.getByLabel(/^Dekont \/ makbuz/).fill("DEKONT-E2E");
  page.once("dialog", (d) => void d.accept());
  await page.getByRole("button", { name: "Tahsilatı kaydet" }).click();
  await expect(page.getByText("Tahsilat kaydedildi, rezervasyon onaylandı.")).toBeVisible();
  await expect(page.locator(".page-head .badge")).toHaveText("Onaylandı");
  await expect(page.getByText("Elle tahsilat · Havale / EFT")).toBeVisible();

  // Liste: kaynak filtresi
  await page.goto("/bookings");
  await page.getByLabel("Kaynak").selectOption("admin");
  await expect(page.getByRole("link", { name: code })).toBeVisible();
});

test("müşteriler sayfasından müşteri ekleme", async ({ page }) => {
  test.skip(!hasCredentials(), SKIP_MESSAGE);
  await page.goto("/customers");
  await page.getByRole("button", { name: "Müşteri ekle" }).click();
  await expect(page.getByRole("heading", { name: "Yeni müşteri" })).toBeVisible();
  await expectNoAxeViolations(page);
  await page.getByLabel("Telefon", { exact: false }).nth(0).fill(`+90532${Math.floor(1_000_000 + Math.random() * 8_999_999)}`);
  await page.getByLabel("Ad soyad").fill("Ayşe Yılmaz");
  await page.getByRole("button", { name: "Müşteri ekle" }).last().click();
  await expect(page.getByText("Ayşe Yılmaz eklendi.")).toBeVisible();
});
