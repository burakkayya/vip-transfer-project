"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import CustomerForm, { type StaffCustomer } from "@/components/CustomerForm";
import PlaceInput, { placeBody, type PlaceValue, type Region } from "@/components/PlaceInput";
import { useCan, useMe } from "@/components/Shell";
import { ErrorBox, Field, Msg, PageHead, Select, useAction, useData } from "@/components/ui";
import { ApiError, api, errorMessage, withQuery } from "@/lib/api";
import { dt, localToIso, money } from "@/lib/format";
import { BOOKING_CHANNEL, DAILY_PACKAGE, LOCALE, MANUAL_PAYMENT_METHOD, SERVICE_TYPE } from "@/lib/labels";
import {
  NAME_MAX, derivePassengers, firstPassengerError, nationalityOptions, passengerApiError, patchPassenger, toPassengersIn,
  validatePassengers, type PassengerErrorKey, type PassengerErrors, type PassengerField, type PassengerRow,
} from "@/lib/passengers";

interface Catalog {
  regions: Region[];
  vehicle_types: { code: string; name: string; capacity: number; luggage_capacity: number }[];
  default_payment_hours: number;
  max_payment_hours: number;
  override_min_percent: number;
  override_max_percent: number;
}

interface QuoteRow {
  vehicle_type_code: string;
  error?: string;
  message?: string;
  quote?: {
    total: string;
    price: string;
    currency: string;
    legs?: { distance_km: string; duration_minutes: number }[];
    // K-79 günlük kiralama teklifi
    day_price?: string;
    days?: number;
    hours_per_day?: number;
    km_per_day?: number;
  };
}

const DAY_COUNTS: Record<string, string> = Object.fromEntries(
  Array.from({ length: 14 }, (_, i) => [String(i + 1), `${i + 1} gün`]),
);

interface Created {
  booking: { id: string; booking_code: string; status: string; total_amount: string; currency: string };
  manual: { pay_url: string; share_text: string; payment_due_at: string | null; cash_by_driver?: boolean };
}

/** K-94 yolcu kimliği hata metinleri. */
const PAX_ERROR: Record<PassengerErrorKey, string> = {
  firstRequired: "Adı yazın.",
  lastRequired: "Soyadı yazın.",
  genderRequired: "Cinsiyeti seçin.",
  idRequired: "Kimlik numarasını yazın.",
  invalidTc: "T.C. kimlik numarası geçersiz (11 hane, algoritmaya uymuyor).",
  invalidPassport: "Pasaport numarası 5-20 harf ve rakamdan oluşmalı.",
};
const PAX_PATCH_FIELD: Partial<Record<keyof PassengerRow, PassengerField>> = {
  firstName: "first", lastName: "last", gender: "gender", idNumber: "id", nationality: "id",
};
const paxId = (i: number, f: PassengerField | "nat") => `pax-${i + 1}-${f}`;

const PAYMENT_HOURS: Record<string, string> = { "2": "2 saat", "6": "6 saat", "12": "12 saat", "24": "24 saat", "48": "48 saat", "72": "72 saat" };

/** K-54: WhatsApp, telefon vb. kanaldan gelen müşteri için manuel rezervasyon. */
export default function NewBookingPage() {
  const can = useCan();
  const isAdmin = useMe().roles.includes("admin");
  const catalog = useData<Catalog>("admin/booking-catalog");

  // 1. Müşteri
  const [phone, setPhone] = useState("");
  const [customer, setCustomer] = useState<StaffCustomer | null>(null);
  const [lookup, setLookup] = useState<"idle" | "missing">("idle");
  const [lookupError, setLookupError] = useState<string | null>(null);

  // 2. Yolculuk (K-79: hizmet türü transfer ya da günlük kiralama)
  const [service, setService] = useState("transfer");
  const [days, setDays] = useState("1");
  const [pkg, setPkg] = useState("tam");
  // K-91: mevzuat gereği anlık çağırma yoktur; tüm rezervasyonlar planlıdır ve en az 2 saat önceden yapılır (yasal alt sınır).
  const type = "planli";
  const [pickup, setPickup] = useState<PlaceValue | null>(null);
  const [dropoff, setDropoff] = useState<PlaceValue | null>(null);
  const [pickupAt, setPickupAt] = useState("");
  const [returnAt, setReturnAt] = useState("");
  const [pax, setPax] = useState("2");
  const [luggage, setLuggage] = useState("2");
  const [flight, setFlight] = useState("");

  // 3. Fiyat
  const [quotes, setQuotes] = useState<QuoteRow[] | null>(null);
  const [quotedKey, setQuotedKey] = useState("");
  const [vehicle, setVehicle] = useState("");
  const [override, setOverride] = useState(false);
  const [overrideTotal, setOverrideTotal] = useState("");
  const [overrideReason, setOverrideReason] = useState("");

  // 4. Yolcu, kanal, ödeme, onay
  const [passenger, setPassenger] = useState("");
  const [note, setNote] = useState("");
  const [locale, setLocale] = useState("tr");
  const [channel, setChannel] = useState("whatsapp");
  const [payMode, setPayMode] = useState<"link" | "paid" | "cash">("link");
  const [hours, setHours] = useState("24");
  const [sms, setSms] = useState(true);
  const [method, setMethod] = useState("havale");
  const [reference, setReference] = useState("");
  const [consent, setConsent] = useState(false);
  // K-94: yolcu sayısı kadar yolcu kimliği (U-ETDS). Uyruk varsayılanı müşterinin ülkesi, ilk satır yolcu adından.
  const [paxStored, setPaxStored] = useState<PassengerRow[]>([]);
  const [paxErrors, setPaxErrors] = useState<PassengerErrors>({});
  const nationalities = useMemo(() => nationalityOptions("tr"), []);

  const quoteAction = useAction();
  const submitAction = useAction();
  const [created, setCreated] = useState<Created | null>(null);
  const [copied, setCopied] = useState<string | null>(null);

  const daily = service === "gunluk";
  // K-91: alış zamanı en erken şimdi + en az ön süre (sunucudan; yasal alt sınır 2 saat). Saat Türkiye saatiyle (UTC+3).
  const rules = useData<{ min_lead_hours: number }>("booking-rules");
  const minLead = rules.data?.min_lead_hours ?? 2;
  const [clock, setClock] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setClock(Date.now()), 30_000);
    return () => clearInterval(id);
  }, []);
  const minAt = new Date(Math.ceil((clock + (minLead + 3) * 3600_000) / 900_000) * 900_000).toISOString().slice(0, 16);
  const tooEarly = !daily && Boolean(pickupAt) && pickupAt < minAt;
  const earliestLabel = minAt.replace("T", " ");
  const trip = useMemo(() => {
    if (daily) {
      if (!pickup || !pickupAt) return null;
      return {
        pickup: placeBody(pickup),
        days: Number(days),
        package: pkg,
        passenger_count: Number(pax) || 1,
        luggage_count: Number(luggage) || 0,
        country_code: customer?.country_code ?? null,
      };
    }
    if (!pickup || !dropoff || !pickupAt) return null;
    return {
      pickup: placeBody(pickup),
      dropoff: placeBody(dropoff),
      return_pickup_at: returnAt ? localToIso(returnAt) : null,
      passenger_count: Number(pax) || 1,
      luggage_count: Number(luggage) || 0,
      country_code: customer?.country_code ?? null,
    };
  }, [daily, days, pkg, pickup, dropoff, pickupAt, returnAt, pax, luggage, customer]);
  const paxCount = Math.max(1, Number(pax) || 1);
  const paxCountry = customer?.country_code ?? "TR";
  const paxRows = derivePassengers(paxStored, paxCount, paxCountry, passenger);
  const tripKey = JSON.stringify([trip, pickupAt]);
  const stale = quotes !== null && quotedKey !== tripKey;
  const selected = quotes?.find((q) => q.vehicle_type_code === vehicle && q.quote)?.quote ?? null;
  const total = override && overrideTotal ? overrideTotal : selected?.total ?? "";

  function chooseCustomer(c: StaffCustomer) {
    setCustomer(c);
    setLookup("idle");
    // Telefonla bulunan müşterinin adı maskeli gelir (ekran 14); yolcu adı yalnızca yeni eklenen müşteride doldurulur.
    const name = c.full_name && !c.full_name.endsWith("***") ? c.full_name : "";
    setPassenger((p) => p || name);
    setLocale(c.locale in LOCALE ? c.locale : "en");
    setQuotes(null);
  }

  async function findCustomer(p = phone) {
    setLookupError(null);
    try {
      chooseCustomer(await api<StaffCustomer>(withQuery("admin/customers/lookup", { phone: p.trim() })));
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) setLookup("missing");
      else setLookupError(errorMessage(e));
    }
  }

  function pickupIso(): string | null {
    return localToIso(pickupAt);
  }

  async function calculate() {
    if (!trip) return;
    const ok = await quoteAction.run(async () => {
      const rows = daily
        ? await api<QuoteRow[]>("admin/daily-quotes", { body: { ...trip, start_at: pickupIso() } })
        : await api<QuoteRow[]>("admin/quotes", { body: { ...trip, pickup_at: pickupIso() } });
      setQuotes(rows);
      setQuotedKey(tripKey);
      if (!rows.some((r) => r.vehicle_type_code === vehicle && r.quote)) setVehicle(rows.find((r) => r.quote)?.vehicle_type_code ?? "");
    });
    if (!ok) setQuotes(null);
  }

  function changePassenger(index: number, patch: Partial<PassengerRow>) {
    setPaxStored((prev) => patchPassenger(derivePassengers(prev, paxCount, paxCountry, passenger), prev, index, patch));
    const fields = Object.keys(patch).map((k) => PAX_PATCH_FIELD[k as keyof PassengerRow]).filter(Boolean) as PassengerField[];
    setPaxErrors((prev) => {
      if (!fields.some((f) => prev[index]?.[f])) return prev;
      const row = { ...prev[index] };
      for (const f of fields) delete row[f];
      return { ...prev, [index]: row };
    });
  }

  async function submit() {
    if (!trip || !customer || !selected) return;
    // K-94: yolcu kimlikleri gönderilmeden denetlenir; ilk hatalı alana odaklanılır.
    const found = validatePassengers(paxRows);
    setPaxErrors(Object.fromEntries(Object.entries(found).map(([i, e]) => [
      i, Object.fromEntries(Object.entries(e).map(([f, key]) => [f, PAX_ERROR[key]])),
    ])));
    const firstBad = firstPassengerError(found);
    if (firstBad) {
      document.getElementById(paxId(firstBad.index, firstBad.field))?.focus();
      return;
    }
    const passengers = toPassengersIn(paxRows);
    let result: Created | null = null;
    const ok = await submitAction.run(async () => {
      try {
        const common = {
          customer_id: customer.id,
          vehicle_type_code: vehicle,
          expected_total: selected.total,
          override_total: override && overrideTotal ? overrideTotal : null,
          override_reason: override ? overrideReason.trim() : null,
          passenger_name: passenger.trim(),
          note: note.trim() || null,
          locale,
          channel,
          consent_confirmed: consent,
          payment_hours: Number(hours),
          send_sms: sms,
          payment: payMode === "paid" ? { method, amount: total, reference: reference.trim() } : null,
          passengers,
        };
        if (daily) {
          result = await api<Created>("admin/daily-bookings", { body: { ...trip, ...common, start_at: pickupIso() } });
          return;
        }
        result = await api<Created>("admin/bookings", {
          body: {
            ...trip,
            pickup_at: pickupIso(),
            customer_id: customer.id,
            vehicle_type_code: vehicle,
            booking_type: type,
            expected_total: selected.total,
            override_total: override && overrideTotal ? overrideTotal : null,
            override_reason: override ? overrideReason.trim() : null,
            passenger_name: passenger.trim(),
            note: note.trim() || null,
            flights: flight.trim() ? [{ leg_order: 1, flight_no: flight.trim() }] : [],
            locale,
            channel,
            consent_confirmed: consent,
            payment_hours: Number(hours),
            send_sms: sms,
            payment: payMode === "paid" ? { method, amount: total, reference: reference.trim() } : null,
            cash_by_driver: payMode === "cash",
            passengers,
          },
        });
      } catch (e) {
        if (e instanceof ApiError && e.code === "price_changed") {
          setQuotes(null);
          throw new ApiError(e.status, e.code, "Fiyat bu arada değişti. Fiyatları yeniden hesaplayın.");
        }
        const pe = passengerApiError(e);
        if (pe && e instanceof ApiError) {
          // K-94: yolcu kimliği hatası ilgili satırın alanında da gösterilir.
          if (pe.index === null) throw new ApiError(e.status, e.code, "Her yolcu için kimlik bilgilerini girin.");
          const index = Math.min(Math.max(pe.index, 0), paxRows.length - 1);
          setPaxErrors({ [index]: { id: PAX_ERROR[pe.key] } });
          window.setTimeout(() => document.getElementById(paxId(index, "id"))?.focus(), 50);
          throw new ApiError(e.status, e.code, `${index + 1}. yolcu: ${PAX_ERROR[pe.key]}`);
        }
        throw e;
      }
    });
    if (ok && result) setCreated(result);
  }

  async function copy(text: string, what: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(what);
    } catch {
      setCopied(null);
    }
  }

  if (!can("operasyon")) return <p className="alert error">Manuel rezervasyon için operasyon yetkisi gerekir.</p>;
  if (!catalog.data) return <ErrorBox error={catalog.error} />;

  if (created) {
    const c = created;
    return (
      <div className="stack">
        <PageHead title={`Rezervasyon oluşturuldu: ${c.booking.booking_code}`}>
          <Link href={`/bookings/${c.booking.id}`} className="btn">Detaya git</Link>
          <button className="btn secondary" type="button" onClick={() => window.location.assign("/bookings/new")}>
            Yeni rezervasyon
          </button>
        </PageHead>
        <div className="card stack">
          <p>
            Tutar <strong>{money(c.booking.total_amount, c.booking.currency)}</strong>.{" "}
            {c.booking.status === "odeme_bekliyor"
              ? <>Ödeme bekleniyor; son ödeme {dt(c.manual.payment_due_at)}. Süre dolarsa rezervasyon kendiliğinden iptal olur.</>
              : c.manual.cash_by_driver
                ? <>Rezervasyon onaylandı; yolcu sürücüye nakit ödeyecek. Müşteriye onay SMS&apos;i gönderildi.</>
                : <>Ödeme kaydedildi, rezervasyon onaylandı. Müşteriye onay SMS&apos;i gönderildi.</>}
          </p>
          {c.booking.status === "odeme_bekliyor" && (
            <Field label="Ödeme bağlantısı" hint="Müşteri açınca telefonuna gelen SMS koduyla girer ve kartla öder">
              <div className="row">
                <input readOnly value={c.manual.pay_url} className="mono" style={{ flex: 1 }} />
                <button className="btn secondary" type="button" onClick={() => void copy(c.manual.pay_url, "link")}>Kopyala</button>
              </div>
            </Field>
          )}
          <Field label="WhatsApp'a yapıştırılacak metin">
            <textarea readOnly rows={8} value={c.manual.share_text} />
          </Field>
          <div className="row">
            <button className="btn" type="button" onClick={() => void copy(c.manual.share_text, "metin")}>Metni kopyala</button>
            {copied && <span className="muted" role="status">Kopyalandı ({copied}).</span>}
          </div>
        </div>
      </div>
    );
  }

  const canQuote = Boolean(customer && trip && pickupAt && !tooEarly);
  // BIZ-04 (K-81): fiyat sistem fiyatının belirli yüzdesi içinde değişir (admin hariç); fiyatı değiştiren
  // personel aynı rezervasyonda "ödeme alındı" kaydı giremez, tahsilatı başka bir personel kaydeder.
  const limits = selected ? {
    min: (Number(selected.total) * catalog.data.override_min_percent / 100).toFixed(2),
    max: (Number(selected.total) * catalog.data.override_max_percent / 100).toFixed(2),
  } : null;
  const overrideActive = override && Boolean(overrideTotal) && overrideTotal !== selected?.total;
  const overrideOutOfRange = Boolean(overrideActive && limits && !isAdmin &&
    (Number(overrideTotal) < Number(limits.min) || Number(overrideTotal) > Number(limits.max)));
  const paidBlocked = overrideActive && payMode === "paid" && !isAdmin;
  // Sürücüye nakit yalnızca tek yön transferde (gidiş-dönüşte iki bacak farklı sürücüye gidebilir).
  const cashAllowed = !daily && !returnAt;
  const canSubmit = Boolean(
    !tooEarly && customer && selected && !stale && passenger.trim().length >= 2 && consent &&
    (!override || (overrideTotal && overrideReason.trim().length >= 3)) && !overrideOutOfRange && !paidBlocked &&
    (payMode !== "paid" || reference.trim()) && (payMode !== "cash" || cashAllowed),
  );

  return (
    <div className="stack">
      <PageHead title="Yeni rezervasyon (admin girişi)">
        <Link href="/bookings" className="btn secondary small">Listeye dön</Link>
      </PageHead>
      <p className="muted">
        WhatsApp, telefon veya e-postayla ulaşan ve uygulamayı kullanmayan müşteri için. Fiyat sitedeki kurallarla hesaplanır.
      </p>

      <section className="card stack" aria-labelledby="s-customer">
        <h2 id="s-customer">1. Müşteri</h2>
        {customer ? (
          <div className="row spread">
            <div>
              <strong>{customer.full_name ?? "—"}</strong> <span className="mono">{customer.phone}</span>
              <div className="hint">
                {customer.country_code ?? "Ülke yok"} · {customer.currency} · {LOCALE[customer.locale] ?? customer.locale}
                {" · "}{customer.verified ? "Telefon doğrulanmış" : "Henüz SMS koduyla giriş yapmadı"}
              </div>
            </div>
            <button className="btn secondary small" type="button" onClick={() => { setCustomer(null); setQuotes(null); }}>
              Değiştir
            </button>
          </div>
        ) : (
          <>
            <form className="row end" onSubmit={(e) => { e.preventDefault(); void findCustomer(); }}>
              <Field label="Telefon (tam numara)" hint="Uluslararası biçimde: +4915112345678">
                <input value={phone} inputMode="tel" placeholder="+90..." onChange={(e) => { setPhone(e.target.value); setLookup("idle"); }} />
              </Field>
              <button className="btn" type="submit" disabled={phone.trim().length < 6}>Müşteriyi bul</button>
            </form>
            <ErrorBox error={lookupError} />
            {lookup === "missing" && (
              <div className="stack">
                <p className="alert info">Bu numarayla müşteri yok. Bilgileri girip ekleyin.</p>
                <CustomerForm initialPhone={phone} onCreated={chooseCustomer}
                  onExisting={(p) => { setPhone(p); void findCustomer(p); }} submitLabel="Müşteriyi ekle ve seç" />
              </div>
            )}
          </>
        )}
      </section>

      <section className="card stack" aria-labelledby="s-trip">
        <h2 id="s-trip">2. Yolculuk</h2>
        <div className="row end">
          <Field label="Hizmet" hint={daily ? "Her gün ayrı iş; araç ve sürücü gün boyu müşteriyle" : undefined}>
            <Select value={service} onChange={(v) => { setService(v); setQuotes(null); setVehicle(""); setOverride(false); }} options={SERVICE_TYPE} />
          </Field>
        </div>
        {daily ? (
          <>
            <div className="row end">
              <Field label="İlk gün başlangıcı (Türkiye saati)" hint={`Müşteri sitesinde en az 24 saat önce; admin girişinde en az ${minLead} saat`}>
                <input type="datetime-local" value={pickupAt} onChange={(e) => setPickupAt(e.target.value)} />
              </Field>
              <Field label="Gün sayısı">
                <Select value={days} onChange={setDays} options={DAY_COUNTS} />
              </Field>
              <Field label="Paket">
                <Select value={pkg} onChange={setPkg} options={DAILY_PACKAGE} />
              </Field>
              <Field label="Yolcu">
                <input type="number" min={1} max={50} value={pax} onChange={(e) => setPax(e.target.value)} />
              </Field>
              <Field label="Bagaj">
                <input type="number" min={0} max={50} value={luggage} onChange={(e) => setLuggage(e.target.value)} />
              </Field>
            </div>
            <PlaceInput label="Başlangıç noktası (otel)" regions={catalog.data.regions} value={pickup} onChange={setPickup} />
          </>
        ) : (
          <>
        <div className="row end">
          <Field label="Alış zamanı (Türkiye saati)" hint={`Anlık çağırma yok: en az ${minLead} saat sonrası`} error={tooEarly ? `En erken ${earliestLabel} olabilir` : undefined} errorId="pickup-at-error">
            <input type="datetime-local" value={pickupAt} min={minAt} aria-invalid={tooEarly || undefined}
              aria-describedby={tooEarly ? "pickup-at-error" : undefined} onChange={(e) => setPickupAt(e.target.value)} />
          </Field>
          <Field label="Dönüş (isteğe bağlı)" hint="Doluysa gidiş-dönüş, %5 indirim">
            <input type="datetime-local" value={returnAt} min={pickupAt || minAt} onChange={(e) => setReturnAt(e.target.value)} />
          </Field>
          <Field label="Yolcu">
            <input type="number" min={1} max={50} value={pax} onChange={(e) => setPax(e.target.value)} />
          </Field>
          <Field label="Bagaj">
            <input type="number" min={0} max={50} value={luggage} onChange={(e) => setLuggage(e.target.value)} />
          </Field>
          <Field label="Uçuş no (isteğe bağlı)">
            <input value={flight} maxLength={10} placeholder="TK2412" onChange={(e) => setFlight(e.target.value.toUpperCase())} />
          </Field>
        </div>
        <div className="grid cols-2">
          <PlaceInput label="Alış noktası" regions={catalog.data.regions} value={pickup} onChange={setPickup} />
          <PlaceInput label="Varış noktası" regions={catalog.data.regions} value={dropoff} onChange={setDropoff} />
        </div>
          </>
        )}
      </section>

      <section className="card stack" aria-labelledby="s-price">
        <h2 id="s-price">3. Araç ve fiyat</h2>
        <div className="row">
          <button className="btn" type="button" disabled={!canQuote || quoteAction.busy} onClick={() => void calculate()}>
            {quotes ? "Fiyatları yeniden hesapla" : "Fiyatları hesapla"}
          </button>
          {!customer && <span className="muted">Önce müşteriyi seçin (para birimi müşterinin ülkesinden).</span>}
          {stale && <span className="alert info" role="status">Yolculuk bilgisi değişti, fiyatları yeniden hesaplayın.</span>}
        </div>
        <Msg message={quoteAction.message} />
        {quotes && (
          <div className="stack" role="radiogroup" aria-label="Araç tipi">
            {quotes.map((q) => {
              const vt = catalog.data!.vehicle_types.find((v) => v.code === q.vehicle_type_code);
              return (
                <label key={q.vehicle_type_code} className={`check option${q.quote ? "" : " disabled"}`}>
                  <input type="radio" name="vehicle" disabled={!q.quote} checked={vehicle === q.vehicle_type_code}
                    onChange={() => setVehicle(q.vehicle_type_code)} />
                  <span style={{ flex: 1 }}>
                    <strong>{vt?.name ?? q.vehicle_type_code}</strong>{" "}
                    <span className="hint">{vt ? `${vt.capacity} yolcu, ${vt.luggage_capacity} bagaj` : ""}</span>
                  </span>
                  {q.quote
                    ? <strong>{money(q.quote.total, q.quote.currency)}</strong>
                    : <span className="muted">{q.error === "luggage_exceeded" ? "Bagaj sığmıyor"
                      : q.error === "daily_rate_unavailable" ? "Günlük fiyat tanımlı değil" : "Kapasite yetmiyor"}</span>}
                </label>
              );
            })}
            {selected?.day_price && (
              <p className="hint">
                {money(selected.day_price, selected.currency)} / gün · günde {selected.hours_per_day} saat, {selected.km_per_day} km
                {" · "}aşım bilgi amaçlı, tahsil edilmez
              </p>
            )}
            {selected?.legs && (
              <p className="hint">
                {selected.legs.map((l, i) => `${i ? "Dönüş" : "Gidiş"} ${Number(l.distance_km).toFixed(0)} km, ~${l.duration_minutes} dk`).join(" · ")}
              </p>
            )}
          </div>
        )}
        {selected && (
          <div className="stack">
            <label className="check">
              <input type="checkbox" checked={override} onChange={(e) => setOverride(e.target.checked)} />
              Fiyatı değiştir (indirim, özel anlaşma)
            </label>
            {override && (
              <div className="row end">
                <Field
                  label={`Yeni toplam (${selected.currency})`}
                  hint={overrideOutOfRange ? undefined : `Sistem fiyatı ${money(selected.total, selected.currency)}` + (limits && !isAdmin
                    ? `; izin verilen ${money(limits.min, selected.currency)} – ${money(limits.max, selected.currency)}` : "")}
                  error={overrideOutOfRange && limits
                    ? `İzin verilen aralık ${money(limits.min, selected.currency)} – ${money(limits.max, selected.currency)}; dışındaki fiyatı yalnızca admin girebilir.`
                    : undefined}
                  errorId="override-error"
                >
                  <input type="number" min={1} step="0.01" value={overrideTotal} aria-invalid={overrideOutOfRange || undefined}
                    aria-describedby={overrideOutOfRange ? "override-error" : undefined}
                    onChange={(e) => setOverrideTotal(e.target.value)} />
                </Field>
                <div style={{ flex: 1, minWidth: 260 }}>
                  <Field label="Gerekçe (zorunlu, denetim kaydına yazılır)">
                    <input value={overrideReason} maxLength={500} onChange={(e) => setOverrideReason(e.target.value)} />
                  </Field>
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      <section className="card stack" aria-labelledby="s-details">
        <h2 id="s-details">4. Yolcu ve kanal</h2>
        <div className="row end">
          <Field label="Yolcu adı (sürücüye gösterilir)">
            <input value={passenger} minLength={2} maxLength={120} onChange={(e) => setPassenger(e.target.value)} />
          </Field>
          <Field label="Talebin geldiği kanal">
            <Select value={channel} onChange={setChannel} options={BOOKING_CHANNEL} />
          </Field>
          <Field label="Dil" hint="SMS ve paylaşım metni">
            <Select value={locale} onChange={setLocale} options={LOCALE} />
          </Field>
        </div>
        <fieldset className="place stack" aria-describedby="pax-legal">
          <legend>Yolcu kimlikleri (U-ETDS, yolcu sayısı kadar)</legend>
          <p className="hint" id="pax-legal">
            Yasal zorunluluk: yolcu bilgileri sefer öncesi Ulaştırma Bakanlığı U-ETDS sistemine bildirilir ve yolculuktan sonra silinir.
          </p>
          {paxRows.map((r, i) => {
            const err = paxErrors[i] ?? {};
            const tr = r.nationality === "TR";
            const a11y = (f: PassengerField) => ({
              id: paxId(i, f),
              "aria-invalid": err[f] ? true : undefined,
              "aria-describedby": err[f] ? `${paxId(i, f)}-error` : undefined,
            });
            return (
              <fieldset className="place" key={i}>
                <legend>{i + 1}. yolcu</legend>
                <div className="row end">
                  <Field label="Ad" error={err.first} errorId={`${paxId(i, "first")}-error`}>
                    <input {...a11y("first")} value={r.firstName} maxLength={NAME_MAX} onChange={(e) => changePassenger(i, { firstName: e.target.value })} />
                  </Field>
                  <Field label="Soyad" error={err.last} errorId={`${paxId(i, "last")}-error`}>
                    <input {...a11y("last")} value={r.lastName} maxLength={NAME_MAX} onChange={(e) => changePassenger(i, { lastName: e.target.value })} />
                  </Field>
                  <Field label="Uyruk">
                    <select id={paxId(i, "nat")} value={r.nationality} onChange={(e) => changePassenger(i, { nationality: e.target.value })}>
                      {nationalities.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
                    </select>
                  </Field>
                  <Field label="Cinsiyet" error={err.gender} errorId={`${paxId(i, "gender")}-error`}>
                    <select {...a11y("gender")} value={r.gender} onChange={(e) => changePassenger(i, { gender: e.target.value as PassengerRow["gender"] })}>
                      <option value="">Seçin</option>
                      <option value="E">Erkek</option>
                      <option value="K">Kadın</option>
                    </select>
                  </Field>
                  <Field label={tr ? "T.C. kimlik no" : "Pasaport no"} error={err.id} errorId={`${paxId(i, "id")}-error`}>
                    <input {...a11y("id")} className="mono" value={r.idNumber} maxLength={tr ? 11 : 20} inputMode={tr ? "numeric" : "text"}
                      autoComplete="off" spellCheck={false}
                      onChange={(e) => changePassenger(i, { idNumber: e.target.value.replace(/\s+/g, "").toUpperCase() })} />
                  </Field>
                </div>
              </fieldset>
            );
          })}
        </fieldset>
        <Field label={daily ? "Gün planı (isteğe bağlı, sürücüye kabulden sonra gösterilir)" : "Not (isteğe bağlı, sürücüye gösterilir)"}>
          <textarea rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
      </section>

      <section className="card stack" aria-labelledby="s-pay">
        <h2 id="s-pay">5. Ödeme</h2>
        <div className="stack" role="radiogroup" aria-label="Ödeme şekli">
          <label className="check">
            <input type="radio" checked={payMode === "link"} onChange={() => setPayMode("link")} />
            Ödeme bağlantısı gönder (müşteri kartla öder)
          </label>
          <label className="check">
            <input type="radio" checked={payMode === "paid"} onChange={() => setPayMode("paid")} />
            Ödeme alındı (havale, nakit, POS)
          </label>
          <label className="check">
            <input type="radio" checked={payMode === "cash"} disabled={!cashAllowed} onChange={() => setPayMode("cash")} />
            Yolcu sürücüye nakit öder {cashAllowed ? "" : "(yalnızca tek yön transferde)"}
          </label>
        </div>
        {payMode === "cash" && (
          <p className="hint">
            Rezervasyon hemen onaylanır. Sürücü tutarın tamamını yolcudan alır; şirket payı yolculuk bitince
            Finans &gt; Sürücü hakedişleri &gt; Sürücüden alınacak listesine düşer, sürücü ödeyince dekont numarasıyla kapatılır.
          </p>
        )}
        {paidBlocked && (
          <p className="alert error" role="alert">
            Fiyatı değiştirdiğiniz rezervasyonda &quot;ödeme alındı&quot; kaydını siz giremezsiniz. Ödeme bağlantısı gönderin
            ya da rezervasyonu oluşturup tahsilatı başka bir personele kaydettirin.
          </p>
        )}
        {payMode === "cash" ? null : payMode === "link" ? (
          <div className="row end">
            <Field label="Ödeme süresi" hint="Alıştan en geç 2 saat öncesine kısalır; süre dolarsa iptal">
              <Select value={hours} onChange={setHours} options={PAYMENT_HOURS} />
            </Field>
            <label className="check">
              <input type="checkbox" checked={sms} onChange={(e) => setSms(e.target.checked)} />
              Müşteriye ödeme bağlantısını SMS ile gönder
            </label>
          </div>
        ) : paidBlocked ? null : (
          <div className="row end">
            <Field label="Yöntem">
              <Select value={method} onChange={setMethod} options={MANUAL_PAYMENT_METHOD} />
            </Field>
            <Field label="Tutar">
              <input readOnly value={total ? money(total, selected?.currency ?? "EUR") : "—"} />
            </Field>
            <Field label="Dekont / makbuz / slip no (zorunlu)">
              <input value={reference} maxLength={100} required aria-required="true" onChange={(e) => setReference(e.target.value)} />
            </Field>
          </div>
        )}
      </section>

      <section className="card stack" aria-labelledby="s-confirm">
        <h2 id="s-confirm">6. Onay</h2>
        <label className="check">
          <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
          Müşteriye KVKK aydınlatma metni, mesafeli satış ön bilgilendirmesi ve iptal koşulları iletildi; onayı alındı.
        </label>
        <Msg message={submitAction.message} />
        <div className="row">
          <button className="btn" type="button" disabled={!canSubmit || submitAction.busy} onClick={() => void submit()}>
            {payMode === "link" ? "Rezervasyonu oluştur" : "Rezervasyonu oluştur ve onayla"}
          </button>
          {total && selected && <span className="muted">Toplam {money(total, selected.currency)}</span>}
          {(overrideOutOfRange || paidBlocked) && (
            <span className="muted">Göndermek için fiyat ve ödeme bölümündeki uyarıyı giderin.</span>
          )}
        </div>
      </section>
    </div>
  );
}
