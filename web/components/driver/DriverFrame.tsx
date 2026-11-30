"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import Icon, { type IconName } from "@/components/Icon";
import { LoadingState } from "@/components/States";
import { ApiError, DRIVER_STATUS, dapi, errorText, tone, type DriverMe } from "@/lib/driver";

type Ctx = { me: DriverMe; setMe: (m: DriverMe) => void; reload: () => Promise<void> };
const DriverContext = createContext<Ctx | null>(null);

export function useDriver(): Ctx {
  const ctx = useContext(DriverContext);
  if (!ctx) throw new Error("DriverFrame dışında kullanılamaz");
  return ctx;
}

const NAV: { href: string; label: string; icon: IconName }[] = [
  { href: "/panel", label: "Özet", icon: "grid" },
  { href: "/hakedis", label: "Hakediş", icon: "wallet" },
  { href: "/belgeler", label: "Belgeler", icon: "file" },
  { href: "/hesap", label: "Hesap ve araçlar", icon: "user" },
];

export async function logout() {
  await dapi("auth/logout", { method: "POST" }).catch(() => undefined);
}

/**
 * Oturum açmış sürücünün sayfa çerçevesi: sürücü kaydını yükler, oturum yoksa girişe, kayıt yoksa başvuruya
 * yönlendirir; üstte bölüm gezinmesi. Askıdaki sürücü yalnızca izin verilen uçları kullanabilir (backend).
 */
export default function DriverFrame(props: { title: string; intro?: React.ReactNode; actions?: React.ReactNode; children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [me, setMe] = useState<DriverMe | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    try {
      setMe(await dapi<DriverMe>("driver/me"));
      setError(null);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) router.replace("/");
      else if (e instanceof ApiError && e.code === "driver_profile_missing") router.replace("/basvuru");
      else setError(errorText(e));
    }
  }, [router]);

  useEffect(() => {
    void reload();
  }, [reload]);

  async function signOut() {
    await logout();
    router.replace("/");
  }

  return (
    <>
      <nav className="dp-nav" aria-label="Sürücü paneli">
        <div className="container dp-nav-inner">
          {NAV.map((n) => {
            const visible = pathname.replace(/^\/surucu/, "") || "/";
            const active = visible === n.href || visible.startsWith(n.href + "/");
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
            <div className="dp-who">
              <span className="dp-who-name">{me.full_name}</span>
              <span className={`badge ${tone(me.status)}`}>{DRIVER_STATUS[me.status] ?? me.status}</span>
            </div>
          )}
        </header>
        {props.actions && <div className="dp-actions">{props.actions}</div>}
        {error && (
          <div className="alert error" role="alert">
            {error}{" "}
            <button type="button" className="text-link" onClick={() => void reload()}>Tekrar dene</button>
          </div>
        )}
        {!me && !error && <LoadingState label="Yükleniyor" />}
        {me && <DriverContext.Provider value={{ me, setMe, reload }}>{props.children}</DriverContext.Provider>}
      </div>
    </>
  );
}
