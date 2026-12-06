"use client";

import { useEffect, useState } from "react";
import { ErrorBox, Msg, PageHead, Table, useAction, useData } from "@/components/ui";
import { api } from "@/lib/api";

type Value = string | number | boolean | string[] | Record<string, unknown>;

const DESCRIPTIONS: Record<string, string> = {
  scheduled_min_lead_hours: "Planlı rezervasyon için alıştan en az kaç saat önce (saat)",
  pending_payment_minutes: "Ödenmeyen rezervasyonun iptal süresi (dakika)",
  try_rounding_step: "TRY fiyat yuvarlama adımı (TL)",
  kvkk_disclosure_version: "KVKK aydınlatma metni sürümü",
  distance_sales_version: "Mesafeli satış ön bilgilendirme sürümü",
  required_driver_documents: "Sürücü için zorunlu belgeler",
  required_vehicle_documents: "Araç için zorunlu belgeler",
  document_expiry_warning_days: "Belge süresi uyarısı (gün önce)",
  uetds_submit_before_minutes: "U-ETDS: sefer bildirimi alıştan kaç dakika önce gönderilsin (60-1440 dakika)",
  unassigned_alarm_hours: "Atanmamış iş alarmı: alıştan kaç saat önce hâlâ sürücüsüzse uyar (2-24 saat; U-ETDS için sürücü ve araç gerekir)",
  support_phone: "Müşteri destek telefonu (web, müşteri uygulaması, bildirimler). Örnek: +902420000000",
  support_whatsapp: "Müşteri WhatsApp destek numarası. Örnek: +905320000000",
  support_hours: "Destek çalışma saatleri (ör. 08:00-24:00). Boşsa 7/24 yazılır",
  driver_ops_phone: "Sürücüler için operasyon telefonu (sürücü uygulaması ve paneli)",
  driver_ops_whatsapp: "Sürücüler için operasyon WhatsApp numarası",
};

/** K-92: destek hatları ayrı bölümde, sistem ayarlarından önce gösterilir. Boş numara o kanalı gizler. */
const SUPPORT_KEYS = ["support_whatsapp", "support_phone", "support_hours", "driver_ops_whatsapp", "driver_ops_phone"];

/** Ekran 19: sistem ayarları. Değer türü değiştirilemez; her değişiklik denetim kaydına yazılır. */
export default function SettingsPage() {
  const { data, error, reload } = useData<Record<string, Value>>("admin/settings");
  const action = useAction();
  const [drafts, setDrafts] = useState<Record<string, string>>({});

  useEffect(() => {
    if (data) setDrafts(Object.fromEntries(Object.entries(data).map(([k, v]) => [k, typeof v === "string" ? v : JSON.stringify(v)])));
  }, [data]);

  async function save(key: string) {
    const original = data![key];
    let value: Value;
    try {
      value = typeof original === "string" ? drafts[key] : JSON.parse(drafts[key]);
    } catch {
      action.setMessage({ ok: false, text: `${key}: geçerli JSON değil.` });
      return;
    }
    if (await action.run(() => api(`admin/settings/${key}`, { method: "PUT", body: { value } }), `${key} kaydedildi.`)) void reload();
  }

  const rows = data ? Object.keys(data).filter((k) => !SUPPORT_KEYS.includes(k)).sort() : null;
  const supportRows = data ? SUPPORT_KEYS.filter((k) => k in data) : null;

  const columns = [
    { key: "key", title: "Ayar", render: (k: string) => <><span className="mono">{k}</span><div className="hint">{DESCRIPTIONS[k]}</div></> },
    {
      key: "value",
      title: "Değer",
      render: (k: string) => (
        <input aria-label={k} style={{ width: "100%", minWidth: 280 }} value={drafts[k] ?? ""} onChange={(e) => setDrafts({ ...drafts, [k]: e.target.value })} />
      ),
    },
    {
      key: "act",
      title: "",
      render: (k: string) => {
        const original = data![k];
        const changed = (typeof original === "string" ? original : JSON.stringify(original)) !== drafts[k];
        return <button className="btn small" disabled={!changed || action.busy} onClick={() => save(k)}>Kaydet</button>;
      },
    },
  ];

  return (
    <div className="stack">
      <PageHead title="Sistem ayarları" />
      <Msg message={action.message} />
      <ErrorBox error={error} />
      <h2>Destek hatları</h2>
      <p className="hint">
        Numaralar uluslararası biçimde girilir (+90...). Müşteri hattı web sitesinde, müşteri uygulamasında ve müşteriye giden
        SMS/WhatsApp bildirimlerinde; operasyon hattı sürücü uygulamasında ve sürücü panelinde görünür. Boş bırakılan kanal gösterilmez.
      </p>
      <Table rows={supportRows} rowKey={(k) => k} columns={columns} />
      <h2>Sistem ayarları</h2>
      <p className="hint">Sayılar düz yazılır, listeler JSON olarak: [&quot;surucu_belgesi&quot;, &quot;src_belgesi&quot;].</p>
      <Table rows={rows} rowKey={(k) => k} columns={columns} />
    </div>
  );
}
