"use client";

import Link from "next/link";
import { useState } from "react";
import { ErrorBox, Msg, PageHead, Table, useAction, useData, usePager } from "@/components/ui";
import { api, withQuery } from "@/lib/api";
import { dt } from "@/lib/format";

interface Row {
  leg_id: string;
  booking_id: string;
  booking_code: string;
  leg_order: number;
  route: string;
  pickup_at: string;
  arrived_at: string | null;
  no_show_at: string;
  driver_name: string | null;
  total_amount: string;
  /** K-95: Standart pakette şirkette kalan kapora; şoföre en çok bu kadar ödenir. */
  deposit?: string | null;
  currency: string;
  driver_share: string;
  /** "prepaid": günlük kiralamada nakit ilk gün verilmişti, karar gerekmedi. */
  resolution: "paid" | "rejected" | "prepaid" | null;
  resolved_at: string | null;
  paid_amount: string | null;
}

const SYMBOL: Record<string, string> = { EUR: "€", TRY: "₺" };

/**
 * K-88: sürücüye nakit ödenecek işte yolcu gelmedi. Para alınmadığı için hakediş oluşmaz; operasyon rezervasyon
 * detayındaki olay konumlarına ve bekleme süresine bakıp sürücüye ödeme (en çok sürücü payı) ya da ret kararı verir.
 */
export default function CashNoShowsPage() {
  const [resolved, setResolved] = useState(false);
  const { limit, offset, setOffset, pager } = usePager();
  const { data, error, reload } = useData<Row[]>(withQuery("admin/cash-no-shows", { resolved: resolved || undefined, limit, offset }));
  const action = useAction();
  const [amounts, setAmounts] = useState<Record<string, string>>({});
  const [reasons, setReasons] = useState<Record<string, string>>({});

  async function decide(r: Row, decision: "pay" | "reject") {
    const reason = (reasons[r.leg_id] ?? "").trim();
    const amount = (amounts[r.leg_id] ?? "").trim().replace(",", ".");
    const ok = await action.run(
      () => api(`admin/cash-no-shows/${r.leg_id}`, { body: { decision, reason, amount: decision === "pay" ? amount : null } }),
      decision === "pay" ? `${r.booking_code}: sürücü hakedişine ${amount} ${SYMBOL[r.currency] ?? r.currency} eklendi.` : `${r.booking_code}: ödeme yapılmadı.`,
    );
    if (ok) void reload();
  }

  return (
    <div className="stack">
      <PageHead title="Nakit iş, yolcu gelmedi" />
      <p className="muted">
        Yolcu sürücüye nakit ödeyecekti ama gelmedi; para alınmadığı için sürücüye hakediş oluşmadı. Rezervasyon
        detayından varış ve bekleme kayıtlarına bakın, sürücüye ödeme yapılıp yapılmayacağına karar verin. Ödeme en çok
        sürücünün bu işteki payı kadar (Standart pakette yanan kapora kadar) olur ve bir sonraki hakediş ödemesine eklenir.
      </p>
      <div className="card row">
        <button className={`btn small${resolved ? " secondary" : ""}`} type="button" onClick={() => { setResolved(false); setOffset(0); }}>Karar bekleyenler</button>
        <button className={`btn small${resolved ? "" : " secondary"}`} type="button" onClick={() => { setResolved(true); setOffset(0); }}>Karar verilenler</button>
      </div>
      <Msg message={action.message} />
      <ErrorBox error={error} />
      <Table
        rows={data}
        rowKey={(r) => r.leg_id}
        empty={resolved ? "Karar verilmiş kayıt yok." : "Karar bekleyen kayıt yok."}
        columns={[
          { key: "code", title: "Kod", render: (r) => <Link href={`/bookings/${r.booking_id}`} className="mono">{r.booking_code}</Link> },
          { key: "route", title: "Rota", render: (r) => <>{r.route}{r.leg_order > 1 && <div className="hint">{r.leg_order}. bacak</div>}</> },
          { key: "driver", title: "Sürücü", render: (r) => r.driver_name ?? "—" },
          { key: "pickup", title: "Alış", render: (r) => dt(r.pickup_at) },
          { key: "wait", title: "Vardı / gelmedi", render: (r) => <>{dt(r.arrived_at)}<div className="hint">{dt(r.no_show_at)}</div></> },
          {
            key: "share",
            title: "Tutar / sürücü payı",
            align: "right",
            render: (r) => <span className="mono">{r.total_amount} / {r.driver_share} {SYMBOL[r.currency] ?? r.currency}{r.deposit && <span className="hint"><br />Yanan kapora: {r.deposit}</span>}</span>,
          },
          {
            key: "act",
            title: resolved ? "Karar" : "",
            render: (r) =>
              r.resolution ? (
                <span className={`badge${r.resolution === "paid" ? " ok" : ""}`}>
                  {r.resolution === "paid" ? `Ödendi: ${r.paid_amount} ${SYMBOL[r.currency] ?? r.currency}` : r.resolution === "prepaid" ? "Nakit önceden verilmişti" : "Ödeme yok"}
                </span>
              ) : (
                <div className="row">
                  <input aria-label="Ödenecek tutar" inputMode="decimal" placeholder={`En çok ${r.driver_share}`} style={{ width: 110 }}
                    value={amounts[r.leg_id] ?? ""} onChange={(e) => setAmounts({ ...amounts, [r.leg_id]: e.target.value })} />
                  <input aria-label="Gerekçe" placeholder="Gerekçe (en az 10 karakter)" style={{ width: 200 }}
                    value={reasons[r.leg_id] ?? ""} onChange={(e) => setReasons({ ...reasons, [r.leg_id]: e.target.value })} />
                  <button className="btn small" disabled={action.busy || (reasons[r.leg_id] ?? "").trim().length < 10 || !(amounts[r.leg_id] ?? "").trim()}
                    onClick={() => decide(r, "pay")}>Öde</button>
                  <button className="btn small danger" disabled={action.busy || (reasons[r.leg_id] ?? "").trim().length < 10}
                    onClick={() => decide(r, "reject")}>Ödeme yok</button>
                </div>
              ),
          },
        ]}
      />
      {pager(data?.length)}
    </div>
  );
}
