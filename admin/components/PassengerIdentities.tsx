"use client";

import { useState } from "react";
import PassengerFields, { PAX_ERROR, paxId } from "@/components/PassengerFields";
import { Msg, Table, useAction } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import {
  firstPassengerError, passengerApiError, toPassengersIn, validatePassengers, type PassengerErrorKey,
  type PassengerErrors, type PassengerRow,
} from "@/lib/passengers";

export interface StoredPassenger {
  position: number;
  first_name: string;
  last_name: string;
  nationality: string;
  gender: string;
  /** Maskeli: yalnızca son 3 hane. */
  id_number: string;
}

/** K-94: U-ETDS yolcu listesi ve operasyonun düzeltme formu. Numara boş bırakılırsa kayıtlı olan korunur. */
export default function PassengerIdentities({ bookingId, count, passengers, editable, onSaved }: {
  bookingId: string;
  count: number;
  passengers: StoredPassenger[];
  editable: boolean;
  onSaved: () => void;
}) {
  const [rows, setRows] = useState<PassengerRow[] | null>(null);
  const [errors, setErrors] = useState<PassengerErrors>({});
  const action = useAction();
  const stored = (i: number) => passengers.find((p) => p.position === i + 1);
  /** Kayıtlı numara korunabilir mi: satır var ve uyruk değişmedi. */
  const canKeep = (r: PassengerRow, i: number) => stored(i)?.nationality === r.nationality;

  if (passengers.length === 0 && !editable) return null;

  function edit() {
    setErrors({});
    action.setMessage(null);
    setRows(Array.from({ length: count }, (_, i) => {
      const p = stored(i);
      return {
        firstName: p?.first_name ?? "", lastName: p?.last_name ?? "", nationality: p?.nationality ?? "TR",
        gender: (p?.gender ?? "") as PassengerRow["gender"], idNumber: "",
      };
    }));
  }

  function showErrors(found: PassengerErrors<PassengerErrorKey>) {
    setErrors(Object.fromEntries(Object.entries(found).map(([i, e]) => [
      i, Object.fromEntries(Object.entries(e).map(([f, key]) => [f, PAX_ERROR[key]])),
    ])));
    const bad = firstPassengerError(found);
    if (bad) window.setTimeout(() => document.getElementById(paxId(bad.index, bad.field))?.focus(), 50);
    return bad !== null;
  }

  async function save() {
    if (!rows) return;
    const found = validatePassengers(rows);
    rows.forEach((r, i) => {
      if (!r.idNumber && canKeep(r, i) && found[i]) {
        delete found[i].id;
        if (Object.keys(found[i]).length === 0) delete found[i];
      }
    });
    if (showErrors(found)) return;
    // Yalnızca değişen yolcular gönderilir: başka personelin diğer yolcudaki düzeltmesi geri alınmasın.
    const changed = toPassengersIn(rows)
      .map((p, i) => ({ ...p, position: i + 1, id_number: p.id_number || null }))
      .filter((p) => {
        const s = stored(p.position - 1);
        return !s || p.id_number !== null || p.first_name !== s.first_name || p.last_name !== s.last_name
          || p.nationality !== s.nationality || p.gender !== s.gender;
      });
    if (changed.length === 0) {
      setRows(null);
      return;
    }
    const ok = await action.run(async () => {
      try {
        const r = await api<{ resubmitted: boolean }>(`admin/bookings/${bookingId}/passengers`, {
          method: "PUT",
          body: { passengers: changed },
        });
        action.setMessage({
          ok: true,
          text: r.resubmitted
            ? "Yolcu kimlikleri kaydedildi. U-ETDS bildirimi yeni bilgilerle yeniden gönderilecek."
            : "Yolcu kimlikleri kaydedildi.",
        });
      } catch (e) {
        const pe = passengerApiError(e);
        if (pe && pe.index !== null && e instanceof ApiError) {
          showErrors({ [pe.index]: { id: pe.key } });
          throw new ApiError(e.status, e.code, `${pe.index + 1}. yolcu: ${PAX_ERROR[pe.key]}`);
        }
        throw e;
      }
    });
    if (ok) {
      setRows(null);
      onSaved();
    }
  }

  return (
    <section className="stack" aria-labelledby="pax-title">
      <div className="row spread">
        <h2 id="pax-title">Yolcu kimlikleri (U-ETDS)</h2>
        {editable && !rows && (
          <button className="btn small secondary" type="button" onClick={edit}>Kimlikleri düzelt</button>
        )}
      </div>
      <p className="hint">Kimlik no yalnızca son 3 hane görünür; kayıtlar son alıştan 24 saat sonra silinir.</p>
      {!rows && <Msg message={action.message} />}
      {rows ? (
        <form className="card stack" onSubmit={(e) => { e.preventDefault(); void save(); }}>
          <PassengerFields rows={rows} errors={errors}
            onChange={(i, patch) => {
              setRows(rows.map((r, k) => (k === i ? { ...r, ...patch } : r)));
              setErrors((prev) => ({ ...prev, [i]: {} }));
            }}
            idHint={(i) => (canKeep(rows[i], i) ? `Boş bırakılırsa ${stored(i)?.id_number} korunur` : undefined)} />
          <Msg message={action.message} />
          <div className="row">
            <button className="btn" type="submit" disabled={action.busy}>Kaydet</button>
            <button className="btn secondary" type="button" disabled={action.busy} onClick={() => { action.setMessage(null); setRows(null); }}>Vazgeç</button>
          </div>
        </form>
      ) : (
        <Table
          rows={passengers}
          rowKey={(p) => String(p.position)}
          empty="Yolcu kimliği kaydı yok."
          columns={[
            { key: "no", title: "#", render: (p) => p.position },
            { key: "name", title: "Ad soyad", render: (p) => `${p.first_name} ${p.last_name}` },
            { key: "nat", title: "Uyruk", render: (p) => p.nationality },
            { key: "gender", title: "Cinsiyet", render: (p) => (p.gender === "E" ? "Erkek" : "Kadın") },
            { key: "id", title: "Kimlik / pasaport no", render: (p) => <span className="mono">{p.id_number}</span> },
          ]}
        />
      )}
    </section>
  );
}
