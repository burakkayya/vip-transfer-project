"use client";

import { useTranslations } from "next-intl";
import Icon from "@/components/Icon";
import { useSupport } from "@/lib/hooks";

/** Ekranda okunur biçim: +90 532 000 11 22 (yalnızca Türkiye numaraları gruplanır). */
export function displayPhone(e164: string): string {
  const m = /^\+90(\d{3})(\d{3})(\d{2})(\d{2})$/.exec(e164);
  return m ? `+90 ${m[1]} ${m[2]} ${m[3]} ${m[4]}` : e164;
}

/**
 * K-92: müşteri destek hattı kartı (rezervasyon ve takip sayfası). Admin numara girmediyse hiç çizilmez.
 * WhatsApp bağlantısı yeni sekmede wa.me'yi açar; telefon `tel:` ile arar.
 */
export function SupportCard() {
  const t = useTranslations("support");
  const support = useSupport();
  if (!support || !(support.whatsapp_url || support.phone)) return null;
  return (
    <section className="card support-card" aria-labelledby="support-title">
      <div className="support-copy">
        <h2 id="support-title">{t("title")}</h2>
        <p className="muted">{t("intro")}</p>
        <p className="hint support-hours">
          <Icon name="clock" size={15} /> {support.hours ? t("hours", { hours: support.hours }) : t("hours24")}
        </p>
      </div>
      <div className="support-actions">
        {support.whatsapp_url && (
          <a className="btn whatsapp" href={support.whatsapp_url} target="_blank" rel="noopener noreferrer">
            <Icon name="whatsapp" size={18} /> {t("whatsapp")}
          </a>
        )}
        {support.phone && (
          <a className="btn secondary" href={`tel:${support.phone}`}>
            <Icon name="phone" size={18} /> {t("call")}
            <span className="support-number" dir="ltr">{displayPhone(support.phone)}</span>
          </a>
        )}
      </div>
    </section>
  );
}

/** Alt bilgideki iletişim sütunu için satırlar. */
export function SupportFooterLinks() {
  const t = useTranslations("support");
  const support = useSupport();
  if (!support) return null;
  return (
    <>
      {support.whatsapp_url && support.whatsapp && (
        <li>
          <a href={support.whatsapp_url} target="_blank" rel="noopener noreferrer">
            {t("footerWhatsapp")}: <span className="footer-phone" dir="ltr">{displayPhone(support.whatsapp)}</span>
          </a>
        </li>
      )}
      {support.phone && (
        <li>
          <a href={`tel:${support.phone}`}>
            {t("footerPhone")}: <span className="footer-phone" dir="ltr">{displayPhone(support.phone)}</span>
          </a>
        </li>
      )}
      {(support.whatsapp || support.phone) && (
        <li className="footer-hours">{support.hours ? t("hours", { hours: support.hours }) : t("hours24")}</li>
      )}
    </>
  );
}
