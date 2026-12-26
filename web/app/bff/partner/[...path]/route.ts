/**
 * Otel/villa partner panelinin backend vekili (K-96). Müşteri vekiliyle aynı katmanlar (lib/bffProxy.ts), ayrı oturum:
 * çerezler `gap_*`, `Path=/bff/partner`. Giriş e-posta ve parolayladır; yalnızca otel hesabı jeton alır.
 */
import { createBffHandler } from "@/lib/bffProxy";

const UUID = "[0-9a-fA-F-]{36}";
const CODE = "[A-Za-z0-9-]{4,20}";

const ALLOWED: RegExp[] = [
  /^client-errors$/,
  /^regions$/,
  /^booking-rules$/,
  /^places\/.+$/,
  /^support$/,
  /^auth\/partner\/login$/,
  /^auth\/logout$/,
  /^partner\/(me|password|quotes|bookings|statement|users)$/,
  new RegExp(`^partner/bookings/${CODE}(/(payments|cancellation|cancel))?$`),
  new RegExp(`^partner/users/${UUID}(/password)?$`),
];

const handle = createBffHandler({
  cookieBase: "gap",
  cookiePath: "/bff/partner",
  sessionDays: 0.5, // staff_session_hours: 12
  allowed: ALLOWED,
  clientApp: "web-partner",
  site: "partner",
  loginPath: "auth/partner/login",
  sessionKind: "partner",
});

export const GET = handle;
export const POST = handle;
export const PATCH = handle;
