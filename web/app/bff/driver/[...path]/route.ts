/**
 * Sürücü web panelinin backend vekili (K-89). Müşteri vekiliyle aynı katmanlar (lib/bffProxy.ts), ayrı oturum:
 * çerezler `gad_*`, `Path=/bff/driver`. Yalnızca hesap işleri iletilir; iş alma, teklif, yolculuk, konum ve
 * çevrimiçi olma uçları kapalıdır (bunlar mobil uygulamada).
 */
import { createBffHandler } from "@/lib/bffProxy";

/** Backend'in belge sınırı 10 MB (app/services/documents.py); çok parçalı gövde için küçük pay. */
const UPLOAD_MAX = 10 * 1024 * 1024 + 64 * 1024;
const UUID = "[0-9a-fA-F-]{36}";

const ALLOWED: RegExp[] = [
  /^client-errors$/,
  /^vehicle-types$/,
  /^auth\/otp\/(request|verify)$/,
  /^auth\/(logout|logout-all|me|sessions)$/,
  new RegExp(`^auth/sessions/${UUID}$`),
  /^driver\/register$/,
  /^driver\/me$/,
  /^driver\/me\/(contact|profile|photo)$/,
  /^driver\/documents$/,
  new RegExp(`^driver/documents/${UUID}(/file)?$`),
  /^driver\/document-alerts$/,
  /^driver\/vehicles$/,
  new RegExp(`^driver/vehicles/${UUID}$`),
  /^driver\/earnings$/,
  /^driver\/support$/, // K-92: sürücü operasyon hattı
  /^driver\/statement(\.xlsx)?$/,
];

const handle = createBffHandler({
  cookieBase: "gad",
  cookiePath: "/bff/driver",
  sessionDays: 14, // driver_web_session_days
  allowed: ALLOWED,
  clientApp: "web-driver",
  site: "driver",
  maxBody: (path) => (path === "driver/documents" || path === "driver/me/photo" ? UPLOAD_MAX : 16 * 1024),
  // Giriş her zaman sürücü hesabıyla yapılır; istemci amacı değiştiremez.
  rewriteLogin: (body) => {
    const phone = body.phone;
    if (typeof phone !== "string") return null;
    const out: Record<string, unknown> = { phone, purpose: "driver", locale: "tr" };
    if (typeof body.code === "string") out.code = body.code;
    return out;
  },
  sessionKind: "driver",
});

export const GET = handle;
export const POST = handle;
export const PUT = handle;
export const PATCH = handle;
export const DELETE = handle;
