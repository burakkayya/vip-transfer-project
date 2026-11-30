"use client";

import { useCallback, useEffect, useState } from "react";
import Icon from "@/components/Icon";
import DriverFrame, { useDriver } from "@/components/driver/DriverFrame";
import { useRouter } from "next/navigation";
import {
  LANGUAGES, VEHICLE_STATUS, dapi, dupload, errorText, tone, trDateTime, type DriverMe, type DriverVehicle, type SessionRow,
  type VehicleType,
} from "@/lib/driver";
import { PROVINCE } from "@/lib/regions";

const PLATE_RE = /^\d{2}\s?[A-Z]{1,3}\s?\d{2,4}$/;
const PHOTO_STATUS: Record<string, string> = { beklemede: "Onay bekliyor", onaylandi: "Onaylı", reddedildi: "Reddedildi" };
type Msg = { ok: boolean; text: string } | null;

/** +905321234567 → +90 532 123 45 67 (yurt dışı numara olduğu gibi). */
function phoneText(p: string | null): string {
  const m = p && /^\+90(\d{3})(\d{3})(\d{2})(\d{2})$/.exec(p);
  return m ? `+90 ${m[1]} ${m[2]} ${m[3]} ${m[4]}` : p ?? "";
}

function Note({ msg }: { msg: Msg }) {
  if (!msg) return null;
  return <p className={msg.ok ? "dp-ok" : "field-error"} role={msg.ok ? "status" : "alert"}>{msg.text}</p>;
}

function Contact() {
  const { me, setMe } = useDriver();
  const [whatsapp, setWhatsapp] = useState(me.whatsapp_phone ?? "");
  const [province, setProvince] = useState(me.operating_province ?? "");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      setMe(await dapi<DriverMe>("driver/me/contact", { method: "PUT", body: { whatsapp_phone: whatsapp.trim() || null, operating_province: province || null } }));
      setMsg({ ok: true, text: "İletişim bilgileri kaydedildi." });
    } catch (err) {
      setMsg({ ok: false, text: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card stack" onSubmit={save} aria-labelledby="ct-title" noValidate>
      <h2 id="ct-title">İletişim ve bölge</h2>
      <div className="dp-form-grid">
        <div className="field">
          <label htmlFor="ct-phone">Telefon (giriş numaranız)</label>
          <input id="ct-phone" value={phoneText(me.phone)} readOnly aria-describedby="ct-phone-hint" className="tabular" />
          <span className="hint" id="ct-phone-hint">Değiştirmek için destekle görüşün.</span>
        </div>
        <div className="field">
          <label htmlFor="ct-wa">WhatsApp numarası (isteğe bağlı)</label>
          <input id="ct-wa" type="tel" inputMode="tel" placeholder="+90 5XX XXX XX XX" maxLength={20} value={whatsapp} onChange={(e) => setWhatsapp(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="ct-prov">Çalıştığınız il</label>
          <select id="ct-prov" value={province} onChange={(e) => setProvince(e.target.value)}>
            <option value="">Seçin</option>
            {Object.entries(PROVINCE).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </div>
      </div>
      <p className="hint">IBAN değişikliği güvenlik için destek üzerinden yapılır.</p>
      <Note msg={msg} />
      <div><button className="btn secondary" type="submit" disabled={busy}>{busy ? "Kaydediliyor…" : "Kaydet"}</button></div>
    </form>
  );
}

function Profile() {
  const { me, setMe } = useDriver();
  const [langs, setLangs] = useState<string[]>(me.languages.length ? me.languages : ["tr"]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);
  const [photoKey, setPhotoKey] = useState(0);

  async function saveLangs() {
    setBusy(true);
    setMsg(null);
    try {
      setMe(await dapi<DriverMe>("driver/me/profile", { method: "PUT", body: { languages: langs } }));
      setMsg({ ok: true, text: "Diller kaydedildi." });
    } catch (err) {
      setMsg({ ok: false, text: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  async function uploadPhoto(file: File | undefined) {
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) return setMsg({ ok: false, text: "Fotoğraf en çok 5 MB olabilir." });
    const form = new FormData();
    form.set("file", file);
    setBusy(true);
    setMsg(null);
    try {
      setMe(await dupload<DriverMe>("driver/me/photo", form));
      setPhotoKey((k) => k + 1);
      setMsg({ ok: true, text: "Fotoğraf yüklendi; onaylanınca yolcuya gösterilir." });
    } catch (err) {
      setMsg({ ok: false, text: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card stack" aria-labelledby="pf-title">
      <h2 id="pf-title">Sürücü kartı</h2>
      <p className="muted">Yolcu, sürücü atandığında adınızı, fotoğrafınızı ve konuştuğunuz dilleri görür.</p>
      <div className="dp-photo-row">
        <div className="dp-photo">
          {me.has_photo
            // eslint-disable-next-line @next/next/no-img-element -- oturumlu vekil üzerinden gelen kişisel görsel
            ? <img src={`/bff/driver/driver/me/photo?v=${photoKey}`} alt="Profil fotoğrafınız" width={96} height={96} />
            : <Icon name="user" size={36} />}
        </div>
        <div className="dp-photo-meta">
          {me.photo_status && <span className={`badge ${tone(me.photo_status === "onaylandi" ? "onayli" : me.photo_status)}`}>{PHOTO_STATUS[me.photo_status] ?? me.photo_status}</span>}
          {me.photo_reject_reason && <p className="field-error">Ret nedeni: {me.photo_reject_reason}</p>}
          <label className="btn small secondary dp-file">
            <Icon name="upload" size={16} /> {me.has_photo ? "Fotoğrafı değiştir" : "Fotoğraf yükle"}
            <input type="file" accept="image/jpeg,image/png" className="sr-only" disabled={busy} onChange={(e) => void uploadPhoto(e.target.files?.[0])} />
          </label>
          <span className="hint">Yüzünüz net görünsün; JPEG veya PNG, en çok 5 MB.</span>
        </div>
      </div>
      <fieldset className="dp-fieldset">
        <legend>Konuştuğunuz diller</legend>
        <div className="row">
          {Object.entries(LANGUAGES).map(([code, label]) => {
            const on = langs.includes(code);
            return (
              <button key={code} type="button" className={`chip${on ? " on" : ""}`} aria-pressed={on}
                onClick={() => setLangs(on ? langs.filter((l) => l !== code) : [...langs, code])}>{label}</button>
            );
          })}
        </div>
      </fieldset>
      <Note msg={msg} />
      <div><button className="btn secondary" type="button" onClick={saveLangs} disabled={busy || langs.length === 0}>Dilleri kaydet</button></div>
    </section>
  );
}

const EMPTY = { plate: "", type: "minivan", brand: "", model: "", year: "", capacity: "6", color: "" };

function Vehicles() {
  const [vehicles, setVehicles] = useState<DriverVehicle[] | null>(null);
  const [types, setTypes] = useState<VehicleType[]>([]);
  const [form, setForm] = useState(EMPTY);
  const [adding, setAdding] = useState(false);
  const [colors, setColors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);

  const load = useCallback(async () => {
    try {
      const [v, t] = await Promise.all([dapi<DriverVehicle[]>("driver/vehicles"), dapi<VehicleType[]>("vehicle-types")]);
      setVehicles(v);
      setTypes(t);
      setAdding(v.length === 0);
    } catch (err) {
      setMsg({ ok: false, text: errorText(err) });
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    const plate = form.plate.toUpperCase().trim();
    if (!PLATE_RE.test(plate)) return setMsg({ ok: false, text: "Plakayı 07 ABC 123 biçiminde yazın." });
    if (!form.brand.trim() || !form.model.trim()) return setMsg({ ok: false, text: "Marka ve modeli yazın." });
    setBusy(true);
    setMsg(null);
    try {
      await dapi("driver/vehicles", {
        body: {
          plate, vehicle_type_code: form.type, brand: form.brand.trim(), model: form.model.trim(),
          year: form.year ? Number(form.year) : null, capacity: Number(form.capacity), color: form.color.trim() || null,
        },
      });
      setForm(EMPTY);
      setMsg({ ok: true, text: "Araç eklendi. Belgeler sayfasından araç fotoğraflarını ve belgelerini yükleyin." });
      await load();
    } catch (err) {
      setMsg({ ok: false, text: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  async function saveColor(v: DriverVehicle) {
    setBusy(true);
    setMsg(null);
    try {
      await dapi(`driver/vehicles/${v.id}`, { method: "PATCH", body: { color: (colors[v.id] ?? v.color ?? "").trim() || null } });
      setMsg({ ok: true, text: `${v.plate} rengi kaydedildi.` });
      await load();
    } catch (err) {
      setMsg({ ok: false, text: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  const typeName = (code: string) => types.find((t) => t.code === code)?.name ?? code;

  return (
    <section className="card stack" id="araclar" aria-labelledby="vh-title">
      <h2 id="vh-title">Araçlarım</h2>
      {vehicles && vehicles.length > 0 && (
        <ul className="dp-vehicles">
          {vehicles.map((v) => (
            <li key={v.id}>
              <div className="row spread">
                <div className="row">
                  <span className="plate dp-plate">{v.plate}</span>
                  <span><strong>{v.brand} {v.model}</strong> <span className="muted">· {typeName(v.vehicle_type_code)} · {v.capacity} yolcu</span></span>
                </div>
                <span className={`badge ${tone(v.status)}`}>{VEHICLE_STATUS[v.status] ?? v.status}</span>
              </div>
              <div className="dp-inline">
                <div className="field">
                  <label htmlFor={`col-${v.id}`}>Renk (yolcu aracı tanısın)</label>
                  <input id={`col-${v.id}`} maxLength={30} placeholder="Siyah" value={colors[v.id] ?? v.color ?? ""}
                    onChange={(e) => setColors({ ...colors, [v.id]: e.target.value })} />
                </div>
                <button className="btn small secondary" type="button" onClick={() => saveColor(v)} disabled={busy}>Kaydet</button>
              </div>
              {v.missing_documents.length > 0 && <p className="hint">{v.missing_documents.length} belge veya fotoğraf eksik ya da onay bekliyor.</p>}
            </li>
          ))}
        </ul>
      )}
      {adding ? (
        <form className="stack" onSubmit={add} noValidate aria-label="Araç ekle">
          <h3>Araç ekle</h3>
          <div className="dp-form-grid">
            <div className="field">
              <label htmlFor="vh-plate">Plaka</label>
              <input id="vh-plate" placeholder="07 ABC 123" autoCapitalize="characters" value={form.plate} onChange={(e) => setForm({ ...form, plate: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="vh-type">Araç tipi</label>
              <select id="vh-type" value={form.type} onChange={(e) => setForm({ ...form, type: e.target.value })}>
                {types.map((t) => <option key={t.code} value={t.code}>{t.name}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="vh-brand">Marka</label>
              <input id="vh-brand" maxLength={50} value={form.brand} onChange={(e) => setForm({ ...form, brand: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="vh-model">Model</label>
              <input id="vh-model" maxLength={50} value={form.model} onChange={(e) => setForm({ ...form, model: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="vh-year">Yıl</label>
              <input id="vh-year" inputMode="numeric" maxLength={4} value={form.year} onChange={(e) => setForm({ ...form, year: e.target.value.replace(/\D/g, "") })} />
            </div>
            <div className="field">
              <label htmlFor="vh-cap">Yolcu kapasitesi</label>
              <input id="vh-cap" inputMode="numeric" maxLength={2} value={form.capacity} onChange={(e) => setForm({ ...form, capacity: e.target.value.replace(/\D/g, "") })} />
            </div>
            <div className="field">
              <label htmlFor="vh-color">Renk</label>
              <input id="vh-color" maxLength={30} placeholder="Siyah" value={form.color} onChange={(e) => setForm({ ...form, color: e.target.value })} />
            </div>
          </div>
          <Note msg={msg} />
          <div className="row">
            <button className="btn" type="submit" disabled={busy}>{busy ? "Ekleniyor…" : "Aracı ekle"}</button>
            {vehicles && vehicles.length > 0 && <button className="btn ghost" type="button" onClick={() => setAdding(false)}>Vazgeç</button>}
          </div>
        </form>
      ) : (
        <>
          <Note msg={msg} />
          <div><button className="btn secondary" type="button" onClick={() => { setAdding(true); setMsg(null); }}>Başka araç ekle</button></div>
        </>
      )}
    </section>
  );
}

type Device = { device: string; sessions: SessionRow[]; current: boolean; latest: string };

/** Aynı cihaz etiketli oturumlar tek satırda toplanır (her girişte yeni oturum açılır; liste uzamasın). */
function groupDevices(rows: SessionRow[]): Device[] {
  const groups = new Map<string, Device>();
  for (const r of rows) {
    const g = groups.get(r.device) ?? { device: r.device, sessions: [], current: false, latest: r.created_at };
    g.sessions.push(r);
    g.current = g.current || r.current;
    if (r.created_at > g.latest) g.latest = r.created_at;
    groups.set(r.device, g);
  }
  return [...groups.values()].sort((a, b) => Number(b.current) - Number(a.current) || b.latest.localeCompare(a.latest));
}

function Sessions() {
  const router = useRouter();
  const [rows, setRows] = useState<SessionRow[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);

  const load = useCallback(async () => {
    try {
      setRows(await dapi<SessionRow[]>("auth/sessions"));
    } catch (err) {
      setMsg({ ok: false, text: errorText(err) });
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function revoke(ids: string[]) {
    setBusy(true);
    setMsg(null);
    try {
      for (const id of ids) await dapi(`auth/sessions/${id}`, { method: "DELETE" });
      setMsg({ ok: true, text: "Oturum kapatıldı." });
      await load();
    } catch (err) {
      setMsg({ ok: false, text: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  async function revokeAll() {
    setBusy(true);
    setMsg(null);
    try {
      await dapi("auth/logout-all", { method: "POST" });
      router.replace("/");
    } catch (err) {
      setMsg({ ok: false, text: errorText(err) });
      setBusy(false);
    }
  }

  return (
    <section className="card stack" aria-labelledby="ss-title">
      <h2 id="ss-title">Giriş yapılan cihazlar</h2>
      <p className="muted">
        Hesabınıza bu cihazlardan girildi. Yeni bir cihazdan girişte telefonunuza SMS ile haber verilir. Tanımadığınız bir
        cihaz görürseniz oturumunu kapatın ve destekle görüşün.
      </p>
      {rows && (
        <ul className="dp-vehicles">
          {groupDevices(rows).map((g) => {
            const others = g.sessions.filter((s) => !s.current);
            return (
              <li key={g.device}>
                <div className="row spread">
                  <div>
                    <strong>{g.device}</strong>{g.current && <span className="badge ok dp-now">Bu cihaz</span>}
                    <span className="hint">
                      Son giriş: {trDateTime(g.latest)}{g.sessions.length > 1 ? ` · ${g.sessions.length} açık oturum` : ""}
                    </span>
                  </div>
                  {others.length > 0 && (
                    <button className="btn small secondary" type="button" disabled={busy} onClick={() => revoke(others.map((s) => s.id))}>
                      {g.current ? `Eski oturumları kapat (${others.length})` : "Oturumu kapat"}
                    </button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
      <Note msg={msg} />
      <div>
        <button className="btn secondary" type="button" disabled={busy} onClick={revokeAll}>Tüm cihazlardan çıkış yap</button>
      </div>
    </section>
  );
}

function Account() {
  const { me } = useDriver();
  // AUTH-06: askıdaki/pasif sürücü hesap bilgilerini değiştiremez (backend `driver_suspended`).
  if (me.status === "askida" || me.status === "pasif") {
    return (
      <div className="stack dp-stack">
        <p className="alert error">Hesabınız {me.status === "askida" ? "askıda" : "pasif"}; hesap ve araç bilgileri değiştirilemez. Destekle görüşün.</p>
        <Sessions />
      </div>
    );
  }
  return (
    <div className="stack dp-stack">
      <Contact />
      <Profile />
      <Vehicles />
      <Sessions />
    </div>
  );
}

export default function DriverAccountPage() {
  return (
    <DriverFrame title="Hesap ve araçlar" intro="İletişim bilgileriniz, sürücü kartınız ve araçlarınız.">
      <Account />
    </DriverFrame>
  );
}
