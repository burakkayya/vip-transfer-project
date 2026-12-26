"use client";

import Link from "next/link";
import { useState } from "react";
import { useCan } from "@/components/Shell";
import { Badge, ErrorBox, Field, Msg, PageHead, Select, Table, useAction, useData } from "@/components/ui";
import { api } from "@/lib/api";
import { dt } from "@/lib/format";

interface Member { id: string; full_name: string; email: string; role: string; active: boolean; must_change_password: boolean; last_login_at: string | null }
interface Partner {
  id: string; name: string; kind: string; status: string; markup_rate: string; contact_phone: string; contact_email: string;
  billing_title: string | null; tax_office: string | null; tax_number: string | null; billing_address: string | null;
  users: Member[];
}

const KIND = { otel: "Otel", villa: "Villa" };
const ROLE = { manager: "Yönetici", reception: "Resepsiyon" };
const STATUS = { aktif: "Aktif", pasif: "Pasif" };

interface Form {
  name: string; kind: string; markup: string; contact_phone: string; contact_email: string;
  billing_title: string; tax_office: string; tax_number: string; billing_address: string;
}
const EMPTY: Form = { name: "", kind: "otel", markup: "10", contact_phone: "", contact_email: "", billing_title: "", tax_office: "", tax_number: "", billing_address: "" };
const toForm = (p: Partner): Form => ({
  name: p.name, kind: p.kind, markup: String(Math.round(Number(p.markup_rate) * 100)), contact_phone: p.contact_phone, contact_email: p.contact_email,
  billing_title: p.billing_title ?? "", tax_office: p.tax_office ?? "", tax_number: p.tax_number ?? "", billing_address: p.billing_address ?? "",
});
const toBody = (f: Form) => ({
  name: f.name.trim(), kind: f.kind, markup_rate: (Number(f.markup) / 100).toFixed(2), contact_phone: f.contact_phone.trim(), contact_email: f.contact_email.trim(),
  billing_title: f.billing_title.trim() || null, tax_office: f.tax_office.trim() || null, tax_number: f.tax_number.trim() || null, billing_address: f.billing_address.trim() || null,
});

function Fields({ form, set }: { form: Form; set: (f: Form) => void }) {
  const input = (k: keyof Form, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <input value={form[k]} onChange={(e) => set({ ...form, [k]: e.target.value })} {...props} />
  );
  return (
    <>
      <div className="row end">
        <Field label="Ad">{input("name", { required: true, minLength: 2, maxLength: 120 })}</Field>
        <Field label="Tür"><Select value={form.kind} onChange={(v) => set({ ...form, kind: v })} options={KIND} /></Field>
        <Field label="Otel payı (%)" hint="Misafir fiyatı = otelin bize ödediği + bu pay. Yeni rezervasyonlarda geçerli olur.">
          {input("markup", { required: true, type: "number", min: 0, max: 100, step: 1 })}
        </Field>
        <Field label="Telefon">{input("contact_phone", { required: true, type: "tel", maxLength: 20 })}</Field>
        <Field label="E-posta">{input("contact_email", { required: true, type: "email" })}</Field>
      </div>
      <div className="row end">
        <Field label="Fatura unvanı">{input("billing_title", { maxLength: 200 })}</Field>
        <Field label="Vergi dairesi">{input("tax_office", { maxLength: 100 })}</Field>
        <Field label="Vergi no">{input("tax_number", { inputMode: "numeric", pattern: "[0-9]{10,11}", maxLength: 11 })}</Field>
        <Field label="Fatura adresi">{input("billing_address", { maxLength: 500 })}</Field>
      </div>
    </>
  );
}

function UserFields({ user, set }: { user: { full_name: string; email: string; password: string }; set: (u: { full_name: string; email: string; password: string }) => void }) {
  return (
    <div className="row end">
      <Field label="Yetkilinin adı"><input required minLength={2} maxLength={120} value={user.full_name} onChange={(e) => set({ ...user, full_name: e.target.value })} /></Field>
      <Field label="Giriş e-postası"><input required type="email" value={user.email} onChange={(e) => set({ ...user, email: e.target.value })} /></Field>
      <Field label="Geçici parola" hint="En az 12 karakter, 7 gün geçerli. Güvenli kanaldan iletin; ilk girişte değiştirilir.">
        <input required type="password" minLength={12} autoComplete="new-password" value={user.password} onChange={(e) => set({ ...user, password: e.target.value })} />
      </Field>
    </div>
  );
}

const NO_USER = { full_name: "", email: "", password: "" };

function Users({ partner, reload, editable }: { partner: Partner; reload: () => Promise<void>; editable: boolean }) {
  const action = useAction();
  const [resetFor, setResetFor] = useState<Member | null>(null);
  const [password, setPassword] = useState("");
  const [user, setUser] = useState(NO_USER);
  const [role, setRole] = useState("reception");
  const base = `admin/partners/${partner.id}/users`;

  async function toggle(m: Member) {
    if (await action.run(() => api(`${base}/${m.id}`, { method: "PATCH", body: { active: !m.active } }), "Hesap güncellendi.")) void reload();
  }
  async function reset(e: React.FormEvent) {
    e.preventDefault();
    if (!resetFor) return;
    if (await action.run(() => api(`${base}/${resetFor.id}/password`, { body: { password } }), "Geçici parola kaydedildi; açık oturumlar kapandı.")) {
      setResetFor(null);
      setPassword("");
      void reload();
    }
  }
  async function add(e: React.FormEvent) {
    e.preventDefault();
    if (await action.run(() => api(base, { body: { ...user, role } }), "Personel eklendi.")) {
      setUser(NO_USER);
      void reload();
    }
  }

  return (
    <div className="stack">
      <h3>Personel</h3>
      <Msg message={action.message} />
      <Table rows={partner.users} rowKey={(m) => m.id} columns={[
        { key: "name", title: "Ad", render: (m) => <>{m.full_name}<div className="hint">{m.email}</div></> },
        { key: "role", title: "Yetki", render: (m) => ROLE[m.role as keyof typeof ROLE] ?? m.role },
        { key: "status", title: "Durum", render: (m) => <Badge value={m.active ? "aktif" : "pasif"} labels={STATUS} /> },
        { key: "login", title: "Son giriş", render: (m) => dt(m.last_login_at) },
        ...(editable ? [{
          key: "act", title: "", render: (m: Member) => (
            <div className="row">
              <button type="button" className="btn small secondary" disabled={action.busy} onClick={() => void toggle(m)}>{m.active ? "Kapat" : "Aç"}</button>
              <button type="button" className="btn small secondary" disabled={action.busy} onClick={() => setResetFor(m)}>Parola ver</button>
            </div>
          ),
        }] : []),
      ]} />
      {resetFor && (
        <form className="row end" onSubmit={reset}>
          <Field label={`${resetFor.full_name} için geçici parola`}>
            <input required type="password" minLength={12} autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
          </Field>
          <button className="btn small" type="submit" disabled={action.busy}>Kaydet</button>
          <button className="btn small secondary" type="button" onClick={() => setResetFor(null)}>Vazgeç</button>
        </form>
      )}
      {editable && (
        <form className="stack" onSubmit={add}>
          <UserFields user={user} set={setUser} />
          <div className="row end">
            <Field label="Yetki"><Select value={role} onChange={setRole} options={ROLE} /></Field>
            <button className="btn small" type="submit" disabled={action.busy}>Personel ekle</button>
          </div>
        </form>
      )}
    </div>
  );
}

/** K-96: otel ve villa partnerleri. Hesabı yalnızca admin açar; operasyon iletişim için, muhasebe fatura için görür. */
export default function PartnersPage() {
  const can = useCan();
  const editable = can(); // rol listesi boş: yalnızca admin
  const { data, error, reload } = useData<Partner[]>("admin/partners");
  const action = useAction();
  const [openId, setOpenId] = useState<string | null>(null);
  const [form, setForm] = useState<Form>(EMPTY);
  const [created, setCreated] = useState<Form>(EMPTY);
  const [manager, setManager] = useState(NO_USER);
  const open = data?.find((p) => p.id === openId) ?? null;

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (open && await action.run(() => api(`admin/partners/${open.id}`, { method: "PATCH", body: toBody(form) }), "Partner kaydedildi.")) void reload();
  }
  async function setStatus(p: Partner) {
    const status = p.status === "aktif" ? "pasif" : "aktif";
    if (status === "pasif" && !confirm(`${p.name} pasif yapılsın mı? Personelin oturumları kapanır; mevcut rezervasyonlar sürer.`)) return;
    if (await action.run(() => api(`admin/partners/${p.id}`, { method: "PATCH", body: { status } }), "Durum güncellendi.")) void reload();
  }
  async function create(e: React.FormEvent) {
    e.preventDefault();
    const body = { ...toBody(created), manager_name: manager.full_name, manager_email: manager.email, manager_password: manager.password };
    if (await action.run(() => api("admin/partners", { body }), "Partner açıldı. Yetkiliye panel adresini ve geçici parolayı iletin.")) {
      setCreated(EMPTY);
      setManager(NO_USER);
      void reload();
    }
  }

  return (
    <div className="stack">
      <PageHead title="Partner oteller">
        <Link href="/bookings?source=partner" className="btn secondary">Otel rezervasyonları</Link>
      </PageHead>
      <p className="muted">Oteller partners.getawaytransfers.com adresinden girer, transferi kendi kartıyla öder ve misafirden kendi fiyatını alır.</p>
      <Msg message={action.message} />
      <ErrorBox error={error} />
      <Table rows={data} rowKey={(p) => p.id} empty="Henüz partner yok." columns={[
        { key: "name", title: "Ad", render: (p) => <>{p.name}<div className="hint">{KIND[p.kind as keyof typeof KIND] ?? p.kind}</div></> },
        { key: "rate", title: "Otel payı", align: "right", render: (p) => `%${Math.round(Number(p.markup_rate) * 100)}` },
        { key: "contact", title: "İletişim", render: (p) => <><span className="mono">{p.contact_phone}</span><div className="hint">{p.contact_email}</div></> },
        { key: "users", title: "Personel", align: "right", render: (p) => p.users.filter((m) => m.active).length },
        { key: "status", title: "Durum", render: (p) => <Badge value={p.status} labels={STATUS} /> },
        {
          key: "act", title: "", render: (p) => (
            <div className="row">
              <button className="btn small secondary" aria-expanded={openId === p.id} onClick={() => { setOpenId(openId === p.id ? null : p.id); setForm(toForm(p)); }}>{openId === p.id ? "Kapat" : "Ayrıntı"}</button>
              {editable && <button className="btn small secondary" disabled={action.busy} onClick={() => void setStatus(p)}>{p.status === "aktif" ? "Pasif yap" : "Aktif yap"}</button>}
            </div>
          ),
        },
      ]} />

      {open && (
        <section className="card stack">
          <h2>{open.name}</h2>
          {editable ? (
            <form className="stack" onSubmit={save}>
              <Fields form={form} set={setForm} />
              <div><button className="btn" type="submit" disabled={action.busy}>Kaydet</button></div>
            </form>
          ) : (
            <p className="muted">{[open.billing_title, open.tax_office, open.tax_number, open.billing_address].filter(Boolean).join(" · ") || "Fatura bilgisi girilmemiş."}</p>
          )}
          <Users key={open.id} partner={open} reload={reload} editable={editable} />
        </section>
      )}

      {editable && (
        <form className="card stack" onSubmit={create}>
          <h2>Yeni partner</h2>
          <Fields form={created} set={setCreated} />
          <UserFields user={manager} set={setManager} />
          <div><button className="btn" type="submit" disabled={action.busy}>Partneri aç</button></div>
        </form>
      )}
    </div>
  );
}
