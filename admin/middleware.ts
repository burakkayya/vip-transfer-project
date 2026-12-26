import { NextRequest, NextResponse } from "next/server";
import { buildCsp, createNonce } from "./lib/csp";
import { requestHostAllowed } from "./lib/hosts";

// İstek başına CSP nonce'ı (WEB-04). Next, istek başlığındaki CSP'den nonce'ı okuyup kendi script'lerine ekler.
export function middleware(req: NextRequest) {
  // K-90: panel yalnızca kendi alan adında sunulur (ADMIN_HOST); başka Host'ta sayfa yoktur.
  if (!requestHostAllowed(req.headers)) return new NextResponse("Not found", { status: 404 });
  const csp = buildCsp(createNonce());
  const headers = new Headers(req.headers);
  headers.set("content-security-policy", csp);
  const res = NextResponse.next({ request: { headers } });
  res.headers.set("content-security-policy", csp);
  return res;
}

export const config = {
  // bff (backend vekili), Next iç dosyaları ve uzantılı dosyalar next.config.ts'teki nonce'suz politikayı alır.
  // SEC-WEB-5: yalnızca bilinen statik uzantılar dışlanır; noktalı başka yollar da Host denetiminden geçer.
  // REV-B-9: önekler yalnızca tam yol parçası olarak dışlanır (`/bffx` middleware'e girer). Desen ve `missing`
  // koşulları next.config.ts'teki yedek kuralların tam tersidir; değiştirirken birlikte değişmeli.
  matcher: [
    {
      source: "/((?!(?:bff|_next)(?:/|$)|.*\\.(?:svg|png|jpe?g|gif|webp|avif|ico|txt|xml|webmanifest|json|js|mjs|css|map|woff2?|ttf|otf)$).*)",
      // Önceden getirme istekleri sayfa çizmez; nonce gerekmez.
      missing: [
        { type: "header", key: "next-router-prefetch" },
        { type: "header", key: "purpose", value: "prefetch" },
      ],
    },
  ],
};
