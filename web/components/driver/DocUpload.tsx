"use client";

import { useId, useRef, useState } from "react";
import Icon from "@/components/Icon";
import { DOC_HINT, DOC_STATUS, EXPIRY_REQUIRED, dapi, dupload, errorText, todayIso, tone, trDate, type DriverDocument } from "@/lib/driver";

/** Sahibin bu türdeki en yeni belgesi. */
export function latest(docs: DriverDocument[], ownerId: string, docType: string): DriverDocument | null {
  return docs.filter((d) => d.owner_id === ownerId && d.doc_type === docType)
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0] ?? null;
}

/**
 * Tek belge satırı: durum, geçerlilik, yükleme (PDF/JPEG/PNG, 10 MB) ve incelemede bekleyeni geri çekme.
 * Araç fotoğraflarında yalnızca JPEG/PNG kabul edilir.
 */
export default function DocUpload(props: {
  docType: string;
  label: string;
  doc: DriverDocument | null;
  vehicleId?: string;
  photo?: boolean;
  onDone: (message: string) => void;
}) {
  const id = useId();
  const fileRef = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [validUntil, setValidUntil] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const needsDate = EXPIRY_REQUIRED.has(props.docType);
  const doc = props.doc;
  const pending = doc?.status === "beklemede";
  const expired = doc?.valid_until && doc.valid_until < todayIso();
  const status = expired && doc?.status === "onayli" ? "suresi_doldu" : doc?.status;

  async function upload(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return setError("Bir dosya seçin.");
    if (file.size > 10 * 1024 * 1024) return setError("Dosya en çok 10 MB olabilir.");
    if (needsDate && !validUntil) return setError("Belgenin son geçerlilik tarihini girin.");
    const form = new FormData();
    form.set("doc_type", props.docType);
    form.set("file", file);
    if (validUntil) form.set("valid_until", validUntil);
    if (props.vehicleId) form.set("vehicle_id", props.vehicleId);
    setBusy(true);
    setError(null);
    try {
      await dupload("driver/documents", form);
      setOpen(false);
      setFile(null);
      setValidUntil("");
      props.onDone(`${props.label} yüklendi, incelemeye gönderildi.`);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function withdraw() {
    if (!doc) return;
    setBusy(true);
    setError(null);
    try {
      await dapi(`driver/documents/${doc.id}`, { method: "DELETE" });
      props.onDone(`${props.label} geri çekildi.`);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="dp-doc">
      <div className="dp-doc-main">
        <div className="dp-doc-text">
          <span className="dp-doc-name">{props.label}</span>
          {DOC_HINT[props.docType] && <span className="hint">{DOC_HINT[props.docType]}</span>}
        </div>
        <div className="dp-doc-meta">
          {doc ? (
            <>
              <span className={`badge ${tone(status ?? "")}`}>{DOC_STATUS[status ?? ""] ?? status}</span>
              {doc.valid_until && <span className="hint tabular">Geçerlilik: {trDate(doc.valid_until)}</span>}
            </>
          ) : (
            <span className="badge">Yüklenmedi</span>
          )}
        </div>
        <div className="dp-doc-actions">
          {pending ? (
            <button type="button" className="btn small secondary" onClick={withdraw} disabled={busy}>Geri çek</button>
          ) : (
            <button type="button" className="btn small secondary" aria-expanded={open} aria-controls={`${id}-form`}
              onClick={() => { setOpen(!open); setError(null); }}>
              <Icon name="upload" size={16} /> {doc ? "Yenisini yükle" : "Yükle"}
            </button>
          )}
        </div>
      </div>
      {open && !pending && (
        <form id={`${id}-form`} className="dp-doc-form" onSubmit={upload} noValidate>
          <div className="field">
            <label htmlFor={`${id}-file`}>Dosya ({props.photo ? "JPEG veya PNG" : "PDF, JPEG veya PNG"}, en çok 10 MB)</label>
            <input id={`${id}-file`} ref={fileRef} type="file" accept={props.photo ? "image/jpeg,image/png" : "application/pdf,image/jpeg,image/png"}
              onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </div>
          {needsDate && (
            <div className="field">
              <label htmlFor={`${id}-date`}>Son geçerlilik tarihi</label>
              <input id={`${id}-date`} type="date" value={validUntil} onChange={(e) => setValidUntil(e.target.value)} />
            </div>
          )}
          <div className="row">
            <button className="btn small" type="submit" disabled={busy}>{busy ? "Yükleniyor…" : "Gönder"}</button>
            <button className="btn small ghost" type="button" onClick={() => setOpen(false)} disabled={busy}>Vazgeç</button>
          </div>
        </form>
      )}
      {error && <p className="field-error" role="alert">{error}</p>}
    </li>
  );
}
