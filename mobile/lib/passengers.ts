import { ApiError } from "./api";
import { countries } from "./countries";

/**
 * K-94 U-ETDS yolcu kimliği (rezervasyonda zorunlu). Yolcu sayısı kadar kayıt: ad, soyad, uyruk (ISO-3166 alpha-2),
 * cinsiyet (`E`/`K`), kimlik no. Uyruk `TR` ise 11 haneli TC kimlik no, değilse 5-20 harf ve rakam pasaport no.
 * Backend aynı kuralları denetler (backend/app/services/passengers.py); burada müşteri göndermeden uyarılır.
 * web/lib/passengers.ts ile aynı mantık.
 */

export type Gender = "E" | "K";

export interface PassengerIn {
  first_name: string;
  last_name: string;
  nationality: string;
  gender: Gender;
  id_number: string;
}

export interface PassengerRow {
  firstName: string;
  lastName: string;
  nationality: string;
  gender: Gender | "";
  idNumber: string;
  /** Ad ve soyad elle değiştirildi: ilk satır artık yolcu adından doldurulmaz. */
  nameTouched?: boolean;
  /** Satıra bilgi girildi ya da uyruk seçildi: uyruk artık müşterinin ülkesini izlemez. */
  natTouched?: boolean;
}

export type PassengerField = "first" | "last" | "gender" | "id";
/** Çeviri anahtarları (`passengers.*`). */
export type PassengerErrorKey = "firstRequired" | "lastRequired" | "genderRequired" | "idRequired" | "invalidTc" | "invalidPassport";
/** Satır sırası (0'dan) → alan → hata. */
export type PassengerErrors<V = string> = Record<number, Partial<Record<PassengerField, V>>>;

export const PASSPORT_RE = /^[A-Z0-9]{5,20}$/;
export const NAME_MAX = 60;

/** TC kimlik no: 11 hane, ilk hane 0 değil; 10. hane = ((tekler × 7) − çiftler) mod 10, 11. hane = ilk 10 hane toplamı mod 10. */
export function isValidTc(no: string): boolean {
  if (!/^[1-9]\d{10}$/.test(no)) return false;
  const d = Array.from(no, Number);
  const odd = d[0] + d[2] + d[4] + d[6] + d[8];
  const even = d[1] + d[3] + d[5] + d[7];
  if ((((odd * 7 - even) % 10) + 10) % 10 !== d[9]) return false;
  return d.slice(0, 10).reduce((a, b) => a + b, 0) % 10 === d[10];
}

/** Kimlik no backend'deki gibi boşluksuz ve büyük harfle karşılaştırılır. */
export const normalizeId = (v: string) => v.replace(/\s+/g, "").toUpperCase();

/** "Ayşe Nur Yılmaz" → ["Ayşe Nur", "Yılmaz"]: son sözcük soyad. */
export function splitName(full: string): [string, string] {
  const parts = full.trim().split(/\s+/).filter(Boolean);
  if (parts.length < 2) return [parts[0] ?? "", ""];
  return [parts.slice(0, -1).join(" "), parts[parts.length - 1]];
}

const emptyRow = (nationality: string): PassengerRow => ({ firstName: "", lastName: "", nationality, gender: "", idNumber: "" });

/**
 * Görünen satırlar: yolcu sayısı kadar (eksikler boş eklenir, fazlalar gizlenir ama saklanır), elle seçilmemiş uyruk
 * müşterinin ülkesini izler, ilk satırın ad ve soyadı elle değiştirilene kadar yolcu adından gelir.
 */
export function derivePassengers(rows: PassengerRow[], count: number, country: string, leadName: string): PassengerRow[] {
  return Array.from({ length: Math.max(1, count) }, (_, i) => {
    const r = rows[i] ?? emptyRow(country);
    const row = r.natTouched ? { ...r } : { ...r, nationality: country };
    if (i === 0 && !r.nameTouched) {
      const [firstName, lastName] = splitName(leadName);
      row.firstName = firstName.slice(0, NAME_MAX);
      row.lastName = lastName.slice(0, NAME_MAX);
    }
    return row;
  });
}

/**
 * Bir satırı değiştirir; değişen alan elle girilmiş sayılır. Saklanan dizi görünen satırlarla güncellenir.
 * Satıra herhangi bir bilgi girilince uyruk o anki değerinde dondurulur: müşteri sonradan ülkeyi (para birimini)
 * değiştirse de girilmiş TC numarası olan yolcu sessizce başka uyruğa geçmez.
 */
export function patchPassenger(shown: PassengerRow[], stored: PassengerRow[], index: number, patch: Partial<PassengerRow>): PassengerRow[] {
  const next = [...shown, ...stored.slice(shown.length)];
  const touched: Partial<PassengerRow> = {};
  if ("firstName" in patch || "lastName" in patch) touched.nameTouched = true;
  touched.natTouched = true; // görünen uyruk (next[index].nationality) artık müşterinin ülkesini izlemez
  next[index] = { ...next[index], ...patch, ...touched };
  return next;
}

export function validatePassengers(rows: PassengerRow[]): PassengerErrors<PassengerErrorKey> {
  const errors: PassengerErrors<PassengerErrorKey> = {};
  rows.forEach((r, i) => {
    const e: Partial<Record<PassengerField, PassengerErrorKey>> = {};
    if (!r.firstName.trim()) e.first = "firstRequired";
    if (!r.lastName.trim()) e.last = "lastRequired";
    if (!r.gender) e.gender = "genderRequired";
    const id = normalizeId(r.idNumber);
    if (!id) e.id = "idRequired";
    else if (r.nationality === "TR" ? !isValidTc(id) : !PASSPORT_RE.test(id)) e.id = r.nationality === "TR" ? "invalidTc" : "invalidPassport";
    if (Object.keys(e).length) errors[i] = e;
  });
  return errors;
}

/** İlk hatalı alanın sırası ve adı (odak için). */
export function firstPassengerError(errors: PassengerErrors<unknown>): { index: number; field: PassengerField } | null {
  for (const i of Object.keys(errors).map(Number).sort((a, b) => a - b)) {
    const field = (["first", "last", "gender", "id"] as const).find((f) => errors[i]?.[f]);
    if (field) return { index: i, field };
  }
  return null;
}

export function toPassengersIn(rows: PassengerRow[]): PassengerIn[] {
  return rows.map((r) => ({
    first_name: r.firstName.trim().replace(/\s+/g, " "),
    last_name: r.lastName.trim().replace(/\s+/g, " "),
    nationality: r.nationality,
    gender: r.gender as Gender,
    id_number: normalizeId(r.idNumber),
  }));
}

/**
 * Backend'in yolcu hatası: `invalid_tc_number` / `invalid_passport_number` hangi yolcuda olduğunu (`position`, 1'den)
 * söyler; `passenger_list_mismatch` listenin bütününe aittir.
 */
export function passengerApiError(e: unknown): { index: number; key: PassengerErrorKey } | { index: null } | null {
  if (!(e instanceof ApiError)) return null;
  if (e.code === "passenger_list_mismatch") return { index: null };
  if (e.code !== "invalid_tc_number" && e.code !== "invalid_passport_number") return null;
  const position = (e.details as { position?: unknown } | undefined)?.position;
  const pos = typeof position === "number" ? position : 1;
  return { index: pos - 1, key: e.code === "invalid_tc_number" ? "invalidTc" : "invalidPassport" };
}

/** Uyruk seçicisindeki ülkeler (ISO-3166 alpha-2, ıssız topraklar hariç). Adları uygulama dilinde `Intl.DisplayNames`'ten. */
export const NATIONALITY_CODES = (
  "AD AE AF AG AI AL AM AO AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BW BY BZ CA CC CD CF " +
  "CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF " +
  "GG GH GI GL GM GN GP GQ GR GT GU GW GY HK HN HR HT HU ID IE IL IM IN IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR " +
  "KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC " +
  "NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI " +
  "SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG US UY UZ VA VC VE VG VI VN " +
  "VU WF WS YE YT ZA ZM ZW"
).split(" ");

/**
 * Uyruk seçenekleri, verilen dilde ada göre sıralı. Hermes'te `Intl.DisplayNames` her sürümde yoktur: o zaman ad
 * telefon ülke listesindeki yerel addan, o da yoksa koddan gelir (seçim ve gönderim yine ISO koduyla).
 */
export function nationalityOptions(locale: string): { code: string; name: string }[] {
  let names: { of(code: string): string | undefined } | null = null;
  try {
    names = typeof Intl.DisplayNames === "function" ? new Intl.DisplayNames([locale], { type: "region" }) : null;
  } catch {
    names = null;
  }
  const local = Object.fromEntries(countries.map((c) => [c.code, c.name]));
  const opts = NATIONALITY_CODES.map((code) => ({ code, name: names?.of(code) ?? local[code] ?? code }));
  try {
    const collator = new Intl.Collator(locale);
    return opts.sort((a, b) => collator.compare(a.name, b.name));
  } catch {
    return opts.sort((a, b) => a.name.localeCompare(b.name));
  }
}
