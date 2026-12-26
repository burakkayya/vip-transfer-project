"use client";

import { useCallback, useEffect, useState } from "react";
import Icon from "@/components/Icon";
import { EmptyState, LoadingState } from "@/components/States";
import DriverFrame from "@/components/driver/DriverFrame";
import {
  KIND_LABEL, LEDGER_STATUS, PAYOUT_STATUS, RECEIVABLE_STATUS, ddownload, dapi, errorText, todayIso, tone, tl, trDate,
  trDateTime, type Statement,
} from "@/lib/driver";
import { company } from "@/lib/site";

type Range = { from: string; to: string };

function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** Hazır aralıklar (İstanbul takvimiyle; bugün `todayIso`). */
function presets(): { key: string; label: string; range: Range }[] {
  const [y, m, d] = todayIso().split("-").map(Number);
  const today = new Date(y, m - 1, d);
  return [
    { key: "month", label: "Bu ay", range: { from: iso(new Date(y, m - 1, 1)), to: iso(today) } },
    { key: "last", label: "Geçen ay", range: { from: iso(new Date(y, m - 2, 1)), to: iso(new Date(y, m - 1, 0)) } },
    { key: "q", label: "Son 3 ay", range: { from: iso(new Date(y, m - 3, 1)), to: iso(today) } },
    { key: "year", label: "Bu yıl", range: { from: iso(new Date(y, 0, 1)), to: iso(today) } },
  ];
}

function query(r: Range): string {
  return `date_from=${encodeURIComponent(r.from)}&date_to=${encodeURIComponent(r.to)}`;
}

function StatementView() {
  const options = presets();
  const [range, setRange] = useState<Range>(options[0].range);
  const [draft, setDraft] = useState<Range>(options[0].range);
  const [data, setData] = useState<Statement | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);

  const load = useCallback(async (r: Range) => {
    setLoading(true);
    setError(null);
    try {
      setData(await dapi<Statement>(`driver/statement?${query(r)}`));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(range);
  }, [load, range]);

  function pick(r: Range) {
    setDraft(r);
    setRange(r);
  }

  async function excel() {
    setDownloading(true);
    setError(null);
    try {
      await ddownload(`driver/statement.xlsx?${query(range)}`, `getaway-hakedis-${range.from}_${range.to}.xlsx`);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setDownloading(false);
    }
  }

  const active = options.find((o) => o.range.from === range.from && o.range.to === range.to)?.key;
  const t = data?.totals;
  const currencies = Object.entries(t?.by_currency ?? {});
  const owed = Object.entries(t?.owed ?? {});

  return (
    <div className="stack dp-stack">
      <section className="card dp-filter dp-noprint" aria-label="Dönem">
        <div className="row" role="group" aria-label="Hazır dönemler">
          {options.map((o) => (
            <button key={o.key} type="button" className={`chip${active === o.key ? " on" : ""}`} aria-pressed={active === o.key}
              onClick={() => pick(o.range)}>{o.label}</button>
          ))}
        </div>
        <form className="dp-range" onSubmit={(e) => { e.preventDefault(); setRange(draft); }}>
          <div className="field">
            <label htmlFor="st-from">Başlangıç</label>
            <input id="st-from" type="date" value={draft.from} max={draft.to} onChange={(e) => setDraft({ ...draft, from: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor="st-to">Bitiş</label>
            <input id="st-to" type="date" value={draft.to} min={draft.from} onChange={(e) => setDraft({ ...draft, to: e.target.value })} />
          </div>
          <button className="btn secondary" type="submit">Göster</button>
        </form>
        <div className="row dp-export">
          <button type="button" className="btn" onClick={excel} disabled={downloading || !data}>
            <Icon name="download" size={18} /> {downloading ? "Hazırlanıyor…" : "Excel indir"}
          </button>
          <button type="button" className="btn secondary" onClick={() => window.print()} disabled={!data}>
            <Icon name="printer" size={18} /> PDF olarak kaydet
          </button>
          <span className="hint">PDF için yazdırma penceresinde hedef olarak &quot;PDF olarak kaydet&quot;i seçin.</span>
        </div>
      </section>

      {error && <p className="alert error" role="alert">{error}</p>}
      {loading && !data && <LoadingState label="Döküm hazırlanıyor" />}

      {data && t && (
        <div className={`stack dp-stack dp-statement${loading ? " dp-busy" : ""}`} aria-busy={loading}>
          <header className="dp-print-head">
            <strong>{company.name} — Sürücü hakediş dökümü</strong>
            <span>{data.driver_name}{data.iban_last4 ? ` · IBAN …${data.iban_last4}` : ""}</span>
            <span>Dönem: {trDate(data.date_from)} – {trDate(data.date_to)} · Oluşturma: {trDateTime(new Date().toISOString())}</span>
          </header>

          <section className="dp-figures" aria-label="Dönem özeti">
            <div className="dp-figure">
              <span className="dp-figure-label">Net hakediş</span>
              <span className="dp-figure-value tabular">{tl(t.net_try)}</span>
              <span className="hint">{t.count} iş · {trDate(data.date_from)} – {trDate(data.date_to)}</span>
              {t.pending_rate_count > 0 && <span className="hint">{t.pending_rate_count} işin TL karşılığı kur bekliyor, toplama dahil değil.</span>}
            </div>
            <div className="dp-figure">
              <span className="dp-figure-label">Ödeme bekleyen</span>
              <span className="dp-figure-value tabular">{tl(t.pending_try)}</span>
              <span className="hint">Ödenen: {tl(t.paid_try)}</span>
            </div>
            <div className="dp-figure">
              <span className="dp-figure-label">Dönemde yapılan ödemeler</span>
              <span className="dp-figure-value tabular">{tl(t.paid_out_try)}</span>
              <span className="hint">{data.payouts.length} ödeme</span>
            </div>
          </section>
          {currencies.length > 0 && (
            <p className="muted dp-currency">
              {currencies.map(([c, v]) => `${c}: brüt ${tl(v.gross, c)}, komisyon ${tl(v.commission, c)}, net ${tl(v.net, c)}`).join(" · ")}.
              {" "}Euro işler, iş bittiği andaki TCMB döviz alış kuruyla TL&apos;ye çevrilir.
            </p>
          )}

          <section aria-labelledby="st-entries">
            <h2 id="st-entries">Hakedişler</h2>
            {data.entries.length === 0 ? (
              <EmptyState title="Bu dönemde hakediş yok" text="Tamamlanan işleriniz burada listelenir." />
            ) : (
              <div className="dp-table-wrap">
                <table className="dp-table">
                  <thead>
                    <tr>
                      <th scope="col">Tarih</th><th scope="col">Rezervasyon</th><th scope="col">Güzergâh</th><th scope="col">Tür</th>
                      <th scope="col" className="num">Brüt</th><th scope="col" className="num">Komisyon</th><th scope="col" className="num">Net</th>
                      <th scope="col" className="num">Net (TL)</th><th scope="col">Durum</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.entries.map((e) => (
                      <tr key={e.id}>
                        <td className="tabular">{trDateTime(e.created_at)}</td>
                        <td className="tabular">{e.booking_code ?? "—"}</td>
                        <td>{e.route ?? "—"}</td>
                        <td>{KIND_LABEL[e.kind.replace(/\d+$/, "")] ?? e.kind}</td>
                        <td className="num tabular">{tl(e.gross, e.currency)}</td>
                        <td className="num tabular">{tl(e.commission, e.currency)}</td>
                        <td className="num tabular">{tl(e.net, e.currency)}</td>
                        <td className="num tabular">{e.net_try ? tl(e.net_try) : <span className="hint">Kur bekleniyor</span>}</td>
                        <td>
                          <span className={`badge ${tone(e.status)}`}>{LEDGER_STATUS[e.status] ?? e.status}</span>
                          {e.paid_at && <span className="hint tabular">{trDate(e.paid_at)}</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section aria-labelledby="st-payouts">
            <h2 id="st-payouts">Ödemeler</h2>
            {data.payouts.length === 0 ? (
              <p className="muted">Bu dönemde ödeme yapılmadı. Hakedişler toplu olarak IBAN&apos;ınıza ödenir.</p>
            ) : (
              <div className="dp-table-wrap">
                <table className="dp-table">
                  <thead>
                    <tr><th scope="col">Ödeme tarihi</th><th scope="col" className="num">Tutar</th><th scope="col" className="num">İş sayısı</th><th scope="col">Durum</th><th scope="col">Dekont / referans</th></tr>
                  </thead>
                  <tbody>
                    {data.payouts.map((p) => (
                      <tr key={p.id}>
                        <td className="tabular">{trDate(p.paid_at ?? p.created_at)}</td>
                        <td className="num tabular">{tl(p.total_try)}</td>
                        <td className="num tabular">{p.entry_count}</td>
                        <td><span className={`badge ${tone(p.status)}`}>{PAYOUT_STATUS[p.status] ?? p.status}</span></td>
                        <td className="tabular">{p.reference ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {(data.receivables.length > 0 || owed.length > 0) && (
            <section aria-labelledby="st-owed">
              <h2 id="st-owed">Nakit işler: şirkete ödenecek</h2>
              <p className="muted">Yolcunun size nakit ödediği işlerde şirket payı. Açık tutar: {owed.length ? owed.map(([c, v]) => tl(v, c)).join(" + ") : tl("0")}.</p>
              <div className="dp-table-wrap">
                <table className="dp-table">
                  <thead>
                    <tr><th scope="col">Tarih</th><th scope="col">Rezervasyon</th><th scope="col">Güzergâh</th><th scope="col" className="num">Tahsil edilen</th><th scope="col" className="num">Şirket payı</th><th scope="col">Durum</th></tr>
                  </thead>
                  <tbody>
                    {data.receivables.map((r) => (
                      <tr key={r.id}>
                        <td className="tabular">{trDate(r.created_at)}</td>
                        <td className="tabular">{r.booking_code ?? "—"}</td>
                        <td>{r.route ?? "—"}</td>
                        <td className="num tabular">{tl(r.collected, r.currency)}</td>
                        <td className="num tabular">{tl(r.amount, r.currency)}</td>
                        <td><span className={`badge ${tone(r.status)}`}>{RECEIVABLE_STATUS[r.status] ?? r.status}</span></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </div>
      )}
    </div>
  );
}

export default function DriverStatementPage() {
  return (
    <DriverFrame title="Hakediş dökümü" intro="İş bazında hakedişler, ödemeler ve nakit işler. Muhasebeniz için Excel veya PDF olarak alın.">
      <StatementView />
    </DriverFrame>
  );
}
