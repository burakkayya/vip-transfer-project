"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import Icon, { type IconName } from "@/components/Icon";
import { LoadingState } from "@/components/States";
import { ApiError, ROLE, errorText, isUnauthorized, papi, readGuestView, writeGuestView, type PartnerMe } from "@/lib/partner";

type Ctx = { me: PartnerMe; guestView: boolean };
const PartnerContext = createContext<Ctx | null>(null);

export function usePartner(): Ctx {
  const ctx = useContext(PartnerContext);
  if (!ctx) throw new Error("PartnerFrame dışında kullanılamaz");
  return ctx;
}

const NAV: { href: string; label: string; icon: IconName; manager?: boolean }[] = [
  { href: "/yeni", label: "Yeni transfer", icon: "route" },
  { href: "/rezervasyonlar", label: "Rezervasyonlar", icon: "list" },
  { href: "/dokum", label: "Aylık döküm", icon: "wallet", manager: true },
  { href: "/personel", label: "Personel", icon: "users", manager: true },
  { href: "/hesap", label: "Hesap", icon: "user" },
];

/**
 * Oturum açmış otel kullanıcısının sayfa çerçevesi. Müşteri Görünümü anahtarı her sayfada durur: açıkken ekranda
 * yalnızca misafir fiyatı kalır (misafir ekrana bakarken otelin ödediği tutar görünmez).
 */
export default function PartnerFrame(props: { title: string; intro?: React.ReactNode; managerOnly?: boolean; guestViewSwitch?: boolean; children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [me, setMe] = useState<PartnerMe | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Tarayıcıdan okunana kadar güvenli varsayılan: tutarlar gizli.
  const [guestView, setGuestView] = useState(true);

  const reload = useCallback(async () => {
    try {
      setMe(await papi<PartnerMe>("partner/me"));
      setError(null);
    } catch (e) {
      if (isUnauthorized(e) || (e instanceof ApiError && e.code === "password_change_required")) router.replace("/");
      else setError(errorText(e));
    }
  }, [router]);

  useEffect(() => {
    setGuestView(readGuestView());
    void reload();
  }, [reload]);

  async function signOut() {
    await papi("auth/logout", { method: "POST" }).catch(() => undefined);
    router.replace("/");
  }

  const visible = pathname.replace(/^\/otel/, "") || "/";
  const denied = me && props.managerOnly && me.role !== "manager";
  return (
    <>
      <nav className="dp-nav dp-noprint" aria-label="Otel paneli">
        <div className="container dp-nav-inner">
          {NAV.filter((n) => !n.manager || me?.role === "manager").map((n) => {
            const active = visible === n.href || (n.href === "/rezervasyonlar" && visible === "/rezervasyon");
            return (
              <Link key={n.href} href={n.href} className={`dp-tab${active ? " on" : ""}`} aria-current={active ? "page" : undefined}>
                <Icon name={n.icon} size={18} /> {n.label}
              </Link>
            );
          })}
          <button type="button" className="dp-tab dp-logout" onClick={signOut}>
            <Icon name="logout" size={18} /> Çıkış
          </button>
        </div>
      </nav>
      <div className="container page dp-page">
        <header className="dp-head">
          <div className="dp-head-text">
            <h1 className="dp-title">{props.title}</h1>
            {props.intro && <p className="muted dp-intro">{props.intro}</p>}
          </div>
          {me && (
            <div className="ot-who">
              <span className="dp-who-name">{me.partner_name}</span>
              <span className="muted">{me.full_name}, {ROLE[me.role]}</span>
            </div>
          )}
        </header>
        {me && props.guestViewSwitch !== false && (
          <div className="ot-guest-view dp-noprint">
            <input id="ot-guest-view" type="checkbox" role="switch" checked={guestView} onChange={(e) => { setGuestView(e.target.checked); writeGuestView(e.target.checked); }} />
            <label htmlFor="ot-guest-view"><strong>Müşteri Görünümü</strong></label>
            <span className="muted">Ekranda yalnızca misafir fiyatı kalır.</span>
          </div>
        )}
        {error && (
          <div className="alert error" role="alert">
            {error} <button type="button" className="text-link" onClick={() => void reload()}>Tekrar dene</button>
          </div>
        )}
        {!me && !error && <LoadingState label="Yükleniyor" />}
        {denied && <p className="alert">Bu sayfayı yalnızca otel yöneticisi görebilir.</p>}
        {me && !denied && <PartnerContext.Provider value={{ me, guestView }}>{props.children}</PartnerContext.Provider>}
      </div>
    </>
  );
}
