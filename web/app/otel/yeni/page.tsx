"use client";

import Image from "next/image";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { FLIGHT_RE } from "@/components/FlightPanel";
import Icon from "@/components/Icon";
import PassengerIdentityFields, { usePassengerIdentities } from "@/components/PassengerIdentityFields";
import TripForm from "@/components/TripForm";
import PartnerFrame, { usePartner } from "@/components/partner/PartnerFrame";
import Prices from "@/components/partner/Prices";
import { INTL_TAG, LOCALES, LOCALE_NAMES } from "@/i18n/locales";
import { localInputToIso } from "@/lib/format";
import {
  ApiError, CREATE_TIMEOUT_MS, QUOTE_ERROR, errorText, isAbort, mainSite, papi, when, type PartnerBooking, type PartnerQuote,
} from "@/lib/partner";
import { emptyTrip, toPlace, type Trip } from "@/lib/trip";

const PHOTO: Record<string, string> = {
  minivan: "/images/fleet-minivan.webp", vip_van: "/images/fleet-vip_van.webp",
  minibus: "/images/fleet-minibus.webp", vip_minibus: "/images/fleet-vip_minibus.webp",
};

/** Misafirin diline göre ilk seçilen uyruk; formda değiştirilebilir. */
const COUNTRY: Record<string, string> = {
  tr: "TR", en: "GB", de: "DE", es: "ES", ru: "RU", fr: "FR", ar: "SA", zh: "CN", ja: "JP", it: "IT", pt: "PT", ko: "KR",
};

type Guest = { name: string; phone: string; locale: string; flight: string; flightReturn: string; seats: number; note: string; informed: boolean };
const EMPTY: Guest = { name: "", phone: "", locale: "en", flight: "", flightReturn: "", seats: 0, note: "", informed: false };

function tripBody(trip: Trip) {
  return {
    pickup: toPlace(trip.from!), dropoff: toPlace(trip.to!), pickup_at: localInputToIso(trip.at),
    return_pickup_at: trip.roundTrip ? localInputToIso(trip.returnAt) : null,
    passenger_count: trip.pax, luggage_count: trip.lug,
  };
}

function NewTransfer() {
  const { guestView } = usePartner();
  const router = useRouter();
  const [initial, setInitial] = useState<Trip | null>(null);
  const [trip, setTrip] = useState<Trip | null>(null);
  const [quotes, setQuotes] = useState<PartnerQuote[] | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [guest, setGuest] = useState<Guest>(EMPTY);
  const [fieldErrors, setFieldErrors] = useState<Partial<Record<"name" | "phone" | "flight" | "flightReturn" | "informed", string>>>({});
  const [busy, setBusy] = useState(false);
  const results = useRef<HTMLHeadingElement>(null);
  const details = useRef<HTMLHeadingElement>(null);
  const pax = usePassengerIdentities("ot-p", trip?.pax ?? 1, COUNTRY[guest.locale] ?? "GB", guest.name);
  // Saat istemcide hesaplanır (sunucu çiziminde farklı olmasın).
  useEffect(() => setInitial(emptyTrip()), []);

  const set = <K extends keyof Guest>(k: K, v: Guest[K]) => {
    setGuest((g) => ({ ...g, [k]: v }));
    setFieldErrors((e) => ({ ...e, [k]: undefined }));
  };

  async function search(t: Trip) {
    setTrip(t);
    setLoading(true);
    setError(null);
    setChosen(null);
    setQuotes(null);
    try {
      setQuotes(await papi<PartnerQuote[]>("partner/quotes", { body: tripBody(t) }));
      window.setTimeout(() => results.current?.focus(), 0);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setLoading(false);
    }
  }

  function choose(code: string) {
    setChosen(code);
    window.setTimeout(() => {
      details.current?.focus({ preventScroll: true });
      details.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 0);
  }

  const quote = quotes?.find((q) => q.vehicle_type_code === chosen) ?? null;

  function validate(): boolean {
    const errs: typeof fieldErrors = {};
    if (guest.name.trim().length < 2) errs.name = "Misafirin adını ve soyadını yazın.";
    if (!/^(\+|00)[\d\s().-]{8,20}$/.test(guest.phone.trim())) errs.phone = "Numarayı ülke koduyla yazın (ör. +49 170 1234567).";
    if (guest.flight.trim() && !FLIGHT_RE.test(guest.flight.trim())) errs.flight = "Uçuş numarası TK1234 biçiminde olmalı.";
    if (trip?.roundTrip && guest.flightReturn.trim() && !FLIGHT_RE.test(guest.flightReturn.trim())) errs.flightReturn = "Uçuş numarası TK1234 biçiminde olmalı.";
    if (!guest.informed) errs.informed = "Metni misafire ilettiğinizi onaylayın.";
    setFieldErrors(errs);
    const paxError = pax.validate();
    const first = (["name", "phone", "flight", "flightReturn"] as const).find((k) => errs[k]);
    const target = first ? `ot-${first}` : paxError ?? (errs.informed ? "ot-informed" : null);
    if (target) document.getElementById(target)?.focus();
    return !target;
  }

  async function book(e: React.FormEvent) {
    e.preventDefault();
    if (!trip || !quote || busy || !validate()) return;
    setBusy(true);
    setError(null);
    try {
      const b = await papi<PartnerBooking>("partner/bookings", {
        timeoutMs: CREATE_TIMEOUT_MS,
        body: {
          ...tripBody(trip), vehicle_type_code: quote.vehicle_type_code, expected_total: quote.cost,
          guest_name: guest.name.trim(), guest_phone: guest.phone.trim(), locale: guest.locale, passengers: pax.body(),
          note: guest.note.trim() || null, child_seat_count: Math.min(guest.seats, trip.pax), guest_informed: guest.informed,
          flights: [{ leg_order: 1, flight_no: guest.flight.trim() }, { leg_order: 2, flight_no: trip.roundTrip ? guest.flightReturn.trim() : "" }]
            .filter((f) => f.flight_no),
        },
      });
      router.push(`/rezervasyon?kod=${b.booking_code}`);
    } catch (err) {
      const paxField = pax.applyApiError(err);
      if (paxField) window.setTimeout(() => document.getElementById(paxField)?.focus(), 0);
      else if (isAbort(err)) setError("Yanıt gecikti; rezervasyon oluşmuş olabilir. Yeniden denemeden önce Rezervasyonlar sayfasına bakın.");
      else {
        const text = errorText(err);
        // Fiyat değiştiyse güncel fiyatlar getirilir; girilen misafir bilgileri kalır.
        if (err instanceof ApiError && err.code === "price_changed") await search(trip);
        setError(text);
      }
    } finally {
      setBusy(false);
    }
  }

  const described = (id: string, err?: string) => ({ "aria-invalid": err ? true : undefined, "aria-describedby": err ? `${id}-error` : undefined });
  const fieldError = (id: string, err?: string) => err && <span className="field-error" id={`${id}-error`}>{err}</span>;

  return (
    <div className="stack dp-stack">
      <section className="card">{initial && <TripForm regions={[]} initial={initial} onSubmit={(t) => void search(t)} compact />}</section>
      {error && <p className="alert error" role="alert">{error}</p>}
      {loading && <p className="muted" role="status">Fiyatlar hesaplanıyor…</p>}

      {quotes && trip && (
        <section aria-labelledby="ot-cars" className={quote ? "dp-noprint" : undefined}>
          <h2 id="ot-cars" ref={results} tabIndex={-1}>Araç seçin</h2>
          <div className="vehicle-list">
            {quotes.map((q) => (
              <button key={q.vehicle_type_code} type="button" className={`vehicle-card${chosen === q.vehicle_type_code ? " selected" : ""}`}
                disabled={!!q.error} aria-pressed={chosen === q.vehicle_type_code} onClick={() => choose(q.vehicle_type_code)}>
                <span className="vehicle-media">
                  {PHOTO[q.vehicle_type_code] ? <Image src={PHOTO[q.vehicle_type_code]} alt="" width={300} height={188} quality={90} sizes="150px" /> : <Icon name="van" size={40} />}
                </span>
                <span className="vehicle-info">
                  <strong>{q.vehicle_name}</strong>
                  <span className="hint">{q.error ? QUOTE_ERROR[q.error] ?? "Bu araç uygun değil." : `En çok ${q.capacity} yolcu`}</span>
                </span>
                {q.cost && q.sale_price && q.earning && (
                  <span className="vehicle-price"><Prices cost={q.cost} sale={q.sale_price} earning={q.earning} currency={q.currency} guestView={guestView} /></span>
                )}
              </button>
            ))}
          </div>
        </section>
      )}

      {quote && trip && (
        <form className="card stack" onSubmit={book} aria-labelledby="ot-guest" noValidate>
          <h2 id="ot-guest" ref={details} tabIndex={-1}>Misafir bilgileri</h2>
          <div className="dp-form-grid">
            <div className="field">
              <label htmlFor="ot-name">Ad soyad</label>
              <input id="ot-name" maxLength={120} autoComplete="off" value={guest.name} {...described("ot-name", fieldErrors.name)} onChange={(e) => set("name", e.target.value)} />
              {fieldError("ot-name", fieldErrors.name)}
            </div>
            <div className="field">
              <label htmlFor="ot-phone">Cep telefonu</label>
              <input id="ot-phone" type="tel" maxLength={20} autoComplete="off" placeholder="+49 170 1234567" value={guest.phone} {...described("ot-phone", fieldErrors.phone)} onChange={(e) => set("phone", e.target.value)} />
              {fieldError("ot-phone", fieldErrors.phone)}
              <span className="hint">Şoför bilgisi ve takip bağlantısı bu numaraya gider.</span>
            </div>
            <div className="field">
              <label htmlFor="ot-lang">Misafirin dili</label>
              <select id="ot-lang" value={guest.locale} onChange={(e) => set("locale", e.target.value)}>
                {LOCALES.map((l) => <option key={l} value={l}>{languageTr(l)}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="ot-flight">Uçuş numarası (isteğe bağlı)</label>
              <input id="ot-flight" maxLength={10} placeholder="TK1234" value={guest.flight} {...described("ot-flight", fieldErrors.flight)} onChange={(e) => set("flight", e.target.value.toUpperCase())} />
              {fieldError("ot-flight", fieldErrors.flight)}
            </div>
            {trip.roundTrip && (
              <div className="field">
                <label htmlFor="ot-flightReturn">Dönüş uçuş numarası (isteğe bağlı)</label>
                <input id="ot-flightReturn" maxLength={10} placeholder="TK1234" value={guest.flightReturn} {...described("ot-flightReturn", fieldErrors.flightReturn)} onChange={(e) => set("flightReturn", e.target.value.toUpperCase())} />
                {fieldError("ot-flightReturn", fieldErrors.flightReturn)}
              </div>
            )}
            <div className="field">
              <label htmlFor="ot-seats">Çocuk koltuğu</label>
              <select id="ot-seats" value={guest.seats} onChange={(e) => set("seats", Number(e.target.value))}>
                {[0, 1, 2, 3, 4].filter((n) => n <= trip.pax).map((n) => <option key={n} value={n}>{n === 0 ? "Gerekmiyor" : `${n} adet`}</option>)}
              </select>
            </div>
          </div>
          <div className="field">
            <label htmlFor="ot-note">Şoföre not (isteğe bağlı)</label>
            <textarea id="ot-note" rows={2} maxLength={500} value={guest.note} onChange={(e) => set("note", e.target.value)} />
          </div>
          <PassengerIdentityFields prefix="ot-p" rows={pax.rows} errors={pax.errors} listError={pax.listError} onChange={pax.onChange} />
          <label className="dp-consent">
            <input id="ot-informed" type="checkbox" checked={guest.informed} aria-invalid={fieldErrors.informed ? true : undefined} aria-describedby={fieldErrors.informed ? "ot-informed-error" : undefined} onChange={(e) => set("informed", e.target.checked)} />
            <span>
              Misafire bilgilerinin transfer için Getaway Transfers&apos;e iletildiğini söyledim ve{" "}
              <a href={mainSite(`/${guest.locale}/legal/privacy`)} target="_blank" rel="noopener noreferrer">aydınlatma metnini</a> gösterdim.
            </span>
          </label>
          {fieldError("ot-informed", fieldErrors.informed)}
          <div className="ot-total">
            <div>
              <strong>{trip.from?.label} → {trip.to?.label}</strong>
              <span className="muted">{when(localInputToIso(trip.at))}{trip.roundTrip ? `, dönüş ${when(localInputToIso(trip.returnAt))}` : ""} · {quote.vehicle_name} · {trip.pax} yolcu</span>
            </div>
            <Prices cost={quote.cost!} sale={quote.sale_price!} earning={quote.earning!} currency={quote.currency} guestView={guestView} />
            <button className="btn" type="submit" disabled={busy}>{busy ? "Kaydediliyor…" : "Ödemeye geç"}</button>
          </div>
        </form>
      )}
    </div>
  );
}

/** Dil adı Türkçe ve kendi dilinde: "Almanca (Deutsch)". */
function languageTr(l: (typeof LOCALES)[number]): string {
  const name = new Intl.DisplayNames(["tr"], { type: "language" }).of(INTL_TAG[l].split("-")[0]) ?? l;
  return l === "tr" ? name : `${name} (${LOCALE_NAMES[l]})`;
}

export default function Page() {
  return (
    <PartnerFrame title="Yeni transfer" intro="Güzergâhı ve saati yazın; araçları ve fiyatları görün.">
      <NewTransfer />
    </PartnerFrame>
  );
}
