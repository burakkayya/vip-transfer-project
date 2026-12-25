/** K-99 boş dönüş: şoför dönüşünün yarım hakedişle doldurulmasına önceden onay verir; uyan iş otomatik atanır. */
import { useEffect, useState } from "react";
import { router } from "expo-router";
import { Alert, Button, Card, Loading, Picker, T, s } from "@/components/ui";
import { api } from "@/lib/api";
import { errorTextTr } from "@/lib/i18n";
import { apiPath } from "@/lib/routeParams";
import type { EmptyLeg, Region } from "@/lib/types";

export function EmptyLegCard(props: { legId: string }) {
  const [state, setState] = useState<EmptyLeg | null>(null);
  const [regions, setRegions] = useState<Region[] | null>(null);
  const [home, setHome] = useState<number | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const path = apiPath`driver/trips/${props.legId}/empty-leg`;

  useEffect(() => {
    let live = true;
    api<EmptyLeg>(path).then((r) => {
      if (!live) return;
      setState(r);
      setHome(r.home_region_id);
    }).catch(() => undefined);
    return () => {
      live = false;
    };
  }, [path]);

  async function run(work: () => Promise<EmptyLeg>) {
    setBusy(true);
    setError(null);
    try {
      setState(await work());
      setOpen(false);
    } catch (e) {
      setError(errorTextTr(e));
    } finally {
      setBusy(false);
    }
  }

  function start() {
    setOpen(true);
    if (!regions) api<Region[]>("regions").then(setRegions).catch((e) => setError(errorTextTr(e)));
  }

  if (!state || (!state.available && !state.matched_leg_id && !state.opted_in)) return null;
  if (state.matched_leg_id) {
    return (
      <Card>
        <T style={{ fontWeight: "700" }}>Dönüş işiniz hazır</T>
        <T style={s.hint}>Bu işin dönüşüne uyan iş, hakedişin %{state.share_percent}&apos;i ile size atandı.</T>
        <Button title="Dönüş işini aç" icon="arrow-forward" variant="secondary" onPress={() => router.push(`/trip/${state.matched_leg_id}`)} />
      </Card>
    );
  }
  return (
    <Card>
      <T style={{ fontWeight: "700" }}>{state.opted_in ? "Dönüşünüz için iş aranıyor" : "Dönüşünüzü dolduralım mı?"}</T>
      <T style={s.hint}>
        {state.opted_in
          ? `${state.home_region} yönüne uyan iş çıkarsa hakedişin %${state.share_percent}'i ile size atanır.`
          : `Bıraktığınız yere yakın, dönüş yolunuza uyan bir iş çıkarsa size otomatik atanır. Hakedişin %${state.share_percent}'ini alırsınız.`}
      </T>
      {open ? (
        <>
          {regions ? (
            <Picker label="Nereye döneceksiniz?" placeholder="İlçe seçin" value={home} onChange={setHome} icon="home-outline"
              options={regions.map((r) => ({ value: r.id, label: r.name }))} />
          ) : <Loading />}
          <Button title="Onaylıyorum" busy={busy} disabled={home === null || !regions}
            onPress={() => void run(() => api<EmptyLeg>(path, { body: { home_region_id: home } }))} />
          <Button title="Vazgeç" variant="secondary" small onPress={() => setOpen(false)} />
        </>
      ) : state.opted_in ? (
        <Button title="Onayı geri al" variant="secondary" small busy={busy}
          onPress={() => void run(() => api<EmptyLeg>(path, { method: "DELETE" }))} />
      ) : (
        <Button title="Evet, dönüşümü doldur" icon="swap-horizontal" variant="secondary" onPress={start} />
      )}
      <Alert text={error} />
    </Card>
  );
}
