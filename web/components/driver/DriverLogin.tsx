"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError, dapi, errorText } from "@/lib/driver";

/** Türkiye cep numarası: 5XX XXX XX XX (başında 0 ya da +90 olabilir). Yurt dışı numara `+` ile yazılır. */
function toE164(raw: string): string | null {
  const v = raw.replace(/[\s()-]/g, "");
  if (v.startsWith("+")) return /^\+\d{8,15}$/.test(v) ? v : null;
  const digits = v.replace(/^0090|^90(?=5\d{9}$)|^0/, "");
  return /^5\d{9}$/.test(digits) ? `+90${digits}` : null;
}

const RESEND_SECONDS = 45;

/** Sürücü girişi: telefon → SMS kodu. Kayıtlı değilse aynı numarayla başvuru başlar. */
export default function DriverLogin(props: { onDone: () => void }) {
  const [raw, setRaw] = useState("");
  const [phone, setPhone] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [devCode, setDevCode] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [left, setLeft] = useState(0);
  const codeRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (left <= 0) return;
    const id = window.setTimeout(() => setLeft(left - 1), 1000);
    return () => window.clearTimeout(id);
  }, [left]);

  async function request(full: string) {
    setBusy(true);
    setError(null);
    try {
      const r = await dapi<{ dev_code?: string | null }>("auth/otp/request", { body: { phone: full } });
      setPhone(full);
      setDevCode(r.dev_code ?? null);
      setCode("");
      setLeft(RESEND_SECONDS);
      window.setTimeout(() => codeRef.current?.focus(), 0);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function send(e: React.FormEvent) {
    e.preventDefault();
    const full = toE164(raw);
    if (!full) {
      setError("Geçerli bir cep telefonu numarası yazın (5XX XXX XX XX).");
      return;
    }
    await request(full);
  }

  async function verify(e: React.FormEvent) {
    e.preventDefault();
    if (!/^\d{4,8}$/.test(code)) {
      setError("SMS ile gelen kodu yazın.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await dapi("auth/otp/verify", { body: { phone, code } });
      props.onDone();
    } catch (err) {
      setError(errorText(err));
      if (err instanceof ApiError && err.code === "otp_invalid") codeRef.current?.select();
    } finally {
      setBusy(false);
    }
  }

  if (!phone) {
    return (
      <form className="stack" onSubmit={send} noValidate>
        <div className="field">
          <label htmlFor="dp-phone">Cep telefonu</label>
          <input id="dp-phone" type="tel" inputMode="tel" autoComplete="tel" placeholder="5XX XXX XX XX" value={raw}
            onChange={(e) => setRaw(e.target.value)} aria-invalid={error ? true : undefined}
            aria-describedby={error ? "dp-login-error" : "dp-phone-hint"} />
          <span className="hint" id="dp-phone-hint">Uygulamada kullandığınız numara. Yurt dışı numarayı + ile yazın.</span>
        </div>
        {error && <p className="field-error" id="dp-login-error" role="alert">{error}</p>}
        <button className="btn" type="submit" disabled={busy}>{busy ? "Gönderiliyor…" : "SMS kodu gönder"}</button>
      </form>
    );
  }

  return (
    <form className="stack" onSubmit={verify} noValidate>
      <p className="muted">
        <span className="tabular">{phone}</span> numarasına gönderilen kodu yazın.{" "}
        <button type="button" className="text-link" onClick={() => { setPhone(null); setError(null); }}>Numarayı değiştir</button>
      </p>
      <div className="field">
        <label htmlFor="dp-code">Doğrulama kodu</label>
        <input id="dp-code" ref={codeRef} className="code-input" inputMode="numeric" autoComplete="one-time-code" maxLength={8}
          value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} aria-invalid={error ? true : undefined}
          aria-describedby={error ? "dp-login-error" : undefined} />
      </div>
      {devCode && (
        <button type="button" className="dev-hint" onClick={() => setCode(devCode)}>Geliştirme kodu: {devCode} (doldurmak için tıklayın)</button>
      )}
      {error && <p className="field-error" id="dp-login-error" role="alert">{error}</p>}
      <div className="row">
        <button className="btn" type="submit" disabled={busy}>{busy ? "Doğrulanıyor…" : "Giriş yap"}</button>
        <button type="button" className="btn secondary" disabled={busy || left > 0} onClick={() => phone && request(phone)}>
          {left > 0 ? `Tekrar gönder (${left})` : "Kodu tekrar gönder"}
        </button>
      </div>
    </form>
  );
}
