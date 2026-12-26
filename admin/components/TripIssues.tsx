"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, ErrorBox, Field, Msg, Table, useAction, useData } from "@/components/ui";
import { api } from "@/lib/api";
import { dt, money } from "@/lib/format";
import { LEG_STATUS } from "@/lib/labels";

/** K-101: şoförün bildirdiği sorunlar, işi bırakma istekleri ve alıştaki fazla yolcu. */
export interface TripIssue {
  id: string;
  kind: string;
  reason: string | null;
  note: string | null;
  created_at: string;
  passenger_count: number | null;
  lat: string | null;
  lng: string | null;
  driver_id: string;
  driver_name: string;
  leg_id: string;
  leg_status: string;
  booking_id: string;
  booking_code: string;
  pickup_at: string;
  pickup: string;
  dropoff: string;
}

const KIND: Record<string, string> = {
  breakdown: "Araç arızalandı",
  accident: "Kaza",
  delay: "Gecikecek",
  other: "Başka sorun",
  release_request: "İşi bırakmak istiyor",
  extra_passengers: "Fazla yolcu",
};
const REASON: Record<string, string> = {
  vehicle: "araç sorunu", health: "sağlık", schedule: "program çakışması", other: "diğer",
};
export const EN_ROUTE = ["yolda", "vardi", "basladi"];

export function TripIssueList({ onChanged, refreshKey = 0 }: { onChanged: () => void; refreshKey?: number }) {
  const issues = useData<TripIssue[]>("admin/trip-issues");
  const [replacing, setReplacing] = useState<string | null>(null);
  const action = useAction();
  const { reload } = issues;

  useEffect(() => {
    const id = setInterval(() => void reload(), 20_000);
    return () => clearInterval(id);
  }, [reload]);
  useEffect(() => {
    if (refreshKey) void reload();
  }, [refreshKey, reload]);

  async function resolve(issue: TripIssue, act: "done" | "reject" | "release_to_pool", success: string) {
    if (await action.run(() => api(`admin/trip-issues/${issue.id}/resolve`, { body: { action: act } }), success)) {
      void reload();
      onChanged();
    }
  }

  if (!issues.error && !action.message && !issues.data?.length) return null;
  return (
    <section className="stack" aria-labelledby="trip-issues">
      <h2 id="trip-issues" style={{ margin: 0 }}>Şoför bildirimleri</h2>
      <ErrorBox error={issues.error} />
      <Msg message={action.message} />
      <Table
        rows={issues.data}
        rowKey={(i) => i.id}
        empty="Açık bildirim yok."
        columns={[
          { key: "kind", title: "Bildirim", render: (i) => (
            <>
              <span className={`badge ${["breakdown", "accident"].includes(i.kind) ? "danger" : "warn"}`}>{KIND[i.kind] ?? i.kind}</span>
              <div className="hint">
                {[dt(i.created_at), i.reason && REASON[i.reason], i.passenger_count && `${i.passenger_count} kişi`].filter(Boolean).join(" · ")}
              </div>
            </>
          ) },
          { key: "note", title: "Not ve konum", render: (i) => (
            <>
              {i.note ?? (i.lat ? null : "—")}
              {i.lat && i.lng && (
                <div>
                  <a href={`https://www.google.com/maps/search/?api=1&query=${i.lat},${i.lng}`} target="_blank" rel="noreferrer">Haritada aç</a>
                </div>
              )}
            </>
          ) },
          { key: "trip", title: "Yolculuk", render: (i) => (
            <>
              <Link href={`/bookings/${i.booking_id}`} className="mono">{i.booking_code}</Link> · {dt(i.pickup_at)}
              <div className="hint">{i.pickup} → {i.dropoff}</div>
            </>
          ) },
          { key: "driver", title: "Şoför", render: (i) => (
            <>
              <Link href={`/drivers/${i.driver_id}`}>{i.driver_name}</Link>
              <div><Badge value={i.leg_status} labels={LEG_STATUS} /></div>
            </>
          ) },
          { key: "act", title: "", render: (i) => (
            <div className="row">
              {EN_ROUTE.includes(i.leg_status) && i.kind !== "extra_passengers" && (
                <button className="btn small" onClick={() => setReplacing(i.leg_id)}>Başka şoföre ver</button>
              )}
              {i.kind === "extra_passengers" && (
                <Link className="btn small" href={`/bookings/${i.booking_id}?change=${i.leg_id}&people=${i.passenger_count ?? ""}`}>
                  Büyük araca geçir
                </Link>
              )}
              {i.leg_status === "atandi" && i.kind !== "extra_passengers" && (
                <button className="btn small" disabled={action.busy}
                  onClick={() => void resolve(i, "release_to_pool", "İş havuza döndü, uygun şoförlere bildiriliyor.")}>
                  Havuza döndür
                </button>
              )}
              {i.kind === "release_request" ? (
                <button className="btn secondary small" disabled={action.busy}
                  onClick={() => void resolve(i, "reject", "Şoföre işin kendisinde kaldığı bildirildi.")}>
                  İsteği reddet
                </button>
              ) : (
                <button className="btn secondary small" disabled={action.busy}
                  onClick={() => void resolve(i, "done", "Bildirim kapatıldı.")}>
                  Çözüldü
                </button>
              )}
            </div>
          ) },
        ]}
      />
      {replacing && (
        <ReplaceDriver legId={replacing} onClose={() => setReplacing(null)}
          onDone={() => { setReplacing(null); void reload(); onChanged(); }} />
      )}
    </section>
  );
}

interface ReplaceInfo {
  booking_code: string;
  status: string;
  driver_name: string;
  net: string;
  currency: string;
  location_known: boolean;
  candidates: { driver_id: string; driver_name: string; is_online: boolean; vehicle_id: string; plate: string; vehicle: string }[];
}

/** Yoldaki işin şoförünü değiştirir. Yolcu araçtaysa kalan yolu yeni şoför tamamlar, kazanç payını personel yazar. */
export function ReplaceDriver({ legId, onClose, onDone }: { legId: string; onClose: () => void; onDone: () => void }) {
  const info = useData<ReplaceInfo>(`admin/dispatch/legs/${legId}/replacement`);
  const action = useAction();
  const [choice, setChoice] = useState("");
  const [reason, setReason] = useState("");
  const [share, setShare] = useState("");
  const [point, setPoint] = useState("");
  const d = info.data;
  const onBoard = d?.status === "basladi";
  const shareValue = Number(share.replace(",", "."));
  const shareOk = !onBoard || (share.trim() !== "" && shareValue >= 0 && shareValue <= Number(d?.net ?? 0));
  const coords = point.split(",").map((x) => Number(x.trim()));
  const pointOk = coords.length === 2 && coords.every((x) => Number.isFinite(x)) && point.trim() !== "";
  const needsPoint = onBoard && d !== null && !d.location_known;
  const [driverId, vehicleId] = choice.split("|");

  async function submit() {
    const ok = await action.run(() => api(`admin/dispatch/legs/${legId}/replace-driver`, {
      body: {
        driver_id: driverId, vehicle_id: vehicleId, reason: reason.trim(),
        previous_driver_share: onBoard ? shareValue.toFixed(2) : null,
        ...(pointOk ? { lat: coords[0], lng: coords[1] } : {}),
      },
    }));
    if (ok) onDone();
  }

  return (
    <div className="card stack">
      <div className="row spread">
        <h2 style={{ margin: 0 }}>Başka şoföre ver{d && ` · ${d.booking_code}`}</h2>
        <button className="btn link" onClick={onClose}>Kapat</button>
      </div>
      <ErrorBox error={info.error} />
      <Msg message={action.message} />
      {d && (
        <>
          <p className="hint">
            Şu anki şoför: {d.driver_name}. {onBoard
              ? "Yolcu araçta; yeni şoför yolcuyu aracın bulunduğu yerden alır ve kalan yolu tamamlar. Müşteriden ek ücret alınmaz."
              : "Yeni şoför yolcuyu alış noktasından alır."} Müşteriye yeni şoförün bilgisi, eski şoföre işin alındığı bildirilir.
          </p>
          <Field label="Yeni şoför">
            <select value={choice} onChange={(e) => setChoice(e.target.value)}>
              <option value="">{d.candidates.length ? "Seçin" : "Uygun şoför yok"}</option>
              {d.candidates.map((c) => (
                <option key={c.driver_id + c.vehicle_id} value={`${c.driver_id}|${c.vehicle_id}`}>
                  {c.driver_name} · {c.vehicle} · {c.plate}{c.is_online ? " · çevrimiçi" : ""}
                </option>
              ))}
            </select>
          </Field>
          {onBoard && (
            <Field label={`Önceki şoföre ödenecek net pay (${d.currency})`}
              hint={`Bu işin şoför kazancı ${money(d.net, d.currency)}. Kalanı yeni şoföre yazılır; pay yoksa 0 girin.`}>
              <input inputMode="decimal" value={share} onChange={(e) => setShare(e.target.value)} />
            </Field>
          )}
          {needsPoint && (
            <Field label="Aracın konumu (enlem, boylam)" hint="Şoförün konumu alınamadı. Örnek: 36.8841, 30.7056">
              <input value={point} onChange={(e) => setPoint(e.target.value)} />
            </Field>
          )}
          <Field label="Gerekçe (denetim kaydına yazılır)">
            <input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
          </Field>
          <div className="row">
            <button className="btn" onClick={() => void submit()}
              disabled={action.busy || !choice || reason.trim().length < 3 || !shareOk || (needsPoint && !pointOk)}>
              Şoförü değiştir
            </button>
          </div>
        </>
      )}
    </div>
  );
}
