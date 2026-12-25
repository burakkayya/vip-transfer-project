/**
 * Müşteri sitesinin backend vekili (BFF). Tarayıcı backend'e doğrudan gitmez; ortak katmanlar lib/bffProxy.ts'te.
 * Yalnızca müşteri sitesinin ihtiyaç duyduğu uçlar iletilir (admin ve sürücü uçları kapalı; sürücü paneli
 * `/bff/driver/*` vekilini kullanır, K-89).
 */
import { createBffHandler } from "@/lib/bffProxy";

const ALLOWED: RegExp[] = [
  /^client-errors$/, // K-83: tarayıcı hata raporu (kimliksiz; backend IP başına sınırlar)
  /^regions$/,
  /^vehicle-types$/,
  /^booking-rules$/, // K-91: rezervasyon zamanı kuralları (en az ön süre)
  /^support$/, // K-92: müşteri destek hattı (telefon, WhatsApp)
  /^quotes$/,
  /^daily-quotes$/,
  /^routes\/preview$/,
  /^places\/.+$/,
  /^auth\/otp\/(request|verify)$/,
  /^auth\/(logout|me)$/,
  /^me\/.+$/,
  // K-62 girişsiz takip bağlantısı ve buluşma rehberi fotoğrafları
  /^track\/[A-Za-z0-9_-]{16,64}(\/driver-photo)?$/,
  /^meeting-guides\/\d+\/photos\/\d+$/,
];

const handle = createBffHandler({ cookieBase: "ga", cookiePath: "/bff", allowed: ALLOWED, clientApp: "web", site: "main" });

export const GET = handle;
export const POST = handle;
export const PUT = handle; // K-102: uçuş numarası
export const PATCH = handle;
export const DELETE = handle;
