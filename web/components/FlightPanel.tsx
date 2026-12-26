"use client";

import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { isUnauthorized } from "@/lib/booking";
import { inputFromNow, isoToLocalInput, localInputToIso } from "@/lib/format";
import { useApiError } from "@/lib/hooks";
import type { Booking, BookingLeg } from "@/lib/types";
import { useSessionExpired } from "./RequireLogin";

export const FLIGHT_RE = /^[A-Za-z0-9]{2,3}\s?\d{1,5}[A-Za-z]?$/;
/** Seçicideki alt sınır; gerçek ön süreyi sunucu denetler. */
const MIN_LEAD_HOURS = 2;

/**
 * K-102: uçuş numarası ekleme ve değiştirme. Uçuş iptal olduysa aynı yerde yeni alış saati de seçilir;
 * iade teklif edilmez, iptal koşulları ilk alış saatine göre kalır (sunucu hesaplar).
 */
export function FlightPanel(props: {
  code: string;
  leg: BookingLeg;
  onDone: (b: Booking, notice: string) => void;
}) {
  const { leg } = props;
  const t = useTranslations("bookings");
  const tb = useTranslations("book");
  const errorText = useApiError();
  const sessionExpired = useSessionExpired();
  const cancelled = leg.can_reschedule ?? false;
  const [open, setOpen] = useState(false);
  const [flightNo, setFlightNo] = useState("");
  const [at, setAt] = useState(() => isoToLocalInput(leg.pickup_at));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<string | null>(null);
  const busyRef = useRef(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const openRef = useRef<HTMLButtonElement>(null);
  const focusNext = useRef<"input" | "open" | null>(null);
  const id = `flight-${leg.id}`;

  useEffect(() => {
    const el = focusNext.current === "input" ? inputRef.current : focusNext.current === "open" ? openRef.current : null;
    if (!el) return;
    focusNext.current = null;
    el.focus();
  });

  if (!leg.can_set_flight && !cancelled) return null;

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (busyRef.current) return;
    const no = flightNo.trim();
    const moved = cancelled && at !== isoToLocalInput(leg.pickup_at);
    setError(null);
    setFieldError(null);
    if (no ? !FLIGHT_RE.test(no) : !moved) {
      setFieldError(no || !cancelled ? tb("flightInvalid") : t("rescheduleNothing"));
      focusNext.current = "input";
      return;
    }
    busyRef.current = true;
    setBusy(true);
    const base = `me/bookings/${props.code}/legs/${leg.id}`;
    try {
      const b = moved
        ? await api<Booking>(`${base}/reschedule`, { body: { pickup_at: localInputToIso(at), flight_no: no || null } })
        : await api<Booking>(`${base}/flight`, { method: "PUT", body: { flight_no: no } });
      setOpen(false);
      setFlightNo("");
      props.onDone(b, t(moved ? "rescheduled" : "flightSaved"));
    } catch (err) {
      if (isUnauthorized(err)) sessionExpired();
      else setError(errorText(err));
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  if (!cancelled && !open) {
    return (
      <div className="flight-panel">
        {!leg.flight && leg.pickup_region.type === "havalimani" && <p className="hint">{t("flightWarn")}</p>}
        <button
          ref={openRef}
          className="btn outline small"
          type="button"
          onClick={() => {
            setFlightNo(leg.flight?.flight_no ?? "");
            focusNext.current = "input";
            setOpen(true);
          }}
        >
          {leg.flight ? t("flightEdit") : t("flightAdd")}
        </button>
      </div>
    );
  }

  return (
    <form className="flight-panel flight-form stack" onSubmit={(e) => void save(e)} noValidate aria-labelledby={`${id}-title`}>
      <h3 id={`${id}-title`}>{cancelled ? t("rescheduleTitle") : leg.flight ? t("flightEdit") : t("flightAdd")}</h3>
      {cancelled && <p className="muted">{t("rescheduleText")}</p>}
      {cancelled && (
        <div className="field">
          <label htmlFor={`${id}-at`}>{t("rescheduleAt")}</label>
          <input id={`${id}-at`} type="datetime-local" value={at} min={inputFromNow(MIN_LEAD_HOURS)}
            onChange={(e) => setAt(e.target.value || isoToLocalInput(leg.pickup_at))} />
        </div>
      )}
      <div className="field">
        <label htmlFor={`${id}-no`}>{cancelled ? t("rescheduleFlight") : t("flightLabel")}</label>
        <input ref={inputRef} id={`${id}-no`} maxLength={10} placeholder="TK1234" autoCapitalize="characters" autoComplete="off"
          value={flightNo} aria-invalid={fieldError ? true : undefined}
          aria-describedby={fieldError ? `${id}-error` : undefined}
          onChange={(e) => {
            setFlightNo(e.target.value.toUpperCase());
            setFieldError(null);
          }} />
        {fieldError && <span className="field-error" id={`${id}-error`}>{fieldError}</span>}
      </div>
      {error && <p className="alert error" role="alert">{error}</p>}
      <div className="cancel-actions">
        <button className="btn primary small" type="submit" aria-disabled={busy || undefined}>
          {busy ? t("flightSaving") : t("flightSave")}
        </button>
        {!cancelled && (
          <button className="btn outline small" type="button" onClick={() => {
            setOpen(false);
            setError(null);
            setFieldError(null);
            focusNext.current = "open";
          }}>
            {t("keep")}
          </button>
        )}
      </div>
    </form>
  );
}
