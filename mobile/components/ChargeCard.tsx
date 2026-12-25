import * as WebBrowser from "expo-web-browser";
import { useEffect, useRef, useState } from "react";
import { View } from "react-native";
import { Alert, Badge, Button, Card, H2, Row, T, s } from "@/components/ui";
import { api } from "@/lib/api";
import { paymentPageUrl } from "@/lib/config";
import { money } from "@/lib/format";
import { LOCALE, errorText, t } from "@/lib/i18n";
import { apiPath } from "@/lib/routeParams";
import type { Booking, BookingCharge } from "@/lib/types";

/** Ödeme sayfası kapanınca sonucun sunucuya ulaşması beklenir; bu aralıkla en çok bu kadar kez okunur. */
const POLL_MS = 2500;
const POLL_MAX = 8;

/** K-103: sonradan eklenen ödemeler (günlük kiralamada paket aşımı, değişikliğin fiyat farkı). */
export default function ChargeCards(props: { booking: Booking; onRefresh: () => Promise<unknown> }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  /** Kalan yoklama sayısı; 0 ise sonuç beklenmiyor. */
  const [left, setLeft] = useState(0);
  const refresh = useRef(props.onRefresh);
  const charges = props.booking.charges ?? [];
  const processing = left > 0 && charges.some((c) => c.payable);

  useEffect(() => {
    refresh.current = props.onRefresh;
  });
  useEffect(() => {
    if (!processing) return;
    const id = setTimeout(() => void refresh.current().finally(() => setLeft((n) => n - 1)), POLL_MS);
    return () => clearTimeout(id);
  }, [processing, left]);

  async function pay(charge: BookingCharge) {
    setBusy(charge.id);
    setError(null);
    try {
      const c = await api<{ iframe_url: string }>(
        apiPath`me/bookings/${props.booking.booking_code}/charges/${charge.id}/payments`, { body: {} });
      // Kart bilgisi sağlayıcının sayfasında girilir; uygulama kart verisine erişmez.
      await WebBrowser.openBrowserAsync(paymentPageUrl(c.iframe_url));
      setLeft(POLL_MAX);
      await props.onRefresh();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <>
      {charges.map((c) => (
        <Card key={c.id}>
          <Row spread style={{ flexWrap: "nowrap", alignItems: "flex-start" }}>
            <View style={{ flex: 1 }}>
              <H2>{t(c.kind === "daily_overage" ? "charges.overageTitle" : "charges.changeTitle")}</H2>
            </View>
            <T style={{ fontWeight: "800", fontSize: 18 }}>{money(c.amount, c.currency, LOCALE)}</T>
          </Row>
          <T style={s.hint}>
            {c.kind === "daily_overage"
              ? t("charges.overageText", { hours: c.extra_hours ?? 0, km: c.extra_km ?? 0 })
              : t("charges.changeText")}
          </T>
          {!c.payable ? (
            <Row><Badge text={t(c.status === "odendi" ? "charges.paid" : "charges.refunded")} tone={c.status === "odendi" ? "ok" : undefined} /></Row>
          ) : (
            <>
              {processing ? <Alert tone="warn" text={t("charges.processing")} /> : null}
              <Alert text={error} />
              <Button title={t("charges.pay")} icon="card" busy={busy === c.id} onPress={() => void pay(c)} />
            </>
          )}
        </Card>
      ))}
    </>
  );
}
