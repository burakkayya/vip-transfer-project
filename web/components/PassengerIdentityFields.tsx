"use client";

import { useLocale, useTranslations } from "next-intl";
import { useMemo, useState } from "react";
import {
  NAME_MAX, derivePassengers, firstPassengerError, nationalityOptions, passengerApiError, patchPassenger, toPassengersIn,
  validatePassengers, type PassengerErrors, type PassengerField, type PassengerRow,
} from "@/lib/passengers";
import Icon from "./Icon";

/** Satırdaki alanın kimliği: `${prefix}-${sıra}-${alan}` (sıra 1'den). Hata metni `${id}-error`. */
export const passengerFieldId = (prefix: string, index: number, field: PassengerField | "nat") => `${prefix}-${index + 1}-${field}`;

const PATCH_FIELD: Partial<Record<keyof PassengerRow, PassengerField>> = {
  firstName: "first", lastName: "last", gender: "gender", idNumber: "id", nationality: "id",
};

/**
 * Sihirbazdaki yolcu kimlik durumu: görünen satırlar (yolcu sayısı, müşterinin ülkesi ve yolcu adından türetilir),
 * çevrilmiş alan hataları, istemci denetimi ve backend hatasının ilgili satıra bağlanması.
 */
export function usePassengerIdentities(prefix: string, count: number, country: string, leadName: string) {
  const t = useTranslations("passengers");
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

  /** İstemci denetimi: hataları gösterir, ilk hatalı alanın kimliğini (yoksa null) döndürür. */
  function validate(): string | null {
    const found = validatePassengers(rows);
    const shown: PassengerErrors = {};
    for (const [i, e] of Object.entries(found)) {
      shown[Number(i)] = Object.fromEntries(Object.entries(e).map(([f, key]) => [f, t(key)]));
    }
    setErrors(shown);
    setListError(null);
    const first = firstPassengerError(found);
    return first ? passengerFieldId(prefix, first.index, first.field) : null;
  }

  /** Backend yolcu hatasını ilgili satıra bağlar; bu bir yolcu hatasıysa odaklanacak alanın kimliğini döndürür. */
  function applyApiError(e: unknown): string | null {
    const pe = passengerApiError(e);
    if (!pe) return null;
    if (pe.index === null) {
      setListError(t("listMismatch"));
      return passengerFieldId(prefix, 0, "first");
    }
    const index = Math.min(Math.max(pe.index, 0), rows.length - 1);
    setErrors({ [index]: { id: t(pe.key) } });
    return passengerFieldId(prefix, index, "id");
  }

  return { rows, errors, listError, onChange, validate, applyApiError, body: () => toPassengersIn(rows) };
}

/**
 * K-94 U-ETDS yolcu kimlik formu: yolcu sayısı kadar satır (ad, soyad, uyruk, cinsiyet, kimlik no) ve yasal not.
 * Durum çağıranda tutulur (lib/passengers.ts: derivePassengers, patchPassenger, validatePassengers).
 */
export default function PassengerIdentityFields(props: {
  prefix: string;
  rows: PassengerRow[];
  errors: PassengerErrors;
  /** Listenin bütününe ait hata (ör. `passenger_list_mismatch`). */
  listError?: string | null;
  onChange: (index: number, patch: Partial<PassengerRow>) => void;
}) {
  const t = useTranslations("passengers");
  const locale = useLocale();
  const options = useMemo(() => nationalityOptions(locale), [locale]);
  const noteId = `${props.prefix}-legal`;
  const listErrorId = `${props.prefix}-list-error`;

  return (
    <fieldset className="passengers" aria-describedby={props.listError ? `${listErrorId} ${noteId}` : noteId}>
      <legend>{t("title")}</legend>
      <p className="passengers-note hint" id={noteId}>
        <Icon name="shield" size={16} />
        <span>{t("legalNote")}</span>
      </p>
      {props.listError && <p className="field-error" id={listErrorId} role="alert">{props.listError}</p>}
      {props.rows.map((row, i) => {
        const err = props.errors[i] ?? {};
        const id = (f: PassengerField | "nat") => passengerFieldId(props.prefix, i, f);
        const a11y = (f: PassengerField, hint?: string) => {
          const ids = [err[f] ? `${id(f)}-error` : null, hint].filter(Boolean).join(" ");
          return { "aria-invalid": err[f] ? true : undefined, "aria-describedby": ids || undefined } as const;
        };
        const error = (f: PassengerField) => err[f] && <span className="field-error" id={`${id(f)}-error`}>{err[f]}</span>;
        const tr = row.nationality === "TR";
        return (
          <fieldset className="passenger-row" key={i}>
            <legend>{t("passenger", { n: i + 1 })}</legend>
            <div className="grid grid-2">
              <div className="field">
                <label htmlFor={id("first")}>{t("firstName")}</label>
                <input id={id("first")} maxLength={NAME_MAX} autoComplete={i === 0 ? "given-name" : "off"} required
                  value={row.firstName} {...a11y("first")}
                  onChange={(e) => props.onChange(i, { firstName: e.target.value })} />
                {error("first")}
              </div>
              <div className="field">
                <label htmlFor={id("last")}>{t("lastName")}</label>
                <input id={id("last")} maxLength={NAME_MAX} autoComplete={i === 0 ? "family-name" : "off"} required
                  value={row.lastName} {...a11y("last")}
                  onChange={(e) => props.onChange(i, { lastName: e.target.value })} />
                {error("last")}
              </div>
              <div className="field">
                <label htmlFor={id("nat")}>{t("nationality")}</label>
                <select id={id("nat")} value={row.nationality} onChange={(e) => props.onChange(i, { nationality: e.target.value })}>
                  {options.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
                </select>
              </div>
              <div className="field">
                <label htmlFor={id("gender")}>{t("gender")}</label>
                <select id={id("gender")} required value={row.gender} {...a11y("gender")}
                  onChange={(e) => props.onChange(i, { gender: e.target.value as PassengerRow["gender"] })}>
                  <option value="">{t("genderChoose")}</option>
                  <option value="E">{t("male")}</option>
                  <option value="K">{t("female")}</option>
                </select>
                {error("gender")}
              </div>
              <div className="field">
                <label htmlFor={id("id")}>{tr ? t("tcNo") : t("passportNo")}</label>
                <input id={id("id")} required autoComplete="off" spellCheck={false} dir="ltr"
                  inputMode={tr ? "numeric" : "text"} maxLength={tr ? 11 : 20} autoCapitalize="characters"
                  value={row.idNumber} {...a11y("id", `${id("id")}-hint`)}
                  onChange={(e) => props.onChange(i, { idNumber: e.target.value.replace(/\s+/g, "").toUpperCase() })} />
                {error("id")}
                <span className="hint" id={`${id("id")}-hint`}>{tr ? t("tcHint") : t("passportHint")}</span>
              </div>
            </div>
          </fieldset>
        );
      })}
    </fieldset>
  );
}
