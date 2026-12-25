// K-102 (#17, #20, #21): çevrimdışı kopya ve bağlantı gelince gönderilen "Vardım".
import { ApiError } from "@/lib/api";
import { clearLocalAccountData } from "@/lib/localCleanup";
import { clearOffline, loadOfflineItem, loadOfflineList, saveOfflineItem, saveOfflineList } from "@/lib/offlineTrips";
import { clearPendingArrival, flushPendingArrival, pendingArrivalFor, queueArrival } from "@/lib/pendingArrival";

jest.mock("@/lib/api", () => ({
  ...jest.requireActual("@/lib/api"),
  api: jest.fn(),
  accessToken: jest.fn(() => "jeton"),
}));
jest.mock("@/components/AuthImage", () => ({ clearAuthImageCache: jest.fn() }));
jest.mock("expo-notifications", () => ({
  dismissAllNotificationsAsync: jest.fn(async () => undefined),
  cancelAllScheduledNotificationsAsync: jest.fn(async () => undefined),
}));

const { api, accessToken } = jest.requireMock("@/lib/api") as { api: jest.Mock; accessToken: jest.Mock };
const LEG = "3f2b8c1e-9a4d-4e6f-8b7a-1c2d3e4f5a6b";
const inHours = (h: number) => new Date(Date.now() + h * 3600_000).toISOString();
const booking = (code: string, status = "onaylandi", h = 24) => ({
  booking_code: code, status, note: "Ö".repeat(1500), legs: [{ id: "1", pickup_at: inHours(h), route_polyline: "x".repeat(5000) }],
});
type B = ReturnType<typeof booking>;

beforeEach(async () => {
  accessToken.mockReturnValue("jeton");
  api.mockReset();
  await clearOffline();
  await clearPendingArrival();
});

test("açık yolculuk kopyalanır, biten ve iptal olan kopyalanmaz, rota çizgisi saklanmaz", async () => {
  await saveOfflineList([booking("GAAAAAA1"), booking("GAAAAAA2", "tamamlandi"), booking("GAAAAAA3", "iptal")], (b) => b.booking_code);
  const saved = await loadOfflineList<B>();
  expect(saved?.items.map((b) => b.booking_code)).toEqual(["GAAAAAA1"]);
  expect(saved?.items[0].note).toHaveLength(1500);
  expect(saved?.items[0].legs[0].route_polyline).toBeNull();
  expect(Date.now() - Date.parse(saved!.at)).toBeLessThan(5000);
});

test("yolculuk bitince kopyası silinir", async () => {
  await saveOfflineItem("GAAAAAA1", booking("GAAAAAA1"));
  expect(await loadOfflineItem("GAAAAAA1")).not.toBeNull();
  await saveOfflineItem("GAAAAAA1", booking("GAAAAAA1", "tamamlandi"));
  expect(await loadOfflineItem("GAAAAAA1")).toBeNull();
});

test("alıştan bir gün sonra kopya gösterilmez ve silinir", async () => {
  await saveOfflineItem("GAAAAAA1", booking("GAAAAAA1", "yolculukta", 1));
  const real = Date.now();
  const spy = jest.spyOn(Date, "now").mockReturnValue(real + 26 * 3600_000);
  expect(await loadOfflineItem("GAAAAAA1")).toBeNull();
  spy.mockRestore();
  expect(await loadOfflineItem("GAAAAAA1")).toBeNull();
});

test("çıkış ve oturum düşmesi kopyayı ve bekleyen basışı siler; sonradan gelen yanıt geri yazmaz", async () => {
  await saveOfflineItem("GAAAAAA1", booking("GAAAAAA1"));
  await queueArrival(LEG, { event: "vardi" });
  await clearLocalAccountData();
  accessToken.mockReturnValue(null);
  await saveOfflineItem("GAAAAAA1", booking("GAAAAAA1"));
  expect(await loadOfflineList()).toBeNull();
  expect(await pendingArrivalFor(LEG)).toBe(false);
});

test("bekleyen basış ağ hatasında kalır, bağlantı gelince bir kez gönderilir", async () => {
  await queueArrival(LEG, { event: "vardi", lat: 36.9, lng: 30.8 });
  api.mockRejectedValueOnce(new ApiError(0, "network", "network"));
  expect(await flushPendingArrival()).toBeNull();
  expect(await pendingArrivalFor(LEG)).toBe(true);
  api.mockResolvedValueOnce({ leg_id: LEG, status: "vardi" });
  expect(await flushPendingArrival()).toEqual({ leg_id: LEG, status: "vardi" });
  expect(api).toHaveBeenLastCalledWith(`driver/trips/${LEG}/events`, { body: { event: "vardi", lat: 36.9, lng: 30.8 } });
  expect(await pendingArrivalFor(LEG)).toBe(false);
  await flushPendingArrival();
  expect(api).toHaveBeenCalledTimes(2);
});

test("sunucu reddederse (zaten vardı ya da iş alındı) basış silinir; sunucu hatasında kalır", async () => {
  await queueArrival(LEG, { event: "vardi" });
  api.mockRejectedValueOnce(new ApiError(503, "unknown", "x"));
  await flushPendingArrival();
  expect(await pendingArrivalFor(LEG)).toBe(true);
  api.mockRejectedValueOnce(new ApiError(409, "invalid_transition", "x"));
  await flushPendingArrival();
  expect(await pendingArrivalFor(LEG)).toBe(false);
});
