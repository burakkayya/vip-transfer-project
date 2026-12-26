"use client";

import { useState } from "react";
import { useCan, useMe } from "@/components/Shell";
import { Field, Msg, Select, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { dt, money } from "@/lib/format";
import { BOOKING_CHANNEL, BOOKING_SOURCE, MANUAL_PAYMENT_METHOD } from "@/lib/labels";

export interface ManualInfo {
  source: string;
  channel: string | null;
  created_by_id: string | null;
  payment_due_at: string | null;
  system_total_amount: string | null;
  price_override_reason: string | null;
  /** Yolcu yolculukta sürücüye nakit öder. */
  cash_by_driver?: boolean;
  booking_url: string;
  /** Otel rezervasyonunda yoktur: ücreti otel kendi panelinden öder (K-96). */
  pay_url: string | null;
  share_text: string;
}

/**
 * K-54: rezervasyon detayında kaynak ve ödeme işlemleri. Ödeme bekleyen her rezervasyonda ödeme bağlantısı ve
 * paylaşım metni; elle tahsilat yalnızca admin girişli rezervasyonda (K-12: sitede havale yok).
 */
export default function ManualBookingPanel(props: {
  bookingId: string;
  status: string;
  total: string;
  currency: string;
  manual: ManualInfo;
  onChanged: () => void;
}) {
  const can = useCan();
  const me = useMe();
  const m = props.manual;
  // BIZ-04 (K-81): fiyatı değiştiren personel aynı rezervasyonun tahsilatını kaydedemez (admin hariç).
  const ownOverride = Boolean(m.system_total_amount) && m.created_by_id === me.id && !me.roles.includes("admin");
  const pending = props.status === "odeme_bekliyor";
  const action = useAction();
  const [copied, setCopied] = useState<string | null>(null);
  const [method, setMethod] = useState("havale");
  const [reference, setReference] = useState("");
  const [note, setNote] = useState("");

  async function copy(text: string, what: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(what);
    } catch {
      setCopied(null);
    }
  }

  async function resend() {
    await action.run(() => api(`admin/bookings/${props.bookingId}/resend-sms`, { body: {} }), "Ödeme SMS'i yeniden gönderildi.");
  }

  async function recordPayment() {
    if (!confirm(`${money(props.total, props.currency)} tahsilat kaydedilsin ve rezervasyon onaylansın mı?`)) return;
    const ok = await action.run(
      () => api(`admin/bookings/${props.bookingId}/manual-payment`, {
        body: { method, amount: props.total, reference: reference.trim(), note: note.trim() || null },
      }),
      "Tahsilat kaydedildi, rezervasyon onaylandı.",
    );
    if (ok) props.onChanged();
  }

  return (
    <div className="card stack">
      <h2>Kaynak ve ödeme</h2>
      <dl className="kv">
        <dt>Kaynak</dt>
        <dd>{BOOKING_SOURCE[m.source] ?? m.source}{m.channel ? ` · ${BOOKING_CHANNEL[m.channel] ?? m.channel}` : ""}</dd>
        {m.cash_by_driver && (
          <><dt>Ödeme</dt><dd>Yolcu sürücüye nakit öder<div className="hint">Şirket payı yolculuk bitince Finans &gt; Sürücü hakedişleri &gt; Sürücüden alınacak listesine düşer.</div></dd></>
        )}
        {pending && (<><dt>Son ödeme</dt><dd>{m.payment_due_at ? dt(m.payment_due_at) : "Genel süre (30 dk)"}</dd></>)}
        {m.system_total_amount && (
          <>
            <dt>Fiyat değişikliği</dt>
            <dd>
              Sistem fiyatı {money(m.system_total_amount, props.currency)} → {money(props.total, props.currency)}
              <div className="hint">{m.price_override_reason}</div>
            </dd>
          </>
        )}
      </dl>

      {pending && m.pay_url && (
        <Field label="Ödeme bağlantısı" hint="Müşteri SMS koduyla girer ve kartla öder">
          <div className="row">
            <input readOnly value={m.pay_url} className="mono" style={{ flex: 1, minWidth: 220 }} />
            <button className="btn secondary small" type="button" onClick={() => void copy(m.pay_url!, "bağlantı")}>Kopyala</button>
          </div>
        </Field>
      )}
      {m.share_text ? (
        <Field label="Müşteriye gönderilecek özet (WhatsApp vb.)">
          <textarea readOnly rows={7} value={m.share_text} />
        </Field>
      ) : (
        <p className="hint">Otel ödemeyi kendi panelinden yapar; misafir rezervasyonu ödemeden sonra görür.</p>
      )}
      <div className="row">
        {m.share_text && (
          <button className="btn secondary small" type="button" onClick={() => void copy(m.share_text, "metin")}>Metni kopyala</button>
        )}
        {pending && m.pay_url && can("operasyon") && (
          <button className="btn secondary small" type="button" disabled={action.busy} onClick={() => void resend()}>
            Ödeme SMS&apos;ini yeniden gönder
          </button>
        )}
        {copied && <span className="muted" role="status">Kopyalandı ({copied}).</span>}
      </div>

      {pending && can("operasyon") && m.source === "admin" && (
        <div className="stack">
          <h3>Elle tahsilat</h3>
          {ownOverride ? (
            <p className="hint">Fiyatı siz değiştirdiğiniz için bu tahsilatı başka bir personel kaydetmeli.</p>
          ) : (
          <div className="row end">
            <Field label="Yöntem">
              <Select value={method} onChange={setMethod} options={MANUAL_PAYMENT_METHOD} />
            </Field>
            <Field label="Tutar">
              <input readOnly value={money(props.total, props.currency)} />
            </Field>
            <Field label="Dekont / makbuz / slip no (zorunlu)">
              <input value={reference} maxLength={100} required aria-required="true" onChange={(e) => setReference(e.target.value)} />
            </Field>
            <Field label="Not">
              <input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
            </Field>
            <button className="btn" type="button" disabled={action.busy || !reference.trim()} onClick={() => void recordPayment()}>
              Tahsilatı kaydet
            </button>
          </div>
          )}
        </div>
      )}
      <Msg message={action.message} />
    </div>
  );
}
