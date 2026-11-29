"use client";

import { useEffect } from "react";
import { reportRenderError } from "@/lib/reportError";

/**
 * Panel içi hata sınırı: bir ekran çizilirken hata olursa menü korunur; personel yeniden dener. Hata Olaylar
 * ekranına düşer (K-83). Hata kimliği (digest) destek için gösterilir; ileti ve yığın gösterilmez.
 */
export default function PanelError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    reportRenderError(error, "admin");
  }, [error]);
  return (
    <div className="card stack" role="alert">
      <h1>Bu ekran açılamadı</h1>
      <p className="muted">
        Beklenmeyen bir hata oluştu ve Olaylar ekranına kaydedildi.
        {error.digest ? <> Hata kimliği: <span className="mono">{error.digest}</span></> : null}
      </p>
      <div className="row">
        <button type="button" className="btn" onClick={reset}>Yeniden dene</button>
      </div>
    </div>
  );
}
