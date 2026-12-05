"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useState } from "react";
import { ApiError, api, checkSession } from "./api";

/** API hatasını kullanıcının dilinde bir mesaja çevirir. İptal ve süre aşımı ağ hatası sayılır. */
export function useApiError() {
  const t = useTranslations("errors");
  return useCallback(
    (e: unknown): string => {
      if (e instanceof ApiError) {
        // 429 durumunda backend kalan süreyi verirse dakika olarak gösterilir (yukarı yuvarlanır).
        if (e.code === "too_many_requests" && e.retryAfter) {
          return t("too_many_requests_wait", { minutes: Math.max(1, Math.ceil(e.retryAfter / 60)) });
        }
        // K-91: ön süre hatalarında metin gerçek süreyi (ayara göre 2 saat ya da daha uzun) söyler.
        const hours = typeof e.details?.hours === "number" ? e.details.hours : 1;
        return t.has(e.code) ? t(e.code, { hours }) : t("unknown");
      }
      return t("network");
    },
    [t],
  );
}

/**
 * Müşteri oturumu. Üç durum:
 * - `loggedIn` true/false: oturum var / yok (yalnızca gerçek 401 "yok" demektir),
 * - `loggedIn` null ve `error` null: denetleniyor,
 * - `loggedIn` null ve `error` dolu: bilinmiyor (ağ, süre aşımı, 5xx); çağıran hata ve `recheck` ile "Tekrar dene" gösterir.
 * `check` sonucu döndürür (bilinmiyorsa hatayı fırlatır), `recheck` yükleniyor durumundan yeniden başlar.
 */
export function useSession() {
  const [loggedIn, setLoggedIn] = useState<boolean | null>(null);
  const [error, setError] = useState<unknown>(null);

  const check = useCallback(async () => {
    try {
      const v = await checkSession();
      setError(null);
      setLoggedIn(v);
      return v;
    } catch (e) {
      setLoggedIn(null);
      setError(e);
      throw e;
    }
  }, []);

  const recheck = useCallback(() => {
    setError(null);
    setLoggedIn(null);
    check().catch(() => undefined);
  }, [check]);

  useEffect(() => {
    check().catch(() => undefined);
  }, [check]);

  return { loggedIn, setLoggedIn, error, check, recheck };
}

/** K-92: müşteri destek hattı. Boş kanal gösterilmez; `hours` boşsa 7/24. Bir kez okunur, sayfalar arasında paylaşılır. */
export type Support = { phone: string | null; whatsapp: string | null; whatsapp_url: string | null; hours: string | null };
let supportCache: Support | null = null;
let supportLoad: Promise<Support> | null = null;

export function useSupport(): Support | null {
  const [support, setSupport] = useState<Support | null>(supportCache);
  useEffect(() => {
    if (supportCache) return;
    let cancelled = false;
    supportLoad ??= api<Support>("support").then((s) => (supportCache = s));
    supportLoad.then(
      (s) => !cancelled && setSupport(s),
      () => {
        supportLoad = null; // ulaşılamazsa destek bölümü gizli kalır, sonraki sayfada yeniden denenir
      },
    );
    return () => {
      cancelled = true;
    };
  }, []);
  return support;
}

/** K-91: rezervasyon zamanı kuralları. Mevzuat gereği anlık çağırma yoktur; en az ön süre sunucudan okunur. */
export type BookingRules = { min_lead_hours: number; daily_min_lead_hours: number; instant_allowed: boolean };
const DEFAULT_RULES: BookingRules = { min_lead_hours: 2, daily_min_lead_hours: 24, instant_allowed: false };
let rulesCache: BookingRules | null = null;

export function useBookingRules(): BookingRules {
  const [rules, setRules] = useState<BookingRules>(rulesCache ?? DEFAULT_RULES);
  useEffect(() => {
    if (rulesCache) return;
    let cancelled = false;
    api<BookingRules>("booking-rules").then(
      (r) => {
        rulesCache = r;
        if (!cancelled) setRules(r);
      },
      () => undefined, // ulaşılamazsa yasal alt sınır varsayılır; sunucu yine denetler
    );
    return () => {
      cancelled = true;
    };
  }, []);
  return rules;
}
