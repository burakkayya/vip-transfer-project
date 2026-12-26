import { useState } from "react";
import { Pressable, View } from "react-native";
import DateTimeField from "@/components/DateTimeField";
import Ionicons from "@/components/Icon";
import { Alert, Button, Input, P, T, colors, s } from "@/components/ui";
import { api } from "@/lib/api";
import { FLIGHT_RE, isoToWallClock, wallClockIso } from "@/lib/format";
import { errorText, t } from "@/lib/i18n";
import { apiPath } from "@/lib/routeParams";
import type { Booking } from "@/lib/types";

/**
 * K-102: uçuş numarası ekleme ve değiştirme. Uçuş iptal olduysa aynı yerde yeni alış saati de seçilir; iade teklif
 * edilmez, iptal koşulları ilk alış saatine göre kalır (sunucu hesaplar).
 */
export default function FlightCard(props: {
  code: string;
  leg: Booking["legs"][number];
  onDone: (b: Booking, notice: string) => void;
}) {
  const { leg } = props;
  const cancelled = leg.can_reschedule ?? false;
  const [open, setOpen] = useState(false);
  const [flightNo, setFlightNo] = useState("");
  const [at, setAt] = useState(() => isoToWallClock(leg.pickup_at));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!leg.can_set_flight && !cancelled) return null;

  async function save() {
    const no = flightNo.trim();
    const moved = cancelled && at.getTime() !== isoToWallClock(leg.pickup_at).getTime();
    if (no ? !FLIGHT_RE.test(no) : !moved) {
      setError(t(no || !cancelled ? "bookings.flightInvalid" : "bookings.rescheduleNothing"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const b = moved
        ? await api<Booking>(apiPath`me/bookings/${props.code}/legs/${leg.id}/reschedule`, {
            body: { pickup_at: wallClockIso(at), flight_no: no || null },
          })
        : await api<Booking>(apiPath`me/bookings/${props.code}/legs/${leg.id}/flight`, { method: "PUT", body: { flight_no: no } });
      setOpen(false);
      setFlightNo("");
      props.onDone(b, t(moved ? "bookings.rescheduled" : "bookings.flightSaved"));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  if (!cancelled && !open) {
    return (
      <View style={{ gap: 2 }}>
        {!leg.flight && leg.pickup_region.type === "havalimani" ? <T style={s.hint}>{t("bookings.flightWarn")}</T> : null}
        <Pressable accessibilityRole="button" onPress={() => { setFlightNo(leg.flight?.flight_no ?? ""); setOpen(true); }}
          style={{ alignSelf: "flex-start", minHeight: 44, paddingVertical: 10, paddingRight: 12, flexDirection: "row", gap: 6, alignItems: "center" }}>
          <Ionicons name="airplane-outline" size={16} color={colors.ink} />
          <T style={{ fontWeight: "600", fontSize: 14, textDecorationLine: "underline" }}>
            {t(leg.flight ? "bookings.flightEdit" : "bookings.flightAdd")}
          </T>
        </Pressable>
      </View>
    );
  }

  return (
    <View style={{ gap: 10 }}>
      {cancelled ? (
        <>
          <T style={{ fontWeight: "700", fontSize: 16 }}>{t("bookings.rescheduleTitle")}</T>
          <P muted small>{t("bookings.rescheduleText")}</P>
          <DateTimeField label={t("bookings.rescheduleAt")} value={at} onChange={setAt} minimumDate={new Date()} />
        </>
      ) : null}
      <Input label={t(cancelled ? "bookings.rescheduleFlight" : "bookings.flightLabel")} icon="airplane-outline" value={flightNo}
        onChangeText={(v) => { setFlightNo(v.toUpperCase()); setError(null); }} autoCapitalize="characters" autoCorrect={false}
        maxLength={10} placeholder="TK1234" />
      <Alert text={error} />
      <Button title={t(busy ? "bookings.flightSaving" : "bookings.flightSave")} busy={busy} onPress={() => void save()} />
      {!cancelled ? <Button title={t("bookings.keep")} variant="secondary" onPress={() => { setOpen(false); setError(null); }} /> : null}
    </View>
  );
}
