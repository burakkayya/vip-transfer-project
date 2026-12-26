// Otel/villa paneli (K-96): API istemcisi, türler ve Türkçe etiketler. Tüm istekler `/bff/partner` vekiline gider;
// müşteri ve sürücü oturumundan ayrı çerez kullanır.

import { ApiError, CREATE_TIMEOUT_MS, api, isAbort, setApiBase } from "./api";

// Ortak bileşenler (adres arama, rezervasyon kuralları) de bu sitede aynı vekilden okur.
if (typeof window !== "undefined") setApiBase("/bff/partner/");

export { ApiError, CREATE_TIMEOUT_MS, api as papi, isAbort };

export type PartnerMe = { id: string; partner_name: string; partner_kind: string; role: "manager" | "reception"; full_name: string; markup_rate: string };

export type PartnerQuote = {
  vehicle_type_code: string;
  vehicle_name: string;
  capacity: number;
  error: string | null;
  cost: string | null;
  sale_price: string | null;
  earning: string | null;
  currency: string;
};

type RegionBrief = { id: number; name: string };

export type PartnerLeg = {
  id: string;
  leg_order: number;
  status: string;
  pickup_region: RegionBrief;
  dropoff_region: RegionBrief;
  pickup_address: string | null;
  dropoff_address: string | null;
  pickup_at: string;
  flight: { flight_no: string } | null;
  driver: { first_name: string; vehicle: string; plate: string } | null;
};

export type PartnerBooking = {
  booking_code: string;
  status: string;
  created_at: string;
  created_by: string | null;
  payment_due_at: string | null;
  guest_name: string;
  guest_phone: string | null;
  vehicle_name: string;
  passenger_count: number;
  luggage_count: number;
  is_round_trip: boolean;
  note: string | null;
  cost: string;
  sale_price: string;
  earning: string;
  refunded: string;
  currency: string;
  cancellable: boolean;
  legs: PartnerLeg[];
};

export type PartnerStatement = {
  month: string;
  rows: {
    booking_code: string; status: string; paid_at: string; pickup_at: string; route: string; guest_name: string;
    created_by: string | null; paid: string; sold: string; earning: string; currency: string;
  }[];
  totals: { currency: string; paid: string; sold: string; earning: string }[];
};

export type PartnerUser = {
  id: string; full_name: string; email: string; role: "manager" | "reception"; active: boolean;
  must_change_password: boolean; last_login_at: string | null;
};

export const ROLE: Record<string, string> = { manager: "Yönetici", reception: "Resepsiyon" };

export const BOOKING_STATUS: Record<string, string> = {
  odeme_bekliyor: "Ödeme bekliyor", onaylandi: "Onaylandı", atandi: "Şoför atandı", yolculukta: "Yolculukta",
  tamamlandi: "Tamamlandı", iptal: "İptal", odeme_basarisiz: "Ödenmedi",
};

export function bookingTone(status: string): "ok" | "warn" | "danger" | "" {
  if (["onaylandi", "atandi", "yolculukta", "tamamlandi"].includes(status)) return "ok";
  if (status === "odeme_bekliyor") return "warn";
  if (status === "iptal" || status === "odeme_basarisiz") return "danger";
  return "";
}

export const isUnauthorized = (e: unknown) => e instanceof ApiError && e.status === 401;

/** Seçilen aracın teklifinde fiyat olmamasının nedeni. */
export const QUOTE_ERROR: Record<string, string> = {
  capacity_exceeded: "Yolcu sayısı bu araca sığmaz.",
  luggage_exceeded: "Bagaj sayısı bu araca sığmaz.",
};

/** Backend hata kodunu Türkçe mesaja çevirir. */
export function errorText(e: unknown): string {
  if (e instanceof ApiError) {
    const map: Record<string, string> = {
      too_many_requests: "Çok fazla deneme yapıldı. Biraz bekleyip tekrar deneyin.",
      validation_error: "Bilgileri kontrol edin; bazı alanlar geçersiz.",
      partner_disabled: "Otel hesabı kapalı. Bizimle iletişime geçin.",
      wrong_account_kind: "Bu hesapla otel paneline girilemez.",
      price_changed: "Fiyat değişti. Fiyatları yenileyip yeniden seçin.",
      region_not_served: "Bu güzergâha hizmet vermiyoruz.",
      same_place: "Alış ve bırakış yeri aynı olamaz.",
      invalid_return_time: "Dönüş saati gidişten sonra olmalı.",
      wrong_password: "Mevcut parola hatalı.",
      temp_password_expired: "Geçici parolanın süresi doldu. Yöneticinizden yeni parola isteyin.",
      lead_time_too_short: "Alış saati çok yakın. Daha ileri bir saat seçin.",
      consent_required: "Aydınlatma metnini misafire ilettiğinizi onaylayın.",
      email_unavailable: "Bu e-posta kullanılamıyor. Başka bir adres yazın ya da bize ulaşın.",
      last_manager: "Otelin son yöneticisi kapatılamaz.",
      same_password: "Yeni parola eskisiyle aynı olamaz.",
      invalid_phone: "Telefon numarasını ülke koduyla yazın (ör. +49 …).",
    };
    if (map[e.code]) return map[e.code];
    if (e.status === 401) return "E-posta veya parola hatalı.";
    if (e.status >= 500) return "Sunucuya ulaşılamadı. Biraz sonra tekrar deneyin.";
    const text = e.message || "Bir şeyler ters gitti";
    return text.charAt(0).toUpperCase() + text.slice(1) + (/[.!?]$/.test(text) ? "" : ".");
  }
  return "Bağlantı kurulamadı. İnternet bağlantınızı kontrol edip tekrar deneyin.";
}

const TZ = "Europe/Istanbul";

export function eur(amount: string | null | undefined, currency = "EUR"): string {
  if (amount == null) return "";
  const n = Number(amount);
  return new Intl.NumberFormat("tr-TR", {
    style: "currency", currency, minimumFractionDigits: Number.isInteger(n) ? 0 : 2, maximumFractionDigits: 2,
  }).format(n);
}

export function when(iso: string): string {
  return new Intl.DateTimeFormat("tr-TR", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: TZ })
    .format(new Date(iso));
}

export function day(iso: string): string {
  return new Intl.DateTimeFormat("tr-TR", { day: "2-digit", month: "2-digit", year: "numeric", timeZone: TZ }).format(new Date(iso));
}

/** İçinde bulunulan ay (İstanbul), `YYYY-MM`. */
export function thisMonth(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: TZ }).format(new Date()).slice(0, 7);
}

/** Müşteri sitesinin adresi: panel `partners.` alt alanındadır (yerelde `partners.localhost`). */
export function mainSite(path: string): string {
  return typeof window === "undefined" ? path : window.location.origin.replace("//partners.", "//") + path;
}

const GUEST_VIEW = "gap_guest_view";
/** Müşteri Görünümü: ekranda yalnızca misafir fiyatı kalır; bilgisayarda hatırlanır. */
export function readGuestView(): boolean {
  try {
    return localStorage.getItem(GUEST_VIEW) === "1";
  } catch {
    return false;
  }
}
export function writeGuestView(on: boolean) {
  try {
    localStorage.setItem(GUEST_VIEW, on ? "1" : "0");
  } catch {
    // Depolama kapalıysa seçim yalnızca bu sayfada geçerlidir.
  }
}
