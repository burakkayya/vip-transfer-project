"use client";

import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import Icon from "@/components/Icon";
import { api } from "@/lib/api";
import { shortTime } from "@/lib/format";
import { useApiError } from "@/lib/hooks";
import type { BookingLeg } from "@/lib/types";

/**
 * K-92 maskeli arama. Santral önce müşterinin kayıtlı telefonunu çalar, açınca sürücüye bağlar; iki taraf da yalnızca
 * santral numarasını görür. Düğme sürücü atanmış ve arama penceresi açılmışsa görünür; açılmadıysa açılış saati yazar.
 */
export default function DriverCall(props: { code: string; legs: BookingLeg[] }) {
  const t = useTranslations("bookings");
  const locale = useLocale();
  const errorText = useApiError();
  const [state, setState] = useState<"idle" | "busy" | "calling">("idle");
  const [error, setError] = useState<string | null>(null);
  const resetTimer = useRef<number | undefined>(undefined);

  useEffect(() => () => window.clearTimeout(resetTimer.current), []);

  const callable = props.legs.find((l) => l.call_available);
  const upcoming = callable ? null : props.legs.find((l) => l.driver && l.call_opens_at);
  if (!callable && !upcoming) return null;

  async function call() {
    if (!callable || state !== "idle") return;
    setState("busy");
    setError(null);
    try {
      await api(`me/bookings/${props.code}/call`, { method: "POST", body: { leg_id: callable.id } });
      setState("calling");
      // Santral birkaç saniye içinde arar; bir dakika sonra düğme yeniden kullanılabilir.
      resetTimer.current = window.setTimeout(() => setState("idle"), 60_000);
    } catch (e) {
      setError(errorText(e));
      setState("idle");
    }
  }

  if (!callable && upcoming?.call_opens_at) {
    return (
      <p className="hint call-note">
        <Icon name="phone" size={16} /> {t("callOpensAt", { time: shortTime(upcoming.call_opens_at, locale) })}
      </p>
    );
  }

  return (
    <div className="driver-call">
      {state !== "calling" && (
        <button className="btn secondary" type="button" onClick={call} disabled={state === "busy"} aria-describedby="call-privacy">
          <Icon name="phone" size={18} /> {state === "busy" ? t("callStarting") : t("callDriver")}
        </button>
      )}
      <div aria-live="polite">
        {state === "calling" && <p className="alert info call-status">{t("callCalling")}</p>}
      </div>
      {error && <p className="alert error" role="alert">{error}</p>}
      <p className="hint" id="call-privacy">{t("callPrivacy")}</p>
    </div>
  );
}
