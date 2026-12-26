"use client";

import { useState } from "react";
import { Badge, ErrorBox, Field, Msg, PageHead, Select, Table, useAction, useData, usePager } from "@/components/ui";
import { api, download, withQuery } from "@/lib/api";
import { dt, money } from "@/lib/format";
import { LEDGER_STATUS, PAYOUT_STATUS } from "@/lib/labels";

// Hakediş türü: yolculuk, bahşiş (K-75), nakit işte yolcu gelmedi ödemesi (K-88).
const LEDGER_KIND: Record<string, string> = { trip: "Yolculuk", tip: "Bahşiş", no_show: "Yolcu gelmedi", relay: "Yarım kalan yolculuk payı", extra: "Ek ödeme" };

interface Entry {
  id: string;
  kind: string;
  driver_id: string;
  leg_id: string;
  gross: string;
  commission: string;
  net: string;
  currency: string;
  net_try: string | null;
  status: string;
  created_at: string;
  booking_id: string | null;
  booking_code: string | null;
  in_payout: boolean;
}
interface Payout { id: string; driver_id: string; total_try: string; status: string; paid_at: string | null; created_at: string }
/** Sürücüye nakit işlerde şirket payı (sürücü şirkete öder, dekontla kapatılır). */
interface Receivable {
  id: string;
  driver_id: string;
  driver_name: string;
  booking_id: string;
  booking_code: string;
  collected: string;
  amount: string;
  currency: string;
  status: string;
  reference: string | null;
  created_at: string;
  closed_at: string | null;
}
const RECEIVABLE_STATUS: Record<string, string> = { acik: "Açık", kapandi: "Kapandı", iptal: "İptal" };

/**
 * Ekran 12: sürücü hakedişleri ve ödeme dosyaları. Otomatik aktarım (split) açılana kadar
 * ödeme, banka toplu ödeme dosyasıyla yapılır ve burada "ödendi" işaretlenir.
 */
export default function PayoutsPage() {
  const [ledgerStatus, setLedgerStatus] = useState("beklemede");
  const { limit, offset, setOffset, pager } = usePager();
  const ledger = useData<Entry[]>(withQuery("admin/ledger", { status: ledgerStatus, limit, offset }));
  const payouts = useData<Payout[]>("admin/payouts");
  const [recStatus, setRecStatus] = useState("acik");
  const receivables = useData<Receivable[]>(withQuery("admin/receivables", { status: recStatus }));
  const [recRefs, setRecRefs] = useState<Record<string, string>>({});
  const action = useAction();
  const [refs, setRefs] = useState<Record<string, string>>({});
  const short = (id: string) => id.slice(0, 8);

  async function createPayouts() {
    if (!confirm("Bekleyen tüm hakedişler sürücü bazında ödeme kaydına dönüştürülsün mü?")) return;
    const ok = await action.run(async () => {
      const r = await api<Payout[]>("admin/payouts", { body: {} });
      action.setMessage({ ok: true, text: `${r.length} ödeme kaydı oluşturuldu.` });
    });
    if (ok) {
      void ledger.reload();
      void payouts.reload();
    }
  }

  async function markPaid(id: string) {
    const ok = await action.run(
      () => api(withQuery(`admin/payouts/${id}/mark-paid`, { provider_ref: refs[id] }), { body: {} }),
      "Ödendi olarak işaretlendi.",
    );
    if (ok) {
      void payouts.reload();
      void ledger.reload();
    }
  }

  async function closeReceivable(r: Receivable) {
    const reference = (recRefs[r.id] ?? "").trim();
    if (!reference) {
      action.setMessage({ ok: false, text: "Dekont veya makbuz numarası yazın." });
      return;
    }
    const ok = await action.run(
      () => api(`admin/receivables/${r.id}/close`, { body: { reference } }),
      "Sürücüden alınacak kaydı kapatıldı.",
    );
    if (ok) void receivables.reload();
  }

  // Nakit alınmadıysa (yolcu ödemeden ayrıldı vb.) alacak iptal edilir; tamamı nakit işte ödeme kaydı iade sayılır ve
  // fatura iptal olur. Standart pakette yalnızca alacak kapanır.
  async function cancelReceivable(r: Receivable) {
    const reason = prompt(`${r.booking_code}: alacak iptal edilecek (nakit alınmadı ya da müşteriye geri verildi). Gerekçe:`);
    if (!reason || reason.trim().length < 5) return;
    const ok = await action.run(
      () => api(`admin/receivables/${r.id}/cancel`, { body: { reason: reason.trim() } }),
      "Kayıt iptal edildi.",
    );
    if (ok) void receivables.reload();
  }

  // K-57: yalnızca henüz ödeme kaydına girmemiş bekleyen hakediş iptal edilir.
  async function cancelEntry(e: Entry) {
    const reason = prompt(`Hakediş iptal edilecek (${money(e.net, e.currency)}). Gerekçe:`);
    if (!reason || reason.trim().length < 3) return;
    const ok = await action.run(
      () => api(`admin/ledger/${e.id}/cancel`, { body: { reason: reason.trim() } }),
      "Hakediş iptal edildi.",
    );
    if (ok) {
      void ledger.reload();
      void payouts.reload();
    }
  }

  return (
    <div className="stack">
      <PageHead title="Sürücü hakedişleri">
        <button className="btn" onClick={createPayouts} disabled={action.busy}>Ödeme kayıtlarını oluştur</button>
        <button className="btn secondary" disabled={action.busy}
          onClick={() => action.run(() => download("admin/payouts/export.csv", "hakedis.csv"))}>
          Banka dosyası (CSV)
        </button>
      </PageHead>
      <p className="hint">Banka dosyası IBAN içerir; indirme denetim kaydına yazılır. EUR hakedişleri ödeme kaydı oluşturulurken güncel kurla TL&apos;ye çevrilir.</p>
      <Msg message={action.message} />

      <h2>Ödeme kayıtları</h2>
      <ErrorBox error={payouts.error} />
      <Table
        rows={payouts.data}
        rowKey={(p) => p.id}
        empty="Ödeme kaydı yok."
        columns={[
          { key: "id", title: "Kayıt", render: (p) => <span className="mono">{short(p.id)}</span> },
          { key: "driver", title: "Sürücü", render: (p) => <a href={`/drivers/${p.driver_id}`}>{short(p.driver_id)}</a> },
          { key: "total", title: "Toplam", align: "right", render: (p) => money(p.total_try, "TRY") },
          { key: "status", title: "Durum", render: (p) => <Badge value={p.status} labels={PAYOUT_STATUS} /> },
          { key: "created", title: "Oluşturma", render: (p) => dt(p.created_at) },
          { key: "paid", title: "Ödeme", render: (p) => dt(p.paid_at) },
          {
            key: "act",
            title: "",
            render: (p) => p.status === "beklemede" && (
              <div className="row">
                <input placeholder="Dekont / ref." style={{ width: 130 }} value={refs[p.id] ?? ""}
                  onChange={(e) => setRefs({ ...refs, [p.id]: e.target.value })} />
                <button className="btn small" disabled={action.busy} onClick={() => markPaid(p.id)}>Ödendi</button>
              </div>
            ),
          },
        ]}
      />

      <h2>Sürücüden alınacak (nakit işler)</h2>
      <p className="hint">Yolcunun sürücüye nakit ödediği işlerde şirket payı. Hakedişten düşülmez; sürücü öder, dekont numarasıyla kapatılır.</p>
      <div className="card row end">
        <Field label="Durum">
          <Select value={recStatus} onChange={setRecStatus} options={RECEIVABLE_STATUS} empty="Tümü" />
        </Field>
      </div>
      <ErrorBox error={receivables.error} />
      <Table
        rows={receivables.data}
        rowKey={(r) => r.id}
        empty="Kayıt yok."
        columns={[
          { key: "created", title: "Tarih", render: (r) => dt(r.created_at) },
          { key: "driver", title: "Sürücü", render: (r) => <a href={`/drivers/${r.driver_id}`}>{r.driver_name}</a> },
          { key: "booking", title: "Rezervasyon", render: (r) => <a href={`/bookings/${r.booking_id}`} className="mono">{r.booking_code}</a> },
          { key: "collected", title: "Tahsil edilen", align: "right", render: (r) => money(r.collected, r.currency) },
          { key: "amount", title: "Şirket payı", align: "right", render: (r) => money(r.amount, r.currency) },
          { key: "status", title: "Durum", render: (r) => <Badge value={r.status} labels={RECEIVABLE_STATUS} /> },
          {
            key: "act",
            title: "",
            render: (r) => r.status === "acik" ? (
              <div className="row">
                <input placeholder="Dekont / makbuz no" aria-label={`${r.booking_code} dekont numarası`} style={{ width: 150 }}
                  maxLength={100} value={recRefs[r.id] ?? ""} onChange={(e) => setRecRefs({ ...recRefs, [r.id]: e.target.value })} />
                <button className="btn small" disabled={action.busy} onClick={() => closeReceivable(r)}>Ödendi</button>
                <button className="btn small danger" disabled={action.busy} onClick={() => cancelReceivable(r)}>Nakit alınmadı</button>
              </div>
            ) : <span className="hint">{r.reference} · {dt(r.closed_at)}</span>,
          },
        ]}
      />

      <h2>Hakediş kayıtları</h2>
      <div className="card row end">
        <Field label="Durum">
          <Select value={ledgerStatus} onChange={(v) => { setLedgerStatus(v); setOffset(0); }} options={LEDGER_STATUS} empty="Tümü" />
        </Field>
      </div>
      <ErrorBox error={ledger.error} />
      <Table
        rows={ledger.data}
        rowKey={(e) => e.id}
        empty="Kayıt yok."
        columns={[
          { key: "created", title: "Tarih", render: (e) => dt(e.created_at) },
          { key: "kind", title: "Tür", render: (e) => LEDGER_KIND[e.kind.replace(/\d+$/, "")] ?? e.kind },
          { key: "driver", title: "Sürücü", render: (e) => <a href={`/drivers/${e.driver_id}`}>{short(e.driver_id)}</a> },
          {
            key: "booking",
            title: "Rezervasyon",
            render: (e) => (e.booking_id ? <a href={`/bookings/${e.booking_id}`} className="mono">{e.booking_code}</a> : "—"),
          },
          { key: "gross", title: "Brüt", align: "right", render: (e) => money(e.gross, e.currency) },
          { key: "comm", title: "Komisyon", align: "right", render: (e) => money(e.commission, e.currency) },
          { key: "net", title: "Net", align: "right", render: (e) => money(e.net, e.currency) },
          { key: "try", title: "Net (TL)", align: "right", render: (e) => (e.net_try ? money(e.net_try, "TRY") : "kur bekliyor") },
          { key: "status", title: "Durum", render: (e) => <Badge value={e.status} labels={LEDGER_STATUS} /> },
          {
            key: "act",
            title: "",
            render: (e) => e.status === "beklemede" && (e.in_payout
              ? <span className="hint">Ödeme kaydında</span>
              : (
                <button className="btn small danger" disabled={action.busy} onClick={() => cancelEntry(e)}>
                  Hakedişi iptal et
                </button>
              )),
          },
        ]}
      />
      {pager(ledger.data?.length)}
    </div>
  );
}
