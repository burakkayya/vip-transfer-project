"use client";

import { useEffect } from "react";
import { reportRenderError } from "@/lib/reportError";

/** Kök düzen çökerse son çare sayfası (genel CSS yüklenmemiş olabilir; stil satır içi). */
export default function GlobalError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    reportRenderError(error, "admin");
  }, [error]);
  return (
    <html lang="tr">
      <body style={{ margin: 0, fontFamily: "system-ui, sans-serif", background: "#f6f5f2", color: "#141414" }}>
        <main style={{ maxWidth: 520, margin: "15vh auto", padding: "0 20px" }}>
          <h1 style={{ fontSize: 24 }}>Panel açılamadı</h1>
          <p>Beklenmeyen bir hata oluştu. Yeniden deneyin; sürerse operasyon sorumlusuna haber verin.</p>
          <button type="button" onClick={reset}
            style={{ padding: "10px 16px", borderRadius: 10, border: 0, background: "#141414", color: "#fff", fontSize: 15 }}>
            Yeniden dene
          </button>
        </main>
      </body>
    </html>
  );
}
