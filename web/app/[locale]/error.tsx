"use client";

import { useEffect } from "react";
import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import { reportRenderError } from "@/lib/reportError";

/**
 * Sayfa içi hata sınırı: bir sayfa çizilirken hata olursa site düzeni (üst menü, alt bilgi) korunur, ziyaretçi
 * yeniden deneyebilir ya da ana sayfaya döner. Hata olay olarak bildirilir (K-83).
 */
export default function PageError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  const t = useTranslations("errors");
  useEffect(() => {
    reportRenderError(error);
  }, [error]);
  return (
    <div className="container narrow not-found" role="alert">
      <h1>{t("unknown")}</h1>
      <p className="lead">{t("page_error")}</p>
      <div className="not-found-actions">
        <button type="button" className="btn" onClick={reset}>{t("retry")}</button>
        <Link href="/" className="btn secondary">{t("back_home")}</Link>
      </div>
    </div>
  );
}
