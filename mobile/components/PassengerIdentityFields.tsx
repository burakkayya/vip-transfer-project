import Ionicons from "@/components/Icon";
import { useMemo, useState } from "react";
import { Pressable, View } from "react-native";
import { Card, H2, Input, Picker, T, colors, s, tap } from "@/components/ui";
import { LOCALE, t, type Key } from "@/lib/i18n";
import {
  NAME_MAX, derivePassengers, firstPassengerError, nationalityOptions, passengerApiError, patchPassenger, toPassengersIn,
  validatePassengers, type PassengerErrors, type PassengerField, type PassengerRow,
} from "@/lib/passengers";

const PATCH_FIELD: Partial<Record<keyof PassengerRow, PassengerField>> = {
  firstName: "first", lastName: "last", gender: "gender", idNumber: "id", nationality: "id",
};

/**
 * K-94 U-ETDS: rezervasyondaki yolcu kimlik durumu (web'deki usePassengerIdentities ile aynı). Satırlar yolcu
 * sayısı, müşterinin ülkesi ve yolcu adından türetilir; hata ilgili satırın alanına bağlanır.
 */
export function usePassengerIdentities(count: number, country: string, leadName: string) {
  const [stored, setStored] = useState<PassengerRow[]>([]);
  const [errors, setErrors] = useState<PassengerErrors>({});
  const [listError, setListError] = useState<string | null>(null);
  const rows = derivePassengers(stored, count, country, leadName);

  function onChange(index: number, patch: Partial<PassengerRow>) {
    setStored((prev) => patchPassenger(derivePassengers(prev, count, country, leadName), prev, index, patch));
    setListError(null);
    const fields = Object.keys(patch).map((k) => PATCH_FIELD[k as keyof PassengerRow]).filter(Boolean) as PassengerField[];
    setErrors((prev) => {
      if (!fields.some((f) => prev[index]?.[f])) return prev;
      const row = { ...prev[index] };
      for (const f of fields) delete row[f];
      return { ...prev, [index]: row };
    });
  }

  /** İstemci denetimi: hatalar alanların altında gösterilir; hata varsa false. */
  function validate(): boolean {
    const found = validatePassengers(rows);
    const shown: PassengerErrors = {};
    for (const [i, e] of Object.entries(found)) {
      shown[Number(i)] = Object.fromEntries(Object.entries(e).map(([f, key]) => [f, t(`passengers.${key}` as Key)]));
    }
    setErrors(shown);
    setListError(null);
    return firstPassengerError(found) === null;
  }

  /** Backend yolcu hatası mı? Öyleyse ilgili satıra bağlanır ve true döner. */
  function applyApiError(e: unknown): boolean {
    const pe = passengerApiError(e);
    if (!pe) return false;
    if (pe.index === null) setListError(t("passengers.listMismatch"));
    else setErrors({ [Math.min(Math.max(pe.index, 0), rows.length - 1)]: { id: t(`passengers.${pe.key}` as Key) } });
    return true;
  }

  return { rows, errors, listError, onChange, validate, applyApiError, body: () => toPassengersIn(rows) };
}

function FieldError({ text, testID }: { text?: string; testID: string }) {
  if (!text) return null;
  return (
    <T testID={testID} accessibilityLiveRegion="polite" style={{ color: colors.danger, fontSize: 13, marginTop: -6 }}>{text}</T>
  );
}

/** Yolcu kimlik formu: yasal not ve yolcu başına bir kart (ad, soyad, uyruk, cinsiyet, kimlik no). */
export default function PassengerIdentityFields(props: {
  rows: PassengerRow[];
  errors: PassengerErrors;
  listError?: string | null;
  onChange: (index: number, patch: Partial<PassengerRow>) => void;
}) {
  const options = useMemo(() => nationalityOptions(LOCALE).map((c) => ({ value: c.code, label: c.name })), []);
  return (
    <View style={{ gap: 12 }}>
      <H2>{t("passengers.title")}</H2>
      <View style={{ flexDirection: "row", gap: 8, alignItems: "flex-start" }}>
        <Ionicons name="shield-checkmark-outline" size={16} color={colors.muted} style={{ marginTop: 2 }} />
        <T testID="pax-legal" style={{ flex: 1, color: colors.muted, fontSize: 13 }}>{t("passengers.legalNote")}</T>
      </View>
      {props.listError ? (
        <T accessibilityRole="alert" style={{ color: colors.danger, fontSize: 13.5 }}>{props.listError}</T>
      ) : null}
      {props.rows.map((row, i) => {
        const err = props.errors[i] ?? {};
        const n = i + 1;
        const tr = row.nationality === "TR";
        const idLabel = tr ? t("passengers.tcNo") : t("passengers.passportNo");
        return (
          <Card flat key={i}>
            <T style={{ fontWeight: "700" }} accessibilityRole="header">{t("passengers.passenger", { n })}</T>
            <Input testID={`pax-${n}-first`} label={t("passengers.firstName")} value={row.firstName} maxLength={NAME_MAX}
              autoComplete={i === 0 ? "given-name" : "off"} accessibilityLabel={t("passengers.firstName")} accessibilityHint={err.first}
              onChangeText={(v) => props.onChange(i, { firstName: v })} />
            <FieldError text={err.first} testID={`pax-${n}-first-error`} />
            <Input testID={`pax-${n}-last`} label={t("passengers.lastName")} value={row.lastName} maxLength={NAME_MAX}
              autoComplete={i === 0 ? "family-name" : "off"} accessibilityLabel={t("passengers.lastName")} accessibilityHint={err.last}
              onChangeText={(v) => props.onChange(i, { lastName: v })} />
            <FieldError text={err.last} testID={`pax-${n}-last-error`} />
            <Picker label={t("passengers.nationality")} placeholder={t("passengers.nationality")} value={row.nationality}
              options={options} onChange={(v) => props.onChange(i, { nationality: v })} icon="flag-outline" />
            <View style={{ gap: 6 }}>
              <T style={s.label}>{t("passengers.gender")}</T>
              <View style={s.segmented} accessibilityRole="radiogroup" accessibilityLabel={t("passengers.gender")}>
                {(["E", "K"] as const).map((g) => {
                  const on = row.gender === g;
                  const label = g === "E" ? t("passengers.male") : t("passengers.female");
                  return (
                    <Pressable key={g} testID={`pax-${n}-gender-${g}`} accessibilityRole="radio" accessibilityState={{ checked: on }}
                      accessibilityLabel={label} accessibilityHint={err.gender}
                      onPress={() => { tap(); props.onChange(i, { gender: g }); }}
                      style={[s.segment, on && { backgroundColor: colors.ink }]}>
                      <T style={{ fontWeight: "600", fontSize: 14, color: on ? "#fff" : colors.muted }}>{label}</T>
                    </Pressable>
                  );
                })}
              </View>
            </View>
            <FieldError text={err.gender} testID={`pax-${n}-gender-error`} />
            <Input testID={`pax-${n}-id`} label={idLabel} hint={tr ? t("passengers.tcHint") : t("passengers.passportHint")}
              value={row.idNumber} maxLength={tr ? 11 : 20} keyboardType={tr ? "number-pad" : "default"} autoCapitalize="characters"
              autoCorrect={false} autoComplete="off" accessibilityLabel={idLabel} accessibilityHint={err.id}
              onChangeText={(v) => props.onChange(i, { idNumber: v.replace(/\s+/g, "").toUpperCase() })} />
            <FieldError text={err.id} testID={`pax-${n}-id-error`} />
          </Card>
        );
      })}
    </View>
  );
}
