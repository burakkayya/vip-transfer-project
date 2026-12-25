"use client";

import { useState } from "react";
import PlaceInput, { placeBody, type PlaceValue, type Region } from "@/components/PlaceInput";
import { ErrorBox, Field, Msg, useAction, useData } from "@/components/ui";
import { api } from "@/lib/api";
import { dt, isoToLocal, localToIso, money } from "@/lib/format";

interface Catalog {
  regions: Region[];
  vehicle_types: { code: string; name: string; capacity: number }[];
}

interface Preview {
  old_price: string;
  new_price: string;
  difference: string;
  currency: string;
}

export interface ChangeLeg {
  id: string;
  leg_order: number;
  pickup_at: string;
  status: string;
}

export const CHANGEABLE = ["beklemede", "atandi", "yolda", "vardi"];

/**
 * K-103: müşteri isteğiyle yolculuk değişikliği. Yola çıkılmadan her bilgi; şoför yoldayken ya da alıştayken yalnızca
 * araç tipi ve kişi sayısı değişir (grup sığmadı), sonra iş "Başka şoföre ver" ile büyük araca geçer.
 */
export default function BookingChange(props: {
  bookingId: string;
  leg: ChangeLeg;
  daily: boolean;
  vehicleCode: string;
  passengerCount: number;
  /** Şoförün bildirdiği toplam kişi sayısı (araca sığmadıysa). */
  requestedCount?: number | null;
  onClose: () => void;
  onDone: (text: string) => void;
}) {
  const { leg } = props;
  const catalog = useData<Catalog>("admin/booking-catalog");
  const action = useAction();
  const started = !["beklemede", "atandi"].includes(leg.status);
  const [at, setAt] = useState(isoToLocal(leg.pickup_at));
  const [vehicle, setVehicle] = useState(props.vehicleCode);
  const [count, setCount] = useState(String(props.requestedCount ?? props.passengerCount));
  const [editPlaces, setEditPlaces] = useState(false);
  const [pickup, setPickup] = useState<PlaceValue | null>(null);
  const [dropoff, setDropoff] = useState<PlaceValue | null>(null);
  const [reason, setReason] = useState("");
  const [charge, setCharge] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);

  const change = {
    ...(at && at !== isoToLocal(leg.pickup_at) ? { pickup_at: localToIso(at) } : {}),
    ...(pickup ? { pickup: placeBody(pickup) } : {}),
    ...(dropoff ? { dropoff: placeBody(dropoff) } : {}),
    ...(vehicle !== props.vehicleCode ? { vehicle_type_code: vehicle } : {}),
    ...(Number(count) !== props.passengerCount ? { passenger_count: Number(count) } : {}),
  };
  const empty = Object.keys(change).length === 0;
  const chargeValue = Number(charge.replace(",", "."));
  const chargeOk = charge.trim() === "" || chargeValue > 0;
  const base = `admin/bookings/${props.bookingId}/legs/${leg.id}/change`;

  /** Bir alan değişince eski fiyat farkı geçersizdir. */
  function edit<T>(set: (v: T) => void) {
    return (v: T) => {
      set(v);
      setPreview(null);
      setCharge("");
    };
  }

  async function compute() {
    await action.run(async () => {
      const p = await api<Preview>(`${base}/preview`, { body: change });
      setPreview(p);
      setCharge(Number(p.difference) > 0 ? p.difference : "");
    });
  }

  async function submit() {
    const ok = await action.run(() => api(base, {
      body: { ...change, reason: reason.trim(), charge_amount: charge.trim() ? chargeValue.toFixed(2) : null },
    }));
    if (!ok) return;
    props.onDone(started
      ? "Araç tipi değişti. Şimdi \"Başka şoföre ver\" ile büyük aracı gönderin."
      : "Yolculuk değişti, müşteriye bildirildi.");
  }

  return (
    <section className="card stack" aria-labelledby="booking-change">
      <div className="row spread">
        <h2 id="booking-change" style={{ margin: 0 }}>
          {props.daily ? `${leg.leg_order}. günü değiştir` : `${leg.leg_order}. yolculuğu değiştir`} · {dt(leg.pickup_at)}
        </h2>
        <button className="btn link" type="button" onClick={props.onClose}>Kapat</button>
      </div>
      <p className="hint">
        {started
          ? "Şoför yola çıktığı için yalnızca araç tipi ve kişi sayısı değişir. İş, siz başka şoföre verene kadar şu anki şoförde kalır."
          : "Müşteriye ve şoföre haber gider; şoför yeni saate uymuyorsa iş havuza döner. İade koşulları ilk alış saatine göre kalır."}
      </p>
      <ErrorBox error={catalog.error} />
      <Msg message={action.message} />
      <div className="row end hints-flow">
        {!started && (
          <Field label="Alış zamanı (Türkiye saati)">
            <input type="datetime-local" value={at} onChange={(e) => edit(setAt)(e.target.value)} />
          </Field>
        )}
        <Field label="Araç tipi" hint="Rezervasyondaki bütün yolculuklar için değişir">
          <select value={vehicle} onChange={(e) => edit(setVehicle)(e.target.value)}>
            {(catalog.data?.vehicle_types ?? []).map((v) => (
              <option key={v.code} value={v.code}>{v.name} ({v.capacity} kişi)</option>
            ))}
          </select>
        </Field>
        <Field label="Kişi sayısı" hint="Artarsa müşteriye kimlik formu gider">
          <input type="number" min={props.passengerCount} max={60} value={count} onChange={(e) => edit(setCount)(e.target.value)} />
        </Field>
      </div>
      {!started && !editPlaces && (
        <div>
          <button className="btn secondary small" type="button" onClick={() => setEditPlaces(true)}>Adresi değiştir</button>
        </div>
      )}
      {editPlaces && catalog.data && (
        <>
          <p className="hint">Yalnızca değişen adresi seçin; boş bırakılan aynı kalır.</p>
          <PlaceInput label="Yeni alış noktası" regions={catalog.data.regions} value={pickup} onChange={edit(setPickup)} />
          {!props.daily && (
            <PlaceInput label="Yeni varış noktası" regions={catalog.data.regions} value={dropoff} onChange={edit(setDropoff)} />
          )}
        </>
      )}
      <div className="row">
        <button className="btn secondary" type="button" disabled={action.busy || empty} onClick={() => void compute()}>
          Fiyat farkını hesapla
        </button>
        {preview && (
          <span role="status">
            {Number(preview.difference) === 0
              ? "Fiyat farkı yok."
              : `Bugünkü fiyatla eski ${money(preview.old_price, preview.currency)}, yeni ${money(preview.new_price, preview.currency)}; fark ${money(preview.difference, preview.currency)}.`}
          </span>
        )}
      </div>
      {preview && (
        <>
          <div className="row end">
            <Field label={`Müşteriden istenecek fark (${preview.currency})`} hint="Boş bırakırsanız ek ödeme istenmez">
              <input inputMode="decimal" value={charge} onChange={(e) => setCharge(e.target.value)} />
            </Field>
            <div style={{ flex: 1, minWidth: 240 }}>
              <Field label="Gerekçe (zorunlu, denetim kaydına yazılır)">
                <input value={reason} maxLength={255} onChange={(e) => setReason(e.target.value)} />
              </Field>
            </div>
          </div>
          <div className="row">
            <button className="btn" type="button" onClick={() => void submit()}
              disabled={action.busy || empty || !chargeOk || reason.trim().length < 3}>
              Değişikliği kaydet
            </button>
          </div>
        </>
      )}
    </section>
  );
}
