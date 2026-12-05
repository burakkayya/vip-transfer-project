"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import Icon from "@/components/Icon";
import { LoadingState } from "@/components/States";
import DriverFrame, { useDriver } from "@/components/driver/DriverFrame";
import OpsSupport from "@/components/driver/OpsSupport";
import { DOC_LABEL, dapi, errorText, tl, trDate, type DocAlert, type DriverVehicle, type Earnings } from "@/lib/driver";

function Overview() {
  const { me } = useDriver();
  const [earnings, setEarnings] = useState<Earnings | null>(null);
  const [alerts, setAlerts] = useState<DocAlert[]>([]);
  const [vehicles, setVehicles] = useState<DriverVehicle[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([
      dapi<Earnings>("driver/earnings"),
      dapi<DocAlert[]>("driver/document-alerts"),
      dapi<DriverVehicle[]>("driver/vehicles"),
    ])
      .then(([e, a, v]) => {
        setEarnings(e);
        setAlerts(a);
        setVehicles(v);
      })
      .catch((e) => setError(errorText(e)));
  }, []);

  if (!vehicles && !error) return <LoadingState label="Yükleniyor" />;
  const list = vehicles ?? [];
  const vehicleMissing = list.reduce((n, v) => n + v.missing_documents.length, 0);
  const todo: { text: string; href: string }[] = [];
  if (me.missing_documents.length) todo.push({ text: `${me.missing_documents.length} kişisel belge eksik veya onay bekliyor`, href: "/belgeler" });
  if (vehicles && list.length === 0) todo.push({ text: "Aracınızı ekleyin", href: "/hesap#araclar" });
  else if (vehicleMissing) todo.push({ text: `${vehicleMissing} araç belgesi veya fotoğrafı eksik ya da onay bekliyor`, href: "/belgeler?arac=1" });
  if (!me.has_photo) todo.push({ text: "Profil fotoğrafı yükleyin (yolcu sizi tanısın)", href: "/hesap" });
  const owed = Object.entries(earnings?.owed ?? {}).filter(([, v]) => Number(v) > 0);

  return (
    <div className="stack dp-stack">
      {error && <p className="alert error" role="alert">{error}</p>}

      {me.status === "basvuru" && (
        <div className="alert info">
          Başvurunuz alındı. Zorunlu belgeleriniz ve aracınız onaylanınca hesabınız açılır; iş almak için Getaway Sürücü
          uygulamasına aynı numarayla giriş yapın.
        </div>
      )}
      {(me.status === "askida" || me.status === "pasif") && (
        <div className="alert error">Hesabınız {me.status === "askida" ? "askıda" : "pasif"}. Yeni iş alamazsınız; hakediş dökümünüzü görmeye devam edebilirsiniz. Ayrıntı için aşağıdaki operasyon hattından bize ulaşın.</div>
      )}

      <section className="dp-figures" aria-label="Hakediş özeti">
        <div className="dp-figure">
          <span className="dp-figure-label">Ödeme bekleyen hakediş</span>
          <span className="dp-figure-value tabular">{earnings ? tl(earnings.pending_try) : "—"}</span>
          <span className="hint">Bir sonraki ödemede IBAN&apos;ınıza yatar.</span>
        </div>
        <div className="dp-figure">
          <span className="dp-figure-label">Bugüne kadar ödenen</span>
          <span className="dp-figure-value tabular">{earnings ? tl(earnings.paid_try) : "—"}</span>
          <span className="hint">Tüm ödemeler hakediş dökümünde.</span>
        </div>
        <div className="dp-figure">
          <span className="dp-figure-label">Şirkete ödenecek (nakit işler)</span>
          <span className="dp-figure-value tabular">{owed.length ? owed.map(([c, v]) => tl(v, c)).join(" + ") : tl("0")}</span>
          <span className="hint">Yolcunun size nakit ödediği işlerde şirket payı.</span>
        </div>
      </section>
      <div className="row">
        <Link className="btn" href="/hakedis"><Icon name="wallet" size={18} /> Hakediş dökümü</Link>
        <Link className="btn secondary" href="/belgeler"><Icon name="file" size={18} /> Belgeler</Link>
      </div>

      <div className="dp-columns">
        <section className="card" aria-labelledby="todo-title">
          <h2 id="todo-title">Yapılacaklar</h2>
          {todo.length === 0 && alerts.length === 0 ? (
            <p className="muted dp-done"><Icon name="check" size={18} /> Her şey tamam. Belgeleriniz ve hesabınız güncel.</p>
          ) : (
            <ul className="dp-list">
              {alerts.map((a) => (
                <li key={a.id} className={a.days_left < 0 ? "danger" : "warn"}>
                  <Icon name="alert" size={18} />
                  <span>
                    <Link href="/belgeler">{DOC_LABEL[a.doc_type] ?? a.doc_type}</Link>:{" "}
                    {a.days_left < 0 ? "süresi doldu" : `${a.days_left} gün kaldı`} ({trDate(a.valid_until)}). Yenisini yükleyin.
                  </span>
                </li>
              ))}
              {todo.map((t) => (
                <li key={t.text}><Icon name="arrow" size={18} /> <Link href={t.href}>{t.text}</Link></li>
              ))}
            </ul>
          )}
        </section>
        <section className="card" aria-labelledby="vehicles-title">
          <h2 id="vehicles-title">Araçlarım</h2>
          {list.length === 0 ? (
            <p className="muted">Henüz araç eklemediniz. <Link className="text-link" href="/hesap#araclar">Araç ekle</Link></p>
          ) : (
            <ul className="dp-list">
              {list.map((v) => (
                <li key={v.id}>
                  <span className="plate dp-plate">{v.plate}</span>
                  <span>{v.brand} {v.model}{v.color ? `, ${v.color}` : ""}</span>
                </li>
              ))}
            </ul>
          )}
          <p className="hint">Puanınız: {me.rating_avg ? `${Number(me.rating_avg).toFixed(1)} / 5 (${me.rating_count} değerlendirme)` : "henüz değerlendirme yok"}</p>
        </section>
      </div>

      <OpsSupport />

      <p className="muted dp-app-note">
        <Icon name="phone" size={18} /> İş teklifleri, yolculuk adımları ve canlı konum yalnızca Getaway Sürücü uygulamasında.
      </p>
    </div>
  );
}

export default function DriverPanelPage() {
  return (
    <DriverFrame title="Özet" intro="Hesabınızın durumu, hakedişleriniz ve yapılacaklar.">
      <Overview />
    </DriverFrame>
  );
}
