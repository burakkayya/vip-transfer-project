"use client";

import { useState } from "react";
import { errorText, papi } from "@/lib/partner";

/** Parola değiştirme: ilk girişte zorunlu, sonra Hesap sayfasında. En az 12 karakter (backend ile aynı). */
export default function PasswordForm(props: { currentLabel?: string; onDone: () => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (next.length < 12) return setError("Yeni parola en az 12 karakter olmalı.");
    if (next !== again) return setError("Yeni parolalar aynı değil.");
    setBusy(true);
    setError(null);
    try {
      await papi("partner/password", { body: { current_password: current, new_password: next } });
      setCurrent("");
      setNext("");
      setAgain("");
      props.onDone();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="stack" onSubmit={save} noValidate>
      <div className="field">
        <label htmlFor="pw-current">{props.currentLabel ?? "Mevcut parola"}</label>
        <input id="pw-current" type="password" autoComplete="current-password" maxLength={200} value={current} onChange={(e) => setCurrent(e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor="pw-next">Yeni parola</label>
        <input id="pw-next" type="password" autoComplete="new-password" maxLength={200} value={next} aria-describedby="pw-hint" onChange={(e) => setNext(e.target.value)} />
        <span className="hint" id="pw-hint">En az 12 karakter.</span>
      </div>
      <div className="field">
        <label htmlFor="pw-again">Yeni parola (tekrar)</label>
        <input id="pw-again" type="password" autoComplete="new-password" maxLength={200} value={again} onChange={(e) => setAgain(e.target.value)} />
      </div>
      {error && <p className="field-error" role="alert">{error}</p>}
      <div><button className="btn" type="submit" disabled={busy || !current}>{busy ? "Kaydediliyor…" : "Parolayı kaydet"}</button></div>
    </form>
  );
}
