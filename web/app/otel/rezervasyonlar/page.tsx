"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { EmptyState, LoadingState } from "@/components/States";
import PartnerFrame, { usePartner } from "@/components/partner/PartnerFrame";
import { BOOKING_STATUS, bookingTone, errorText, eur, papi, when, type PartnerBooking } from "@/lib/partner";

const PAGE = 50;

function Bookings() {
  const { me, guestView } = usePartner();
  const [rows, setRows] = useState<PartnerBooking[] | null>(null);
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (offset: number) => {
    setBusy(true);
    try {
      const next = await papi<PartnerBooking[]>(`partner/bookings?limit=${PAGE}&offset=${offset}`);
      setRows((prev) => (offset && prev ? [...prev, ...next] : next));
      setMore(next.length === PAGE);
      setError(null);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => void load(0), [load]);

  if (error) return <p className="alert error" role="alert">{error} <button type="button" className="text-link" onClick={() => void load(rows?.length ?? 0)}>Tekrar dene</button></p>;
  if (!rows) return <LoadingState label="Rezervasyonlar yükleniyor" />;
  if (!rows.length) return <EmptyState title="Henüz rezervasyon yok" text="Misafiriniz için ilk transferi ayırtın." action={<Link className="btn" href="/yeni">Yeni transfer</Link>} />;
  return (
    <div className="stack">
      {/* Dar ekranda tablo klavyeyle de kaydırılır. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <div className="dp-table-wrap" role="region" aria-label="Rezervasyon listesi" tabIndex={0}>
        <table className="dp-table">
          <thead>
            <tr>
              <th scope="col">Alış</th><th scope="col">Misafir</th><th scope="col">Güzergâh</th><th scope="col">Durum</th>
              {me.role === "manager" && <th scope="col">Yapan</th>}
              {!guestView && <th scope="col" className="num">Ödediğiniz</th>}
              <th scope="col" className="num">Misafir fiyatı</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((b) => (
              <tr key={b.booking_code}>
                <td>{when(b.legs[0].pickup_at)}{b.is_round_trip && <span className="hint">Gidiş dönüş</span>}</td>
                <td><Link href={`/rezervasyon?kod=${b.booking_code}`}>{b.guest_name}</Link><span className="hint tabular">{b.booking_code}</span></td>
                <td>{b.legs[0].pickup_region.name} → {b.legs[0].dropoff_region.name}</td>
                <td><span className={`badge ${bookingTone(b.status)}`}>{BOOKING_STATUS[b.status] ?? b.status}</span></td>
                {me.role === "manager" && <td>{b.created_by}</td>}
                {!guestView && <td className="num tabular">{eur(b.cost, b.currency)}</td>}
                <td className="num tabular">{eur(b.sale_price, b.currency)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {more && <div><button type="button" className="btn secondary" disabled={busy} onClick={() => void load(rows.length)}>{busy ? "Yükleniyor…" : "Daha fazla göster"}</button></div>}
    </div>
  );
}

export default function Page() {
  return <PartnerFrame title="Rezervasyonlar"><Bookings /></PartnerFrame>;
}
