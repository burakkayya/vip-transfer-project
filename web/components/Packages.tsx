"use client";

import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { ApiError } from "@/lib/api";
import { money } from "@/lib/format";
import { useApiError } from "@/lib/hooks";
import type { PackageOption, PlanCode } from "@/lib/types";
import Icon from "./Icon";

/** Seçili paket; daha önce seçilen artık sunulmuyorsa ilk (en uygun fiyatlı) paket. */
export function pickPackage(options: PackageOption[], plan: PlanCode | null): PackageOption | null {
  return options.find((p) => p.code === plan) ?? options[0] ?? null;
}

/** K-104: Standart ve Plus. Paketler kapalıyken tek seçenek gelir ve bu alan çizilmez. */
export function PackageChoice(props: {
  options: PackageOption[];
  selected: PlanCode;
  daily?: boolean;
  onSelect: (code: PlanCode) => void;
}) {
  const t = useTranslations("book");
  const locale = useLocale();
  if (props.options.length < 2) return null;
  return (
    <fieldset className="plans">
      <legend>{t("planTitle")}</legend>
      {props.options.map((p) => {
        const standard = p.code === "standard";
        const card = money(p.card_amount, p.currency, locale);
        const cash = money(p.cash_amount, p.currency, locale);
        const lines = standard
          ? [t(props.daily ? "planStandardPayDaily" : "planStandardPay", { card, cash }), t("planStandardCancel"), t("planStandardWait")]
          : [t("planPlusPay"), t("planPlusCancel"), t("planPlusWait")];
        return (
          <div className="option-card" key={p.code}>
            <input id={`plan-${p.code}`} type="radio" name="plan" value={p.code} checked={props.selected === p.code}
              aria-describedby={`plan-${p.code}-terms`} onChange={() => props.onSelect(p.code)} />
            <label htmlFor={`plan-${p.code}`}>
              <span className="plan-head">
                <strong>{t(standard ? "planStandard" : "planPlus")}</strong>
                <span className="price">{money(p.total, p.currency, locale)}</span>
              </span>
              <span className="plan-terms" id={`plan-${p.code}-terms`}>
                {lines.map((line) => (
                  <span key={line}><Icon name="check" size={16} /> <span>{line}</span></span>
                ))}
              </span>
            </label>
          </div>
        );
      })}
    </fieldset>
  );
}

/** K-98: kupon kodu. `onApply` teklifi kodla yeniler; hata alanın altında gösterilir. */
export function CouponField(props: { id: string; applied: string | null; onApply: (code: string | null) => Promise<void> }) {
  const t = useTranslations("book");
  const errorText = useApiError();
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function apply(code: string | null) {
    if (busy) return;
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
      <p className="coupon-applied" role="status">
        <Icon name="check" size={16} /> <span>{t("couponApplied", { code: props.applied })}</span>
        <button className="btn link" type="button" disabled={busy} onClick={() => void apply(null)}>{t("couponRemove")}</button>
      </p>
    );
  }
  return (
    <form className="field" noValidate onSubmit={(e) => {
      e.preventDefault();
      if (value.trim()) void apply(value.trim().toUpperCase());
    }}>
      <label htmlFor={props.id}>{t("coupon")}</label>
      <div className="coupon-row">
        <input id={props.id} maxLength={20} autoCapitalize="characters" autoComplete="off" spellCheck={false} value={value}
          aria-invalid={error ? true : undefined} aria-describedby={error ? `${props.id}-error` : undefined}
          onChange={(e) => {
            setValue(e.target.value.toUpperCase());
            setError(null);
          }} />
        <button className="btn secondary" type="submit" disabled={busy || value.trim().length < 4}>{t("couponApply")}</button>
      </div>
      {error && <span className="field-error" id={`${props.id}-error`} role="alert">{error}</span>}
    </form>
  );
}

/** Seçili paketin toplamı; Standart'ta kartla ve şoföre nakit ödenecek tutarlar ayrı yazılır. */
export function PackageTotal(props: { option: PackageOption }) {
  const t = useTranslations("book");
  const locale = useLocale();
  const p = props.option;
  const fmt = (v: string) => money(v, p.currency, locale);
  const extras = [
    [t("planFee"), p.plan_fee, ""],
    [t("couponDiscount"), p.discount, "-"],
  ].filter(([, v]) => Number(v) > 0);
  return (
    <div className="package-total">
      {extras.map(([label, v, sign]) => (
        <div className="row spread" key={label}><span>{label}</span><span className="amount" dir="ltr">{sign}{fmt(v)}</span></div>
      ))}
      <div className="row spread total-row"><span>{t("total")}</span><span className="price">{fmt(p.total)}</span></div>
      {Number(p.cash_amount) > 0 && (
        <>
          <div className="row spread"><span>{t("payCardNow")}</span><span className="amount">{fmt(p.card_amount)}</span></div>
          <div className="row spread"><span>{t("payCashLater")}</span><span className="amount">{fmt(p.cash_amount)}</span></div>
        </>
      )}
    </div>
  );
}

/** Kupon artık geçerli değilse (kullanıldı, süresi doldu) rezervasyon hatası kupon alanına aittir. */
export const isCouponError = (e: unknown) => e instanceof ApiError && Boolean(e.code?.startsWith("coupon_"));
