"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { LoadingState } from "@/components/States";
import PartnerFrame, { usePartner } from "@/components/partner/PartnerFrame";
import Prices from "@/components/partner/Prices";
import {
  BOOKING_STATUS, CREATE_TIMEOUT_MS, bookingTone, errorText, eur, papi, when, type PartnerBooking,
} from "@/lib/partner";

type Preview = { refund_percent: number; refund_amount: string; currency: string };
const POLL_MS = 4000;

/** Ödeme: kart bilgisi PayTR sayfasına yazılır; sonuç sunucu bildirimiyle kesinleşir, bu ekran durumu yoklar. */
function Payment({ booking, failed, onChange }: { booking: PartnerBooking; failed: boolean; onChange: () => Promise<void> }) {
  const [url, setUrl] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function start() {
    setBusy(true);
    setError(null);
    try {
      const c = await papi<{ iframe_url: string }>(`partner/bookings/${booking.booking_code}/payments`, { body: {}, timeoutMs: CREATE_TIMEOUT_MS });
      try {
        sessionStorage.setItem("gap_pay", booking.booking_code); // dönüşte bu rezervasyon açılır
      } catch {
        // Depolama kapalıysa dönüşte rezervasyon listesi açılır.
      }
      setUrl(c.iframe_url);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (!url) return;
    const id = window.setInterval(() => void onChange(), POLL_MS);
    return () => window.clearInterval(id);
  }, [url, onChange]);

  return (
    <section className="card stack" aria-labelledby="ot-pay">
      <h2 id="ot-pay">Ödeme</h2>
      {failed && !url && <p className="alert error" role="alert">Ödeme tamamlanmadı, kartınızdan tutar alınmadı. Yeniden deneyebilirsiniz.</p>}
      {!url && (
        <>
          <p className="muted">Rezervasyon, otelin kartıyla ödendiğinde kesinleşir{booking.payment_due_at ? ` (son ödeme ${when(booking.payment_due_at)})` : ""}. Misafire ödeme tamamlanınca haber verilir.</p>
          {error && <p className="field-error" role="alert">{error}</p>}
          <div><button type="button" className="btn" disabled={busy} onClick={() => void start()}>{busy ? "Ödeme sayfası açılıyor…" : "Otelin kartıyla öde"}</button></div>
        </>
      )}
      {url && <div className="iframe-wrap"><iframe src={url} title="Kart ile ödeme" allow="payment" /></div>}
    </section>
  );
}

function Cancel({ booking, onDone }: { booking: PartnerBooking; onDone: (b: PartnerBooking) => void }) {
  const [preview, setPreview] = useState<Preview | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const unpaid = booking.status === "odeme_bekliyor";

  async function ask() {
    setBusy(true);
    setError(null);
    try {
      if (!unpaid) setPreview(await papi<Preview>(`partner/bookings/${booking.booking_code}/cancellation`));
      setOpen(true);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function confirm() {
    setBusy(true);
    setError(null);
    try {
      onDone(await papi<PartnerBooking>(`partner/bookings/${booking.booking_code}/cancel`, { body: { reason: "otel iptali" }, timeoutMs: CREATE_TIMEOUT_MS }));
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  return (
    <section className="card stack" aria-labelledby="ot-cancel">
      <h2 id="ot-cancel">İptal</h2>
      {!open ? (
        <div><button type="button" className="btn secondary" disabled={busy} onClick={() => void ask()}>Rezervasyonu iptal et</button></div>
      ) : (
        <>
          <p>
            {unpaid ? "Ödenmemiş rezervasyon silinir; ücret alınmaz." : Number(preview?.refund_amount) > 0
              ? `Otelin kartına ${eur(preview!.refund_amount, preview!.currency)} iade edilir (%${preview!.refund_percent}). Misafire iptal bildirilir; ödediği tutarı siz geri verirsiniz.`
              : "Bu saatte iptalde iade yapılmaz. Misafire iptal bildirilir."}
          </p>
          <div className="row">
            <button type="button" className="btn danger" disabled={busy} onClick={() => void confirm()}>{busy ? "İptal ediliyor…" : "Evet, iptal et"}</button>
            <button type="button" className="btn secondary" disabled={busy} onClick={() => setOpen(false)}>Vazgeç</button>
          </div>
        </>
      )}
      {error && <p className="field-error" role="alert">{error}</p>}
    </section>
  );
}

function Detail() {
  const { me, guestView } = usePartner();
  const params = useSearchParams();
  const code = (params.get("kod") ?? "").toUpperCase();
  const [booking, setBooking] = useState<PartnerBooking | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setBooking(await papi<PartnerBooking>(`partner/bookings/${encodeURIComponent(code)}`));
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, [code]);
  useEffect(() => void load(), [load]);

  if (error && !booking) return <p className="alert error" role="alert">{error} <Link href="/rezervasyonlar">Rezervasyonlara dön</Link></p>;
  if (!booking) return <LoadingState label="Rezervasyon yükleniyor" />;
  return (
    <div className="stack dp-stack">
      <section className="card stack" aria-labelledby="ot-summary">
        <div className="row spread">
          <h2 id="ot-summary">{booking.guest_name}</h2>
          <span className={`badge ${bookingTone(booking.status)}`}>{BOOKING_STATUS[booking.status] ?? booking.status}</span>
        </div>
        <dl className="summary">
          {booking.legs.map((leg) => (
            <div key={leg.id} className="ot-pair">
              <dt>{booking.is_round_trip ? (leg.leg_order === 1 ? "Gidiş" : "Dönüş") : "Yolculuk"}</dt>
              <dd>
                <strong>{when(leg.pickup_at)}</strong>
                <span>{leg.pickup_address || leg.pickup_region.name} → {leg.dropoff_address || leg.dropoff_region.name}</span>
                {leg.flight && <span className="muted">Uçuş {leg.flight.flight_no}</span>}
                {leg.driver && <span className="muted">Şoför {leg.driver.first_name}, {leg.driver.vehicle}, {leg.driver.plate}</span>}
              </dd>
            </div>
          ))}
          <div className="ot-pair"><dt>Araç</dt><dd>{booking.vehicle_name}, {booking.passenger_count} yolcu, {booking.luggage_count} bagaj</dd></div>
          <div className="ot-pair"><dt>Misafir telefonu</dt><dd className="tabular">{booking.guest_phone}</dd></div>
          {booking.note && <div className="ot-pair"><dt>Not</dt><dd>{booking.note}</dd></div>}
          {me.role === "manager" && <div className="ot-pair"><dt>Yapan</dt><dd>{booking.created_by}</dd></div>}
          <div className="ot-pair"><dt>Rezervasyon kodu</dt><dd className="tabular">{booking.booking_code}</dd></div>
        </dl>
        {booking.status !== "iptal" && <Prices cost={booking.cost} sale={booking.sale_price} earning={booking.earning} currency={booking.currency} guestView={guestView} />}
        {booking.status === "iptal" && !guestView && Number(booking.refunded) > 0 && <p>Otelin kartına iade: <strong className="tabular">{eur(booking.refunded, booking.currency)}</strong></p>}
      </section>
      {booking.status === "odeme_bekliyor" && <Payment booking={booking} failed={params.get("sonuc") === "fail"} onChange={load} />}
      {booking.cancellable && <Cancel booking={booking} onDone={setBooking} />}
    </div>
  );
}

export default function Page() {
  return <PartnerFrame title="Rezervasyon"><Suspense><Detail /></Suspense></PartnerFrame>;
}
