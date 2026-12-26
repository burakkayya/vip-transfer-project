/** K-103: alışta yolcu fazla çıktı. Şoför yalnızca kişi sayısını bildirir; kimlikleri müşteri kendi formundan girer. */
import { useState } from "react";
import { View } from "react-native";
import { Alert, Button, Card, IconButton, Row, T, s } from "@/components/ui";
import { api } from "@/lib/api";
import { errorTextTr } from "@/lib/i18n";
import { apiPath } from "@/lib/routeParams";
import type { Trip } from "@/lib/types";

const MAX = 60;

export function PassengerCountCard(props: { trip: Trip; onDone: () => void }) {
  const current = props.trip.passenger_count;
  const [open, setOpen] = useState(false);
  const [count, setCount] = useState(current + 1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ tone: "ok" | "warn"; text: string } | null>(null);

  async function send() {
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ fits: boolean }>(apiPath`driver/trips/${props.trip.leg_id}/passenger-count`, { body: { count } });
      setResult(r.fits
        ? { tone: "ok", text: `Kişi sayısı ${count} oldu. Kimlik bilgileri için müşteriye form gitti; siz bilgi almayın.` }
        : { tone: "warn", text: "Bu kadar yolcu araca sığmıyor. Operasyona bildirildi, sizi arayacaklar; yolculuğu başlatmadan bekleyin." });
      setOpen(false);
      if (r.fits) props.onDone();
    } catch (e) {
      setError(errorTextTr(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <T style={{ fontWeight: "700" }}>Yolcu sayısı: {current}</T>
      {result ? <Alert tone={result.tone} text={result.text} /> : null}
      {!open ? (
        <Button title="Daha fazla yolcu geldi" icon="people-outline" variant="secondary" small
          onPress={() => { setCount(current + 1); setResult(null); setOpen(true); }} />
      ) : (
        <>
          <T style={s.hint}>Araca binecek toplam kişi sayısını seçin (sürücü hariç).</T>
          <Row gap={16} style={{ alignItems: "center" }}>
            <IconButton icon="remove" label="Azalt" onPress={() => setCount((n) => Math.max(current + 1, n - 1))} />
            <View accessibilityLiveRegion="polite">
              <T style={{ fontSize: 24, fontWeight: "800", minWidth: 40, textAlign: "center" }}>{count}</T>
            </View>
            <IconButton icon="add" label="Artır" onPress={() => setCount((n) => Math.min(MAX, n + 1))} />
          </Row>
          <Alert text={error} />
          <Button title="Kişi sayısını bildir" busy={busy} onPress={() => void send()} />
          <Button title="Vazgeç" variant="secondary" small onPress={() => setOpen(false)} />
        </>
      )}
    </Card>
  );
}
