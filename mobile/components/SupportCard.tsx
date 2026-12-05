import { useEffect, useState } from "react";
import { Linking, View } from "react-native";
import { Button, Card, H2, P, T, s } from "@/components/ui";
import { api } from "@/lib/api";
import { t } from "@/lib/i18n";

/** K-92 destek hattı: admin Ayarlar'dan girilir; boş kanal gösterilmez, `hours` boşsa 7/24. */
export type Support = { phone: string | null; whatsapp: string | null; whatsapp_url: string | null; hours: string | null };

const cache: Partial<Record<string, Support>> = {};

/**
 * `path`: müşteri "support", sürücü "driver/support". Son bilinen değer hemen gösterilir, her ekran açılışında
 * sunucudan tazelenir (admin numarayı değiştirirse uygulama yeniden başlatılmadan güncellenir).
 */
export function useSupport(path: "support" | "driver/support" = "support"): Support | null {
  const [support, setSupport] = useState<Support | null>(cache[path] ?? null);
  useEffect(() => {
    let cancelled = false;
    api<Support>(path).then(
      (v) => {
        cache[path] = v;
        if (!cancelled) setSupport(v);
      },
      () => undefined, // ulaşılamazsa son bilinen değer kalır; hiç yoksa bölüm gizlidir
    );
    return () => {
      cancelled = true;
    };
  }, [path]);
  return support;
}

export function displayPhone(e164: string): string {
  const m = /^\+90(\d{3})(\d{3})(\d{2})(\d{2})$/.exec(e164);
  return m ? `+90 ${m[1]} ${m[2]} ${m[3]} ${m[4]}` : e164;
}

/** Müşteri destek kartı (rezervasyon ekranı). */
export default function SupportCard(props: { delay?: number }) {
  const support = useSupport();
  if (!support || !(support.whatsapp_url || support.phone)) return null;
  return (
    <Card delay={props.delay}>
      <View style={{ gap: 4 }}>
        <H2>{t("support.title")}</H2>
        <P muted>{t("support.intro")}</P>
        <T style={s.hint}>{support.hours ? t("support.hours", { hours: support.hours }) : t("support.hours24")}</T>
      </View>
      {support.whatsapp_url ? (
        <Button title={t("support.whatsapp")} icon="logo-whatsapp" onPress={() => void Linking.openURL(support.whatsapp_url!)} />
      ) : null}
      {support.phone ? (
        <Button title={`${t("support.call")} · ${displayPhone(support.phone)}`} icon="call-outline" variant="secondary"
          onPress={() => void Linking.openURL(`tel:${support.phone}`)} />
      ) : null}
    </Card>
  );
}

/** K-92: sürücüler için operasyon hattı (sürücü uygulaması). Admin numara girmediyse çizilmez. */
export function OpsSupportCard(props: { delay?: number; text?: string }) {
  const ops = useSupport("driver/support");
  if (!ops || !(ops.whatsapp_url || ops.phone)) return null;
  return (
    <Card delay={props.delay}>
      <H2>Operasyon hattı</H2>
      <T style={s.hint}>{props.text ?? "Yolculukta sorun, kaza, yolcuya ulaşamama ya da hesabınızla ilgili her konuda bize ulaşın."}</T>
      {ops.whatsapp_url ? (
        <Button title="WhatsApp'tan yazın" icon="logo-whatsapp" variant="secondary" onPress={() => void Linking.openURL(ops.whatsapp_url!)} />
      ) : null}
      {ops.phone ? (
        <Button title={`Arayın · ${displayPhone(ops.phone)}`} icon="call-outline" variant="secondary"
          onPress={() => void Linking.openURL(`tel:${ops.phone}`)} />
      ) : null}
    </Card>
  );
}
