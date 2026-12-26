"use client";

import Link from "next/link";
import { useEffect } from "react";
import { useCan } from "@/components/Shell";
import { Badge, ErrorBox, Msg, Table, useAction, useData } from "@/components/ui";
import { api } from "@/lib/api";
import { dt, money } from "@/lib/format";

/** K-103: sonradan istenen ödeme (günlük kiralamada paket aşımı, değişikliğin fiyat farkı). */
export interface Charge {
  id: string;
  leg_id: string;
  kind: string;
  status: string;
  amount: string;
  currency: string;
  extra_hours: number | null;
  extra_km: number | null;
  note: string | null;
  created_at: string;
  paid_at: string | null;
}

interface PendingCharge extends Charge {
  booking_id: string;
  booking_code: string;
  day: number;
  pickup_at: string;
  km_reported: boolean;
}

const KIND: Record<string, string> = { daily_overage: "Paket aşımı", change_difference: "Değişiklik farkı" };
const STATUS: Record<string, string> = {
  onay_bekliyor: "Onay bekliyor",
  odeme_bekliyor: "Ödeme bekliyor",
  odendi: "Ödendi",
  iptal: "İptal",
  iade: "İade edildi",
};

const usage = (c: Charge) => (c.kind === "daily_overage" ? `${c.extra_hours ?? 0} sa, ${c.extra_km ?? 0} km` : c.note ?? "—");

function useChargeActions(onChanged: () => void) {
  const action = useAction();
  async function approve(c: Charge) {
    const raw = prompt(`Müşteriye ödeme bağlantısı gider. Tutarı (${c.currency}) onaylayın ya da düşürün:`, c.amount);
    if (raw === null) return;
    const amount = Number(raw.replace(",", "."));
    if (!(amount > 0)) {
      action.setMessage({ ok: false, text: "Geçerli bir tutar yazın." });
      return;
    }
    if (await action.run(() => api(`admin/charges/${c.id}/approve`, { body: { amount: amount.toFixed(2) } }),
      "Onaylandı, müşteriye ödeme bağlantısı gönderildi.")) onChanged();
  }
  async function close(c: Charge, act: "cancel" | "refund") {
    const why = prompt(act === "cancel"
      ? `${money(c.amount, c.currency)} müşteriden istenmeyecek. Gerekçe:`
      : `${money(c.amount, c.currency)} müşteriye iade edilecek. Gerekçe:`);
    if (!why || why.trim().length < 3) return;
    if (await action.run(() => api(`admin/charges/${c.id}/${act}`, { body: { reason: why.trim() } }),
      act === "cancel" ? "Ek ödeme iptal edildi." : "İade başlatıldı.")) onChanged();
  }
  return { action, approve, close };
}

function ChargeButtons({ c, actions }: { c: Charge; actions: ReturnType<typeof useChargeActions> }) {
  const can = useCan();
  const { action, approve, close } = actions;
  return (
    <div className="row">
      {c.status === "onay_bekliyor" && can("operasyon") && (
        <button className="btn small" type="button" disabled={action.busy} onClick={() => void approve(c)}>Onayla</button>
      )}
      {["onay_bekliyor", "odeme_bekliyor"].includes(c.status) && can("operasyon") && (
        <button className="btn small secondary" type="button" disabled={action.busy} onClick={() => void close(c, "cancel")}>
          İsteme
        </button>
      )}
      {c.status === "odendi" && can("operasyon", "muhasebe") && (
        <button className="btn small secondary" type="button" disabled={action.busy} onClick={() => void close(c, "refund")}>
          İade et
        </button>
      )}
    </div>
  );
}

/** Rezervasyon detayındaki ek ödemeler. */
export function ChargeList(props: { charges: Charge[]; legNo: (id: string) => number | string; onChanged: () => void }) {
  const actions = useChargeActions(props.onChanged);
  if (!props.charges.length) return null;
  return (
    <>
      <h2>Ek ödemeler</h2>
      <Msg message={actions.action.message} />
      <Table
        rows={props.charges}
        rowKey={(c) => c.id}
        columns={[
          { key: "leg", title: "#", render: (c) => props.legNo(c.leg_id) },
          { key: "kind", title: "Tür", render: (c) => KIND[c.kind] ?? c.kind },
          { key: "usage", title: "Açıklama", render: usage },
          { key: "amount", title: "Tutar", align: "right", render: (c) => money(c.amount, c.currency) },
          { key: "status", title: "Durum", render: (c) => <Badge value={c.status} labels={STATUS} /> },
          { key: "paid", title: "Ödeme zamanı", render: (c) => dt(c.paid_at) },
          { key: "act", title: "", render: (c) => <ChargeButtons c={c} actions={actions} /> },
        ]}
      />
    </>
  );
}

/** Eşleştirme ekranında onay bekleyen günlük kiralama aşımları; yoksa hiçbir şey göstermez. */
export function PendingCharges() {
  const pending = useData<PendingCharge[]>("admin/charges/pending");
  const { reload } = pending;
  const actions = useChargeActions(() => void reload());
  useEffect(() => {
    const id = setInterval(() => void reload(), 60_000);
    return () => clearInterval(id);
  }, [reload]);
  if (!pending.error && !actions.action.message && !pending.data?.length) return null;
  return (
    <section className="stack" aria-labelledby="pending-charges">
      <h2 id="pending-charges" style={{ margin: 0 }}>Onay bekleyen paket aşımları</h2>
      <ErrorBox error={pending.error} />
      <Msg message={actions.action.message} />
      <Table
        rows={pending.data}
        rowKey={(c) => c.id}
        empty="Onay bekleyen aşım yok."
        columns={[
          { key: "code", title: "Rezervasyon", render: (c) => (
            <>
              <Link href={`/bookings/${c.booking_id}`} className="mono">{c.booking_code}</Link> · {c.day}. gün
              <div className="hint">{dt(c.pickup_at)}</div>
            </>
          ) },
          { key: "usage", title: "Aşım", render: (c) => (
            <>
              {usage(c)}
              {!c.km_reported && <div className="hint">Şoför kilometreyi henüz girmedi</div>}
            </>
          ) },
          { key: "amount", title: "Tutar", align: "right", render: (c) => money(c.amount, c.currency) },
          { key: "act", title: "", render: (c) => <ChargeButtons c={c} actions={actions} /> },
        ]}
      />
    </section>
  );
}
