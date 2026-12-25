// K-102: "Vardım" internet yokken basılırsa basış güvenli depoda saklanır ve bağlantı gelince gönderilir. Bekleme süresi
// sunucuya ulaştığı andan sayılır (sunucu kendi saatini kullanır). Yalnızca bu adım saklanır; diğer adımlar bağlantı ister.
import { ApiError, accessToken, api } from "./api";
import { apiPath, parseLegId } from "./routeParams";
import { storage } from "./storage";
import type { Trip } from "./types";

const KEY = "ga_pending_arrival";
export const ARRIVED = "vardi";
/** Bu kadar eski basış gönderilmez (o yolculuk çoktan başka biçimde kapanmıştır). */
const MAX_AGE_MS = 6 * 3600_000;

interface Pending {
  legId: string;
  at: number;
  body: { event: string; lat?: number; lng?: number };
}

async function read(): Promise<Pending | null> {
  try {
    const raw = await storage.get(KEY);
    const p = raw ? (JSON.parse(raw) as Pending) : null;
    return p && parseLegId(p.legId) && Date.now() - p.at < MAX_AGE_MS ? p : null;
  } catch {
    return null;
  }
}

export async function pendingArrivalFor(legId: string): Promise<boolean> {
  return (await read())?.legId === legId;
}

export async function queueArrival(legId: string, body: Pending["body"]): Promise<void> {
  await storage.set(KEY, JSON.stringify({ legId, at: Date.now(), body } satisfies Pending));
}

export async function clearPendingArrival(): Promise<void> {
  await storage.remove(KEY);
}

let sending: Promise<Trip | null> | null = null;

/**
 * Saklanan basışı gönderir. Gönderilirse güncel yolculuğu döndürür. Ağ ya da sunucu hatasında saklı kalır; sunucu
 * reddederse (yolculuk zaten "vardı", iptal ya da başka şoförde) silinir.
 */
export function flushPendingArrival(): Promise<Trip | null> {
  sending ??= (async () => {
    const p = await read();
    if (!p) {
      if (await storage.get(KEY).catch(() => null)) await clearPendingArrival();
      return null;
    }
    if (!accessToken()) return null;
    try {
      const trip = await api<Trip>(apiPath`driver/trips/${p.legId}/events`, { body: p.body });
      await clearPendingArrival();
      return trip;
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      if (status >= 400 && status < 500 && status !== 401 && status !== 429) await clearPendingArrival();
      return null;
    }
  })().finally(() => {
    sending = null;
  });
  return sending;
}
