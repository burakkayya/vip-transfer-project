"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";
import { BOOKING_CODE_RE } from "@/lib/booking";

/** PayTR ödeme sonunda iFrame içinde bu sayfaya döner; sayfa üst pencereye çıkıp rezervasyonu açar. */
function Result() {
  const router = useRouter();
  const params = useSearchParams();
  const status = params.get("status") === "ok" ? "ok" : "fail";
  useEffect(() => {
    if (window.top && window.top !== window.self) {
      try {
        window.top.location.href = window.location.href;
      } catch {
        // Üst pencereye geçiş engelliyse aşağıdaki bağlantı çıkış yoludur.
      }
      return;
    }
    let code: string | null = null;
    try {
      code = sessionStorage.getItem("gap_pay");
    } catch {
      code = null;
    }
    router.replace(code && BOOKING_CODE_RE.test(code) ? `/rezervasyon?kod=${code}&sonuc=${status}` : "/rezervasyonlar");
  }, [router, status]);
  return (
    <p className="container page" role="status">
      Ödeme sonucu alınıyor… <Link href="/rezervasyonlar" target="_top">Rezervasyonlar</Link>
    </p>
  );
}

export default function Page() {
  return <Suspense><Result /></Suspense>;
}
