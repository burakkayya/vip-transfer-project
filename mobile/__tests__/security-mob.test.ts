// SEC-MOB-1: geçici yenileme hatası oturumu silmez; SEC-MOB-6: ödeme sayfası izin listesi.
import { ApiError, api, saveTokens } from "@/lib/api";
import { paymentPageUrl } from "@/lib/config";

const SecureStore = jest.requireMock("expo-secure-store");

function res(status: number, body: unknown = {}) {
  return { ok: status >= 200 && status < 300, status, json: async () => body, headers: new Headers() } as Response;
}

describe("SEC-MOB-1 yenileme", () => {
  beforeEach(async () => {
    await saveTokens({ access_token: "a1", refresh_token: "r1" });
  });

  it("ağ hatasında jetonlar korunur ve ağ hatası döner", async () => {
    globalThis.fetch = jest.fn()
      .mockResolvedValueOnce(res(401))            // istek: erişim jetonu süresi dolmuş
      .mockRejectedValueOnce(new TypeError("offline")) as unknown as typeof fetch; // yenileme: ağ yok
    await expect(api("me/profile")).rejects.toMatchObject({ code: "network" });
    expect(await SecureStore.getItemAsync("ga_refresh")).toBe("r1");
  });

  it("5xx yenilemede de oturum silinmez", async () => {
    globalThis.fetch = jest.fn().mockResolvedValueOnce(res(401)).mockResolvedValueOnce(res(503)) as unknown as typeof fetch;
    await expect(api("me/profile")).rejects.toBeInstanceOf(ApiError);
    expect(await SecureStore.getItemAsync("ga_refresh")).toBe("r1");
  });

  it("401 yenilemede oturum silinir", async () => {
    globalThis.fetch = jest.fn().mockResolvedValueOnce(res(401)).mockResolvedValueOnce(res(401))
      .mockResolvedValue(res(401)) as unknown as typeof fetch;
    await expect(api("me/profile")).rejects.toBeInstanceOf(ApiError);
    expect(await SecureStore.getItemAsync("ga_refresh")).toBeNull();
  });
});

describe("SEC-MOB-6 ödeme adresi", () => {
  it("yalnızca https PayTR ya da geliştirmede API kökeni", () => {
    expect(paymentPageUrl("https://www.paytr.com/odeme/guvenli/abc")).toBe("https://www.paytr.com/odeme/guvenli/abc");
    expect(() => paymentPageUrl("https://evil.example.com/pay")).toThrow("payment_url_invalid");
    expect(() => paymentPageUrl("http://www.paytr.com/odeme")).toThrow("payment_url_invalid");
    expect(() => paymentPageUrl("javascript:alert(1)")).toThrow("payment_url_invalid");
    expect(paymentPageUrl("http://localhost:8000/api/v1/payments/fake/x")).toContain("/payments/fake/x");
  });
});
