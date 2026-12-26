"use client";

import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { CHARGE_KEY, isUnauthorized, session } from "@/lib/booking";
import { money } from "@/lib/format";
import { useApiError } from "@/lib/hooks";
import type { Booking, BookingCharge, Checkout } from "@/lib/types";
import { useSessionExpired } from "./RequireLogin";

/** Dönüşte sonucun sunucuya ulaşması beklenir; bu aralıkla en çok bu kadar kez okunur. */
const POLL_MS = 2500;
const POLL_MAX = 12;

/**
 * K-103: rezervasyona sonradan eklenen ödemeler (günlük kiralamada paket aşımı, değişikliğin fiyat farkı).
 * Kart sayfası bahşişteki gibi aynı yerde açılır; kesin sonuç sunucu bildirimiyle gelir.
 */
export function ChargePanel(props: { booking: Booking; result: "ok" | "fail" | null; onRefresh: () => Promise<void> }) {
  const t = useTranslations("charges");
  const locale = useLocale();
  const errorText = useApiError();
  const sessionExpired = useSessionExpired();
  const [frame, setFrame] = useState<{ id: string; url: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tries, setTries] = useState(0);
  const refreshRef = useRef(props.onRefresh);
  const charges = props.booking.charges ?? [];
  const waiting = charges.some((c) => c.payable);
  const processing = props.result === "ok" && waiting && tries < POLL_MAX;

  useEffect(() => {
    refreshRef.current = props.onRefresh;
  });
  useEffect(() => {
    if (!processing) return;
    const timer = setTimeout(() => {
      void refreshRef.current().finally(() => setTries((n) => n + 1));
    }, POLL_MS);
    return () => clearTimeout(timer);
  }, [processing, tries]);

  if (charges.length === 0) return null;

  async function pay(charge: BookingCharge) {
    if (busy) return;
    setBusy(charge.id);
    setError(null);
    try {
      const c = await api<Checkout>(`me/bookings/${props.booking.booking_code}/charges/${charge.id}/payments`, { body: {} });
      session.set(CHARGE_KEY, props.booking.booking_code);
      setFrame({ id: charge.id, url: c.iframe_url });
    } catch (e) {
      if (isUnauthorized(e)) sessionExpired();
      else setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <>
      {charges.map((c) => {
        const title = t(c.kind === "daily_overage" ? "overageTitle" : "changeTitle");
        const titleId = `charge-${c.id}`;
        return (
          <section key={c.id} className="card stack charge-card" aria-labelledby={titleId}>
            <div className="charge-head">
              <h2 id={titleId}>{title}</h2>
              <p className="price">{money(c.amount, c.currency, locale)}</p>
            </div>
            <p className="muted">
              {c.kind === "daily_overage"
                ? t("overageText", { hours: c.extra_hours ?? 0, km: c.extra_km ?? 0 })
                : t("changeText")}
            </p>
            {!c.payable ? (
              <p>
                <span className={`badge ${c.status === "odendi" ? "ok" : ""}`}>{t(c.status === "odendi" ? "paid" : "refunded")}</span>
              </p>
            ) : frame?.id === c.id ? (
              <iframe className="pay-frame tip-frame" src={frame.url} title={title} allow="payment" />
            ) : processing ? (
              <p role="status">{t("processing")}</p>
            ) : (
              <>
                {(error || props.result === "fail") && <p className="alert error" role="alert">{error ?? t("failed")}</p>}
                <div>
                  <button className="btn primary" type="button" aria-disabled={busy === c.id || undefined} onClick={() => void pay(c)}>
                    {t("pay")}
                  </button>
                </div>
              </>
            )}
          </section>
        );
      })}
    </>
  );
}
