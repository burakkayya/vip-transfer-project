"use client";

import { useMemo } from "react";
import { Field } from "@/components/ui";
import {
  NAME_MAX, nationalityOptions, type PassengerErrorKey, type PassengerErrors, type PassengerField, type PassengerRow,
} from "@/lib/passengers";

/** K-94 yolcu kimliği hata metinleri. */
export const PAX_ERROR: Record<PassengerErrorKey, string> = {
  firstRequired: "Adı yazın.",
  lastRequired: "Soyadı yazın.",
  genderRequired: "Cinsiyeti seçin.",
  idRequired: "Kimlik numarasını yazın.",
  invalidTc: "T.C. kimlik numarası geçersiz (11 hane, algoritmaya uymuyor).",
  invalidPassport: "Pasaport numarası 5-20 harf ve rakamdan oluşmalı.",
};
export const paxId = (i: number, f: PassengerField | "nat") => `pax-${i + 1}-${f}`;

/** Yolcu başına ad, soyad, uyruk, cinsiyet ve kimlik no (manuel rezervasyon ve kimlik düzeltme). */
export default function PassengerFields({ rows, errors, onChange, idHint }: {
  rows: PassengerRow[];
  errors: PassengerErrors;
  onChange: (index: number, patch: Partial<PassengerRow>) => void;
  idHint?: (index: number) => string | undefined;
}) {
  const nationalities = useMemo(() => nationalityOptions("tr"), []);
  return rows.map((r, i) => {
    const err = errors[i] ?? {};
    const tr = r.nationality === "TR";
    const a11y = (f: PassengerField) => ({
      id: paxId(i, f),
      "aria-invalid": err[f] ? true : undefined,
      "aria-describedby": err[f] ? `${paxId(i, f)}-error` : undefined,
    });
    return (
      <fieldset className="place" key={i}>
        <legend>{i + 1}. yolcu</legend>
        <div className="row end">
          <Field label="Ad" error={err.first} errorId={`${paxId(i, "first")}-error`}>
            <input {...a11y("first")} value={r.firstName} maxLength={NAME_MAX} onChange={(e) => onChange(i, { firstName: e.target.value })} />
          </Field>
          <Field label="Soyad" error={err.last} errorId={`${paxId(i, "last")}-error`}>
            <input {...a11y("last")} value={r.lastName} maxLength={NAME_MAX} onChange={(e) => onChange(i, { lastName: e.target.value })} />
          </Field>
          <Field label="Uyruk">
            <select id={paxId(i, "nat")} value={r.nationality} onChange={(e) => onChange(i, { nationality: e.target.value })}>
              {nationalities.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
            </select>
          </Field>
          <Field label="Cinsiyet" error={err.gender} errorId={`${paxId(i, "gender")}-error`}>
            <select {...a11y("gender")} value={r.gender} onChange={(e) => onChange(i, { gender: e.target.value as PassengerRow["gender"] })}>
              <option value="">Seçin</option>
              <option value="E">Erkek</option>
              <option value="K">Kadın</option>
            </select>
          </Field>
          <Field label={tr ? "T.C. kimlik no" : "Pasaport no"} hint={err.id ? undefined : idHint?.(i)} error={err.id} errorId={`${paxId(i, "id")}-error`}>
            <input {...a11y("id")} className="mono" value={r.idNumber} maxLength={tr ? 11 : 20} inputMode={tr ? "numeric" : "text"}
              autoComplete="off" spellCheck={false}
              onChange={(e) => onChange(i, { idNumber: e.target.value.replace(/\s+/g, "").toUpperCase() })} />
          </Field>
        </div>
      </fieldset>
    );
  });
}
