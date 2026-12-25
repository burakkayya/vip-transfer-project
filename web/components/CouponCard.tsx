"use client";

import { useLocale, useTranslations } from "next-intl";
import { dateOnly } from "@/lib/format";
import type { Booking } from "@/lib/types";
import { Link } from "@/i18n/navigation";

/** K-98: rezervasyonun verdiği kuponlar. Dönüş kuponunda ters güzergâh hazır gelir. */
export function CouponCards({ booking }: { booking: Booking }) {
  const t = useTranslations("bookings");
  const locale = useLocale();
  return (booking.coupons ?? []).map((c) => {
    const leg = booking.legs[0];
    const back = c.kind === "return" && !booking.daily;
    const href = back
      ? `/book?from=${leg.dropoff_region.code}&to=${leg.pickup_region.code}&pax=${booking.passenger_count}&lug=${booking.luggage_count}&edit=1`
      : "/book";
    return (
      <section className="card stack" key={c.code} aria-labelledby={`coupon-${c.code}`}>
        <h2 className="leg-title" id={`coupon-${c.code}`}>
          {t(c.kind === "return" ? "couponReturnTitle" : "couponApologyTitle", { percent: c.percent })}
        </h2>
        {c.used ? (
          <p className="muted">{t("couponUsed")}</p>
        ) : (
          <>
            <p className="coupon-code" dir="ltr">{c.code}</p>
            <p className="muted">{t("couponText", { code: c.code, date: dateOnly(c.valid_until, locale) })}</p>
            {back && <div><Link className="btn secondary" href={href}>{t("couponBook")}</Link></div>}
          </>
        )}
      </section>
    );
  });
}
