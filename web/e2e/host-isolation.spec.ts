import { expect, test } from "@playwright/test";
import { adminHostAllowed, hostnameOf as adminHostnameOf } from "../../admin/lib/hosts";
import { originConfig, isAllowedOrigin } from "../lib/bffGuard";
import { DRIVER_PAGES, driverHostname, hostnameOf, isDriverHost, isInternalDriverPath, originOnDriverHost, toInternalDriverPath } from "../lib/hosts";

// K-90: alan adı ayrımının saf kuralları (sunucu gerekmez). Sürücü paneli ve admin paneli kendi alan adlarında yanıt verir;
// üretimde alan adı tanımsızsa kapalı başarısızlık.

test.describe("alan adı ayrımı (saf)", () => {
  test.beforeEach(({}, info) => test.skip(info.project.name !== "desktop", "Saf testler tek projede koşar"));

  test("hostnameOf port, büyük harf ve IPv6'yı doğru ayıklar", () => {
    expect(hostnameOf("Driver.GetawayTransfers.com:443")).toBe("driver.getawaytransfers.com");
    expect(hostnameOf("[::1]:3000")).toBe("[::1]");
    expect(hostnameOf(null)).toBe("");
    expect(hostnameOf("  ")).toBe("");
    expect(adminHostnameOf("ADMIN.example.com:3001")).toBe("admin.example.com");
  });

  test("sürücü alan adı: ortamdan okunur, üretimde tanımsızsa hiçbir adres sürücü paneli değildir", () => {
    const env = { DRIVER_HOST: "driver.getawaytransfers.com", NODE_ENV: "production" };
    expect(driverHostname(env)).toBe("driver.getawaytransfers.com");
    expect(isDriverHost("driver.getawaytransfers.com", env)).toBe(true);
    expect(isDriverHost("driver.getawaytransfers.com:443", env)).toBe(true);
    for (const host of ["getawaytransfers.com", "evil.example", "driver.getawaytransfers.com.evil.example", "xdriver.getawaytransfers.com", "", null]) {
      expect(isDriverHost(host, env), String(host)).toBe(false);
    }
    // Üretimde tanımsız: kapalı başarısızlık.
    expect(driverHostname({ NODE_ENV: "production" })).toBeNull();
    expect(isDriverHost("driver.localhost", { NODE_ENV: "production" })).toBe(false);
    // Geliştirmede varsayılan driver.localhost.
    expect(driverHostname({ NODE_ENV: "development" })).toBe("driver.localhost");
    expect(isDriverHost("driver.localhost:3000", { NODE_ENV: "development" })).toBe(true);
  });

  test("sürücü yolları: yalnızca panel sayfaları, iç önek görünür adresten ayrı", () => {
    expect([...DRIVER_PAGES].sort()).toEqual(["/", "/basvuru", "/belgeler", "/hakedis", "/hesap", "/panel"]);
    expect(toInternalDriverPath("/")).toBe("/surucu");
    expect(toInternalDriverPath("/panel")).toBe("/surucu/panel");
    expect(isInternalDriverPath("/surucu")).toBe(true);
    expect(isInternalDriverPath("/surucu/panel")).toBe(true);
    expect(isInternalDriverPath("/surucuevil")).toBe(false);
    expect(isInternalDriverPath("/tr/surucu")).toBe(false);
  });

  test("köken sürücü alan adına mı: yalnızca tam ana bilgisayar eşleşmesi", () => {
    const env = { DRIVER_HOST: "driver.getawaytransfers.com", NODE_ENV: "production" };
    expect(originOnDriverHost("https://driver.getawaytransfers.com", env)).toBe(true);
    expect(originOnDriverHost("https://DRIVER.getawaytransfers.com:443", env)).toBe(true);
    for (const o of ["https://getawaytransfers.com", "https://driver.getawaytransfers.com.evil.example", "https://evil.example", "null", "", null, undefined, "not a url"]) {
      expect(originOnDriverHost(o, env), String(o)).toBe(false);
    }
    expect(originOnDriverHost("https://driver.getawaytransfers.com", { NODE_ENV: "production" })).toBe(false); // DRIVER_HOST yok: kapalı
  });

  test("admin yalnızca ADMIN_HOST'ta yanıt verir; üretimde tanımsızsa hiçbir adreste", () => {
    const env = { ADMIN_HOST: "admin.getawaytransfers.com", NODE_ENV: "production" };
    expect(adminHostAllowed("admin.getawaytransfers.com", env)).toBe(true);
    expect(adminHostAllowed("ADMIN.getawaytransfers.com:443", env)).toBe(true);
    for (const host of ["getawaytransfers.com", "driver.getawaytransfers.com", "api.getawaytransfers.com", "203.0.113.7", "admin.getawaytransfers.com.evil.example", "", null]) {
      expect(adminHostAllowed(host, env), String(host)).toBe(false);
    }
    expect(adminHostAllowed("admin.getawaytransfers.com", { NODE_ENV: "production" })).toBe(false); // kapalı başarısızlık
    expect(adminHostAllowed("whatever", { NODE_ENV: "development" })).toBe(true);
  });

  test("geliştirmede *.localhost yerel makine sayılır, benzeri alan adları sayılmaz; üretimde listeye bağlı", () => {
    const dev = originConfig({ NODE_ENV: "development" });
    expect(isAllowedOrigin("http://driver.localhost:3000", dev)).toBe(true);
    expect(isAllowedOrigin("http://localhost:3000", dev)).toBe(true);
    expect(isAllowedOrigin("http://evil.localhost.evil.example", dev)).toBe(false);
    expect(isAllowedOrigin("https://driver.localhost", dev)).toBe(false); // yalnızca http geliştirme
    const prod = originConfig({ NODE_ENV: "production", ALLOWED_ORIGINS: "https://getawaytransfers.com https://driver.getawaytransfers.com" });
    expect(isAllowedOrigin("https://driver.getawaytransfers.com", prod)).toBe(true);
    expect(isAllowedOrigin("https://admin.getawaytransfers.com", prod)).toBe(false);
    expect(isAllowedOrigin("http://driver.localhost:3000", prod)).toBe(false);
  });
});
