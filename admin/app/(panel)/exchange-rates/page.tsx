"use client";

import { useState } from "react";
import { ErrorBox, Field, Msg, PageHead, Table, useAction, useData } from "@/components/ui";
import { api } from "@/lib/api";
import { dt, localToIso } from "@/lib/format";

interface Rate { id: number; base: string; quote: string; rate: string; buying_rate: string | null; source: string; valid_from: string }

/**
 * EUR/TRY kuru (K-88). Müşteri TL fiyatı TCMB efektif satış kuruyla, EUR işlerin sürücü hakedişi işin bittiği
 * andaki TCMB döviz alış kuruyla hesaplanır. Kur her gün TCMB'den otomatik alınır; elle giriş acil durum yedeğidir.
 */
export default function ExchangeRatesPage() {
  const { data, error, reload } = useData<Rate[]>("admin/exchange-rates");
  const action = useAction();
  const [rate, setRate] = useState("");
  const [buying, setBuying] = useState("");
  const [validFrom, setValidFrom] = useState("");

  async function add(e: React.FormEvent) {
    e.preventDefault();
    const ok = await action.run(
      () => api("admin/exchange-rates", { body: { rate, buying_rate: buying, valid_from: localToIso(validFrom) } }),
      "Kur eklendi.",
    );
    if (ok) {
      setRate("");
      setBuying("");
      void reload();
    }
  }

  return (
    <div className="stack">
      <PageHead title="Döviz kuru (EUR/TRY)" />
      <p className="hint">Kur her gün TCMB&apos;den otomatik alınır. Müşteri TL fiyatı efektif satış, sürücü hakedişi döviz alış kuruyla hesaplanır. TRY rezervasyonlar kuru dondurur. Elle giriş yalnızca TCMB&apos;ye ulaşılamadığında kullanılır.</p>
      <Msg message={action.message} />
      <form className="card row end" onSubmit={add}>
        <Field label="Efektif satış (müşteri)"><input required type="number" step="0.0001" min="0.0001" value={rate} onChange={(e) => setRate(e.target.value)} /></Field>
        <Field label="Döviz alış (hakediş)"><input required type="number" step="0.0001" min="0.0001" value={buying} onChange={(e) => setBuying(e.target.value)} /></Field>
        <Field label="Geçerlilik başlangıcı" hint="Boş: hemen"><input type="datetime-local" value={validFrom} onChange={(e) => setValidFrom(e.target.value)} /></Field>
        <button className="btn" type="submit" disabled={action.busy}>Kur ekle</button>
      </form>
      <ErrorBox error={error} />
      <Table
        rows={data}
        rowKey={(r) => String(r.id)}
        empty="Kur girilmemiş. TRY fiyat gösterilemez."
        columns={[
          { key: "pair", title: "Parite", render: (r) => `${r.base}/${r.quote}` },
          { key: "rate", title: "Efektif satış", align: "right", render: (r) => Number(r.rate).toLocaleString("tr-TR", { minimumFractionDigits: 4 }) },
          { key: "buy", title: "Döviz alış", align: "right", render: (r) => (r.buying_rate ? Number(r.buying_rate).toLocaleString("tr-TR", { minimumFractionDigits: 4 }) : "—") },
          { key: "src", title: "Kaynak", render: (r) => r.source },
          { key: "from", title: "Geçerlilik", render: (r) => dt(r.valid_from) },
        ]}
      />
    </div>
  );
}
