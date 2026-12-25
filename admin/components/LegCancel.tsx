"use client";

import { useState } from "react";
import { Field, Msg, Select, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { money } from "@/lib/format";
import { CANCEL_SOURCE } from "@/lib/labels";

interface LegRefund {
  refund_percent: number;
  refund_amount: string;
  discount_removed: string;
  currency: string;
}

/** K-79, K-103: günlük kiralamada tek gün, gidiş-dönüşte tek yön iptali. İade o yolculuğun kendi saatine göredir. */
export default function LegCancel(props: {
  bookingId: string;
  daily: boolean;
  /** Başlamamış yolculuklar; en az iki tane varken gösterilir (sonuncusu rezervasyon iptaliyle kapanır). */
  legs: { id: string; no: number }[];
  onChanged: () => void;
}) {
  const action = useAction();
  const [legId, setLegId] = useState("");
  const [reason, setReason] = useState("");
  const [source, setSource] = useState("");
  const [override, setOverride] = useState("");
  const [preview, setPreview] = useState<LegRefund | null>(null);
  const name = (no: number) => (props.daily ? `${no}. gün` : `${no}. yolculuk`);
  const base = `admin/bookings/${props.bookingId}/legs/${legId}`;
  const badPercent = override !== "" && !(Number(override) >= 0 && Number(override) <= 100);

  async function select(id: string) {
    setLegId(id);
    setPreview(null);
    if (!id) return;
    await action.run(async () => {
      setPreview(await api<LegRefund>(`admin/bookings/${props.bookingId}/legs/${id}/cancellation`));
    });
  }

  async function cancel() {
    const leg = props.legs.find((x) => x.id === legId);
    if (!leg || !confirm(`${name(leg.no)} iptal edilsin mi? Atanmış sürücüye iptal bildirimi gider.`)) return;
    const ok = await action.run(
      () => api(`${base}/cancel`, { body: { reason: reason.trim(), refund_percent: override === "" ? null : Number(override), source } }),
      `${name(leg.no)} iptal edildi.`,
    );
    if (ok) {
      setLegId("");
      setReason("");
      setSource("");
      setOverride("");
      setPreview(null);
      props.onChanged();
    }
  }

  return (
    <div className="stack">
      <h3>{props.daily ? "Tek gün iptali" : "Tek yön iptali"}</h3>
      <Msg message={action.message} />
      <div className="row end">
        <Field label={props.daily ? "Gün" : "Yolculuk"}>
          <Select value={legId} onChange={(v) => void select(v)} empty="Seçin"
            options={Object.fromEntries(props.legs.map((x) => [x.id, name(x.no)]))} />
        </Field>
        <div style={{ flex: 1, minWidth: 240 }}>
          <Field label="Gerekçe (zorunlu, denetim kaydına yazılır)" hint="En az 3 karakter">
            <input value={reason} maxLength={500} required onChange={(e) => setReason(e.target.value)} />
          </Field>
        </div>
        <Field label="İptal kimden kaynaklandı">
          <Select value={source} onChange={setSource} empty="Seçin" options={CANCEL_SOURCE} />
        </Field>
        <Field label="İade oranı (%)"
          hint={badPercent ? "0 ile 100 arasında olmalı" : source === "company" ? "Boş: tamamı iade edilir" : "Boş: kendi başlangıç saatine göre politika"}>
          <input type="number" min={0} max={100} value={override} onChange={(e) => setOverride(e.target.value)} />
        </Field>
        <button className="btn danger" type="button" onClick={() => void cancel()}
          disabled={action.busy || !legId || !source || reason.trim().length < 3 || badPercent}>
          {props.daily ? "Günü iptal et" : "Yolculuğu iptal et"}
        </button>
      </div>
      {preview && (
        <p className="hint" role="status">
          Politika iadesi: {money(preview.refund_amount, preview.currency)} (%{preview.refund_percent})
          {Number(preview.discount_removed) > 0 &&
            `. Kalan yolculuk tek yön olduğu için ${money(preview.discount_removed, preview.currency)} gidiş-dönüş indirimi düşüldü.`}
        </p>
      )}
    </div>
  );
}
