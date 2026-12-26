/**
 * K-101: "Sorun yaşıyorum" ve "İşi bırak". Sorun bildirimi personele anında ulaşır, konum varsa eklenir.
 * İş bırakma: alışa süre varsa iş hemen havuza döner, azsa operasyona istek gider.
 */
import { useState } from "react";
import { Alert as NativeAlert, View } from "react-native";
import Ionicons from "@/components/Icon";
import { Alert, Button, Card, Input, Row, T, colors, s } from "@/components/ui";
import type { LatLng } from "@/components/mapTypes";
import { api } from "@/lib/api";
import { errorTextTr } from "@/lib/i18n";
import type { Trip } from "@/lib/types";

const PROBLEMS: [string, string, "construct-outline" | "warning-outline" | "time-outline" | "help-circle-outline"][] = [
  ["breakdown", "Araç arızalandı", "construct-outline"],
  ["accident", "Kaza oldu", "warning-outline"],
  ["delay", "Gecikeceğim", "time-outline"],
  ["other", "Başka bir sorun", "help-circle-outline"],
];
const REASONS: [string, string][] = [
  ["vehicle", "Araç sorunu"],
  ["health", "Sağlık"],
  ["schedule", "Program çakışması"],
  ["other", "Diğer"],
];

export function TripIssueCard(props: { trip: Trip; position: LatLng | null; onReleased: () => void }) {
  const { trip, position } = props;
  const [mode, setMode] = useState<"closed" | "problem" | "release">("closed");
  const [choice, setChoice] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const canRelease = trip.status === "atandi" && !trip.is_relay;
  const [requested, setRequested] = useState(Boolean(trip.release_requested));

  function open(next: "problem" | "release") {
    setMode(next);
    setChoice(null);
    setNote("");
    setError(null);
    setDone(null);
  }

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (e) {
      setError(errorTextTr(e));
    } finally {
      setBusy(false);
    }
  }

  const sendProblem = () => run(async () => {
    await api(`driver/trips/${trip.leg_id}/issues`, {
      body: { kind: choice, note: note.trim() || null, lat: position?.latitude ?? null, lng: position?.longitude ?? null },
    });
    setMode("closed");
    setDone("Operasyona iletildi. Güvenli bir yerde bekleyin, sizinle görüşecekler.");
  });

  const sendRelease = () => run(async () => {
    const r = await api<{ released: boolean }>(`driver/trips/${trip.leg_id}/release`, {
      body: { reason: choice, note: note.trim() || null },
    });
    setMode("closed");
    if (r.released) {
      props.onReleased();
      return;
    }
    setRequested(true);
    setDone("Alışa az kaldığı için isteğiniz operasyona gitti. Yanıt gelene kadar iş sizde kalır.");
  });

  function confirmRelease() {
    NativeAlert.alert("İşi bırak", "İş başka bir şoföre verilir ve size bir daha önerilmez.", [
      { text: "Vazgeç", style: "cancel" },
      { text: "İşi bırak", style: "destructive", onPress: () => void sendRelease() },
    ]);
  }

  if (mode === "closed") {
    return (
      <Card delay={90}>
        <T style={{ fontWeight: "700" }}>Bir sorun mu var?</T>
        {done ? <Alert tone="ok" text={done} /> : <T style={s.hint}>Arıza, kaza veya gecikmede operasyona tek dokunuşla haber verin.</T>}
        <Button title="Sorun yaşıyorum" icon="alert-circle-outline" variant="secondary" onPress={() => open("problem")} />
        {requested && !done ? <T style={s.hint}>İşi bırakma isteğiniz operasyonda, yanıt bekleniyor.</T> : null}
        {canRelease && !requested ? <Button title="İşi bırak" variant="secondary" small onPress={() => open("release")} /> : null}
      </Card>
    );
  }

  const problem = mode === "problem";
  const options = problem ? PROBLEMS : REASONS;
  return (
    <Card>
      <T style={{ fontWeight: "700", fontSize: 17 }}>{problem ? "Ne oldu?" : "İşi neden bırakıyorsunuz?"}</T>
      <View style={{ gap: 8 }}>
        {options.map(([value, label, icon]) => (
          <Button key={value} title={label} icon={icon} small variant={choice === value ? "primary" : "secondary"}
            selected={choice === value} onPress={() => setChoice(value)} />
        ))}
      </View>
      <Input label="Açıklama (isteğe bağlı)" value={note} onChangeText={setNote} maxLength={500} multiline />
      {problem ? (
        <Row gap={6} style={{ flexWrap: "nowrap" }}>
          <Ionicons name={position ? "location" : "location-outline"} size={16} color={colors.muted} />
          <T style={[s.hint, { flex: 1 }]}>
            {position ? "Konumunuz bildirime eklenir." : "Konumunuz alınamadı; açıklamaya nerede olduğunuzu yazın."}
          </T>
        </Row>
      ) : null}
      <Alert text={error} />
      <Button title={problem ? "Operasyona bildir" : "İşi bırak"} busy={busy} disabled={!choice}
        onPress={problem ? () => void sendProblem() : confirmRelease} />
      <Button title="Vazgeç" variant="secondary" small onPress={() => setMode("closed")} />
    </Card>
  );
}
