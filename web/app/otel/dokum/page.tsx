"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import Icon from "@/components/Icon";
import { EmptyState, LoadingState } from "@/components/States";
import PartnerFrame, { usePartner } from "@/components/partner/PartnerFrame";
import { BOOKING_STATUS, day, errorText, eur, papi, thisMonth, type PartnerStatement } from "@/lib/partner";
import { company } from "@/lib/site";

function Statement() {
  const { me } = usePartner();
  const [month, setMonth] = useState(thisMonth);
  const [data, setData] = useState<PartnerStatement | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async (m: string) => {
    try {
      setData(await papi<PartnerStatement>(`partner/statement?month=${m}`));
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);
  useEffect(() => {
    if (/^20\d\d-\d\d$/.test(month)) void load(month);
  }, [load, month]);
  const title = new Intl.DateTimeFormat("tr-TR", { month: "long", year: "numeric" }).format(new Date(`${data?.month ?? month}-15T12:00:00`));

  return (
    <div className="stack dp-stack dp-statement">
      <section className="card dp-range dp-noprint">
        <div className="field">
          <label htmlFor="ot-month">Ay</label>
          <input id="ot-month" type="month" value={month} max={thisMonth()} onChange={(e) => setMonth(e.target.value)} />
        </div>
        <button type="button" className="btn secondary" disabled={!data?.rows.length} onClick={() => window.print()}><Icon name="printer" size={18} /> PDF olarak kaydet</button>
      </section>
      {error && <p className="alert error" role="alert">{error}</p>}
      {!data && !error && <LoadingState label="Döküm hazırlanıyor" />}
      {data && !data.rows.length && <EmptyState title={`${title} için ödeme yok`} text="Ödenen rezervasyonlar, ödemenin yapıldığı ayda görünür." />}
      {data && data.rows.length > 0 && (
        <>
          <header className="dp-print-head"><strong>{company.name}: {me.partner_name}, {title}</strong></header>
          {data.totals.map((t) => (
            <section key={t.currency} className="dp-figures" aria-label={`${title} toplamı`}>
              <div className="dp-figure"><span className="dp-figure-label">Bize ödediğiniz</span><span className="dp-figure-value tabular">{eur(t.paid, t.currency)}</span></div>
              <div className="dp-figure"><span className="dp-figure-label">Misafir fiyatı toplamı</span><span className="dp-figure-value tabular">{eur(t.sold, t.currency)}</span></div>
              <div className="dp-figure"><span className="dp-figure-label">Kazancınız</span><span className="dp-figure-value tabular">{eur(t.earning, t.currency)}</span></div>
            </section>
          ))}
          {/* Dar ekranda tablo klavyeyle de kaydırılır. */}
          {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
          <div className="dp-table-wrap" role="region" aria-label="Aylık döküm" tabIndex={0}>
            <table className="dp-table">
              <caption className="sr-only">{title} dökümü</caption>
              <thead><tr><th scope="col">Ödeme</th><th scope="col">Misafir</th><th scope="col">Güzergâh</th><th scope="col">Yapan</th><th scope="col" className="num">Ödediğiniz</th><th scope="col" className="num">Misafir fiyatı</th><th scope="col" className="num">Kazanç</th></tr></thead>
              <tbody>
                {data.rows.map((r) => (
                  <tr key={r.booking_code}>
                    <td>{day(r.paid_at)}</td>
                    <td><Link href={`/rezervasyon?kod=${r.booking_code}`}>{r.guest_name}</Link><span className="hint tabular">{r.booking_code}{r.status === "iptal" ? `, ${BOOKING_STATUS.iptal}` : ""}</span></td>
                    <td>{r.route}<span className="hint">{day(r.pickup_at)}</span></td>
                    <td>{r.created_by}</td>
                    <td className="num tabular">{eur(r.paid, r.currency)}</td><td className="num tabular">{eur(r.sold, r.currency)}</td><td className="num tabular">{eur(r.earning, r.currency)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="hint">Misafirden alınan tutarı siz tahsil edersiniz; buradaki rakam rezervasyondaki misafir fiyatıdır. İade edilen tutar ödediğinizden düşülür.</p>
        </>
      )}
    </div>
  );
}

export default function Page() {
  return <PartnerFrame title="Aylık döküm" managerOnly guestViewSwitch={false}><Statement /></PartnerFrame>;
}
