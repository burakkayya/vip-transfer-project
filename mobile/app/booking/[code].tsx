import Ionicons from "@/components/Icon";
import { router, useLocalSearchParams } from "expo-router";
import * as WebBrowser from "expo-web-browser";
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert as NativeAlert, Image, Linking, Pressable, View } from "react-native";
import Animated, { FadeInDown, useAnimatedStyle, useSharedValue, withRepeat, withTiming } from "react-native-reanimated";
import MapCanvas from "@/components/MapCanvas";
import MapSheet from "@/components/MapSheet";
import {
  DriverAvatar, DriverLanguages, MeetingGuideCard, PassengerStatus, RatingCard, ShareTrip, driverSubline, showPassengerStatus,
} from "@/components/MeetingTools";
import {
  Alert, Badge, Button, Card, H2, IconButton, Info, Loading, P, ProgressSegments, RouteStops, Row, Screen, T,
  Timeline, colors, s, statusTone,
} from "@/components/ui";
import { api, expireSession } from "@/lib/api";
import { paymentPageUrl } from "@/lib/config";
import { clock, dateTime, money } from "@/lib/format";
import { regionName } from "@/lib/airports";
import { LOCALE, errorText, statusLabel, t } from "@/lib/i18n";
import { useLiveLocation } from "@/lib/liveSocket";
import { customerLiveProps, endLiveTrip, showLiveTrip } from "@/lib/liveTrip";
import { apiPath, consumeAutoPay, parseBookingCode } from "@/lib/routeParams";
import type { Booking, DriverLocation, Eta, RefundQuote } from "@/lib/types";
import { VEHICLE_IMAGE, vehicleName } from "@/lib/vehicles";
import ChargeCards from "@/components/ChargeCard";
import { BookingPayLines, CouponCards } from "@/components/Packages";
import ExtraPassengers from "@/components/ExtraPassengers";
import FlightCard from "@/components/FlightCard";
import { isOffline, loadOfflineItem, saveOfflineItem } from "@/lib/offlineTrips";
import SupportCard from "@/components/SupportCard";

const TRACKABLE = ["yolda", "vardi", "basladi"];
const CANCELLABLE = ["odeme_bekliyor", "onaylandi", "atandi"];
const LEG_FLOW = ["beklemede", "atandi", "yolda", "vardi", "basladi", "bitti"];

/** Sürücü aranırken dönen halka. */
function Searching() {
  const r = useSharedValue(0);
  useEffect(() => {
    r.value = withRepeat(withTiming(1, { duration: 1400 }), -1, false);
  }, [r]);
  const st = useAnimatedStyle(() => ({ transform: [{ scale: 0.6 + r.value * 0.8 }], opacity: 1 - r.value }));
  return (
    <View style={{ width: 44, height: 44, alignItems: "center", justifyContent: "center" }}>
      <Animated.View style={[{ position: "absolute", width: 44, height: 44, borderRadius: 22, backgroundColor: colors.accent }, st]} />
      <View style={{ width: 30, height: 30, borderRadius: 15, backgroundColor: colors.ink, alignItems: "center", justifyContent: "center" }}>
        <Ionicons name="car" size={16} color="#fff" />
      </View>
    </View>
  );
}

/** Müşteri ekranları 2, 4, 5: rezervasyon detayı, ödeme, canlı takip, iptal. */
// K-60: uçuş takibi açıksa tahmini iniş saati (Türkiye saati) gösterilir.
function flightText(f: { flight_no: string; status: string | null; estimated_at: string | null }) {
  if (f.status === "iptal") return `${f.flight_no} · ${t("bookings.flightCancelled")}`;
  if (!f.estimated_at || !f.status || f.status === "bilinmiyor" || f.status === "yonlendirildi") return f.flight_no;
  const time = clock(f.estimated_at, LOCALE);
  return `${f.flight_no} · ${f.status === "indi" ? t("bookings.flightLanded", { time }) : t("bookings.flightEta", { time })}`;
}

/** K-79, K-103: günlük kiralamada bir gün, gidiş-dönüşte bir yön; başlamamış ve başka açık yolculuk varsa. */
function canCancelDay(b: Booking, l: Booking["legs"][number]): boolean {
  if (b.partner_name) return false; // K-96: iptal otelden yapılır
  if (!(b.daily || b.is_round_trip) || !["onaylandi", "atandi", "yolculukta"].includes(b.status)) return false;
  if (!["beklemede", "atandi"].includes(l.status)) return false;
  return b.legs.some((x) => x.id !== l.id && x.status !== "iptal");
}

export default function BookingScreen() {
  const params = useLocalSearchParams<{ code: string }>();
  // MOB-02: kod derin bağlantıdan gelebilir; biçimi doğrulanmadan hiçbir istek atılmaz.
  const code = parseBookingCode(params.code);
  if (!code) {
    return (
      <Screen>
        <View style={{ height: 40 }} />
        <Alert text={t("errors.invalid_link")} />
        <Button title={t("back")} variant="secondary" icon="arrow-back"
          onPress={() => (router.canGoBack() ? router.back() : router.replace("/bookings"))} />
      </Screen>
    );
  }
  return <BookingDetail code={code} />;
}

function BookingDetail({ code }: { code: string }) {
  const [booking, setBooking] = useState<Booking | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [refund, setRefund] = useState<RefundQuote | null>(null);
  const [location, setLocation] = useState<DriverLocation | null>(null);
  const [busy, setBusy] = useState(false);
  const [waitingPayment, setWaitingPayment] = useState(false);
  const [eta, setEta] = useState<Eta | null>(null);
  const [unread, setUnread] = useState(0);
  const [calling, setCalling] = useState<"idle" | "busy" | "calling">("idle");
  const callTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(callTimer.current), []);
  // Otomatik ödeme yalnızca uygulama içi rezervasyon akışından istenir; derin bağlantıdaki `pay=1` yok sayılır.
  const [autoPayRequested] = useState(() => consumeAutoPay(code));
  const autoPay = useRef(autoPayRequested);

  // K-92 maskeli arama: santral önce müşterinin telefonunu çalar, açınca sürücüye bağlar; numaralar gizli kalır.
  async function callDriver(legId: string) {
    if (calling !== "idle") return;
    setCalling("busy");
    setError(null);
    setNotice(null);
    try {
      await api(apiPath`me/bookings/${code}/call`, { method: "POST", body: { leg_id: legId } });
      setNotice(t("bookings.callCalling"));
      setCalling("calling");
      // Santral birkaç saniye içinde arar; bir dakika sonra düğme yeniden görünür.
      callTimer.current = setTimeout(() => setCalling("idle"), 60_000);
    } catch (e) {
      setError(errorText(e));
      setCalling("idle");
    }
  }

  const [offlineAt, setOfflineAt] = useState<string | null>(null);

  const received = useCallback((b: Booking) => {
    setBooking(b);
    setOfflineAt(null);
    void saveOfflineItem(code, b);
  }, [code]);

  // K-102: internet yoksa cihazdaki şifreli kopya gösterilir; ekrandaki veri varsa o kalır, üstüne saati yazılır.
  const failed = useCallback(async (e: unknown) => {
    const saved = isOffline(e) ? await loadOfflineItem<Booking>(code) : null;
    if (!saved) {
      setError(errorText(e));
      return;
    }
    setBooking((b) => b ?? saved.item);
    setOfflineAt(saved.at);
  }, [code]);

  const load = useCallback(async () => {
    try {
      const b = await api<Booking>(apiPath`me/bookings/${code}`);
      received(b);
      return b;
    } catch (e) {
      await failed(e);
      return null;
    }
  }, [code, received, failed]);

  const startPayment = useCallback(async () => {
    setError(null);
    try {
      const c = await api<{ iframe_url: string }>(apiPath`me/bookings/${code}/payments`, { body: {} });
      const url = paymentPageUrl(c.iframe_url); // izin listesi dışındaysa "bekleniyor" durumuna geçilmez
      setWaitingPayment(true);
      // Kart bilgisi sağlayıcının sayfasında girilir; uygulama kart verisine erişmez.
      await WebBrowser.openBrowserAsync(url);
      await load();
    } catch (e) {
      setError(errorText(e));
    }
  }, [code, load]);

  useEffect(() => {
    let live = true;
    api<Booking>(apiPath`me/bookings/${code}`).then(
      (b) => {
        if (!live) return;
        received(b);
        if (autoPay.current && b.status === "odeme_bekliyor") {
          autoPay.current = false;
          void startPayment();
        }
      },
      (e) => {
        if (live) void failed(e);
      },
    );
    return () => {
      live = false;
    };
  }, [code, startPayment, received, failed]);

  // Ödeme bildirimi gelene kadar durum yoklanır.
  useEffect(() => {
    if (!waitingPayment || booking?.status !== "odeme_bekliyor") return;
    const id = setInterval(load, 3000);
    return () => clearInterval(id);
  }, [waitingPayment, booking?.status, load]);

  // Atama ve yolculuk adımları için durum periyodik yenilenir.
  const finished = !booking || ["iptal", "tamamlandi"].includes(booking.status);
  useEffect(() => {
    if (finished) return;
    const id = setInterval(load, 10_000);
    return () => clearInterval(id);
  }, [finished, load]);

  const tracking = booking?.legs.some((l) => TRACKABLE.includes(l.status)) ?? false;
  const hasDriver = booking?.legs.some((l) => l.driver && !["bitti", "iptal"].includes(l.status)) ?? false;

  // Sürücünün tahmini varış süresi (yolcu alınana kadar alışa, sonra varışa) (K-51).
  useEffect(() => {
    if (!tracking) return;
    const tick = () => api<Eta>(apiPath`me/bookings/${code}/eta`).then(setEta).catch(() => undefined);
    void tick();
    const id = setInterval(tick, 10_000);
    return () => clearInterval(id);
  }, [tracking, code]);

  // K-59: yolculuk durumu bildirim ekranında sabit (iOS Canlı Etkinlik, Android kalıcı bildirim).
  useEffect(() => {
    if (!booking) return;
    const l = booking.legs.find((x) => !["bitti", "iptal"].includes(x.status)) ?? booking.legs[booking.legs.length - 1];
    if (booking.status === "iptal") {
      void endLiveTrip(booking.booking_code);
      return;
    }
    const live = customerLiveProps({
      bookingStatus: booking.status,
      legStatus: l.status,
      from: regionName(l.pickup_region, LOCALE),
      to: regionName(l.dropoff_region, LOCALE),
      driver: l.driver,
      etaMinutes: eta?.eta_minutes ?? null,
      bookingType: booking.booking_type,
      pickupAt: l.pickup_at,
    });
    if (!live) return;
    if (live.done) void endLiveTrip(booking.booking_code, live.props);
    else void showLiveTrip(booking.booking_code, live.props, `getaway://booking/${booking.booking_code}`);
  }, [booking, eta]);

  // Okunmamış mesaj sayısı (K-50).
  useEffect(() => {
    if (!hasDriver) return;
    const tick = () => api<{ unread: number }>(apiPath`me/bookings/${code}/messages/unread`).then((r) => setUnread(r.unread)).catch(() => undefined);
    void tick();
    const id = setInterval(tick, 10_000);
    return () => clearInterval(id);
  }, [hasDriver, code]);

  // K-48: yolcu araçtayken yolculuk her an bitirilebilir; tamamlandı sayılır, iade yoktur.
  function confirmFinish() {
    NativeAlert.alert(t("finish.title"), t("finish.text"), [
      { text: t("finish.cancel"), style: "cancel" },
      { text: t("finish.confirm"), style: "destructive", onPress: () => void finishTrip() },
    ]);
  }

  async function finishTrip() {
    setBusy(true);
    try {
      setBooking(await api<Booking>(apiPath`me/bookings/${code}/finish`, { body: {} }));
      setNotice(t("finish.done"));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  // Canlı konum WebSocket ile gelir; jeton URL'de değil ilk mesajda gönderilir. Kapanış kodlarına göre
  // sınırlı yeniden bağlanma (lib/liveSocket.ts); oturum geçersizse giriş ekranına dönülür.
  const onAuthLost = useCallback(() => {
    void expireSession().finally(() => router.replace("/login"));
  }, []);
  useLiveLocation(code, tracking, setLocation, onAuthLost);

  // K-79, K-103: tek gün ya da tek yön iptali (önce kendi iade önizlemesi, sonra onay).
  async function cancelDay(legId: string, n: number) {
    if (busy) return;
    const daily = Boolean(booking?.daily);
    setBusy(true);
    try {
      const q = await api<RefundQuote>(apiPath`me/bookings/${code}/legs/${legId}/cancellation`);
      NativeAlert.alert(
        t(daily ? "daily.cancelDayTitle" : "bookings.cancelTripTitle", { n }),
        [
          t(daily ? "daily.cancelDayText" : "bookings.cancelTripText",
            { percent: q.refund_percent, amount: money(q.refund_amount, q.currency, LOCALE) }),
          Number(q.discount_removed ?? 0) > 0
            ? t("bookings.cancelTripDiscount", { amount: money(q.discount_removed ?? "0", q.currency, LOCALE) }) : null,
        ].filter(Boolean).join(" "),
        [
          { text: t("bookings.keep"), style: "cancel" },
          { text: t(daily ? "daily.cancelDayConfirm" : "bookings.cancelTripConfirm"), style: "destructive", onPress: () => void confirmCancelDay(legId, n) },
        ],
      );
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function confirmCancelDay(legId: string, n: number) {
    setBusy(true);
    try {
      setBooking(await api<Booking>(apiPath`me/bookings/${code}/legs/${legId}/cancel`, { body: {} }));
      setNotice(t(booking?.daily ? "daily.dayCancelled" : "bookings.tripCancelled", { n }));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function previewCancel() {
    try {
      setRefund(await api<RefundQuote>(apiPath`me/bookings/${code}/cancellation`));
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function cancel() {
    setBusy(true);
    try {
      setBooking(await api<Booking>(apiPath`me/bookings/${code}/cancel`, { body: {} }));
      setRefund(null);
      setNotice(t("bookings.cancelled"));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  if (!booking) {
    return (
      <Screen>
        <View style={{ height: 40 }} />
        {error ? <Alert text={error} /> : <Loading />}
      </Screen>
    );
  }

  const fmt = (a: string) => money(a, booking.currency, LOCALE);
  const leg = booking.legs.find((l) => !["bitti", "iptal"].includes(l.status)) ?? booking.legs[0];
  const legIdx = LEG_FLOW.indexOf(leg.status);
  // Sürücü atanana kadar rezervasyon durumu, sonra yolculuk adımı başlık olur.
  const headline = leg.status === "beklemede" || ["odeme_bekliyor", "iptal", "tamamlandi"].includes(booking.status)
    ? statusLabel("status", booking.status)
    : statusLabel("leg", leg.status);
  const mapMode = tracking ? "driver" : booking.status === "iptal" ? "idle" : "route";
  const progress = leg.status === "vardi" ? 0 : undefined;
  const driverPos = tracking && location ? { latitude: location.lat, longitude: location.lng } : null;
  const mapSummary = t(driverPos ? "map.summaryDriver" : "map.summaryRoute", { from: regionName(leg.pickup_region, LOCALE), to: regionName(leg.dropoff_region, LOCALE) });

  return (
    <MapSheet
      map={<MapCanvas seed={booking.booking_code} mode={mapMode} progress={progress} focusTop={0.55}
        route={leg.route_polyline} driver={driverPos} accessibilitySummary={mapSummary} />}
      mapRatio={0.42}
      refreshing={false}
      onRefresh={load}
      overlay={
        <>
          <IconButton icon="arrow-back" label={t("back")} onPress={() => (router.canGoBack() ? router.back() : router.replace("/bookings"))} />
          <View style={{ backgroundColor: colors.ink, borderRadius: 999, paddingHorizontal: 14, paddingVertical: 9 }}>
            <T style={{ color: "#fff", fontWeight: "700", letterSpacing: 1.5, fontSize: 13 }}>{booking.booking_code}</T>
          </View>
        </>
      }
      bottom={booking.status === "odeme_bekliyor" ? (
        <Button title={`${t("bookings.payNow")} · ${fmt(booking.card_amount ?? booking.total_amount)}`} icon="card" onPress={startPayment} />
      ) : leg.status === "basladi" ? (
        <Button title={t("finish.button")} icon="flag" variant="secondary" busy={busy} onPress={confirmFinish} />
      ) : undefined}
    >
      <Animated.View entering={FadeInDown.duration(400)} style={{ gap: 10 }}>
        <Row spread style={{ flexWrap: "nowrap", alignItems: "flex-start" }}>
          <View style={{ flex: 1, gap: 2 }}>
            <T style={{ fontSize: 24, fontWeight: "800", letterSpacing: -0.7 }}>{headline}</T>
            <T style={s.hint}>{dateTime(leg.pickup_at, LOCALE)}</T>
          </View>
          <Badge text={statusLabel("status", booking.status)} tone={statusTone(booking.status)} />
        </Row>
        {booking.status !== "iptal" && booking.status !== "odeme_bekliyor" ? (
          <ProgressSegments total={LEG_FLOW.length} done={Math.max(1, legIdx + 1)} color={tracking ? colors.ok : colors.ink} />
        ) : null}
      </Animated.View>

      {offlineAt ? <Alert tone="warn" text={t("offline.banner", { time: dateTime(offlineAt, LOCALE) })} /> : null}
      <Alert text={error} />
      <Alert text={notice} tone="ok" />
      {waitingPayment && booking.status === "odeme_bekliyor" ? <Alert tone="warn" text={t("bookings.paymentWaiting")} /> : null}

      {(booking.missing_passengers ?? 0) > 0 ? (
        <ExtraPassengers key={booking.missing_passengers} booking={booking}
          onDone={(b, text) => { received(b); setError(null); setNotice(text); }} />
      ) : null}
      <CouponCards booking={booking} />
      <ChargeCards booking={booking} onRefresh={load} />

      {booking.status !== "iptal" && booking.status !== "odeme_bekliyor" && (
        leg.driver ? (
          <Card elevated delay={80}>
            <Row style={{ flexWrap: "nowrap" }} gap={14}>
              <DriverAvatar code={booking.booking_code} driver={leg.driver} size={54} />
              <View style={{ flex: 1, gap: 2 }}>
                <T style={{ fontWeight: "700", fontSize: 17 }}>{leg.driver.first_name}</T>
                <T style={s.hint} numberOfLines={1}>{driverSubline(leg.driver)}</T>
                <DriverLanguages driver={leg.driver} />
              </View>
              <View style={{ borderWidth: 1.5, borderColor: colors.ink, borderRadius: 8, paddingHorizontal: 8, paddingVertical: 5, backgroundColor: "#fff" }}>
                <T style={{ fontWeight: "800", letterSpacing: 1, fontSize: 13 }}>{leg.driver.plate}</T>
              </View>
            </Row>
            {tracking ? (
              <View style={{ gap: 2 }}>
                <T style={{ fontSize: 20, fontWeight: "800", letterSpacing: -0.4 }}>
                  {leg.status === "vardi"
                    ? t("track.arrived")
                    : leg.status === "basladi"
                      ? eta?.eta_minutes ? t("track.etaTrip", { min: eta.eta_minutes }) : t("track.onboard")
                      : eta?.eta_minutes ? t("track.eta", { min: eta.eta_minutes }) : statusLabel("leg", leg.status)}
                </T>
              </View>
            ) : null}
            {!["bitti", "iptal"].includes(leg.status) ? (
              <Pressable accessibilityRole="button" accessibilityLabel={unread ? `${t("chat.open")} (${unread})` : t("chat.open")}
                onPress={() => router.push(`/chat/${booking.booking_code}`)}
                style={({ pressed }) => [{ flexDirection: "row", gap: 8, alignItems: "center", justifyContent: "center", borderRadius: 14, paddingVertical: 13, backgroundColor: colors.canvas }, pressed && { opacity: 0.8 }]}>
                <Ionicons name="chatbubble-ellipses" size={18} color={colors.ink} />
                <T style={{ fontWeight: "700" }}>{t("chat.open")}</T>
                {unread > 0 ? (
                  <View style={{ minWidth: 20, height: 20, borderRadius: 10, backgroundColor: colors.danger, alignItems: "center", justifyContent: "center", paddingHorizontal: 5 }}>
                    <T style={{ color: "#fff", fontSize: 12, fontWeight: "800" }}>{unread}</T>
                  </View>
                ) : null}
              </Pressable>
            ) : null}
            {leg.call_available && calling !== "calling" ? (
              <View style={{ gap: 6 }}>
                <Button title={calling === "busy" ? t("bookings.callStarting") : t("bookings.callDriver")} icon="call-outline"
                  variant="secondary" busy={calling === "busy"} onPress={() => void callDriver(leg.id)}
                  accessibilityHint={t("bookings.callPrivacy")} />
                <T style={s.hint}>{t("bookings.callPrivacy")}</T>
              </View>
            ) : leg.call_opens_at && !["bitti", "iptal"].includes(leg.status) ? (
              <T style={s.hint}>{t("bookings.callOpensAt", { time: clock(leg.call_opens_at, LOCALE) })}</T>
            ) : null}
            {showPassengerStatus(leg) ? (
              <PassengerStatus code={booking.booking_code} leg={leg}
                onChange={(st) => setBooking((b) => b && { ...b, legs: b.legs.map((x) => (x.id === leg.id ? { ...x, passenger_status: st } : x)) })} />
            ) : null}
            {tracking ? (
              <View style={{ backgroundColor: colors.okSoft, borderRadius: 14, padding: 12, gap: 4 }}>
                <Row gap={8}>
                  <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: colors.ok }} />
                  <T style={{ fontWeight: "700", color: colors.ok }}>{t("bookings.live")}</T>
                </Row>
                {location ? (
                  <>
                    <T style={[s.hint, { color: colors.ok }]}>{t("bookings.liveUpdated", { time: dateTime(location.at, LOCALE) })}</T>
                    <T style={{ color: colors.ink, fontWeight: "600", textDecorationLine: "underline" }}
                      onPress={() => Linking.openURL(`https://www.openstreetmap.org/?mlat=${location.lat}&mlon=${location.lng}#map=16/${location.lat}/${location.lng}`)}>
                      {t("bookings.openMap")} ›
                    </T>
                  </>
                ) : (
                  <T style={[s.hint, { color: colors.ok }]}>{t("bookings.liveNone")}</T>
                )}
              </View>
            ) : null}
          </Card>
        ) : (
          <Card flat delay={80}>
            <Row gap={14} style={{ flexWrap: "nowrap" }}>
              <Searching />
              <View style={{ flex: 1 }}>
                <T style={{ fontWeight: "700" }}>{t("bookings.driverPending")}</T>
                <T style={s.hint}>{t("home.promoText")}</T>
              </View>
            </Row>
          </Card>
        )
      )}

      {leg.pickup_region.type === "havalimani" && !["bitti", "iptal"].includes(leg.status) && booking.status !== "odeme_bekliyor" ? (
        <MeetingGuideCard code={booking.booking_code} leg={leg} driver={driverPos}
          onStatus={(st) => setBooking((b) => b && { ...b, legs: b.legs.map((x) => (x.id === leg.id ? { ...x, passenger_status: st } : x)) })} />
      ) : null}
      {["onaylandi", "atandi", "yolculukta"].includes(booking.status) ? <ShareTrip code={booking.booking_code} /> : null}
      {booking.status === "tamamlandi" ? (
        <RatingCard code={booking.booking_code} driverName={[...booking.legs].reverse().find((l) => l.driver)?.driver?.first_name ?? ""} />
      ) : null}

      <Card delay={140}>
        <H2>{t("bookings.details")}</H2>
        {booking.daily ? (
          // K-29 günlük kiralama: paket, gün sayısı ve günlük sınırlar; her gün ayrı satır.
          <View style={{ gap: 4 }}>
            <T style={{ fontWeight: "700" }}>
              {booking.daily.days === 1
                ? t("daily.bookingLine1", { package: booking.daily.package === "tam" ? t("daily.full") : t("daily.half") })
                : t("daily.bookingLine", { days: booking.daily.days, package: booking.daily.package === "tam" ? t("daily.full") : t("daily.half") })}
            </T>
            <T style={s.hint}>{t("daily.limits", { hours: booking.daily.hours_per_day, km: booking.daily.km_per_day })}</T>
            <T style={s.hint}>
              {t("daily.extras", { hour: money(booking.daily.extra_hour_price, booking.currency, LOCALE), km: money(booking.daily.extra_km_price, booking.currency, LOCALE) })}
            </T>
          </View>
        ) : null}
        {booking.legs.map((l, i) => (
          <View key={l.id} style={{ gap: 10 }}>
            {booking.daily ? (
              <T style={[s.hint, { fontWeight: "700" }]}>
                {t("daily.dayN", { n: l.leg_order })} · {dateTime(l.pickup_at, LOCALE)}
                {l.status === "iptal" || l.status === "bitti" ? ` · ${statusLabel("leg", l.status)}` : ""}
              </T>
            ) : booking.legs.length > 1 ? <T style={[s.hint, { fontWeight: "700" }]}>{i === 0 ? "1 · " : "2 · "}{dateTime(l.pickup_at, LOCALE)}
                {l.status === "iptal" ? ` · ${statusLabel("leg", l.status)}` : ""}</T> : null}
            {booking.daily && i > 0 ? null : <RouteStops from={regionName(l.pickup_region, LOCALE)} to={regionName(l.dropoff_region, LOCALE)} fromHint={l.pickup_address ?? undefined} toHint={l.dropoff_address ?? undefined} />}
            {l.flight ? <Info icon="airplane-outline" label={t("bookings.flight")}>{flightText(l.flight)}</Info> : null}
            <FlightCard key={`${l.pickup_at}-${l.can_reschedule ?? false}`} code={booking.booking_code} leg={l}
              onDone={(b, text) => { received(b); setError(null); setNotice(text); }} />
            {canCancelDay(booking, l) ? (
              <Pressable accessibilityRole="button" accessibilityLabel={t(booking.daily ? "daily.cancelDayTitle" : "bookings.cancelTripTitle", { n: l.leg_order })}
                accessibilityState={{ disabled: busy }} disabled={busy} onPress={() => void cancelDay(l.id, l.leg_order)}
                hitSlop={{ top: 4, bottom: 4 }}
                style={{ alignSelf: "flex-start", minHeight: 44, paddingVertical: 10, paddingRight: 12, flexDirection: "row", gap: 6, alignItems: "center" }}>
                <Ionicons name="close-circle-outline" size={16} color={colors.danger} />
                <T style={{ color: colors.danger, fontWeight: "600", fontSize: 14 }}>{t(booking.daily ? "daily.cancelDay" : "bookings.cancelTrip")}</T>
              </Pressable>
            ) : null}
          </View>
        ))}
        <View style={{ height: 1, backgroundColor: colors.line }} />
        <Row spread style={{ flexWrap: "nowrap" }}>
          <View style={{ gap: 2, flex: 1 }}>
            <T style={s.hint}>{t("bookings.vehicle")}</T>
            <T style={{ fontWeight: "700" }}>{vehicleName(booking.vehicle_type, LOCALE)}</T>
            <T style={s.hint}>{booking.passenger_name} · {booking.passenger_count} · {booking.luggage_count}</T>
            {booking.child_seat_count ? <T style={s.hint}>{t("meet.childSeatCount", { count: booking.child_seat_count })}</T> : null}
            {booking.market_stop ? <T style={s.hint}>{t("meet.marketStop")}</T> : null}
          </View>
          {VEHICLE_IMAGE[booking.vehicle_type.code] ? (
            <Image source={VEHICLE_IMAGE[booking.vehicle_type.code]} style={{ width: 110, height: 70, mixBlendMode: "multiply" } as object} resizeMode="contain" />
          ) : null}
        </Row>
        <View style={{ backgroundColor: colors.canvas, borderRadius: 14, padding: 14 }}>
          {booking.partner_name ? (
            <>
              <T style={{ fontWeight: "700" }}>{t("bookings.partnerBooked", { partner: booking.partner_name })}</T>
              <P muted small>{t("bookings.partnerHelp", { partner: booking.partner_name })}</P>
            </>
          ) : (
            <Row spread>
              <P muted>{t("book.total")}</P>
              <T style={{ fontWeight: "800", fontSize: 20, letterSpacing: -0.4 }}>{fmt(booking.total_amount)}</T>
            </Row>
          )}
          <BookingPayLines booking={booking} />
          {booking.cash_by_driver ? <View style={{ marginTop: 6 }}><P muted small>{t("bookings.cashToDriver")}</P></View> : null}
        </View>
      </Card>

      {booking.status !== "iptal" && booking.status !== "odeme_bekliyor" && (
        <Card delay={200}>
          <Timeline current={leg.status} steps={LEG_FLOW.map((k) => ({ key: k, label: statusLabel("leg", k) }))} />
        </Card>
      )}

      {booking.status !== "odeme_bekliyor" ? <SupportCard delay={240} /> : null}

      {CANCELLABLE.includes(booking.status) && !booking.partner_name && !refund && (
        <Pressable onPress={previewCancel} style={{ alignSelf: "center", padding: 10, flexDirection: "row", gap: 6, alignItems: "center" }}>
          <Ionicons name="close-circle-outline" size={18} color={colors.danger} />
          <T style={{ color: colors.danger, fontWeight: "600" }}>{t("bookings.cancel")}</T>
        </Pressable>
      )}
      {refund && (
        <Card style={{ borderColor: colors.danger }}>
          <P>
            {booking.status === "odeme_bekliyor"
              ? t("bookings.cancelNoPay")
              : t("bookings.cancelPreview", { percent: refund.refund_percent, amount: fmt(refund.refund_amount) })}
            {refund.guarantee_applied ? ` ${t("bookings.cancelGuarantee")}` : ""}
          </P>
          <Button title={t("bookings.cancelConfirm")} variant="danger" busy={busy} onPress={cancel} />
          <Button title={t("bookings.keep")} variant="secondary" onPress={() => setRefund(null)} />
        </Card>
      )}
      {booking.status !== "iptal" && booking.status !== "tamamlandi" && !booking.partner_name && <P muted small center>{t("bookings.change")}</P>}
    </MapSheet>
  );
}
