/**
 * K-83: hata sınırına (error.tsx) düşen çizim hatasını backend'e olay olarak bildirir. `window.onerror`
 * bunları yakalamaz. Kişisel veri gönderilmez: ileti ve yığın backend'de maskelenir; ekran adı şablon yoldur.
 */
export function reportRenderError(error: Error & { digest?: string }, source: "web" | "admin" = "admin") {
  const name = (error.name ?? "").replace(/[^A-Za-z]/g, "").slice(0, 40);
  const parts = window.location.pathname.split("/").filter(Boolean).slice(0, 8);
  const screen = "/" + parts.map((p) => (/^[a-z][a-z-]{0,19}$/.test(p) ? p : "[x]")).join("/");
  void fetch("/bff/client-errors", {
    method: "POST",
    headers: { "content-type": "application/json" },
    keepalive: true,
    body: JSON.stringify({
      source,
      code: name ? `fatal_${name}` : "fatal",
      // Backend ileti sınırı 500 karakter: digest eki dahil kesilir.
      message: ((error.message || "bilinmeyen hata") + (error.digest ? ` (digest ${error.digest})` : "")).slice(0, 500),
      stack: error.stack?.slice(0, 4000),
      screen,
    }),
  }).catch(() => undefined);
}
