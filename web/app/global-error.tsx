"use client";

import { useEffect } from "react";
import { reportRenderError } from "@/lib/reportError";

/**
 * Kök düzenin kendisi çökerse (çeviri ve düzen yüklenemez) gösterilen son çare sayfası. Çeviri sağlayıcısı
 * olmadığı için kısa metin Türkçe ve İngilizce birlikte yazılır; stil satır içi (genel CSS yüklenmemiş olabilir).
 */
export default function GlobalError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    reportRenderError(error);
  }, [error]);
  return (
    <html lang="tr">
      <body style={{ margin: 0, fontFamily: "system-ui, sans-serif", background: "#f6f5f2", color: "#141414" }}>
        <main style={{ maxWidth: 560, margin: "15vh auto", padding: "0 20px" }}>
          <h1 style={{ fontSize: 28, margin: "0 0 12px" }}>Bir sorun oluştu · Something went wrong</h1>
          <p style={{ lineHeight: 1.5 }}>
            Sayfa şu anda gösterilemiyor. Lütfen yeniden deneyin. · The page can&apos;t be shown right now. Please try again.
          </p>
          <div style={{ display: "flex", gap: 12, marginTop: 20 }}>
            <button type="button" onClick={reset}
              style={{ padding: "12px 18px", borderRadius: 12, border: 0, background: "#141414", color: "#fff", fontSize: 16 }}>
              Yeniden dene · Try again
            </button>
            {/* Kök düzen çöktüğünde istemci yönlendiricisi güvenilir değil; tam sayfa yüklemesi gerekir. */}
            {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
            <a href="/" style={{ padding: "12px 18px", borderRadius: 12, border: "1px solid #141414", color: "#141414", textDecoration: "none" }}>
              Ana sayfa · Home
            </a>
          </div>
        </main>
      </body>
    </html>
  );
}
