"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import DocUpload, { latest } from "@/components/driver/DocUpload";
import DriverFrame, { useDriver } from "@/components/driver/DriverFrame";
import {
  DOC_LABEL, DOC_TYPES_DRIVER, VEHICLE_DOCS, VEHICLE_PHOTOS, VEHICLE_STATUS, dapi, errorText, tone, trDate,
  type DocAlert, type DriverDocument, type DriverVehicle,
} from "@/lib/driver";

type Tab = "driver" | "vehicle";
// Mobil ekranla aynı: SRC ve turizm taşımacılığı yetkisi zorunlu değilse listelenmez.
const OPTIONAL = ["src_belgesi", "turizm_tasimacilik_yetki"];

function Documents() {
  const { me, reload } = useDriver();
  const [tab, setTab] = useState<Tab>("driver");
  const [welcome, setWelcome] = useState(false);
  const [docs, setDocs] = useState<DriverDocument[]>([]);
  const [vehicles, setVehicles] = useState<DriverVehicle[]>([]);
  const [alerts, setAlerts] = useState<DocAlert[]>([]);
  const [vehicleId, setVehicleId] = useState<string | null>(null);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    if (q.get("arac")) setTab("vehicle");
    if (q.get("yeni")) setWelcome(true);
  }, []);

  const load = useCallback(async () => {
    try {
      const [d, v, a] = await Promise.all([
        dapi<DriverDocument[]>("driver/documents"),
        dapi<DriverVehicle[]>("driver/vehicles"),
        dapi<DocAlert[]>("driver/document-alerts"),
      ]);
      setDocs(d);
      setVehicles(v);
      setAlerts(a);
      setVehicleId((cur) => (cur && v.some((x) => x.id === cur) ? cur : v[0]?.id ?? null));
    } catch (e) {
      setMessage({ ok: false, text: errorText(e) });
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const done = useCallback((text: string) => {
    setMessage({ ok: true, text });
    void load();
    void reload();
  }, [load, reload]);

  const required = useMemo(() => {
    const base = Object.keys(DOC_TYPES_DRIVER).filter((k) => !OPTIONAL.includes(k));
    return [...base, ...me.missing_documents.filter((k) => !base.includes(k))];
  }, [me]);
  const current = vehicles.find((v) => v.id === vehicleId) ?? null;
  const vehicleDocs = useMemo(() => {
    const base = Object.keys(VEHICLE_DOCS).filter((k) => k !== "ticari_plaka_yetki");
    const extra = (current?.missing_documents ?? []).filter((k) => !base.includes(k) && !(k in VEHICLE_PHOTOS));
    return [...base, ...extra];
  }, [current]);

  return (
    <div className="stack dp-stack">
      {welcome && (
        <div className="alert ok">
          Başvurunuz alındı. Şimdi kişisel belgelerinizi yükleyin, ardından <Link className="text-link" href="/surucu/hesap#araclar">aracınızı ekleyip</Link> araç belgelerini ve fotoğraflarını yükleyin.
        </div>
      )}
      {alerts.map((a) => (
        <div key={a.id} className={`alert ${a.days_left < 0 ? "error" : "info"}`}>
          {DOC_LABEL[a.doc_type] ?? a.doc_type}: {a.days_left < 0 ? "süresi doldu" : `${a.days_left} gün kaldı`} ({trDate(a.valid_until)}). Yenisini yükleyin.
        </div>
      ))}
      <div className="dp-seg" role="tablist" aria-label="Belge grubu">
        <button type="button" role="tab" aria-selected={tab === "driver"} className={tab === "driver" ? "on" : ""} onClick={() => setTab("driver")}>
          Kişisel belgeler <span className="dp-seg-count">{required.length - me.missing_documents.filter((d) => required.includes(d)).length}/{required.length}</span>
        </button>
        <button type="button" role="tab" aria-selected={tab === "vehicle"} className={tab === "vehicle" ? "on" : ""} onClick={() => setTab("vehicle")}>
          Araç belgeleri
        </button>
      </div>
      {message && <p className={`alert ${message.ok ? "ok" : "error"}`} role={message.ok ? "status" : "alert"}>{message.text}</p>}

      {tab === "driver" && (
        <section className="card" aria-label="Kişisel belgeler">
          <p className="muted">Her belge ayrı incelenir. Onaylı ve geçerli belgelerle iş alırsınız. Dosyalar şifreli saklanır.</p>
          <ul className="dp-docs">
            {required.map((k) => (
              <DocUpload key={k} docType={k} label={DOC_LABEL[k] ?? k} doc={latest(docs, me.id, k)} onDone={done} />
            ))}
          </ul>
        </section>
      )}

      {tab === "vehicle" && (
        vehicles.length === 0 ? (
          <section className="card">
            <h2>Önce aracınızı ekleyin</h2>
            <p className="muted">Araç belgeleri ve fotoğrafları araca bağlı yüklenir.</p>
            <Link className="btn" href="/surucu/hesap#araclar">Araç ekle</Link>
          </section>
        ) : (
          <>
            {vehicles.length > 1 && (
              <div className="row" role="group" aria-label="Araç">
                {vehicles.map((v) => (
                  <button key={v.id} type="button" className={`chip${v.id === vehicleId ? " on" : ""}`} aria-pressed={v.id === vehicleId}
                    onClick={() => setVehicleId(v.id)}>{v.plate}</button>
                ))}
              </div>
            )}
            {current && (
              <>
                <section className="card" aria-label="Araç">
                  <div className="row spread">
                    <div className="row">
                      <span className="plate dp-plate">{current.plate}</span>
                      <strong>{current.brand} {current.model}</strong>
                    </div>
                    <span className={`badge ${tone(current.status)}`}>{VEHICLE_STATUS[current.status] ?? current.status}</span>
                  </div>
                </section>
                <section className="card" aria-labelledby="vp-title">
                  <h2 id="vp-title">Araç fotoğrafları</h2>
                  <p className="muted">Gün ışığında, aracın tamamı görünecek şekilde çekin. JPEG veya PNG.</p>
                  <ul className="dp-docs">
                    {Object.entries(VEHICLE_PHOTOS).map(([k, label]) => (
                      <DocUpload key={k} docType={k} label={label} vehicleId={current.id} photo doc={latest(docs, current.id, k)} onDone={done} />
                    ))}
                  </ul>
                </section>
                <section className="card" aria-labelledby="vd-title">
                  <h2 id="vd-title">Araç belgeleri</h2>
                  <ul className="dp-docs">
                    {vehicleDocs.map((k) => (
                      <DocUpload key={k} docType={k} label={DOC_LABEL[k] ?? k} vehicleId={current.id} doc={latest(docs, current.id, k)} onDone={done} />
                    ))}
                  </ul>
                </section>
              </>
            )}
          </>
        )
      )}
    </div>
  );
}

export default function DriverDocumentsPage() {
  return (
    <DriverFrame title="Belgeler" intro="Kişisel ve araç belgelerinizi yükleyin; süresi dolan belgeleri buradan yenileyin.">
      <Documents />
    </DriverFrame>
  );
}
