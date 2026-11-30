"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { LoadingState } from "@/components/States";
import { ApiError, dapi, errorText } from "@/lib/driver";
import { PROVINCE } from "@/lib/regions";

/** K-89: web'den sürücü başvurusu (mobil kayıt ekranıyla aynı alanlar). Belgeler başvurudan sonra yüklenir. */
export default function DriverApply() {
  const router = useRouter();
  const [ready, setReady] = useState(false);
  const [fullName, setFullName] = useState("");
  const [province, setProvince] = useState("");
  const [whatsapp, setWhatsapp] = useState("");
  const [tursab, setTursab] = useState("");
  const [iban, setIban] = useState("");
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const normalizedIban = iban.replace(/\s/g, "").toUpperCase();
  const ibanInvalid = normalizedIban !== "" && !/^TR\d{24}$/.test(normalizedIban);

  useEffect(() => {
    dapi("driver/me")
      .then(() => router.replace("/surucu/panel"))
      .catch((e) => {
        if (e instanceof ApiError && e.status === 401) router.replace("/surucu");
        else setReady(true);
      });
  }, [router]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (fullName.trim().length < 3) return setError("Adınızı ve soyadınızı yazın.");
    if (!province) return setError("Çalıştığınız ili seçin.");
    if (ibanInvalid) return setError("IBAN TR ile başlamalı ve 26 karakter olmalı.");
    if (!consent) return setError("Devam etmek için aydınlatma metnini okuduğunuzu onaylayın.");
    setBusy(true);
    setError(null);
    try {
      await dapi("driver/register", {
        body: {
          full_name: fullName.trim(),
          operating_province: province,
          whatsapp_phone: whatsapp.trim() || null,
          tursab_or_agency_no: tursab.trim() || null,
          iban: normalizedIban || null,
        },
      });
      router.replace("/surucu/belgeler?yeni=1");
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  if (!ready) return <div className="container page"><LoadingState label="Yükleniyor" /></div>;

  return (
    <div className="container page">
      <div className="dp-apply">
        <header>
          <h1 className="dp-title">Getaway sürücüsü olun</h1>
          <p className="dp-lead">
            Getaway ile çalışan sürücüler TÜRSAB onaylı, D2 yetki belgeli bağımsız ortaklardır. Başvurunuzu gönderin,
            ardından kişisel ve araç belgelerinizi yükleyin. Belgeler onaylanınca uygulamadan iş almaya başlarsınız.
          </p>
          <ol className="dp-steps" aria-label="Başvuru adımları">
            <li className="on" aria-current="step"><span>1</span> Bilgiler</li>
            <li><span>2</span> Belgeler ve araç</li>
            <li><span>3</span> Onay</li>
          </ol>
        </header>
        <form className="card dp-form" onSubmit={submit} noValidate>
          <div className="field">
            <label htmlFor="ap-name">Ad soyad</label>
            <input id="ap-name" autoComplete="name" maxLength={120} value={fullName} onChange={(e) => setFullName(e.target.value)} />
          </div>
          <div className="dp-form-grid">
            <div className="field">
              <label htmlFor="ap-province">Çalıştığınız il</label>
              <select id="ap-province" value={province} onChange={(e) => setProvince(e.target.value)}>
                <option value="">Seçin</option>
                {Object.entries(PROVINCE).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="ap-wa">WhatsApp numarası (isteğe bağlı)</label>
              <input id="ap-wa" type="tel" inputMode="tel" placeholder="+90 5XX XXX XX XX" maxLength={20} value={whatsapp}
                onChange={(e) => setWhatsapp(e.target.value)} />
            </div>
          </div>
          <div className="field">
            <label htmlFor="ap-tursab">TÜRSAB / acente belge no (isteğe bağlı)</label>
            <input id="ap-tursab" maxLength={50} value={tursab} onChange={(e) => setTursab(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="ap-iban">IBAN (hakediş ödemesi için, isteğe bağlı)</label>
            <input id="ap-iban" className="tabular" placeholder="TR00 0000 0000 0000 0000 0000 00" autoCapitalize="characters"
              value={iban} onChange={(e) => setIban(e.target.value)} aria-invalid={ibanInvalid || undefined} aria-describedby="ap-iban-hint" />
            <span className="hint" id="ap-iban-hint">IBAN şifreli saklanır, yalnızca hakediş ödemesinde kullanılır. Sonradan değiştirmek için destekle görüşün.</span>
          </div>
          <label className="dp-consent">
            <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
            <span>
              Kişisel verilerimin sürücü başvurusunun değerlendirilmesi ve hakediş ödemesi için işleneceğini okudum
              (<a className="text-link" href="/tr/legal/privacy" target="_blank" rel="noopener">aydınlatma metni</a>).
            </span>
          </label>
          {error && <p className="field-error" role="alert">{error}</p>}
          <button className="btn" type="submit" disabled={busy}>{busy ? "Gönderiliyor…" : "Başvuruyu gönder"}</button>
        </form>
      </div>
    </div>
  );
}
