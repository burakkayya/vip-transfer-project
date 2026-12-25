"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Fragment, useState } from "react";
import { useCan } from "@/components/Shell";
import { Badge, ErrorBox, Field, Msg, PageHead, Select, Table, useAction, useData } from "@/components/ui";
import { api } from "@/lib/api";
import { dt, money, pct } from "@/lib/format";
import BookingChange, { CHANGEABLE } from "@/components/BookingChange";
import BookingTimeline from "@/components/BookingTimeline";
import { ChargeList, type Charge } from "@/components/Charges";
import ChatReview from "@/components/ChatReview";
import LegCancel from "@/components/LegCancel";
import ManualBookingPanel, { type ManualInfo } from "@/components/ManualBookingPanel";
import PassengerIdentities, { type StoredPassenger } from "@/components/PassengerIdentities";
import { EN_ROUTE, ReplaceDriver } from "@/components/TripIssues";
import UetdsCheck from "@/components/UetdsCheck";
import DailyOps, { type DayUsage } from "@/components/DailyOps";
import {
  BOOKING_STATUS,
  BOOKING_TYPE,
  CANCEL_SOURCE,
  COUPON_KIND,
  DAILY_PACKAGE,
  LEDGER_STATUS,
  LEG_STATUS,
  PAYMENT_METHOD_LABEL,
  PAYMENT_PLAN,
  OFFER_STATUS,
  PAYMENT_PROVIDER,
  PAYMENT_STATUS,
  REFUND_STATUS,
  SERVICE_TYPE,
  TRIP_EVENT,
  UETDS_ERROR,
  UETDS_STATUS,
  UETDS_TONE,
} from "@/lib/labels";

// K-60: uçuş takibinden gelen sade durum (tahmini iniş saati ile birlikte gösterilir).
const FLIGHT_STATUS: Record<string, string> = {
  planlandi: "Zamanında",
  rotarli: "Rötarlı",
  havada: "Havada",
  indi: "İndi",
  iptal: "Uçuş iptal",
  yonlendirildi: "Yönlendirildi",
  bulunamadi: "Uçuş bulunamadı",
};

interface Leg {
  id: string;
  leg_order: number;
  status: string;
  pickup_region: { name: string };
  dropoff_region: { name: string };
  pickup_address: string | null;
  dropoff_address: string | null;
  pickup_at: string;
  distance_km: string;
  flight: { flight_no: string; status: string | null; estimated_at: string | null } | null;
  driver: { first_name: string; vehicle: string; plate: string } | null;
}

interface Detail {
  booking: {
    booking_code: string;
    booking_type: string;
    service_type?: string;
    daily?: { package: string; days: number; hours_per_day: number; km_per_day: number; extra_hour_price: string; extra_km_price: string } | null;
    status: string;
    is_round_trip?: boolean;
    vehicle_type: { code: string; name: string };
    passenger_name: string;
    passenger_count: number;
    luggage_count: number;
    note: string | null;
    quoted_price: string;
    guarantee_fee: string;
    total_amount: string;
    currency: string;
    created_at: string;
    cancelled_at: string | null;
    /** K-95, K-104: paket, kartla ödenen ve şoföre nakit ödenecek tutar, kupon indirimi. */
    payment_plan?: string;
    card_amount?: string;
    cash_amount?: string;
    plan_fee?: string;
    discount_amount?: string;
    coupons?: { code: string; kind: string; percent: number; valid_until: string; used: boolean }[];
    legs: Leg[];
  };
  customer_phone: string;
  customer_name: string | null;
  manual: ManualInfo;
  commission_rate: string;
  price_eur: string;
  cancel_reason: string | null;
  cancel_source?: string | null;
  coupon_used?: string | null;
  /** K-99: boş dönüş işi; bacak kimliği → şoförün hakediş oranı (0.50). */
  empty_legs?: Record<string, string>;
  /** K-96: rezervasyonu yapan otel; iptal ve değişiklikte otel aranır. */
  partner?: { name: string; contact_phone: string; contact_email: string; sale_amount: string; booked_by: string | null } | null;
  /** K-94: bacak başına U-ETDS durumu ve (hata ise) hata kodu. */
  uetds?: { leg_id: string; status: string; error: string | null; trip_ref: string | null; resolvable: boolean }[];
  /** K-94: U-ETDS yolcu listesi; kimlik no yalnızca son 3 hane görünür. */
  passengers?: StoredPassenger[];
  events: { leg_id: string; event: string; at: string }[];
  offers: { leg_id: string; driver_id: string; status: string; offered_at: string }[];
  payments: {
    id: string;
    provider: string;
    merchant_oid: string;
    amount: string;
    currency: string;
    status: string;
    paid_at: string | null;
    manual_method: string | null;
    provider_ref: string | null;
    note: string | null;
    refunds: { id: string; amount: string; percent: number; status: string; reason: string }[];
    refundable: string;
    /** "booking" rezervasyon tahsilatı, "tip" bahşiş (K-62), "charge" ek ödeme (K-103). */
    purpose?: string;
  }[];
  earnings: {
    id: string;
    leg_id: string;
    driver_id: string;
    net: string;
    currency: string;
    net_try: string | null;
    status: string;
    in_payout: boolean;
  }[];
  refund_target: { payment_id: string; refundable: string; currency: string } | null;
  day_usage?: DayUsage[] | null;
  /** K-103: ek ödemeler ve kimliği girilmemiş yolcu sayısı. */
  charges?: Charge[];
  /** K-95: iptal edilen günün, şoföre önceden verilmiş nakdi; müşteriye geri verilir. */
  cash_to_return?: { leg_id: string; driver_name: string; amount: string; currency: string; status: string }[];
  missing_passengers?: number;
}

// K-57: personel başlamış yolculuğu da iptal edebilir; tamamlanmış yolculukta iade ve hakediş iptali ayrıdır.
const CANCELLABLE = ["odeme_bekliyor", "onaylandi", "atandi", "yolculukta"];
const CANCEL_NOTE: Record<string, string> = {
  none: "Müşteriye iptal iletisi gider; gerekçe müşteriye gösterilmez.",
  customer: "Müşteriye iptal ve iade tutarı bildirilir; gerekçe gösterilmez.",
  company: "Müşteriye özür iletisi, iade tutarı ve sonraki yolculuğu için indirim kuponu gider; gerekçe gösterilmez.",
};
const num = (v: string) => Number(v.replace(",", "."));

/**
 * Ekran 3: rezervasyon detayı, iptal (iade oranı ezilebilir), para iadesi, hakediş iptali, atamaya geçiş.
 * `id` sayfa (sunucu) bileşeninde UUID olarak doğrulanmış ve kodlanmış gelir (WEB-06).
 */
export default function BookingDetail({ id }: { id: string }) {
  const can = useCan();
  const { data, error, reload } = useData<Detail>(`admin/bookings/${id}`);
  const action = useAction();
  const [reason, setReason] = useState("");
  const [override, setOverride] = useState("");
  const [source, setSource] = useState("");
  const [cancelEarnings, setCancelEarnings] = useState(false);
  const [refundAmount, setRefundAmount] = useState("");
  const [refundReason, setRefundReason] = useState("");
  const [replacing, setReplacing] = useState<string | null>(null);
  // Eşleştirme ekranındaki "fazla yolcu" bildirimi değişiklik formunu açık getirir.
  const search = useSearchParams();
  const [changing, setChanging] = useState<string | null>(search.get("change"));
  const people = Number(search.get("people")) || null;

  if (!data) return <ErrorBox error={error} />;
  const b = data.booking;

  async function retryUetds(legId: string) {
    const ok = await action.run(() => api(`admin/legs/${legId}/uetds/retry`, { method: "POST" }),
      "U-ETDS bildirimi yeniden denenecek (en geç bir dakika içinde).");
    if (ok) void reload();
  }
  const openLegs = b.legs.filter((l) => ["beklemede", "atandi"].includes(l.status));
  const live = ["onaylandi", "atandi", "yolculukta"].includes(b.status);
  const changeLeg = b.legs.find((l) => l.id === changing && CHANGEABLE.includes(l.status));
  const legNo = (legId: string) => b.legs.find((l) => l.id === legId)?.leg_order ?? "?";

  // Elle iade backend'in seçtiği ödemeden yapılır (en yeni ödenmiş ödeme).
  const refundable = Number(data.refund_target?.refundable ?? 0);
  const refundCurrency = data.refund_target?.currency ?? b.currency;
  const amount = num(refundAmount);

  async function cancel() {
    const started = b.status === "yolculukta" ? " Yolculuk başlamış; sürücüye iptal bildirimi gider." : "";
    if (!confirm(`${b.booking_code} iptal edilsin mi?${started}`)) return;
    const ok = await action.run(
      () =>
        api(`admin/bookings/${id}/cancel`, {
          body: {
            reason,
            refund_percent: override === "" ? null : Number(override),
            cancel_driver_earnings: cancelEarnings,
            source,
          },
        }),
      "Rezervasyon iptal edildi.",
    );
    if (ok) void reload();
  }

  async function refund() {
    if (!confirm(`Müşteriye ${money(String(amount), refundCurrency)} iade edilsin mi?`)) return;
    const ok = await action.run(
      () => api(`admin/bookings/${id}/refund`, { body: { amount: amount.toFixed(2), reason: refundReason.trim() } }),
      "İade başlatıldı.",
    );
    if (ok) {
      setRefundAmount("");
      setRefundReason("");
      void reload();
    }
  }

  /** K-81: ödenmiş bahşişin tam iadesi; sürücünün bekleyen bahşiş hakedişi iptal edilir. */
  async function refundTip(p: Detail["payments"][number]) {
    const why = prompt(`${money(p.refundable, p.currency)} bahşiş müşteriye iade edilecek ve sürücünün bahşiş hakedişi iptal edilecek. Gerekçe:`);
    if (!why || why.trim().length < 3) return;
    const ok = await action.run(async () => {
      const r = await api<{ status: string }>(`admin/bookings/${id}/tip-refund`, { body: { reason: why.trim() } });
      action.setMessage(r.status === "basarisiz"
        ? { ok: false, text: "Bahşiş iadesi sağlayıcıda başarısız oldu; Finans > Ödemeler ve iadeler'den tekrar deneyin. Bahşiş hakedişi iptal edildi." }
        : { ok: true, text: `Bahşiş iadesi: ${REFUND_STATUS[r.status] ?? r.status}.` });
    });
    if (ok) void reload();
  }

  async function cancelEarning(entryId: string, label: string) {
    const why = prompt(`Sürücü hakedişi (${label}) iptal edilecek. Gerekçe:`);
    if (!why || why.trim().length < 3) return;
    const ok = await action.run(
      () => api(`admin/ledger/${entryId}/cancel`, { body: { reason: why.trim() } }),
      "Hakediş iptal edildi.",
    );
    if (ok) void reload();
  }

  return (
    <div className="stack">
      <PageHead title={`Rezervasyon ${b.booking_code}`}>
        <Badge value={b.status} labels={BOOKING_STATUS} />
        <Link href="/bookings" className="btn secondary small">Listeye dön</Link>
      </PageHead>
      <Msg message={action.message} />

      <div className="grid cols-2">
        <div className="card">
          <h2>Özet</h2>
          <dl className="kv">
            <dt>Tür</dt>
            <dd>
              {b.daily
                ? `${SERVICE_TYPE.gunluk} · ${b.daily.days} gün · ${DAILY_PACKAGE[b.daily.package] ?? b.daily.package} (${b.daily.hours_per_day} sa / ${b.daily.km_per_day} km)`
                : BOOKING_TYPE[b.booking_type]}
            </dd>
            {b.daily && (
              <>
                <dt>Aşım ücreti</dt>
                <dd>{money(b.daily.extra_hour_price, b.currency)}/sa · {money(b.daily.extra_km_price, b.currency)}/km</dd>
              </>
            )}
            <dt>Araç tipi</dt><dd>{b.vehicle_type.name}</dd>
            <dt>Yolcu</dt><dd>{b.passenger_name} ({b.passenger_count} kişi, {b.luggage_count} bagaj)</dd>
            <dt>Müşteri</dt><dd>{data.customer_name ?? "—"} <span className="mono">{data.customer_phone}</span></dd>
            {data.partner && (
              <>
                <dt>Partner</dt>
                <dd>{data.partner.name}{data.partner.booked_by ? `, ${data.partner.booked_by}` : ""}</dd>
                <dt>Partner iletişim</dt>
                <dd><a className="mono" href={`tel:${data.partner.contact_phone}`}>{data.partner.contact_phone}</a> · {data.partner.contact_email}</dd>
              </>
            )}
            <dt>Not</dt><dd>{b.note ?? "—"}</dd>
            <dt>Oluşturma</dt><dd>{dt(b.created_at)}</dd>
            {b.cancelled_at && (<><dt>İptal</dt><dd>{dt(b.cancelled_at)}: {data.cancel_reason}{data.cancel_source ? ` (${CANCEL_SOURCE[data.cancel_source] ?? data.cancel_source})` : ""}</dd></>)}
          </dl>
        </div>
        <div className="card">
          <h2>Fiyat</h2>
          <dl className="kv">
            <dt>{b.daily ? "Kiralama" : "Transfer"}</dt><dd>{money(b.quoted_price, b.currency)}</dd>
            <dt>Garanti</dt><dd>{money(b.guarantee_fee, b.currency)}</dd>
            {Number(b.plan_fee ?? 0) > 0 && (<><dt>Plus farkı</dt><dd>{money(b.plan_fee!, b.currency)}</dd></>)}
            {Number(b.discount_amount ?? 0) > 0 && (
              <><dt>Kupon indirimi</dt><dd>-{money(b.discount_amount!, b.currency)}{data.coupon_used ? <span className="mono"> {data.coupon_used}</span> : null}</dd></>
            )}
            <dt>Toplam</dt><dd><strong>{money(b.total_amount, b.currency)}</strong></dd>
            {data.partner && (<><dt>Misafir fiyatı (otelin)</dt><dd>{money(data.partner.sale_amount, b.currency)}</dd></>)}
            {b.payment_plan && b.payment_plan !== "full" && (<><dt>Paket</dt><dd>{PAYMENT_PLAN[b.payment_plan] ?? b.payment_plan}</dd></>)}
            {b.payment_plan === "standard" && (
              <>
                <dt>Kartla kapora</dt><dd>{money(b.card_amount!, b.currency)}</dd>
                <dt>Şoföre nakit</dt><dd>{money(b.cash_amount!, b.currency)}</dd>
              </>
            )}
            <dt>EUR karşılığı</dt><dd>{money(data.price_eur, "EUR")}</dd>
            <dt>Komisyon (dondurulmuş)</dt><dd>{pct(data.commission_rate)}</dd>
            {(b.coupons ?? []).map((c) => (
              <Fragment key={c.code}>
                <dt>{COUPON_KIND[c.kind] ?? c.kind}</dt>
                <dd><span className="mono">{c.code}</span> · %{c.percent} · {c.used ? "kullanıldı" : `${dt(c.valid_until)} tarihine kadar`}</dd>
              </Fragment>
            ))}
          </dl>
        </div>
      </div>

      <ManualBookingPanel bookingId={id} status={b.status} total={b.total_amount} currency={b.currency}
        manual={data.manual} onChanged={() => void reload()} />

      <h2>{b.daily ? "Günler" : "Bacaklar"}</h2>
      <Table
        rows={b.legs}
        rowKey={(l) => l.id}
        columns={[
          { key: "no", title: "#", render: (l) => l.leg_order },
          { key: "at", title: "Alış", render: (l) => dt(l.pickup_at) },
          {
            key: "route",
            title: "Rota",
            render: (l) => (
              <>
                {b.daily ? `${l.pickup_region.name} (gün boyu)` : `${l.pickup_region.name} → ${l.dropoff_region.name}`}
                {data.empty_legs?.[l.id] && <div className="hint">Boş dönüş: şoför hakedişin %{Math.round(Number(data.empty_legs[l.id]) * 100)}&apos;ini alır</div>}
                <div className="hint">
                  {b.daily ? l.pickup_address : [l.pickup_address, l.dropoff_address].filter(Boolean).join(" → ")}
                </div>
              </>
            ),
          },
          { key: "km", title: "Km", align: "right", render: (l) => Number(l.distance_km).toFixed(1) },
          {
            key: "flight",
            title: "Uçuş",
            render: (l) =>
              l.flight ? (
                <>
                  {l.flight.flight_no}
                  {l.flight.status && FLIGHT_STATUS[l.flight.status] ? (
                    <div className="hint">
                      {FLIGHT_STATUS[l.flight.status]}
                      {l.flight.estimated_at && !["iptal", "bulunamadi"].includes(l.flight.status) ? ` · ${dt(l.flight.estimated_at)}` : ""}
                    </div>
                  ) : null}
                </>
              ) : (
                "—"
              ),
          },
          {
            key: "driver",
            title: "Sürücü",
            render: (l) =>
              l.driver ? (
                <>
                  {l.driver.first_name} · {l.driver.plate}
                  {can("operasyon") && EN_ROUTE.includes(l.status) && (
                    <div><button className="btn link" onClick={() => setReplacing(l.id)}>Başka şoföre ver</button></div>
                  )}
                </>
              ) : (
                can("operasyon") && l.status === "beklemede" && b.status !== "odeme_bekliyor"
                  ? <Link href={`/dispatch?leg=${l.id}`}>Ata</Link> : "—"
              ),
          },
          { key: "status", title: "Durum", render: (l) => (
              <>
                <Badge value={l.status} labels={LEG_STATUS} />
                {can("operasyon") && live && CHANGEABLE.includes(l.status) && (
                  <div>
                    <button className="btn link" type="button" onClick={() => setChanging(l.id)}
                      aria-label={`${l.leg_order}. yolculuğu değiştir`}>
                      Değiştir
                    </button>
                  </div>
                )}
              </>
            ) },
          {
            key: "uetds",
            title: "U-ETDS",
            render: (l) => {
              const u = data.uetds?.find((x) => x.leg_id === l.id);
              if (!u) return "—";
              return (
                <div className="stack tight" data-testid={`uetds-${l.leg_order}`}>
                  <span className={`badge ${UETDS_TONE[u.status] ?? ""}`}>{UETDS_STATUS[u.status] ?? u.status}</span>
                  {u.status === "hata" && u.error && <span className="hint">{UETDS_ERROR[u.error] ?? u.error}</span>}
                  {u.status === "atanmamis" && <span className="hint">Sürücü ve araç atanınca bildirilir</span>}
                  {u.resolvable && can("operasyon") && (
                    <UetdsCheck legId={l.id} legOrder={l.leg_order} tripRef={u.trip_ref} onResolved={() => void reload()} />
                  )}
                  {u.status === "hata" && u.error !== "sonuc_belirsiz" && can("operasyon") && (
                    <button className="btn small secondary" aria-label={`Bacak ${l.leg_order} U-ETDS yeniden dene`} disabled={action.busy}
                      onClick={() => void retryUetds(l.id)}>
                      Yeniden dene
                    </button>
                  )}
                </div>
              );
            },
          },
        ]}
      />

      {changeLeg && live && can("operasyon") && (
        <BookingChange key={changeLeg.id} bookingId={id} leg={changeLeg} daily={Boolean(b.daily)}
          vehicleCode={b.vehicle_type.code} passengerCount={b.passenger_count}
          requestedCount={people && people > b.passenger_count ? people : null}
          onClose={() => setChanging(null)}
          onDone={(text) => {
            setChanging(null);
            action.setMessage({ ok: true, text });
            if (EN_ROUTE.includes(changeLeg.status)) setReplacing(changeLeg.id);
            void reload();
          }} />
      )}

      {replacing && (
        <ReplaceDriver legId={replacing} onClose={() => setReplacing(null)}
          onDone={() => { setReplacing(null); action.setMessage({ ok: true, text: "Şoför değiştirildi." }); void reload(); }} />
      )}

      {(data.missing_passengers ?? 0) > 0 && (
        <p className="alert info">{data.missing_passengers} yolcunun kimlik bilgisi eksik; müşteriye form gönderildi.</p>
      )}
      <PassengerIdentities bookingId={id} count={b.passenger_count} passengers={data.passengers ?? []}
        editable={can("operasyon") && CANCELLABLE.includes(b.status)} onSaved={() => void reload()} />

      {b.daily && data.day_usage && (
        <DailyOps bookingId={id} status={b.status} usage={data.day_usage} onChanged={() => void reload()} />
      )}

      {(data.cash_to_return ?? []).filter((x) => x.status === "acik").map((x) => (
        <p className="alert info" key={x.leg_id}>
          {legNo(x.leg_id)}. günün nakdi ({money(x.amount, x.currency)}) {x.driver_name} adlı şoförde. Kart iadesine dahil değil;
          müşteriye ayrıca geri verin. Şoför parayı müşteriye elden verdiyse finans, Hakedişler sayfasındaki alacağı iptal eder.
        </p>
      ))}

      <ChargeList charges={data.charges ?? []} legNo={legNo} onChanged={() => void reload()} />

      {!b.daily && live && openLegs.length > 1 && can("operasyon") && (
        <div className="card">
          <LegCancel daily={false} bookingId={id} legs={openLegs.map((l) => ({ id: l.id, no: l.leg_order }))}
            onChanged={() => void reload()} />
        </div>
      )}

      <div className="grid cols-2">
        <div>
          <h2>Yolculuk olayları</h2>
          <Table rows={data.events} rowKey={(e) => e.leg_id + e.event + e.at} empty="Olay yok."
            columns={[
              { key: "leg", title: "Bacak", render: (e) => legNo(e.leg_id) },
              { key: "event", title: "Olay", render: (e) => TRIP_EVENT[e.event] ?? e.event },
              { key: "at", title: "Zaman", render: (e) => dt(e.at) },
            ]} />
        </div>
        <div>
          <h2>Teklifler</h2>
          <Table rows={data.offers} rowKey={(o) => o.leg_id + o.driver_id + o.offered_at} empty="Teklif yok."
            columns={[
              { key: "leg", title: "Bacak", render: (o) => legNo(o.leg_id) },
              { key: "driver", title: "Sürücü", render: (o) => <Link href={`/drivers/${o.driver_id}`}>sürücü</Link> },
              { key: "status", title: "Durum", render: (o) => <Badge value={o.status} labels={OFFER_STATUS} /> },
              { key: "at", title: "Gönderim", render: (o) => dt(o.offered_at) },
            ]} />
        </div>
      </div>

      {b.legs.some((l) => l.driver) && can("operasyon", "destek") && <ChatReview bookingId={id} />}

      {can("operasyon") && <BookingTimeline bookingId={id} />}

      <h2>Ödemeler</h2>
      <Table
        rows={data.payments}
        rowKey={(p) => p.id}
        empty="Ödeme denemesi yok."
        columns={[
          { key: "oid", title: "Sipariş no", render: (p) => <span className="mono">{p.merchant_oid}</span> },
          {
            key: "provider",
            title: "Sağlayıcı",
            render: (p) => (
              <>
                {p.purpose === "tip" && <Badge value="tip" labels={{ tip: "Bahşiş" }} />}
                {p.purpose === "charge" && <Badge value="charge" labels={{ charge: "Ek ödeme" }} />}{" "}
                {PAYMENT_PROVIDER[p.provider] ?? p.provider}
                {p.manual_method && ` · ${PAYMENT_METHOD_LABEL[p.manual_method] ?? p.manual_method}`}
                {(p.provider_ref || p.note) && (
                  <div className="hint">{[p.provider_ref, p.note].filter(Boolean).join(" · ")}</div>
                )}
              </>
            ),
          },
          { key: "amount", title: "Tutar", align: "right", render: (p) => money(p.amount, p.currency) },
          { key: "status", title: "Durum", render: (p) => <Badge value={p.status} labels={PAYMENT_STATUS} /> },
          { key: "paid", title: "Ödeme zamanı", render: (p) => dt(p.paid_at) },
          {
            key: "refunds",
            title: "İadeler",
            render: (p) =>
              p.refunds.length === 0 ? "—" : p.refunds.map((r) => (
                <div key={r.id}>
                  {money(r.amount, p.currency)} (%{r.percent}) <Badge value={r.status} labels={REFUND_STATUS} />
                </div>
              )),
          },
          {
            key: "act",
            title: "",
            render: (p) =>
              p.purpose === "tip" && Number(p.refundable) > 0 && can("operasyon", "muhasebe") ? (
                <button className="btn small secondary" type="button" disabled={action.busy} onClick={() => void refundTip(p)}>
                  Bahşişi iade et
                </button>
              ) : null,
          },
        ]}
      />

      {data.earnings.length > 0 && (
        <>
          <h2>Sürücü hakedişleri</h2>
          <Table
            rows={data.earnings}
            rowKey={(e) => e.id}
            columns={[
              { key: "leg", title: "Bacak", render: (e) => legNo(e.leg_id) },
              { key: "driver", title: "Sürücü", render: (e) => <Link href={`/drivers/${e.driver_id}`}>sürücü</Link> },
              { key: "net", title: "Net", align: "right", render: (e) => money(e.net, e.currency) },
              { key: "try", title: "Net (TL)", align: "right", render: (e) => (e.net_try ? money(e.net_try, "TRY") : "kur bekliyor") },
              {
                key: "status",
                title: "Durum",
                render: (e) => (
                  <>
                    <Badge value={e.status} labels={LEDGER_STATUS} />
                    {e.in_payout && e.status === "beklemede" && <div className="hint">Ödeme kaydında, iptal edilemez</div>}
                  </>
                ),
              },
              {
                key: "act",
                title: "",
                render: (e) => can("operasyon", "muhasebe") && e.status === "beklemede" && !e.in_payout && (
                  <button className="btn small danger" disabled={action.busy}
                    onClick={() => cancelEarning(e.id, money(e.net, e.currency))}>
                    Hakedişi iptal et
                  </button>
                ),
              },
            ]}
          />
        </>
      )}

      {can("operasyon", "muhasebe") && refundable > 0 && (
        <div className="card stack">
          <h2>Para iadesi</h2>
          <p className="hint">
            Kalan iade edilebilir tutar: <strong>{money(String(refundable), refundCurrency)}</strong>. İade ödeme
            sağlayıcısına gönderilir (elle tahsilatta muhasebe kapatır) ve denetim kaydına yazılır.
          </p>
          <div className="row end">
            <Field label={`Tutar (${refundCurrency})`}>
              <input inputMode="decimal" value={refundAmount} placeholder="0,00" style={{ width: 140 }}
                onChange={(e) => setRefundAmount(e.target.value)} />
            </Field>
            <div style={{ flex: 1, minWidth: 260 }}>
              <Field label="Gerekçe (zorunlu, denetim kaydına yazılır)">
                <input value={refundReason} maxLength={255} onChange={(e) => setRefundReason(e.target.value)} />
              </Field>
            </div>
            <button className="btn secondary" type="button" onClick={() => setRefundAmount(refundable.toFixed(2))}>
              Tamamı
            </button>
            <button className="btn danger" onClick={refund}
              disabled={action.busy || refundReason.trim().length < 3 || !(amount > 0) || amount > refundable + 0.001}>
              İade et
            </button>
          </div>
        </div>
      )}

      {can("operasyon") && CANCELLABLE.includes(b.status) && (
        <div className="card stack">
          <h2>İptal</h2>
          <div className="row end">
            <div style={{ flex: 1, minWidth: 260 }}>
              <Field label="Gerekçe (zorunlu, denetim kaydına yazılır)">
                <input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
              </Field>
            </div>
            <Field label="İptal kimden kaynaklandı">
              <Select value={source} onChange={setSource} empty="Seçin" options={CANCEL_SOURCE} />
            </Field>
            <Field label="İade oranı (%)" hint={source === "company" ? "Boş: tamamı iade edilir" : "Boş: iptal politikası uygulanır"}>
              <input type="number" min={0} max={100} value={override} onChange={(e) => setOverride(e.target.value)} />
            </Field>
            <button className="btn danger" disabled={action.busy || !source || reason.trim().length < 3} onClick={cancel}>
              {b.status === "yolculukta" ? "Yolculuğu iptal et" : "İptal et"}
            </button>
          </div>
          <p className="hint">{CANCEL_NOTE[source] ?? CANCEL_NOTE.none}</p>
          {data.partner && <p className="hint">Rezervasyonu {data.partner.name} yaptı: iade otelin kartına gider, misafire otelle görüşmesi yazılır. Oteli {data.partner.contact_phone} numarasından arayın.</p>}
          {data.earnings.some((e) => e.status === "beklemede" && !e.in_payout) && (
            <label className="row">
              <input type="checkbox" checked={cancelEarnings} onChange={(e) => setCancelEarnings(e.target.checked)} />
              Bekleyen sürücü hakedişlerini de iptal et
            </label>
          )}
        </div>
      )}
    </div>
  );
}
