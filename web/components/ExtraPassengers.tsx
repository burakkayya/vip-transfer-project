"use client";

import { useLocale, useTranslations } from "next-intl";
import { useRef, useState } from "react";
import { api } from "@/lib/api";
import { isUnauthorized } from "@/lib/booking";
import { useApiError } from "@/lib/hooks";
import { defaultCountry } from "@/lib/site";
import type { Booking } from "@/lib/types";
import PassengerIdentityFields, { usePassengerIdentities } from "./PassengerIdentityFields";
import { useSessionExpired } from "./RequireLogin";

/** K-103: kişi sayısı sonradan arttı; eksik yolcuların kimliklerini yalnızca müşteri girer. */
export function ExtraPassengers(props: { booking: Booking; onDone: (b: Booking, notice: string) => void }) {
  const t = useTranslations("extraPassengers");
  const tb = useTranslations("bookings");
  const locale = useLocale();
  const errorText = useApiError();
  const sessionExpired = useSessionExpired();
  const missing = props.booking.missing_passengers ?? 0;
  const ids = usePassengerIdentities("extra", missing, defaultCountry[locale] ?? "GB", "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const busyRef = useRef(false);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (busyRef.current) return;
    setError(null);
    const invalid = ids.validate();
    if (invalid) {
      document.getElementById(invalid)?.focus();
      return;
    }
    busyRef.current = true;
    setBusy(true);
    try {
      const b = await api<Booking>(`me/bookings/${props.booking.booking_code}/passengers`, { body: { passengers: ids.body() } });
      props.onDone(b, t("saved"));
    } catch (err) {
      if (isUnauthorized(err)) sessionExpired();
      else {
        const field = ids.applyApiError(err);
        if (field) document.getElementById(field)?.focus();
        else setError(errorText(err));
      }
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  return (
    <form className="card stack" onSubmit={(e) => void save(e)} noValidate aria-labelledby="extra-passengers-title">
      <h2 id="extra-passengers-title">{t("title")}</h2>
      <p>{t("text", { count: props.booking.passenger_count, missing })}</p>
      <PassengerIdentityFields prefix="extra" rows={ids.rows} errors={ids.errors} listError={ids.listError} onChange={ids.onChange} />
      {error && <p className="alert error" role="alert">{error}</p>}
      <div>
        <button className="btn primary" type="submit" aria-disabled={busy || undefined}>
          {busy ? tb("flightSaving") : t("save")}
        </button>
      </div>
    </form>
  );
}
