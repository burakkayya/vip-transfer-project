// K-102 çevrimdışı görünüm: yaklaşan yolculuklar cihazın güvenli deposunda (Keychain / Keystore) şifreli tutulur.
// İnternet yokken liste ve detay ekranı bu kopyayı "Çevrimdışı, son güncelleme …" notuyla gösterir. Biten ve iptal
// olan yolculuk ilk güncellemede, saklama süresi dolan kayıt okunurken, tamamı çıkışta silinir.
import { ApiError, accessToken } from "./api";
import { storage } from "./storage";

const HEAD = "ga_offline";
/** Güvenli depo küçük değerler içindir: metin parçalara bölünür. */
const CHUNK = 900;
const MAX_ITEMS = 6;
/** Alış saatinden bu kadar sonra kopya gösterilmez ve silinir (uygulama hiç çevrimiçi olmasa da). */
const KEEP_AFTER_MS = 24 * 3600_000;

const CLOSED = new Set(["tamamlandi", "iptal", "odeme_basarisiz", "bitti", "gelmedi"]);

interface Row {
  id: string;
  /** Bu tarihten sonra silinir. */
  until: number;
  /** Sunucudan alındığı an. */
  at: string;
  data: unknown;
}

let queue: Promise<unknown> = Promise.resolve();
/** Okuma ve yazmalar sıraya girer: üst üste binen kayıtlar birbirinin parçalarını bozmaz. */
function serial<T>(fn: () => Promise<T>): Promise<T> {
  const run = queue.then(fn, fn);
  queue = run.catch(() => undefined);
  return run;
}

async function readRows(): Promise<Row[]> {
  try {
    const n = Number(await storage.get(HEAD));
    if (!Number.isInteger(n) || n < 1) return [];
    let text = "";
    for (let i = 0; i < n; i += 1) text += (await storage.get(`${HEAD}.${i}`)) ?? "";
    const rows = JSON.parse(text) as Row[];
    return Array.isArray(rows) ? rows : [];
  } catch {
    return [];
  }
}

/** Son yazılan içerik: veri değişmediyse dakikada birden sık yazılmaz (ana ekran birkaç saniyede bir yoklar). */
let last = { text: "", at: 0 };
function unchanged(rows: Row[]): boolean {
  const text = JSON.stringify(rows.map((x) => [x.id, x.data]));
  const now = Date.now();
  if (text === last.text && now - last.at < 60_000) return true;
  last = { text, at: now };
  return false;
}

async function writeRows(rows: Row[]): Promise<void> {
  const before = Number(await storage.get(HEAD).catch(() => null)) || 0;
  const text = rows.length ? JSON.stringify(rows) : "";
  const n = Math.ceil(text.length / CHUNK);
  for (let i = 0; i < n; i += 1) await storage.set(`${HEAD}.${i}`, text.slice(i * CHUNK, (i + 1) * CHUNK));
  if (n) await storage.set(HEAD, String(n));
  else await storage.remove(HEAD);
  for (let i = n; i < before; i += 1) await storage.remove(`${HEAD}.${i}`);
}

type Leg = { pickup_at: string; route_polyline?: string | null };
type Item = { status: string; pickup_at?: string; legs?: Leg[]; route_polyline?: string | null };

/** Rota çizgisi saklanmaz (büyük; çevrimdışı harita zaten yüklenmez). */
function slim(item: Item): Item {
  const copy = { ...item };
  if ("route_polyline" in copy) copy.route_polyline = null;
  if (copy.legs) copy.legs = copy.legs.map((l) => ({ ...l, route_polyline: null }));
  return copy;
}

function toRow(id: string, item: Item, now: number): Row | null {
  if (CLOSED.has(item.status)) return null;
  const times = [item.pickup_at, ...(item.legs ?? []).map((l) => l.pickup_at)].filter(Boolean).map((x) => Date.parse(x!));
  const until = Math.max(...times) + KEEP_AFTER_MS;
  return Number.isFinite(until) && until > now ? { id, until, at: new Date(now).toISOString(), data: slim(item) } : null;
}

/** Listenin tamamı yenilendi: yalnızca açık yolculuklar kalır (en yakın birkaç tanesi). */
export function saveOfflineList<T extends object>(items: T[], idOf: (item: T) => string): Promise<void> {
  return serial(async () => {
    if (!accessToken()) return; // çıkıştan sonra gelen yanıt geri yazılmaz
    const now = Date.now();
    const rows = items.map((x) => toRow(idOf(x), x as unknown as Item, now)).filter((x): x is Row => x !== null);
    rows.sort((a, b) => a.until - b.until);
    const kept = rows.slice(0, MAX_ITEMS);
    if (!unchanged(kept)) await writeRows(kept);
  }).catch(() => undefined);
}

/** Tek yolculuk yenilendi; bittiyse ya da iptal olduysa kopyası silinir. */
export function saveOfflineItem<T extends object>(id: string, item: T): Promise<void> {
  return serial(async () => {
    if (!accessToken()) return;
    const now = Date.now();
    const rest = (await readRows()).filter((x) => x.id !== id && x.until > now);
    const row = toRow(id, item as unknown as Item, now);
    const rows = row ? [...rest, row] : rest;
    rows.sort((a, b) => a.until - b.until);
    await writeRows(rows.slice(0, MAX_ITEMS));
  }).catch(() => undefined);
}

async function freshRows(): Promise<Row[]> {
  const rows = await readRows();
  const now = Date.now();
  const fresh = rows.filter((x) => x.until > now);
  if (fresh.length !== rows.length) await writeRows(fresh).catch(() => undefined);
  return fresh;
}

export function loadOfflineList<T>(): Promise<{ at: string; items: T[] } | null> {
  return serial(async () => {
    const rows = await freshRows();
    if (!rows.length) return null;
    // Banner en eski kopyanın saatini söyler: hiçbir satır yazandan daha eski değildir.
    const at = rows.map((x) => x.at).sort()[0];
    return { at, items: rows.map((x) => x.data as T) };
  });
}

export function loadOfflineItem<T>(id: string): Promise<{ at: string; item: T } | null> {
  return serial(async () => {
    const row = (await freshRows()).find((x) => x.id === id);
    return row ? { at: row.at, item: row.data as T } : null;
  });
}

/** Çıkış ve oturum düşmesi. */
export function clearOffline(): Promise<void> {
  return serial(async () => {
    last = { text: "", at: 0 };
    await writeRows([]);
  });
}

export function isOffline(e: unknown): boolean {
  return e instanceof ApiError && e.code === "network";
}
