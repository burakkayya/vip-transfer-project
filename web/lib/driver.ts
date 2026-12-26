// Sürücü web paneli (K-89): API istemcisi, türler ve Türkçe etiketler. Tüm istekler `/bff/driver` vekiline gider;
// müşteri oturumundan ayrı çerez kullanır.

import { ApiError, REQUEST_TIMEOUT_MS } from "./api";

export { ApiError };

const BASE = "/bff/driver/";

async function parse<T>(res: Response): Promise<T> {
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const err = data?.error;
    const retry = typeof err?.retry_after === "number" ? err.retry_after : undefined;
    throw new ApiError(res.status, err?.code ?? "unknown", err?.message ?? res.statusText, err?.details ?? {}, retry);
  }
  return data as T;
}

export async function dapi<T>(path: string, init: { method?: string; body?: unknown; timeoutMs?: number } = {}): Promise<T> {
  const res = await fetch(BASE + path, {
    method: init.method ?? (init.body === undefined ? "GET" : "POST"),
    headers: init.body === undefined ? undefined : { "content-type": "application/json" },
    body: init.body === undefined ? undefined : JSON.stringify(init.body),
    credentials: "same-origin",
    cache: "no-store",
    signal: AbortSignal.timeout(init.timeoutMs ?? REQUEST_TIMEOUT_MS),
  });
  return parse<T>(res);
}

/** Dosya yükleme (çok parçalı). Yükleme süresi bağlantıya göre uzun olabilir. */
export async function dupload<T>(path: string, form: FormData): Promise<T> {
  const res = await fetch(BASE + path, {
    method: "POST",
    body: form,
    credentials: "same-origin",
    cache: "no-store",
    signal: AbortSignal.timeout(120_000),
  });
  return parse<T>(res);
}

/** Dosya indirme: yanıtı bloba alıp sunucunun verdiği adla kaydettirir. */
export async function ddownload(path: string, fallbackName: string): Promise<void> {
  const res = await fetch(BASE + path, { credentials: "same-origin", cache: "no-store", signal: AbortSignal.timeout(60_000) });
  if (!res.ok) await parse(res);
  const blob = await res.blob();
  const match = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") ?? "");
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = match?.[1] ?? fallbackName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// --- Türler -------------------------------------------------------------------

export type DriverMe = {
  id: string;
  full_name: string;
  status: string;
  is_online: boolean;
  missing_documents: string[];
  languages: string[];
  has_photo: boolean;
  photo_status: string | null;
  photo_reject_reason: string | null;
  rating_avg: string | null;
  rating_count: number;
  phone: string | null;
  whatsapp_phone: string | null;
  operating_province: string | null;
};

export type DriverDocument = {
  id: string;
  owner_type: string;
  owner_id: string;
  doc_type: string;
  content_type: string;
  valid_until: string | null;
  status: string;
  created_at: string;
};

export type DriverVehicle = {
  id: string;
  plate: string;
  vehicle_type_code: string;
  brand: string;
  model: string;
  capacity: number;
  status: string;
  missing_documents: string[];
  color: string | null;
};

export type VehicleType = { code: string; name: string };
export type SessionRow = { id: string; device: string; created_at: string; expires_at: string; current: boolean };
export type DocAlert = { id: string; doc_type: string; valid_until: string; status: string; days_left: number };

export type Earnings = {
  pending_try: string;
  paid_try: string;
  owed: Record<string, string>;
};

export type StatementEntry = {
  id: string;
  created_at: string;
  booking_code: string | null;
  pickup_at: string | null;
  route: string | null;
  kind: string;
  gross: string;
  commission: string;
  net: string;
  currency: string;
  net_try: string | null;
  status: string;
  paid_at: string | null;
};

export type Statement = {
  driver_name: string;
  iban_last4: string | null;
  date_from: string;
  date_to: string;
  entries: StatementEntry[];
  payouts: { id: string; created_at: string; paid_at: string | null; total_try: string; status: string; reference: string | null; entry_count: number }[];
  receivables: { id: string; created_at: string; booking_code: string | null; route: string | null; collected: string; amount: string; currency: string; status: string; reference: string | null; closed_at: string | null }[];
  totals: {
    pending_try: string;
    paid_try: string;
    net_try: string;
    paid_out_try: string;
    by_currency: Record<string, { gross: string; commission: string; net: string }>;
    owed: Record<string, string>;
    count: number;
    pending_rate_count: number;
  };
};

// --- Etiketler (mobil uygulamayla aynı: mobile/lib/driverLabels.ts) ------------

export const DOC_TYPES_DRIVER: Record<string, string> = {
  kimlik: "Kimlik kartı",
  surucu_belgesi: "Ehliyet",
  adli_sicil: "Adli sicil kaydı",
  d2_yetki_belgesi: "D2 yetki belgesi",
  tursab_belgesi: "TÜRSAB belgesi",
  src_belgesi: "SRC belgesi",
  turizm_tasimacilik_yetki: "Turizm taşımacılığı yetki belgesi",
};

export const VEHICLE_PHOTOS: Record<string, string> = {
  arac_foto_dis: "Dış görünüm",
  arac_foto_on_koltuk: "Ön koltuklar",
  arac_foto_arka_koltuk: "Arka koltuklar",
  arac_foto_bagaj: "Bagaj",
};

export const VEHICLE_DOCS: Record<string, string> = {
  arac_ruhsati: "Araç ruhsatı",
  arac_muayene: "Muayene raporu",
  arac_sigortasi: "Kasko ve zorunlu trafik sigortası",
  ticari_plaka_yetki: "Ticari plaka yetkisi",
};

export const DOC_LABEL: Record<string, string> = {
  ...DOC_TYPES_DRIVER,
  ...Object.fromEntries(Object.entries(VEHICLE_PHOTOS).map(([k, v]) => [k, `Araç fotoğrafı: ${v.toLowerCase()}`])),
  ...VEHICLE_DOCS,
};

export const DOC_HINT: Record<string, string> = {
  kimlik: "Nüfus cüzdanı, ön ve arka yüz",
  surucu_belgesi: "Sürücü belgesi, ön ve arka yüz",
  adli_sicil: "e-Devlet'ten alınan sabıka kaydı",
  d2_yetki_belgesi: "Ulaştırma Bakanlığı D2 yetki belgesi",
  tursab_belgesi: "TÜRSAB üyelik veya acente belgesi",
  arac_ruhsati: "Araç tescil belgesi",
  arac_muayene: "Geçerli muayene raporu",
  arac_sigortasi: "Kasko ve zorunlu trafik poliçesi",
};

/** Son geçerlilik tarihi istenen belgeler (backend `documents.EXPIRY_REQUIRED` ile aynı). */
export const EXPIRY_REQUIRED = new Set(["kimlik", "surucu_belgesi", "d2_yetki_belgesi", "tursab_belgesi", "arac_muayene", "arac_sigortasi"]);

export const DRIVER_STATUS: Record<string, string> = { basvuru: "Onay bekliyor", onayli: "Onaylı", askida: "Askıda", pasif: "Pasif" };
export const DOC_STATUS: Record<string, string> = { beklemede: "İnceleniyor", onayli: "Onaylı", reddedildi: "Reddedildi", suresi_doldu: "Süresi doldu" };
export const VEHICLE_STATUS: Record<string, string> = { beklemede: "Onay bekliyor", aktif: "Aktif", pasif: "Pasif" };
export const KIND_LABEL: Record<string, string> = { trip: "Yolculuk", tip: "Bahşiş", no_show: "Yolcu gelmedi", relay: "Yarım kalan yolculuk payı", extra: "Ek ödeme" };
export const LEDGER_STATUS: Record<string, string> = { beklemede: "Ödeme bekliyor", odendi: "Ödendi", iptal: "İptal" };
export const PAYOUT_STATUS: Record<string, string> = { beklemede: "Hazırlanıyor", odendi: "Ödendi", basarisiz: "Başarısız" };
export const RECEIVABLE_STATUS: Record<string, string> = { acik: "Açık", kapandi: "Ödendi", iptal: "İptal" };

export const LANGUAGES: Record<string, string> = {
  tr: "Türkçe", en: "İngilizce", de: "Almanca", ru: "Rusça", ar: "Arapça", fr: "Fransızca",
  es: "İspanyolca", it: "İtalyanca", pt: "Portekizce", zh: "Çince", ja: "Japonca", ko: "Korece",
};

export function tone(status: string): "ok" | "warn" | "danger" | "" {
  if (["onayli", "aktif", "odendi", "kapandi"].includes(status)) return "ok";
  if (["beklemede", "basvuru", "acik"].includes(status)) return "warn";
  if (["reddedildi", "askida", "suresi_doldu", "basarisiz", "iptal"].includes(status)) return "danger";
  return "";
}

// --- Biçim --------------------------------------------------------------------

const TZ = "Europe/Istanbul";

export function tl(amount: string | null | undefined, currency = "TRY"): string {
  if (amount == null) return "—";
  return new Intl.NumberFormat("tr-TR", { style: "currency", currency, maximumFractionDigits: 2 }).format(Number(amount));
}

export function trDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = iso.length === 10 ? new Date(`${iso}T12:00:00+03:00`) : new Date(iso);
  return new Intl.DateTimeFormat("tr-TR", { day: "2-digit", month: "2-digit", year: "numeric", timeZone: TZ }).format(d);
}

export function trDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Intl.DateTimeFormat("tr-TR", { dateStyle: "short", timeStyle: "short", timeZone: TZ }).format(new Date(iso));
}

/** Bugünün tarihi (İstanbul), `YYYY-MM-DD`. */
export function todayIso(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: TZ }).format(new Date());
}

/** Backend hata kodunu Türkçe mesaja çevirir. */
export function errorText(e: unknown): string {
  if (e instanceof ApiError) {
    const map: Record<string, string> = {
      otp_invalid: "Kod hatalı ya da süresi dolmuş. Yeni kod isteyin.",
      too_many_requests: "Çok fazla deneme yapıldı. Biraz bekleyip tekrar deneyin.",
      invalid_range: "Tarih aralığı en çok 366 gün olabilir ve bitiş başlangıçtan önce olamaz.",
      driver_suspended: "Hesabınız askıda veya pasif. Destekle görüşün.",
      payload_too_large: "Dosya çok büyük. En çok 10 MB yükleyebilirsiniz.",
      validation_error: "Bilgileri kontrol edin; bazı alanlar geçersiz.",
      document_not_pending: "Bu belge incelendiği için geri çekilemez.",
      invalid_language: "Desteklenmeyen dil seçildi.",
      wrong_account_kind: "Bu numara sürücü hesabı olarak kullanılamıyor.",
      document_quota_exceeded: "Belge yükleme sınırına ulaşıldı. Operasyon ekibiyle görüşün.",
    };
    if (map[e.code]) return map[e.code];
    if (e.status === 409 || e.status === 400 || e.status === 429) return e.message.charAt(0).toUpperCase() + e.message.slice(1) + ".";
    if (e.status >= 500) return "Sunucuya ulaşılamadı. Biraz sonra tekrar deneyin.";
    return e.message || "Bir şeyler ters gitti.";
  }
  return "Bağlantı kurulamadı. İnternet bağlantınızı kontrol edip tekrar deneyin.";
}
