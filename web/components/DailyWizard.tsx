"use client";

import Image from "next/image";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useRouter } from "@/i18n/navigation";
import { ApiError, CREATE_TIMEOUT_MS, api, isAbort, quoteApi } from "@/lib/api";
import { dateTime, inputFromNow, localInputToIso, money } from "@/lib/format";
import { useApiError, useSession } from "@/lib/hooks";
import { defaultCountry } from "@/lib/site";
import { toPlace } from "@/lib/trip";
import type { Booking, DailyPackage, DailyQuote, Endpoint, PlanCode, Region, VehicleType } from "@/lib/types";
import { vehicleName } from "@/lib/vehicleNames";
import { vehicleImage } from "@/lib/vehicles";
import AddressField from "./AddressField";
import CountrySelect from "./CountrySelect";
import { ErrorState } from "./ErrorState";
import Icon, { vehicleIcon } from "./Icon";
import OtpLogin from "./OtpLogin";
import { CouponField, PackageChoice, PackageTotal, isCouponError, pickPackage } from "./Packages";
import PassengerIdentityFields, { usePassengerIdentities } from "./PassengerIdentityFields";
import RouteMap, { type MapPoint } from "./RouteMap";
import Segmented from "./Segmented";

type Step = "plan" | "vehicle" | "details" | "verify" | "confirm";
const MAX_DAYS = 14;

/** Kullanıcıya olduğu gibi gösterilecek, zaten çevrilmiş mesaj. */
class Shown extends Error {}

interface Plan {
  start: Endpoint | null;
  at: string;
  days: number;
  pkg: DailyPackage;
  pax: number;
  lug: number;
}

/**
 * K-29 şoförlü günlük kiralama sihirbazı: plan (başlangıç, saat, gün, paket) → araç → bilgiler → doğrulama → onay.
 * Fiyat backend'den gelir (gün fiyatı × gün); istemci hesaplamaz. Oluşan rezervasyon transferle aynı ödeme sayfasına gider.
 */
export default function DailyWizard(props: { regions: Region[]; vehicleTypes: VehicleType[] }) {
  const t = useTranslations("daily");
  const tb = useTranslations("book");
  const tErr = useTranslations("errors");
  const tBk = useTranslations("bookings");
  const tTrip = useTranslations("trip");
  const tm = useTranslations("meet");
  const locale = useLocale();
  const router = useRouter();
  const errorText = useApiError();
  const { loggedIn, setLoggedIn, error: sessionError, check: checkSession, recheck } = useSession();

  const [plan, setPlan] = useState<Plan>({ start: null, at: inputFromNow(48).slice(0, 11) + "09:00", days: 2, pkg: "tam", pax: 2, lug: 2 });
  const [step, setStep] = useState<Step>("plan");
  const [startMissing, setStartMissing] = useState(false);
  const [atError, setAtError] = useState<string | null>(null);
  const [quotes, setQuotes] = useState<Record<string, DailyQuote | ApiError | undefined>>({});
  const [loadingQuotes, setLoadingQuotes] = useState(false);
  const [vehicle, setVehicle] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [nameError, setNameError] = useState<string | null>(null);
  const [country, setCountry] = useState(defaultCountry[locale] ?? "GB");
  const [note, setNote] = useState("");
  const [childSeats, setChildSeats] = useState(0);
  // K-94: yolcu sayısı kadar yolcu kimliği (U-ETDS).
  const pax = usePassengerIdentities("daily-p", plan.pax, country, name);
  const [finalQuote, setFinalQuote] = useState<DailyQuote | null>(null);
  // K-104 ödeme paketi ve K-98 kupon: son adımda seçilir.
  const [payPlan, setPayPlan] = useState<PlanCode | null>(null);
  const [coupon, setCoupon] = useState<string | null>(null);
  const [consents, setConsents] = useState({ disclosure: false, distanceSales: false, marketing: false });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [createUncertain, setCreateUncertain] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const first = useRef(true);

  // Adım değişince odak yeni adımın başlığına taşınır (ilk açılışta sayfa başlığında kalır).
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    heading.current?.focus();
  }, [step]);

  const set = <K extends keyof Plan>(k: K, v: Plan[K]) => setPlan((p) => ({ ...p, [k]: v }));
  const fmt = (amount: string, currency: string) => money(amount, currency, locale);
  const pkgLabel = (p: DailyPackage) => (p === "tam" ? t("full") : t("half"));
  // Tek günde tekil biçim (ör. "1 day", "1 Tag"); diğer sayılarda çoğul metin.
  const summaryText = (days: number, p: DailyPackage) =>
    days === 1 ? t("summary1", { package: pkgLabel(p) }) : t("summary", { days, package: pkgLabel(p) });
  const totalText = (days: number) => (days === 1 ? t("total1") : t("total", { days }));
  const request = (vt: string) => ({
    pickup: toPlace(plan.start!),
    vehicle_type_code: vt,
    start_at: localInputToIso(plan.at),
    days: plan.days,
    package: plan.pkg,
    passenger_count: plan.pax,
    luggage_count: plan.lug,
  });
  const mapFrom = useMemo<MapPoint | null>(() => {
    const e = plan.start;
    if (!e) return null;
    if (e.point) return { lat: e.point.lat, lng: e.point.lng, label: e.label };
    const lat = Number(e.region.latitude);
    const lng = Number(e.region.longitude);
    return Number.isFinite(lat) && Number.isFinite(lng) ? { lat, lng, label: e.label } : null;
  }, [plan.start]);

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Shown ? e.message : errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function loadQuotes(e: React.FormEvent) {
    e.preventDefault();
    if (!plan.start) {
      setStartMissing(true);
      document.getElementById("daily-start")?.focus();
      return;
    }
    // En az 24 saat önceden (backend de denetler); hata alanın yanında söylenir.
    if (new Date(localInputToIso(plan.at)).getTime() < Date.now() + 24 * 3600_000) {
      setAtError(tErr("daily_lead_time_too_short"));
      document.getElementById("daily-at")?.focus();
      return;
    }
    setAtError(null);
    setError(null);
    setStep("vehicle");
    await fetchQuotes();
  }

  async function fetchQuotes() {
    setLoadingQuotes(true);
    setQuotes({});
    setFinalQuote(null);
    const rows = await Promise.all(
      props.vehicleTypes.map((vt) =>
        quoteApi<DailyQuote>("daily-quotes", request(vt.code)).then(
          (q) => [vt.code, q] as const,
          (err) => [vt.code, err instanceof ApiError ? err : new ApiError(0, "network", "")] as const,
        ),
      ),
    );
    setQuotes(Object.fromEntries(rows));
    setLoadingQuotes(false);
  }

  /** Teklifi kuponla yeniler. Kupon artık geçmiyorsa kaldırılır ve hata çağırana iletilir. */
  async function refreshQuote(code: string | null): Promise<DailyQuote> {
    try {
      const q = await quoteApi<DailyQuote>("daily-quotes", { ...request(vehicle!), coupon_code: code });
      setFinalQuote(q);
      setCoupon(code);
      return q;
    } catch (e) {
      if (code !== null && code === coupon && isCouponError(e)) await refreshQuote(null);
      throw e;
    }
  }

  async function confirmQuote() {
    try {
      await refreshQuote(coupon);
    } catch (e) {
      if (!isCouponError(e)) throw e;
      setError(errorText(e)); // kupon kaldırıldı; adım kuponsuz fiyatla açılır
    }
    setStep("confirm");
  }

  function submitDetails(e: React.FormEvent) {
    e.preventDefault();
    const nameBad = name.trim().length < 2;
    setNameError(nameBad ? tb("nameRequired") : null);
    const paxError = pax.validate();
    const first = nameBad ? "daily-name" : paxError;
    if (first) {
      document.getElementById(first)?.focus();
      return;
    }
    if (loggedIn === true) void run(confirmQuote);
    else if (loggedIn === false) setStep("verify");
    else void run(async () => {
      if (await checkSession()) await confirmQuote();
      else setStep("verify");
    });
  }

  function createBooking() {
    return run(async () => {
      const option = pickPackage(finalQuote!.packages, payPlan)!;
      const body = {
        ...request(vehicle!),
        coupon_code: coupon,
        payment_plan: option.code,
        expected_total: option.total,
        accept_marketing: consents.marketing,
        passenger_name: name.trim(),
        note: note.trim() || null,
        child_seat_count: Math.min(childSeats, plan.pax),
        locale,
        accept_disclosure: consents.disclosure,
        accept_distance_sales: consents.distanceSales,
        passengers: pax.body(),
      };
      try {
        const booking = await api<Booking>("me/daily-bookings", { body, timeoutMs: CREATE_TIMEOUT_MS });
        router.push(`/bookings/${booking.booking_code}/pay`);
      } catch (e) {
        if (e instanceof ApiError && e.code === "price_changed") {
          const next = pickPackage((await refreshQuote(coupon)).packages, option.code)!;
          throw new Shown(tb("priceChanged", { total: fmt(next.total, next.currency) }));
        }
        if (isCouponError(e)) await refreshQuote(null);
        if (e instanceof ApiError && (e.code === "package_unavailable" || e.code === "payment_plan_required")) await refreshQuote(coupon);
        const paxField = pax.applyApiError(e);
        if (paxField) {
          // K-94: yolcu kimliği hatası bilgiler adımındaki ilgili alanın altında gösterilir.
          setStep("details");
          window.setTimeout(() => document.getElementById(paxField)?.focus(), 80);
          return;
        }
        if (isAbort(e)) {
          setCreateUncertain(true);
          return;
        }
        if (e instanceof ApiError && e.status === 401) {
          setLoggedIn(false);
          setStep("verify");
          throw new Shown(tErr("unauthorized"));
        }
        throw e;
      }
    });
  }

  const steps: Step[] = loggedIn === true ? ["plan", "vehicle", "details", "confirm"] : ["plan", "vehicle", "details", "verify", "confirm"];
  const stepName = (s: Step) => (s === "plan" ? t("planStep") : tb(`steps.${s}`));
  const quoteList = props.vehicleTypes.map((v) => quotes[v.code]);
  // K-82: fiyata dahil günlük km (seçilen paketin sınırı; bütün araç tiplerinde aynı).
  const includedKm = Object.values(quotes).find((q): q is DailyQuote => !(q instanceof ApiError))?.km_per_day ?? null;
  const allUnavailable = !loadingQuotes && quoteList.length > 0 && quoteList.every((q) => q instanceof ApiError);
  const stepIndex = steps.indexOf(step);
  const selectedType = props.vehicleTypes.find((v) => v.code === vehicle);
  const selectedQuote = vehicle ? quotes[vehicle] : undefined;
  const shownQuote = finalQuote ?? (selectedQuote && !(selectedQuote instanceof ApiError) ? selectedQuote : null);
  const finalOption = finalQuote ? pickPackage(finalQuote.packages, payPlan) : null;
  const canPay = consents.disclosure && consents.distanceSales;
  const newTab = <span className="sr-only"> ({tBk("newTab")})</span>;
  const errorBox = error ? <p className="alert error" role="alert">{error}</p> : null;
  const head = (title: string, backTo?: Step) => (
    <div className="wizard-step-head">
      <h2 ref={heading} tabIndex={-1}>{title}</h2>
      {backTo && (
        <button className="btn link wizard-back" type="button" onClick={() => setStep(backTo)}>
          <Icon name="arrow" size={16} /> {tb("back")}
        </button>
      )}
    </div>
  );

  return (
    <div className="wizard daily-wizard">
      <div className="wizard-map">
        <RouteMap from={mapFrom} to={null} />
      </div>
      <div className="wizard-main">
        {sessionError ? (
          <div className="wizard-session-error">
            <ErrorState text={errorText(sessionError)} onRetry={recheck} />
          </div>
        ) : (
          <ol className="stepper-bar" aria-label={tb("progress")}>
            {steps.map((s, i) => (
              <li key={s} className={i === stepIndex ? "active" : i < stepIndex ? "done" : ""} aria-current={i === stepIndex ? "step" : undefined}>
                <span className="name">{stepName(s)}</span>
                {i < stepIndex && <span className="sr-only"> ({tb("stepDone")})</span>}
              </li>
            ))}
          </ol>
        )}

        {step === "plan" && (
          <form className="card stack wizard-step" onSubmit={loadQuotes} noValidate>
            {head(t("planStep"))}
            {errorBox}
            <AddressField id="daily-start" label={t("start")} icon="pin" regions={props.regions} value={plan.start}
              error={startMissing && !plan.start ? t("startRequired") : null}
              onChange={(v) => {
                set("start", v);
                setStartMissing(false);
              }} />
            <div className="grid grid-2">
              <div className="field">
                <label htmlFor="daily-at">{t("startAt")}</label>
                <input id="daily-at" type="datetime-local" required value={plan.at} min={inputFromNow(24)}
                  aria-invalid={atError ? true : undefined}
                  aria-describedby={atError ? "daily-at-error daily-lead" : "daily-lead"}
                  onChange={(e) => {
                    set("at", e.target.value);
                    setAtError(null);
                  }} />
                {atError && <span className="field-error" id="daily-at-error">{atError}</span>}
              </div>
              <div className="field">
                <label htmlFor="daily-days">{t("days")}</label>
                <select id="daily-days" value={plan.days} onChange={(e) => set("days", Number(e.target.value))}>
                  {Array.from({ length: MAX_DAYS }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n}</option>)}
                </select>
              </div>
            </div>
            <div className="field">
              <span className="field-label" id="daily-package-label">{t("package")}</span>
              <Segmented labelledBy="daily-package-label" value={plan.pkg} onChange={(v) => set("pkg", v)}
                options={(["tam", "yarim"] as const).map((p) => ({ value: p, label: pkgLabel(p) }))} />
            </div>
            <div className="grid grid-2">
              <div className="field">
                <label htmlFor="daily-pax">{tTrip("passengers")}</label>
                <input id="daily-pax" type="number" min={1} max={50} value={plan.pax} onChange={(e) => set("pax", Math.max(1, Number(e.target.value) || 1))} />
              </div>
              <div className="field">
                <label htmlFor="daily-lug">{tTrip("luggage")}</label>
                <input id="daily-lug" type="number" min={0} max={50} value={plan.lug} onChange={(e) => set("lug", Math.max(0, Number(e.target.value) || 0))} />
              </div>
            </div>
            <p className="hint" id="daily-lead"><Icon name="clock" size={16} /> {t("leadTime")}</p>
            <div className="wizard-actions">
              <button className="btn primary big" type="submit">{t("showPrices")}</button>
            </div>
          </form>
        )}

        {step === "vehicle" && (
          <section className="stack wizard-step">
            {head(t("chooseVehicle"), "plan")}
            {errorBox}
            <p className={loadingQuotes ? "muted" : "sr-only"} role="status">
              {loadingQuotes ? tb("loading") : Object.keys(quotes).length > 0 ? tb("pricesReady") : ""}
            </p>
            {allUnavailable && (
              <div className="alert error stack" role="alert">
                <p>{t("allUnavailable")}</p>
                <button className="btn secondary" type="button" onClick={() => setStep("plan")}>{t("changePlan")}</button>
              </div>
            )}
            <div className="vehicle-list">
              {props.vehicleTypes.map((vt) => {
                const q = quotes[vt.code];
                const ok = q && !(q instanceof ApiError);
                const img = vehicleImage(vt.code);
                return (
                  <button type="button" key={vt.code} className={`vehicle-card ${vehicle === vt.code ? "selected" : ""}`}
                    disabled={!ok} aria-busy={!q && loadingQuotes}
                    onClick={() => {
                      setVehicle(vt.code);
                      setFinalQuote(null);
                      setError(null);
                      setStep("details");
                    }}>
                    <span className="vehicle-media">
                      {img ? <Image src={img} alt="" width={300} height={188} quality={90} sizes="(max-width: 720px) 110px, 150px" /> : <Icon name={vehicleIcon(vt.code)} size={40} />}
                    </span>
                    <span className="vehicle-info">
                      <strong>{vehicleName(vt, locale)}</strong>
                      <span className="specs">
                        <span><Icon name="users" size={16} /> <span aria-hidden="true">{vt.capacity}</span><span className="sr-only">{tb("seats", { count: vt.capacity })}</span></span>
                        <span><Icon name="bag" size={16} /> <span aria-hidden="true">{vt.luggage_capacity}</span><span className="sr-only">{tb("bags", { count: vt.luggage_capacity })}</span></span>
                      </span>
                      {ok && (
                        <span className="hint">
                          {t("perDay", { price: fmt(q.day_price, q.currency) })} · {t("limits", { hours: q.hours_per_day, km: q.km_per_day })}
                        </span>
                      )}
                      {q instanceof ApiError && <span className="hint">{errorText(q)}</span>}
                    </span>
                    <span className="vehicle-price">
                      {ok ? (
                        <>
                          <span className="price">{fmt(q.total, q.currency)}</span>
                          <span className="hint">{totalText(plan.days)}</span>
                        </>
                      ) : !q && loadingQuotes ? (
                        <span className="skeleton" aria-hidden="true" />
                      ) : (
                        <span className="hint">{tb("unavailable")}</span>
                      )}
                    </span>
                  </button>
                );
              })}
            </div>
            {includedKm !== null && <p className="hint">{t("kmIncluded", { km: includedKm })}</p>}
          </section>
        )}

        {step === "details" && (
          <form className="card stack wizard-step" onSubmit={submitDetails} noValidate>
            {head(tb("steps.details"), "vehicle")}
            {errorBox}
            <div className="grid grid-2">
              <div className="field">
                <label htmlFor="daily-name">{tb("passengerName")}</label>
                <input id="daily-name" required minLength={2} maxLength={120} autoComplete="name" value={name}
                  aria-invalid={nameError ? true : undefined} aria-describedby={nameError ? "daily-name-error daily-name-hint" : "daily-name-hint"}
                  onChange={(e) => {
                    setName(e.target.value);
                    setNameError(null);
                  }} />
                {nameError && <span className="field-error" id="daily-name-error">{nameError}</span>}
                <span className="hint" id="daily-name-hint">{tb("passengerNameHint")}</span>
              </div>
              <CountrySelect id="daily-country" label={tb("country")} hint={tb("countryHint")} value={country} onChange={setCountry} />
            </div>
            <PassengerIdentityFields prefix="daily-p" rows={pax.rows} errors={pax.errors} listError={pax.listError} onChange={pax.onChange} />
            <div className="field">
              <label htmlFor="daily-note">{t("plan")}</label>
              <textarea id="daily-note" rows={3} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} aria-describedby="daily-note-hint" />
              <span className="hint" id="daily-note-hint">{t("planHint")}</span>
            </div>
            <div className="field">
              <label htmlFor="daily-child">{tm("childSeatLabel")}</label>
              <input id="daily-child" type="number" min={0} max={Math.min(4, plan.pax)} value={childSeats}
                onChange={(e) => setChildSeats(Math.max(0, Math.min(Number(e.target.value) || 0, 4, plan.pax)))} />
            </div>
            <div className="wizard-actions">
              <button className="btn primary big" type="submit" disabled={busy}>{tb("continue")}</button>
            </div>
          </form>
        )}

        {step === "verify" && (
          <div className="card stack wizard-step">
            {head(tb("verifyTitle"), "details")}
            <p className="muted">{tb("verifyText")}</p>
            {errorBox}
            <OtpLogin busy={busy} country={country} onDone={() => {
              setLoggedIn(true);
              // K-105: para birimini telefonun ülke kodu belirler; araç fiyatları da yenilenir.
              void run(async () => {
                const list = fetchQuotes();
                await confirmQuote();
                await list;
              });
            }} />
          </div>
        )}

        {step === "confirm" && finalQuote && (
          <div className="card stack wizard-step">
            {head(tb("steps.confirm"), "details")}
            {finalOption && <PackageChoice daily options={finalQuote.packages} selected={finalOption.code} onSelect={setPayPlan} />}
            {finalQuote.packages.length < 2 && (
              <p className="cancel-tiers"><Icon name="refund" size={18} /><span>{tb("cancelTiers")}</span></p>
            )}
            <CouponField id="daily-coupon" applied={coupon} onApply={async (code) => void (await refreshQuote(code))} />
            <p className="hint">{t("extras", { hour: fmt(finalQuote.extra_hour_price, finalQuote.currency), km: fmt(finalQuote.extra_km_price, finalQuote.currency) })}</p>
            <fieldset className="consents">
              <legend className="sr-only">{tb("consentsLegend")}</legend>
              <label className="check">
                <input type="checkbox" aria-required="true" checked={consents.disclosure}
                  onChange={(e) => setConsents((c) => ({ ...c, disclosure: e.target.checked }))} />
                <span>{tb.rich("acceptDisclosure", { link: (c) => <Link href="/legal/privacy" target="_blank">{c}{newTab}</Link> })}</span>
              </label>
              <label className="check">
                <input type="checkbox" aria-required="true" checked={consents.distanceSales}
                  onChange={(e) => setConsents((c) => ({ ...c, distanceSales: e.target.checked }))} />
                <span>
                  {tb.rich("acceptDistanceSales", {
                    link: (c) => <Link href="/legal/distance-sales" target="_blank">{c}{newTab}</Link>,
                    policy: (c) => <Link href="/legal/cancellation" target="_blank">{c}{newTab}</Link>,
                  })}
                </span>
              </label>
              <label className="check">
                <input type="checkbox" checked={consents.marketing} onChange={(e) => setConsents((c) => ({ ...c, marketing: e.target.checked }))} />
                <span>{tb("acceptMarketing")}</span>
              </label>
            </fieldset>
            {finalOption && <div className="confirm-total"><PackageTotal option={finalOption} /></div>}
            {errorBox}
            {createUncertain && (
              <p className="alert error create-uncertain" role="alert">{tb("createUncertain")} <Link href="/bookings">{tBk("title")}</Link></p>
            )}
            <div className="wizard-actions">
              <button className="btn primary big" type="button" onClick={createBooking} disabled={busy || !canPay || createUncertain}
                aria-describedby={canPay ? undefined : "daily-pay-hint"}>
                <Icon name="lock" size={18} /> {busy ? tb("creating") : tb("payNow")}
              </button>
              {!canPay && <p className="hint" id="daily-pay-hint">{tb("payHint")}</p>}
            </div>
          </div>
        )}
      </div>

      <aside className="wizard-summary" aria-labelledby="daily-summary-title">
        <div className="card elevated stack">
          <h3 id="daily-summary-title">{tb("summary")}</h3>
          <dl className="summary">
            <dt><Icon name="pin" size={16} /> {t("start")}</dt>
            <dd>{plan.start?.label ?? "—"}</dd>
            <dt><Icon name="calendar" size={16} /> {tb("when")}</dt>
            <dd>{dateTime(localInputToIso(plan.at), locale)}<br />{summaryText(plan.days, plan.pkg)}</dd>
            <dt><Icon name="users" size={16} /> {tb("people")}</dt>
            <dd>{tb("seats", { count: plan.pax })} · {tb("bags", { count: plan.lug })}</dd>
            {selectedType && (
              <>
                <dt><Icon name={vehicleIcon(selectedType.code)} size={16} /> {tb("vehicle")}</dt>
                <dd>{vehicleName(selectedType, locale)}</dd>
              </>
            )}
          </dl>
          {shownQuote && (
            <div className="price-box">
              <div className="row spread"><span>{t("perDay", { price: fmt(shownQuote.day_price, shownQuote.currency) })}</span><span className="amount">× {shownQuote.days}</span></div>
              <div className="row spread"><span>{t("limits", { hours: shownQuote.hours_per_day, km: shownQuote.km_per_day })}</span></div>
              <p className="hint">{t("kmIncluded", { km: shownQuote.km_per_day })}</p>
              {finalOption ? (
                <PackageTotal option={finalOption} />
              ) : (
                <div className="row spread total-row"><span>{tb("total")}</span><span className="price">{fmt(shownQuote.total, shownQuote.currency)}</span></div>
              )}
            </div>
          )}
          <ul className="trust-list">
            <li><Icon name="shield" size={16} /> {tb("fixedPrice")}</li>
            <li><Icon name="refund" size={16} /> {tb(finalOption?.code === "plus" ? "planPlusCancel" : "freeCancel")}</li>
            <li><Icon name="lock" size={16} /> {tb("secure")}</li>
          </ul>
        </div>
      </aside>
    </div>
  );
}
