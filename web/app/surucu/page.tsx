"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import Icon from "@/components/Icon";
import DriverLogin from "@/components/driver/DriverLogin";
import { ApiError, dapi } from "@/lib/driver";

/** K-89: sürücü girişi ve başvurunun başladığı yer. Oturum varsa panele, kayıt yoksa başvuruya geçer. */
export default function DriverHome() {
  const router = useRouter();
  const [checking, setChecking] = useState(true);

  const route = useCallback(async () => {
    try {
      await dapi("driver/me");
      router.replace("/surucu/panel");
    } catch (e) {
      if (e instanceof ApiError && e.code === "driver_profile_missing") router.replace("/surucu/basvuru");
      else setChecking(false);
    }
  }, [router]);

  useEffect(() => {
    void route();
  }, [route]);

  return (
    <div className="container page">
      <div className="dp-login">
        <section className="dp-login-intro">
          <h1 className="dp-title">Getaway sürücü paneli</h1>
          <p className="dp-lead">
            Hakedişlerinizi, belgelerinizi ve aracınızı bilgisayardan yönetin. İşleri ve yolculukları Getaway Sürücü
            uygulamasından almaya devam edersiniz.
          </p>
          <ul className="dp-points">
            <li><Icon name="wallet" /> <span><strong>Hakediş dökümü.</strong> İş bazında döküm ve yapılan ödemeler; Excel ve PDF olarak indirin.</span></li>
            <li><Icon name="file" /> <span><strong>Belgeler.</strong> Taranmış belgeleri yükleyin, süresi dolanları yenileyin.</span></li>
            <li><Icon name="van" /> <span><strong>Hesap ve araçlar.</strong> İletişim bilgileri, konuşulan diller, araç ekleme.</span></li>
            <li><Icon name="shield" /> <span><strong>Yeni misiniz?</strong> Aynı numarayla giriş yapın, başvuru formu açılır.</span></li>
          </ul>
        </section>
        <section className="card elevated dp-login-card" aria-labelledby="dp-login-title">
          <h2 id="dp-login-title">Giriş yap veya başvur</h2>
          <p className="muted">Telefonunuza SMS ile tek kullanımlık kod gönderilir.</p>
          {checking ? <p className="muted" role="status">Oturum denetleniyor…</p> : <DriverLogin onDone={() => void route()} />}
        </section>
      </div>
    </div>
  );
}
