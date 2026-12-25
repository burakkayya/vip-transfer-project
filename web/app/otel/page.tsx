"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import Icon from "@/components/Icon";
import PasswordForm from "@/components/partner/PasswordForm";
import { ApiError, errorText, isUnauthorized, papi } from "@/lib/partner";

type Step = "checking" | "login" | "password";

/** K-96: otel paneli girişi. Hesabı Getaway açar; ilk girişte geçici parola değiştirilir. */
export default function PartnerHome() {
  const router = useRouter();
  const [step, setStep] = useState<Step>("checking");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const route = useCallback(async () => {
    try {
      await papi("partner/me");
      router.replace("/yeni");
    } catch (e) {
      if (e instanceof ApiError && e.code === "password_change_required") return setStep("password");
      if (!isUnauthorized(e)) setError(errorText(e));
      setStep("login");
    }
  }, [router]);

  useEffect(() => {
    void route();
  }, [route]);

  async function login(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await papi("auth/partner/login", { body: { email: email.trim(), password } });
      setPassword("");
      await route();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="container page">
      <div className="dp-login">
        <section className="dp-login-intro">
          <h1 className="dp-title">Getaway otel paneli</h1>
          <p className="dp-lead">Misafirleriniz için resepsiyondan transfer ayırtın; şoför kapınıza gelir, misafir takip bağlantısını telefonunda görür.</p>
          <ul className="dp-points">
            <li><Icon name="wallet" /> <span><strong>Kazancınız ekranda.</strong> Bize ödeyeceğiniz tutar ve misafire söyleyeceğiniz fiyat yan yana durur.</span></li>
            <li><Icon name="card" /> <span><strong>Kartla ödeme.</strong> Misafirden kendi fiyatınızı alırsınız, transferi otelin kartıyla ödersiniz.</span></li>
            <li><Icon name="list" /> <span><strong>Aylık döküm.</strong> Kim, hangi misafir için ne kadar ödedi; tek listede.</span></li>
          </ul>
        </section>
        <section className="card elevated dp-login-card" aria-labelledby="ot-login-title">
          {step === "password" ? (
            <>
              <h2 id="ot-login-title">Parolanızı belirleyin</h2>
              <p className="muted">Size verilen geçici parolayı yalnızca siz bileceğiniz bir parolayla değiştirin.</p>
              <PasswordForm currentLabel="Geçici parola" onDone={() => void route()} />
            </>
          ) : (
            <>
              <h2 id="ot-login-title">Giriş yap</h2>
              {step === "checking" ? <p className="muted" role="status">Oturum denetleniyor…</p> : (
                <form className="stack" onSubmit={login} noValidate>
                  <div className="field">
                    <label htmlFor="ot-email">E-posta</label>
                    <input id="ot-email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
                  </div>
                  <div className="field">
                    <label htmlFor="ot-password">Parola</label>
                    <input id="ot-password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
                  </div>
                  {error && <p className="field-error" role="alert">{error}</p>}
                  <button className="btn" type="submit" disabled={busy || !email || !password}>{busy ? "Giriş yapılıyor…" : "Giriş yap"}</button>
                  <p className="hint">Parolanızı unuttuysanız otelinizin yöneticisi yeni bir geçici parola verebilir.</p>
                </form>
              )}
            </>
          )}
        </section>
      </div>
    </div>
  );
}
