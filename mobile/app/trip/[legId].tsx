import Ionicons from "@/components/Icon";
import * as Location from "expo-location";
import { router, useLocalSearchParams } from "expo-router";
import { useCallback, useEffect, useRef, useState } from "react";
import { Linking, Pressable, View } from "react-native";
import Animated, { FadeInDown } from "react-native-reanimated";
import MapCanvas from "@/components/MapCanvas";
import MapSheet from "@/components/MapSheet";
import NameSign from "@/components/NameSign";
import type { LatLng } from "@/components/mapTypes";
import {
  Alert, Avatar, Badge, Button, Card, H2, IconButton, Info, Loading, ProgressSegments, RouteStops, Row, Screen, T, colors, s,
  shadow,
} from "@/components/ui";
import { api } from "@/lib/api";
import { LEG_STATUS, NEXT_STEP, dailyLine, DAILY_DROPOFF } from "@/lib/driverLabels";
import { clock, dateTime, money } from "@/lib/format";
import { errorTextTr, t } from "@/lib/i18n";
import { driverLiveProps, endLiveTrip, showLiveTrip } from "@/lib/liveTrip";
import { CustomerNoteCard, DayReportCard, DepartureCard, WaitCard } from "@/components/DriverTripTools";
import { OpsSupportCard } from "@/components/SupportCard";
import { PassengerCountCard } from "@/components/PassengerCount";
import { EmptyLegCard } from "@/components/EmptyLeg";
import { TripIssueCard } from "@/components/TripIssue";
import { isOffline, loadOfflineItem, saveOfflineItem } from "@/lib/offlineTrips";
import { ARRIVED, flushPendingArrival, pendingArrivalFor, queueArrival } from "@/lib/pendingArrival";
import { apiPath, parseLegId } from "@/lib/routeParams";
import { backgroundSupported, distanceM, navigationUrls, startBackgroundTracking, stopBackgroundTracking } from "@/lib/tracking";
import type { Approach, MeetingPoint, Trip } from "@/lib/types";

const SHARING = ["yolda", "vardi", "basladi"];
const PASSENGER_STATUS: Record<string, string> = { indi: "Yolcu indi", bagajda: "Yolcu bagajda", cikiyor: "Yolcu çıkıyor", noktada: "Yolcu buluşma noktasında" };
const LANG_TR: Record<string, string> = { tr: "Türkçe", en: "İngilizce", de: "Almanca", es: "İspanyolca", ru: "Rusça", fr: "Fransızca", ar: "Arapça", zh: "Çince", ja: "Japonca", it: "İtalyanca", pt: "Portekizce", ko: "Korece" };
const OPEN = ["atandi", "yolda", "vardi", "basladi"];
const FLOW = ["atandi", "yolda", "vardi", "basladi", "bitti"];
const LOCATION_INTERVAL_MS = 10_000;
const APPROACH_REFRESH_MS = 60_000;
const APPROACH_MOVE_M = 1_000;
const UNREAD_REFRESH_MS = 10_000;
const RECONNECT_MS = 8_000;

const STAGE_HINT: Record<string, string> = {
  atandi: "Yola çıkınca yolcuya bildirim gider ve canlı takip başlar.",
  yolda: "Alış noktasına gidiyorsunuz. Yolcu sizi canlı izliyor.",
  vardi: "Yolcuyu karşılayın. Havalimanında karşılama tabelasını kullanın.",
  basladi: "Yolcu araçta. Varış noktasına yaklaşınca yolculuğu bitirin.",
  bitti: "Yolculuk tamamlandı. Hakedişiniz Kazanç sekmesine eklendi.",
};

// K-60: uçuş takibi. Durum backend'den sade kod olarak gelir.
const FLIGHT_STATUS_TR: Record<string, string> = {
  planlandi: "Zamanında", rotarli: "Rötarlı", havada: "Havada", indi: "İndi",
  iptal: "İptal edildi", yonlendirildi: "Başka havalimanına yönlendirildi",
  bulunamadi: "Uçuş bulunamadı, numarayı yolcuyla teyit edin",
};

function driverFlightLine(no: string, status?: string | null, eta?: string | null) {
  const label = status ? FLIGHT_STATUS_TR[status] : undefined;
  if (!label) return no;
  if (status === "iptal" || status === "yonlendirildi" || status === "bulunamadi") return `${no} · ${label}`;
  return `${no} · ${label} · ${status === "indi" ? "iniş" : "tahmini iniş"} ${clock(eta)}`;
}

function fmtKm(m: number) {
  return m >= 1000 ? `${(m / 1000).toLocaleString("tr-TR", { maximumFractionDigits: 1 })} km` : `${m} m`;
}

/**
 * Sürücü yolculuk ekranı: aşamaya göre hedef (yolcu alınana kadar alış, sonra varış), uygulama içi rota,
 * telefonun harita uygulamasında yol tarifi, canlı konum paylaşımı (geliştirme/mağaza derlemesinde arka
 * planda da), yolcuyla mesajlaşma ve varışa yakınken yolculuğu bitirme (K-49).
 */
export default function TripScreen() {
  const params = useLocalSearchParams<{ legId: string }>();
  // MOB-02: bacak kimliği derin bağlantı veya bildirimden gelebilir; UUID değilse istek atılmaz.
  const legId = parseLegId(params.legId);
  if (!legId) {
    return (
      <Screen>
        <View style={{ height: 40 }} />
        <Alert text={t("errors.invalid_link")} />
        <Button title="Ana sayfaya dön" variant="secondary" icon="arrow-back"
          onPress={() => (router.canGoBack() ? router.back() : router.replace("/home"))} />
      </Screen>
    );
  }
  return <TripDetail legId={legId} />;
}

function TripDetail({ legId }: { legId: string }) {
  const [trip, setTrip] = useState<Trip | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [permission, setPermission] = useState<"unknown" | "granted" | "denied">("unknown");
  const [background, setBackground] = useState(false);
  const [position, setPosition] = useState<LatLng | null>(null);
  const [approach, setApproach] = useState<Approach | null>(null);
  const [unread, setUnread] = useState(0);
  const [callState, setCallState] = useState<"idle" | "busy" | "calling">("idle");
  const callTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(callTimer.current), []);
  const [sign, setSign] = useState(false);
  const [points, setPoints] = useState<MeetingPoint[]>([]);
  const [simulated, setSimulated] = useState(0);
  const positionRef = useRef<LatLng | null>(null);

  // K-92 maskeli arama: santral önce sürücünün telefonunu çalar, açınca yolcuya bağlar.
  async function callPassenger() {
    if (callState === "busy") return;
    setCallState("busy");
    setError(null);
    try {
      await api(apiPath`driver/trips/${legId}/call`, { method: "POST" });
      setCallState("calling");
      callTimer.current = setTimeout(() => setCallState("idle"), 60_000);
    } catch (e) {
      setError(errorTextTr(e));
      setCallState("idle");
    }
  }

  const [offlineAt, setOfflineAt] = useState<string | null>(null);
  const [arrivalWaiting, setArrivalWaiting] = useState(false);

  const received = useCallback((next: Trip) => {
    setTrip(next);
    setOfflineAt(null);
    void saveOfflineItem(legId, next);
  }, [legId]);

  const load = useCallback(async (alive: () => boolean = () => true) => {
    try {
      const next = await api<Trip>(apiPath`driver/trips/${legId}`);
      if (alive()) received(next);
    } catch (e) {
      // K-102: internet yoksa cihazdaki şifreli kopya gösterilir.
      const saved = isOffline(e) ? await loadOfflineItem<Trip>(legId) : null;
      if (!alive()) return;
      if (!saved) {
        setError(errorTextTr(e));
        return;
      }
      setTrip((cur) => cur ?? saved.item);
      setOfflineAt(saved.at);
    }
  }, [legId, received]);

  useEffect(() => {
    let live = true;
    // İlk istek etkinin gövdesinde değil bir sonraki turda atılır (etki içinde eşzamanlı setState olmaz).
    const first = setTimeout(() => {
      void load(() => live);
      void pendingArrivalFor(legId).then((x) => live && setArrivalWaiting(x));
    }, 0);
    return () => {
      live = false;
      clearTimeout(first);
    };
  }, [legId, load]);

  // K-102: bağlantı yokken basılan "Vardım" saklandı; bağlantı gelince gönderilir ve ekran güncellenir.
  const reconnect = offlineAt !== null || arrivalWaiting;
  useEffect(() => {
    if (!reconnect) return;
    let live = true;
    const id = setInterval(async () => {
      if (arrivalWaiting) {
        const sent = await flushPendingArrival().catch(() => null);
        const still = await pendingArrivalFor(legId);
        if (!live) return;
        if (sent?.leg_id === legId) received(sent);
        if (still) return;
        setArrivalWaiting(false);
      }
      if (live) await load(() => live);
    }, RECONNECT_MS);
    return () => {
      live = false;
      clearInterval(id);
    };
  }, [reconnect, arrivalWaiting, legId, load, received]);

  const status = trip?.status ?? "";
  const open = OPEN.includes(status);
  const sharing = SHARING.includes(status);
  // Arka plan hizmeti yalnızca paylaşım aşamasında geçerlidir.
  const bgActive = background && sharing;

  // Ekran açıkken konum izlenir (rota ve bitirme mesafesi için). Arka plan hizmeti yoksa paylaşım da buradan yapılır.
  useEffect(() => {
    if (!open) return;
    let sub: Location.LocationSubscription | null = null;
    let cancelled = false;
    (async () => {
      const { status: perm } = await Location.requestForegroundPermissionsAsync();
      if (cancelled) return;
      if (perm !== "granted") {
        setPermission("denied");
        return;
      }
      setPermission("granted");
      sub = await Location.watchPositionAsync(
        { accuracy: Location.Accuracy.High, timeInterval: LOCATION_INTERVAL_MS, distanceInterval: 20 },
        (pos) => {
          const p = { latitude: pos.coords.latitude, longitude: pos.coords.longitude };
          positionRef.current = p;
          setPosition(p);
          if (sharing && !bgActive) {
            const heading = pos.coords.heading !== null && pos.coords.heading >= 0 ? pos.coords.heading : null;
            void api(apiPath`driver/trips/${legId}/location`, { body: { lat: p.latitude, lng: p.longitude, heading } }).catch(() => undefined);
          }
        },
      );
    })();
    return () => {
      cancelled = true;
      sub?.remove();
    };
  }, [open, sharing, bgActive, legId]);

  // Aktif yolculukta arka plan paylaşımı (uygulama kapatılsa da sürer); yolculuk bitince durur.
  useEffect(() => {
    if (!trip) return;
    if (sharing) {
      void startBackgroundTracking(legId).then(setBackground).catch(() => setBackground(false));
    } else if (status === "bitti" || status === "iptal") {
      void stopBackgroundTracking();
    }
  }, [trip, sharing, status, legId]);

  // Sürücüden hedefe rota (alış veya varış): dakikada bir, aşama değişince ve araç 1 km'den fazla
  // ilerleyince yenilenir (rota sağlayıcısı maliyeti için her konumda değil).
  const approachFrom = useRef<LatLng | null>(null);
  const refreshApproach = useCallback(async () => {
    const p = positionRef.current;
    if (!p || !open) return;
    approachFrom.current = p;
    try {
      const a = await api<Approach>(apiPath`driver/trips/${legId}/approach?lat=${p.latitude}&lng=${p.longitude}`);
      setApproach(a?.target ? a : null);
    } catch {
      // Rota yardımcı bilgidir; hata ekranı bozmaz.
    }
  }, [legId, open]);

  const hasPosition = position !== null;
  useEffect(() => {
    if (!hasPosition || !open) return;
    // İlk istek etkinin gövdesinde değil bir sonraki turda atılır (etki içinde eşzamanlı setState olmaz).
    const first = setTimeout(refreshApproach, 0);
    const id = setInterval(refreshApproach, APPROACH_REFRESH_MS);
    return () => {
      clearTimeout(first);
      clearInterval(id);
    };
  }, [hasPosition, open, status, refreshApproach]);

  useEffect(() => {
    const from = approachFrom.current;
    if (!position || !from || !open) return;
    if (distanceM(from.latitude, from.longitude, position.latitude, position.longitude) > APPROACH_MOVE_M) void refreshApproach();
  }, [position, open, refreshApproach]);

  // Okunmamış mesaj sayısı.
  // K-59: aktif iş bildirim ekranında sabit (iOS Canlı Etkinlik, Android kalıcı bildirim).
  useEffect(() => {
    if (!trip) return;
    if (trip.status === "iptal") {
      void endLiveTrip(trip.leg_id);
      return;
    }
    const toDropoff = trip.status === "basladi";
    const live = driverLiveProps({
      status: trip.status,
      // Kilit ekranında tam adres değil ilçe/havalimanı (K-59, KVKK).
      pickup: trip.pickup_region,
      dropoff: trip.dropoff_region,
      passenger: trip.passenger_name,
      pickupTime: dateTime(trip.pickup_at, "tr-TR"),
      pickupAt: trip.pickup_at,
      etaMinutes: approach && (toDropoff || trip.status === "yolda") ? approach.duration_minutes ?? null : null,
    });
    if (!live) return;
    if (live.done) void endLiveTrip(trip.leg_id, live.props);
    else void showLiveTrip(trip.leg_id, live.props, `getawaydriver://trip/${trip.leg_id}`);
  }, [trip, approach]);

  useEffect(() => {
    if (!trip) return;
    const tick = () => api<{ unread: number }>(apiPath`driver/trips/${legId}/messages/unread`).then((r) => setUnread(r.unread)).catch(() => undefined);
    void tick();
    const id = setInterval(tick, UNREAD_REFRESH_MS);
    return () => clearInterval(id);
  }, [trip, legId]);

  async function advance(event: string) {
    setBusy(true);
    setError(null);
    const p = positionRef.current;
    const body = p ? { event, lat: p.latitude, lng: p.longitude } : { event };
    try {
      received(await api<Trip>(apiPath`driver/trips/${legId}/events`, { body }));
      setApproach(null);
    } catch (e) {
      if (event === ARRIVED && isOffline(e)) {
        await queueArrival(legId, body);
        setArrivalWaiting(true);
      } else setError(errorTextTr(e));
    } finally {
      setBusy(false);
    }
  }

  // K-97: havalimanının personel onaylı buluşma noktaları (alıştan önce).
  const prePickup = status === "atandi" || status === "yolda" || status === "vardi";
  useEffect(() => {
    if (!legId || !prePickup) return;
    let live = true;
    api<MeetingPoint[]>(apiPath`driver/trips/${legId}/meeting-points`)
      .then((list) => live && setPoints(list))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [legId, prePickup]);
  // Tek nokta varsa alış navigasyonu doğrudan oraya gider; birden çoksa sürücü terminali seçer.
  const onlyPoint = prePickup && points.length === 1 ? points[0] : null;

  async function openNavigation(to?: { lat: string; lng: string }) {
    if (!trip) return;
    const goal = to ?? (status === "basladi" ? { lat: trip.dropoff_lat, lng: trip.dropoff_lng }
      : onlyPoint ?? { lat: trip.pickup_lat, lng: trip.pickup_lng });
    const lat = Number(goal.lat);
    const lng = Number(goal.lng);
    if (!Number.isFinite(lat) || !Number.isFinite(lng)) return;
    for (const url of navigationUrls(lat, lng)) {
      if (url.startsWith("http") || (await Linking.canOpenURL(url).catch(() => false))) {
        await Linking.openURL(url).catch(() => undefined);
        return;
      }
    }
  }

  /** Yalnızca geliştirme: GPS olmadan hedefe yakın bir konum gönderir (emülatör ve web önizlemesi). */
  async function simulateLocation() {
    if (!trip) return;
    const toDropoff = status === "basladi";
    // Her basışta hedefin çevresinde (yaklaşık 200 m) başka bir nokta.
    const angle = simulated * 2.4;
    const lat = Number(toDropoff ? trip.dropoff_lat : trip.pickup_lat) + Math.cos(angle) * 0.002;
    const lng = Number(toDropoff ? trip.dropoff_lng : trip.pickup_lng) + Math.sin(angle) * 0.002;
    const p = { latitude: lat, longitude: lng };
    positionRef.current = p;
    setPosition(p);
    try {
      if (sharing) await api(apiPath`driver/trips/${legId}/location`, { body: { lat, lng, heading: null } });
      setSimulated((n) => n + 1);
      setError(null);
      void refreshApproach();
    } catch (e) {
      setError(errorTextTr(e));
    }
  }

  if (!trip) {
    return (
      <Screen>
        <View style={{ height: 40 }} />
        {error ? <Alert text={error} /> : <Loading />}
      </Screen>
    );
  }

  const next = NEXT_STEP[status];
  const idx = FLOW.indexOf(status);
  const toDropoff = status === "basladi";
  // K-29 günlük kiralama: gün içinde varış noktası yok; gün istenen yerde bitirilir.
  const daily = trip.service_type === "gunluk";
  const pickupPt = trip.pickup_lat ? { latitude: Number(trip.pickup_lat), longitude: Number(trip.pickup_lng) } : null;
  const dropoffPt = trip.dropoff_lat ? { latitude: Number(trip.dropoff_lat), longitude: Number(trip.dropoff_lng) } : null;

  // Bitirme kuralı (K-49): sunucunun yarıçapı, yerel konumla anlık mesafe.
  const radius = approach?.finish_radius_m ?? null;
  const finishDistance = toDropoff && position && dropoffPt
    ? distanceM(position.latitude, position.longitude, dropoffPt.latitude, dropoffPt.longitude)
    : approach?.finish_distance_m ?? null;
  const canFinish = !toDropoff || daily || (finishDistance !== null && radius !== null && finishDistance <= radius);

  // Harita: konum varsa sürücüden hedefe rota (hedef işaretli), yoksa yolculuk rotası.
  const useApproach = open && approach?.polyline;
  const mapRoute = useApproach ? approach?.polyline : trip.route_polyline;
  const stops = useApproach ? (toDropoff ? { dropoff: dropoffPt } : { pickup: pickupPt }) : undefined;
  const etaText = approach && open && !(daily && toDropoff)
    ? `${toDropoff ? "Varışa" : "Alışa"} ${approach.duration_minutes ?? "—"} dk${approach.distance_km !== null ? ` · ${fmtKm(Math.round(Number(approach.distance_km) * 1000))}` : ""}`
    : null;

  return (
    <>
      <MapSheet
        map={<MapCanvas seed={trip.booking_code} mode={sharing ? "driver" : "route"} focusTop={0.55}
          route={mapRoute} stops={stops} driver={open ? position : null}
          accessibilitySummary={`Harita: ${trip.pickup_region} → ${trip.dropoff_region}${open && position ? ". Konumunuz haritada işaretli." : ""}${etaText ? ` ${etaText}.` : ""}`} />}
        mapRatio={0.46}
        refreshing={false}
        onRefresh={() => load()}
        overlay={
          <>
            <IconButton icon="arrow-back" label="Geri" onPress={() => (router.canGoBack() ? router.back() : router.replace("/home"))} />
            {etaText ? (
              <View style={[{ backgroundColor: colors.ink, borderRadius: 999, paddingHorizontal: 14, paddingVertical: 9, flexDirection: "row", gap: 6, alignItems: "center" }, shadow.card]}>
                <Ionicons name={toDropoff ? "flag" : "person"} size={14} color={colors.accent} />
                <T style={{ color: "#fff", fontWeight: "700", fontSize: 13 }}>{etaText}</T>
              </View>
            ) : null}
            {open ? <IconButton icon="navigate" label="Haritalarda aç" dark onPress={() => void openNavigation()} /> : null}
          </>
        }
        bottom={next ? (
          <View style={{ gap: 6 }}>
            {toDropoff && !canFinish ? (
              <T style={[s.hint, { textAlign: "center" }]}>
                {finishDistance !== null && radius !== null
                  ? `Varışa ${fmtKm(finishDistance)}. ${fmtKm(radius)} içinde bitirebilirsiniz.`
                  : "Konumunuz alınınca yolculuğu bitirebilirsiniz."}
              </T>
            ) : null}
            <Button title={next.label} iconRight="arrow-forward" busy={busy} disabled={!canFinish || arrivalWaiting} onPress={() => advance(next.event)}
              variant={toDropoff ? "accent" : "primary"} />
          </View>
        ) : undefined}
      >
        <Animated.View entering={FadeInDown.duration(400)} style={{ gap: 10 }}>
          <Row spread style={{ flexWrap: "nowrap", alignItems: "flex-start" }}>
            <View style={{ flex: 1, gap: 2 }}>
              <T style={{ fontSize: 24, fontWeight: "800", letterSpacing: -0.7 }}>{LEG_STATUS[status] ?? status}</T>
              <T style={s.hint}>{STAGE_HINT[status] ?? ""}</T>
            </View>
            <Badge text={trip.booking_code} tone="dark" />
          </Row>
          {idx >= 0 ? <ProgressSegments total={FLOW.length - 1} done={idx} color={sharing ? colors.ok : colors.ink} /> : null}
        </Animated.View>

        {offlineAt ? <Alert tone="warn" text={`Çevrimdışı, son güncelleme ${dateTime(offlineAt)}`} /> : null}
        {arrivalWaiting ? (
          <Alert tone="warn" text="Vardığınız kaydedildi, internet gelince gönderilecek. Bekleme süresi gönderildiği anda başlar." />
        ) : null}
        <Alert text={error} />
        {sharing && permission === "denied" ? (
          <Alert tone="danger" text="Konum izni verilmedi. Yolcu sizi canlı takip edemez ve yolculuğu bitiremezsiniz; ayarlardan izin verin." />
        ) : sharing ? (
          <Alert tone="ok" text={bgActive
            ? "Konumunuz yolcuyla paylaşılıyor. Uygulamadan çıksanız da paylaşım bildirim çubuğundan sürer."
            : backgroundSupported
              ? "Konumunuz paylaşılıyor. Arka planda da sürmesi için konum iznini \"Her zaman\" yapın."
              : "Konumunuz paylaşılıyor. Bu önizlemede uygulama açıkken paylaşılır."} />
        ) : null}
        {status === "bitti" && <Alert tone="ok" text={trip.cash_to_collect
          ? (trip.no_show
            ? "Yolcu gelmedi olarak kaydedildi. Nakit tahsil edilmediği için hakediş oluşmadı; operasyon sizinle görüşecek."
            : trip.payment_plan === "standard" ? "Yolculuk tamamlandı. Nakit tahsilat kaydedildi; kazancınız sizde, şirkete ödeme yok."
            : "Yolculuk tamamlandı. Nakit tahsilat kaydedildi; şirket payı Kazanç sekmesinde \"Şirkete ödenecek\" altında.")
          : trip.no_show
            ? "Yolcu gelmedi olarak kaydedildi. Bekleme kanıtınız saklandı, hakedişiniz Kazanç sekmesine eklendi."
            : "Yolculuk tamamlandı. Hakedişiniz Kazanç sekmesine eklendi."} />}
        {trip.is_relay && open ? (
          <Alert tone="danger" text={toDropoff
            ? "Yolcu devralındı. Varış noktasına götürüp yolculuğu bitirin."
            : "Yolcu, arızalanan araçta bekliyor. Alış noktası aracın bulunduğu yerdir."} />
        ) : null}
        {status === "atandi" ? <DepartureCard trip={trip} position={position} /> : null}
        {status === "vardi" ? <WaitCard trip={trip} position={position} onDone={setTrip} /> : null}
        {daily && (status === "basladi" || status === "bitti") ? <DayReportCard trip={trip} onDone={setTrip} /> : null}

        {/* Navigasyon: aşamaya göre hedef */}
        {open && !(daily && toDropoff) && (
          <Card elevated delay={40}>
            <Row style={{ flexWrap: "nowrap" }} gap={12}>
              <View style={{ width: 44, height: 44, borderRadius: 14, backgroundColor: colors.ink, alignItems: "center", justifyContent: "center" }}>
                <Ionicons name={toDropoff ? "flag" : "person-circle"} size={22} color="#fff" />
              </View>
              <View style={{ flex: 1, gap: 2 }}>
                <T style={s.hint}>{toDropoff ? "Varış noktası" : "Alış noktası"}</T>
                <T style={{ fontWeight: "700" }} numberOfLines={2}>
                  {toDropoff ? trip.dropoff_address ?? trip.dropoff_region : trip.is_relay ? "Arızalanan aracın bulunduğu yer" : trip.pickup_address ?? trip.pickup_region}
                </T>
              </View>
            </Row>
            <Button title={toDropoff ? "Varışa yol tarifi" : "Alışa yol tarifi"} icon="navigate" variant="secondary" onPress={() => void openNavigation()} />
          </Card>
        )}

        <Card elevated delay={80}>
          <Row style={{ flexWrap: "nowrap" }} gap={14}>
            <Avatar name={trip.passenger_name} size={52} dark={false} />
            <View style={{ flex: 1, gap: 2 }}>
              <T style={{ fontWeight: "700", fontSize: 17 }}>{trip.passenger_name}</T>
              {trip.flight_no ? <T style={s.hint}>{trip.flight_no}</T> : null}
              {trip.customer_locale && trip.customer_locale !== "tr" ? (
                <T style={s.hint}>Yolcunun dili: {LANG_TR[trip.customer_locale] ?? trip.customer_locale.toUpperCase()} · mesajlar çevrilir</T>
              ) : null}
            </View>
          </Row>
          <CustomerNoteCard trip={trip} />
          {trip.passenger_status ? (
            <View style={{ backgroundColor: colors.okSoft, borderRadius: 14, padding: 12, flexDirection: "row", gap: 8, alignItems: "center" }}>
              <Ionicons name="walk" size={18} color={colors.ok} />
              <T style={{ fontWeight: "700", color: colors.ok }}>
                {PASSENGER_STATUS[trip.passenger_status] ?? trip.passenger_status}
                {trip.passenger_status_at ? ` · ${clock(trip.passenger_status_at)}` : ""}
              </T>
            </View>
          ) : null}
          {prePickup ? points.map((p) => (
            <View key={`${p.terminal}-${p.lat}`} style={{ borderTopWidth: 1, borderColor: colors.line, paddingTop: 10, gap: 6 }}>
              <T style={s.hint}>Buluşma noktası{p.terminal ? ` · ${p.terminal}` : ""}</T>
              <T style={{ fontWeight: "700" }}>{p.label}</T>
              {p.note ? <T style={s.hint}>{p.note}</T> : null}
              <Button title="Buluşma noktasına git" icon="navigate" variant="secondary" onPress={() => void openNavigation(p)} />
            </View>
          )) : null}
          <View style={{ flexDirection: "row", gap: 10 }}>
            <Pressable accessibilityRole="button" accessibilityLabel={unread ? `Yolcuya yaz, ${unread} okunmamış mesaj` : "Yolcuya yaz"}
              onPress={() => router.push(`/chat/${legId}`)}
              style={({ pressed }) => [{ flex: 1, flexDirection: "row", gap: 8, alignItems: "center", justifyContent: "center", borderRadius: 14, paddingVertical: 13, backgroundColor: colors.canvas }, pressed && { opacity: 0.8 }]}>
              <Ionicons name="chatbubble-ellipses" size={18} color={colors.ink} />
              <T style={{ fontWeight: "700" }}>Mesaj</T>
              {unread > 0 ? (
                <View style={{ minWidth: 20, height: 20, borderRadius: 10, backgroundColor: colors.danger, alignItems: "center", justifyContent: "center", paddingHorizontal: 5 }}>
                  <T style={{ color: "#fff", fontSize: 12, fontWeight: "800" }}>{unread}</T>
                </View>
              ) : null}
            </Pressable>
            <Pressable accessibilityRole="button" accessibilityLabel="Karşılama tabelası" onPress={() => setSign(true)}
              style={({ pressed }) => [{ flex: 1, flexDirection: "row", gap: 8, alignItems: "center", justifyContent: "center", borderRadius: 14, paddingVertical: 13, backgroundColor: colors.canvas }, pressed && { opacity: 0.8 }]}>
              <Ionicons name="easel-outline" size={18} color={colors.ink} />
              <T style={{ fontWeight: "700" }}>Karşılama tabelası</T>
            </Pressable>
          </View>
          {trip.call_available && callState !== "calling" ? (
            <Button title={callState === "busy" ? "Bağlanıyor…" : "Yolcuyu ara"} icon="call-outline" variant="secondary"
              busy={callState === "busy"} onPress={() => void callPassenger()}
              accessibilityHint="Önce sizin telefonunuz çalar, açınca yolcuya bağlanırsınız" />
          ) : trip.call_opens_at && OPEN.includes(trip.status) ? (
            <T style={s.hint}>Yolcuyu arama {clock(trip.call_opens_at)} itibarıyla açılır.</T>
          ) : null}
          {callState === "calling" ? (
            <Alert tone="ok" text="Telefonunuz birazdan çalacak. Açtığınızda yolcuya bağlanacaksınız." />
          ) : null}
          <T style={s.hint}>Yolcu bilgileri yalnızca bu iş için gösterilir. Arama şirket santrali üzerinden yapılır; iki taraf da birbirinin numarasını görmez.</T>
        </Card>

        {open ? (
          <TripIssueCard trip={trip} position={position}
            onReleased={() => (router.canGoBack() ? router.back() : router.replace("/home"))} />
        ) : null}
        {open && !daily && !trip.empty_leg ? <EmptyLegCard legId={trip.leg_id} /> : null}
        {open ? <PassengerCountCard trip={trip} onDone={() => void load()} /> : null}

        <OpsSupportCard delay={100} text="Yolcuya ulaşamıyorsanız, yolda sorun ya da kaza olursa bize hemen ulaşın." />

        <Card delay={120}>
          <H2>Rota</H2>
          <RouteStops from={trip.pickup_region} to={trip.service_type === "gunluk" ? DAILY_DROPOFF : trip.dropoff_region} fromHint={trip.pickup_address ?? undefined} toHint={trip.dropoff_address ?? undefined} />
          <Info icon="calendar-outline">{dateTime(trip.pickup_at)}</Info>
          {/* Müşteri notu kabulden sonra görünür (K-63); günlük kiralamada gün planıdır (K-29). */}
          {trip.customer_note ? (
            <Info icon="document-text-outline" label={daily ? "Gün planı" : "Müşteri notu"}>{trip.customer_note}</Info>
          ) : null}
          {trip.flight_no ? <Info icon="airplane-outline">{driverFlightLine(trip.flight_no, trip.flight_status, trip.flight_estimated_at)}</Info> : null}
          {daily ? (
            <Info icon="sunny-outline">{dailyLine(trip.duration_minutes, trip.distance_km)}. Gün, müşterinin istediği yerde bitirilir.</Info>
          ) : trip.distance_km ? (
            <Info icon="speedometer-outline">{Number(trip.distance_km).toFixed(0)} km{trip.duration_minutes ? ` · ~${trip.duration_minutes} dk` : ""}</Info>
          ) : null}
          <View style={{ backgroundColor: colors.canvas, borderRadius: 14, padding: 14 }}>
            <Row spread>
              <T style={s.hint}>Kazancınız</T>
              <T style={{ fontWeight: "800", fontSize: 20 }}>{money(trip.driver_amount, trip.currency)}</T>
            </Row>
            {trip.empty_leg ? <T style={s.hint}>Boş dönüş işi: önceden onayladığınız oranla.</T> : null}
            {trip.cash_to_collect ? (
              <View style={{ marginTop: 8, gap: 2 }}>
                <Row spread>
                  <T style={s.hint}>Yolcudan nakit alın</T>
                  <T style={{ fontWeight: "800", fontSize: 20 }}>{money(trip.cash_to_collect, trip.currency)}</T>
                </Row>
                <T style={s.hint}>{trip.payment_plan === "standard"
                  ? (trip.service_type === "gunluk" ? "Bütün günlerin ücretidir ve kazancınızın tamamıdır; şirkete ödeme yok." : "Kazancınızın tamamı bu nakittir; şirkete ödeme yok.")
                  : "Kazancınız sizde kalır; aradaki şirket payını Kazanç sekmesindeki \"Şirkete ödenecek\" bölümünden takip edin."}</T>
              </View>
            ) : null}
          </View>
        </Card>

        {open && __DEV__ && (
          <Button title={`Geliştirme: hedefe yakın konum${simulated ? ` (${simulated})` : ""}`} variant="secondary" icon="locate-outline" small onPress={simulateLocation} />
        )}
      </MapSheet>

      <NameSign visible={sign} onClose={() => setSign(false)} name={trip.passenger_name} code={trip.booking_code} flight={trip.flight_no} />
    </>
  );
}
