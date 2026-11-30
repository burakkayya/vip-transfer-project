"use client";

import { useState } from "react";
import { Field, Msg, PageHead, useAction } from "@/components/ui";
import { useMe } from "@/components/Shell";
import { api } from "@/lib/api";

/** Personelin kendi parolasını değiştirmesi. Diğer cihazlardaki oturumlar kapatılır. */
export default function AccountPage() {
  const action = useAction();
  const me = useMe();
  const required = me.password_change_required === true;
  const [form, setForm] = useState({ current: "", next: "", repeat: "" });
  const mismatch = form.repeat !== "" && form.next !== form.repeat;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const ok = await action.run(
      () => api("auth/staff/password", { body: { current_password: form.current, new_password: form.next } }),
      "Parolanız değiştirildi. Diğer cihazlardaki oturumlar kapatıldı.",
    );
    if (ok) setForm({ current: "", next: "", repeat: "" });
    // Zorunlu değişiklikten sonra panel yeniden yüklenir (menü ve yetkiler açılır).
    if (ok && required) window.location.href = "/";
  }

  return (
    <div className="stack" style={{ maxWidth: 480 }}>
      <PageHead title="Parolamı değiştir" />
      {required && (
        <p className="alert info">Hesabınız geçici bir parolayla açıldı. Panele devam etmek için kendi parolanızı belirleyin.</p>
      )}
      <form className="card stack" onSubmit={submit}>
        <Field label={required ? "Geçici parola" : "Mevcut parola"}>
          <input type="password" required autoComplete="current-password" value={form.current}
            onChange={(e) => setForm({ ...form, current: e.target.value })} />
        </Field>
        <Field label="Yeni parola" hint="En az 12 karakter. Bir parola yöneticisi kullanmanızı öneririz.">
          <input type="password" required minLength={12} autoComplete="new-password" value={form.next}
            onChange={(e) => setForm({ ...form, next: e.target.value })} />
        </Field>
        <Field label="Yeni parola (tekrar)">
          <input type="password" required autoComplete="new-password" value={form.repeat}
            onChange={(e) => setForm({ ...form, repeat: e.target.value })} />
        </Field>
        {mismatch && <p className="alert error">Parolalar eşleşmiyor.</p>}
        <Msg message={action.message} />
        <div>
          <button className="btn" type="submit" disabled={action.busy || mismatch || form.next.length < 12}>Değiştir</button>
        </div>
      </form>
    </div>
  );
}
