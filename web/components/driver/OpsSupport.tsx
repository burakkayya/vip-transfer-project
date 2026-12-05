"use client";

import { useEffect, useState } from "react";
import Icon from "@/components/Icon";
import { displayPhone } from "@/components/SupportContact";
import { dapi } from "@/lib/driver";

type Support = { phone: string | null; whatsapp: string | null; whatsapp_url: string | null };

/** K-92: sürücüler için operasyon hattı (sorun, kaza, yolcu bulunamadı). Admin numara girmediyse çizilmez. */
export default function OpsSupport() {
  const [support, setSupport] = useState<Support | null>(null);
  useEffect(() => {
    dapi<Support>("driver/support").then(setSupport, () => undefined);
  }, []);
  if (!support || !(support.whatsapp_url || support.phone)) return null;
  return (
    <section className="card support-card" aria-labelledby="ops-title">
      <div className="support-copy">
        <h2 id="ops-title">Operasyon hattı</h2>
        <p className="muted">Yolculukta sorun, kaza, yolcuya ulaşamama ya da hesabınızla ilgili her konuda bize ulaşın.</p>
      </div>
      <div className="support-actions">
        {support.whatsapp_url && (
          <a className="btn whatsapp" href={support.whatsapp_url} target="_blank" rel="noopener noreferrer">
            <Icon name="whatsapp" size={18} /> WhatsApp&apos;tan yazın
          </a>
        )}
        {support.phone && (
          <a className="btn secondary" href={`tel:${support.phone}`}>
            <Icon name="phone" size={18} /> Arayın <span className="support-number">{displayPhone(support.phone)}</span>
          </a>
        )}
      </div>
    </section>
  );
}
