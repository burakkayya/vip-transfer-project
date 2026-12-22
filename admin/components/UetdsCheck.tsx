"use client";

import { useState } from "react";
import { Field, Msg, useAction } from "@/components/ui";
import { ApiError, api } from "@/lib/api";

/**
 * K-94: U-ETDS'nin yanıtı alınamadı ya da bilinen sefer reddedildi. Çift sefer açılmasın diye bildirim durur;
 * operasyon U-ETDS ekranına bakıp sonucu burada bildirir.
 */
export default function UetdsCheck({ legId, legOrder, tripRef, onResolved }: {
  legId: string;
  legOrder: number;
  tripRef: string | null;
  onResolved: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [ref, setRef] = useState(tripRef ?? "");
  const action = useAction();

  async function send(body: { trip_ref: string } | { not_found: true }) {
    const ok = await action.run(async () => {
      try {
        await api(`admin/legs/${legId}/uetds/resolve`, { body });
      } catch (e) {
        if (e instanceof ApiError && e.code === "uetds_not_resolvable") onResolved(); // başka yerde çözüldü: güncel durumu göster
        throw e;
      }
    });
    if (ok) onResolved();
  }

  if (!open) {
    return (
      <button className="btn small" type="button" aria-label={`Bacak ${legOrder} U-ETDS kontrol sonucunu gir`} onClick={() => setOpen(true)}>
        Kontrol sonucunu gir
      </button>
    );
  }
  return (
    <form className="stack tight" onSubmit={(e) => { e.preventDefault(); void send({ trip_ref: ref.trim() }); }}>
      <Field label="U-ETDS'deki açık seferin referans no" hint="Bu sefer kapatılır; iş sürüyorsa yenisi açılır">
        <input className="mono" readOnly={tripRef !== null} value={ref} maxLength={64} autoComplete="off" onChange={(e) => setRef(e.target.value)} />
      </Field>
      <button className="btn small" type="submit" disabled={action.busy || !/^[A-Za-z0-9-]+$/.test(ref.trim())}>Bu seferi kapat</button>
      <button className="btn small secondary" type="button" disabled={action.busy}
        onClick={() => {
          if (confirm("U-ETDS ekranında bu iş için açık sefer olmadığını kontrol ettiniz mi? Açık sefer varsa bakanlıkta iki kayıt oluşur.")) {
            void send({ not_found: true });
          }
        }}>
        Açık sefer yok
      </button>
      <Msg message={action.message} />
    </form>
  );
}
