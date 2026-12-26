"use client";

import { NextIntlClientProvider, type AbstractIntlMessages } from "next-intl";
// Yan etki: ortak bileşenlerin istekleri otel vekiline gider (lib/partner.ts).
import "@/lib/partner";

/** K-96: otel paneli yalnızca Türkçedir; müşteri sitesinden alınan bileşenler Türkçe metinle çizilir. */
export default function PartnerRoot(props: { messages: AbstractIntlMessages; children: React.ReactNode }) {
  return (
    <NextIntlClientProvider locale="tr" timeZone="Europe/Istanbul" messages={props.messages}>
      {props.children}
    </NextIntlClientProvider>
  );
}
