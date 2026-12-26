"use client";

import { useCallback, useEffect, useState } from "react";
import { LoadingState } from "@/components/States";
import PartnerFrame, { usePartner } from "@/components/partner/PartnerFrame";
import { ROLE, errorText, papi, when, type PartnerUser } from "@/lib/partner";

function ResetPassword({ user, onDone }: { user: PartnerUser; onDone: (text: string) => void }) {
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (password.length < 12) return setError("Geçici parola en az 12 karakter olmalı.");
    try {
      await papi(`partner/users/${user.id}/password`, { body: { password } });
      setOpen(false);
      setPassword("");
      onDone(`${user.full_name} için geçici parola kaydedildi. İlk girişte değiştirmesi istenir.`);
    } catch (err) {
      setError(errorText(err));
    }
  }
  if (!open) return <button type="button" className="btn secondary small" onClick={() => setOpen(true)}>Parola ver</button>;
  return (
    <form className="dp-inline" onSubmit={save}>
      <div className="field">
        <label htmlFor={`pw-${user.id}`}>Geçici parola</label>
        <input id={`pw-${user.id}`} type="text" autoComplete="off" maxLength={200} value={password} onChange={(e) => setPassword(e.target.value)} />
        {error && <span className="field-error" role="alert">{error}</span>}
      </div>
      <button className="btn secondary" type="submit">Kaydet</button>
    </form>
  );
}

function Staff() {
  const { me } = usePartner();
  const [rows, setRows] = useState<PartnerUser[] | null>(null);
  const [form, setForm] = useState({ full_name: "", email: "", password: "", role: "reception" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      setRows(await papi<PartnerUser[]>("partner/users"));
    } catch (e) {
      setError(errorText(e));
    }
  }, []);
  useEffect(() => void load(), [load]);

  async function run(action: () => Promise<unknown>, text: string) {
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      await action();
      setDone(text);
      await load();
      return true;
    } catch (e) {
      setError(errorText(e));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function add(e: React.FormEvent) {
    e.preventDefault();
    if (form.password.length < 12) return setError("Geçici parola en az 12 karakter olmalı.");
    if (await run(() => papi("partner/users", { body: form }), `${form.full_name} eklendi. Geçici parolayı kendisine iletin; ilk girişte değiştirmesi istenir.`))
      setForm({ full_name: "", email: "", password: "", role: "reception" });
  }

  return (
    <div className="stack dp-stack">
      {error && <p className="alert error" role="alert">{error}</p>}
      {done && <p className="dp-ok" role="status">{done}</p>}
      {!rows && !error && <LoadingState label="Personel yükleniyor" />}
      {rows && (
        // Dar ekranda tablo klavyeyle de kaydırılır.
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        <div className="dp-table-wrap" role="region" aria-label="Personel listesi" tabIndex={0}>
          <table className="dp-table">
            <thead><tr><th scope="col">Ad</th><th scope="col">Yetki</th><th scope="col">Son giriş</th><th scope="col">Durum</th><th scope="col"><span className="sr-only">İşlemler</span></th></tr></thead>
            <tbody>
              {rows.map((u) => (
                <tr key={u.id}>
                  <td>{u.full_name}<span className="hint">{u.email}</span></td>
                  <td>{ROLE[u.role]}</td>
                  <td>{u.last_login_at ? when(u.last_login_at) : "Henüz girmedi"}</td>
                  <td><span className={`badge ${u.active ? "ok" : ""}`}>{u.active ? "Açık" : "Kapalı"}</span></td>
                  <td>
                    {u.id === me.id ? <span className="hint">Bu sizin hesabınız</span> : <div className="row">
                      <ResetPassword user={u} onDone={setDone} />
                      <button type="button" className="btn secondary small" disabled={busy}
                        onClick={() => void run(() => papi(`partner/users/${u.id}`, { method: "PATCH", body: { active: !u.active } }), `${u.full_name} hesabı ${u.active ? "kapatıldı" : "açıldı"}.`)}>
                        {u.active ? "Hesabı kapat" : "Hesabı aç"}
                      </button>
                    </div>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <form className="card stack" onSubmit={add} aria-labelledby="ot-add" noValidate>
        <h2 id="ot-add">Personel ekle</h2>
        <div className="dp-form-grid">
          <div className="field"><label htmlFor="us-name">Ad soyad</label><input id="us-name" maxLength={120} autoComplete="off" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></div>
          <div className="field"><label htmlFor="us-mail">E-posta</label><input id="us-mail" type="email" autoComplete="off" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></div>
          <div className="field"><label htmlFor="us-role">Yetki</label>
            <select id="us-role" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}><option value="reception">Resepsiyon</option><option value="manager">Yönetici</option></select>
            <span className="hint">Resepsiyon yalnızca kendi yaptığı rezervasyonları görür.</span>
          </div>
          <div className="field"><label htmlFor="us-pw">Geçici parola</label><input id="us-pw" type="text" autoComplete="off" maxLength={200} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /><span className="hint">En az 12 karakter.</span></div>
        </div>
        <div><button className="btn" type="submit" disabled={busy || !form.full_name || !form.email}>Personeli ekle</button></div>
      </form>
    </div>
  );
}

export default function Page() {
  return <PartnerFrame title="Personel" intro="Panele girebilen kişiler. İşten ayrılan kişinin hesabını kapatın." managerOnly guestViewSwitch={false}><Staff /></PartnerFrame>;
}
