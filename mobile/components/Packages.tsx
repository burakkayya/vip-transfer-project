import { useState } from "react";
import { Pressable, View } from "react-native";
import Ionicons from "@/components/Icon";
import { Alert, Button, Card, H2, Input, P, Row, T, colors, s, tap } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { date, money } from "@/lib/format";
import { LOCALE, errorText, t } from "@/lib/i18n";
import type { Booking, PackageOption, PlanCode } from "@/lib/types";

/** Seçili paket; daha önce seçilen artık sunulmuyorsa ilk (en uygun fiyatlı) paket. */
export function pickPackage(options: PackageOption[] | undefined, plan: PlanCode | null): PackageOption | null {
  return options?.find((p) => p.code === plan) ?? options?.[0] ?? null;
}

export const isCouponError = (e: unknown) => e instanceof ApiError && Boolean(e.code?.startsWith("coupon_"));
export const isPackageError = (e: unknown) =>
  e instanceof ApiError && (e.code === "package_unavailable" || e.code === "payment_plan_required");

/** K-104: Standart ve Plus. Paketler kapalıyken tek seçenek gelir ve bu alan çizilmez. */
export function PackageChoice(props: {
  options: PackageOption[];
  selected: PlanCode;
  daily?: boolean;
  onSelect: (code: PlanCode) => void;
}) {
  if (props.options.length < 2) return null;
  return (
    <View style={{ gap: 10 }}>
      <H2>{t("book.planTitle")}</H2>
      <View style={{ gap: 10 }} accessibilityRole="radiogroup" accessibilityLabel={t("book.planTitle")}>
        {props.options.map((p) => {
          const standard = p.code === "standard";
          const on = props.selected === p.code;
          const name = t(standard ? "book.planStandard" : "book.planPlus");
          const total = money(p.total, p.currency, LOCALE);
          const card = money(p.card_amount, p.currency, LOCALE);
          const cash = money(p.cash_amount, p.currency, LOCALE);
          const lines = standard
            ? [t(props.daily ? "book.planStandardPayDaily" : "book.planStandardPay", { card, cash }), t("book.planStandardCancel"), t("book.planStandardWait")]
            : [t("book.planPlusPay"), t("book.planPlusCancel"), t("book.planPlusWait")];
          return (
            <Pressable key={p.code} onPress={() => { tap(); props.onSelect(p.code); }}
              accessibilityRole="radio" accessibilityState={{ checked: on }} accessibilityLabel={[name, total, ...lines].join(". ")}
              style={{ padding: 14, gap: 8, borderRadius: 18, borderWidth: 2, borderColor: on ? colors.ink : colors.line, backgroundColor: "#fff" }}>
              <Row spread>
                <T style={{ fontWeight: "700", fontSize: 16.5 }}>{name}</T>
                <T style={{ fontWeight: "800", fontSize: 17, letterSpacing: -0.3 }}>{total}</T>
              </Row>
              {lines.map((line) => (
                <View key={line} style={{ flexDirection: "row", gap: 8, alignItems: "flex-start" }}>
                  <Ionicons name="checkmark" size={16} color={colors.muted} style={{ marginTop: 2 }} />
                  <T style={[s.hint, { flex: 1 }]}>{line}</T>
                </View>
              ))}
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}

/** K-98: kupon kodu. `onApply` teklifi kodla yeniler; hata alanın altında gösterilir. */
export function CouponField(props: { applied: string | null; onApply: (code: string | null) => Promise<void> }) {
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function apply(code: string | null) {
    setBusy(true);
    setError(null);
    try {
      await props.onApply(code);
      setValue("");
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  if (props.applied) {
    return (
      <Row spread>
        <T style={[s.hint, { flex: 1 }]} accessibilityLiveRegion="polite">{t("book.couponApplied", { code: props.applied })}</T>
        <Button title={t("book.couponRemove")} variant="secondary" busy={busy} onPress={() => void apply(null)} />
      </Row>
    );
  }
  return (
    <View style={{ gap: 8 }}>
      <Input label={t("book.coupon")} icon="pricetag-outline" value={value} autoCapitalize="characters" autoCorrect={false} maxLength={20}
        onChangeText={(v) => { setValue(v.toUpperCase()); setError(null); }} />
      {value.trim().length >= 4 ? (
        <Button title={t("book.couponApply")} variant="secondary" busy={busy} onPress={() => void apply(value.trim())} />
      ) : null}
      <Alert text={error} />
    </View>
  );
}

/** Ekranın altındaki toplam; Standart'ta kartla ve şoföre nakit ödenecek tutarlar ayrı yazılır. */
export function PackageTotal({ option }: { option: PackageOption | null }) {
  const fmt = (v: string) => money(v, option!.currency, LOCALE);
  const line = (label: string, value: string) => (
    <Row spread key={label}><T style={s.hint}>{label}</T><T style={{ fontWeight: "600" }}>{value}</T></Row>
  );
  return (
    <View style={{ gap: 4 }}>
      {option && Number(option.discount) > 0 ? line(t("book.couponDiscount"), `-${fmt(option.discount)}`) : null}
      <Row spread>
        <T style={s.hint}>{t("book.total")}</T>
        <T style={{ fontWeight: "800", fontSize: 20, letterSpacing: -0.4 }}>{option ? fmt(option.total) : "—"}</T>
      </Row>
      {option && Number(option.cash_amount) > 0 ? (
        <>
          {line(t("book.payCardNow"), fmt(option.card_amount))}
          {line(t("book.payCashLater"), fmt(option.cash_amount))}
        </>
      ) : null}
    </View>
  );
}

/** Rezervasyon toplamının altındaki satırlar: kartla ödenen ve şoföre verilecek nakit (Standart paket). */
export function BookingPayLines({ booking }: { booking: Booking }) {
  if (booking.cash_by_driver || !(Number(booking.cash_amount ?? 0) > 0)) return null;
  const fmt = (v: string) => money(v, booking.currency, LOCALE);
  return (
    <View style={{ marginTop: 6, gap: 2 }}>
      <P muted small>{t("bookings.paidByCard", { amount: fmt(booking.card_amount ?? "0") })}</P>
      <P muted small>{t(booking.daily ? "bookings.cashDueDaily" : "bookings.cashDue", { amount: fmt(booking.cash_amount!) })}</P>
    </View>
  );
}

/** K-98: rezervasyonun verdiği kuponlar (dönüş kuponu, özür kuponu). */
export function CouponCards({ booking }: { booking: Booking }) {
  return (booking.coupons ?? []).map((c) => (
    <Card key={c.code}>
      <T style={{ fontWeight: "700", fontSize: 16 }}>
        {t(c.kind === "return" ? "bookings.couponReturnTitle" : "bookings.couponApologyTitle", { percent: c.percent })}
      </T>
      {c.used ? (
        <P muted small>{t("bookings.couponUsed")}</P>
      ) : (
        <>
          <T selectable style={{ fontWeight: "800", fontSize: 20, letterSpacing: 1, writingDirection: "ltr" }}>{c.code}</T>
          <P muted small>{t("bookings.couponText", { code: c.code, date: date(c.valid_until, LOCALE) })}</P>
        </>
      )}
    </Card>
  ));
}
