// K-102: bildirimi gösteren müşteri uygulaması bunu sunucuya onaylar; onay gelmezse aynı içerik birkaç dakika sonra
// WhatsApp ya da SMS ile gider. FCM iletisi yalnızca veri taşıdığı için Android bu görevi uygulama kapalıyken de çalıştırır.
import Constants from "expo-constants";
import * as Notifications from "expo-notifications";
import * as TaskManager from "expo-task-manager";
import { Platform } from "react-native";
import { api, loadSession } from "./api";
import { VARIANT } from "./config";

export const PUSH_TASK = "getaway-push-ack";
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const supported = Platform.OS === "android" && VARIANT === "customer" && Constants.executionEnvironment !== "storeClient";

/** Gösterilen bildirimleri onaylar. Bildirim izni yoksa hiçbir şey gösterilmemiştir, onaylanmaz. Hata yutulur. */
export async function ackUpdates(ids: string[]): Promise<void> {
  if (VARIANT !== "customer") return;
  const valid = [...new Set(ids)].filter((x) => UUID.test(x)).slice(0, 100);
  if (!valid.length) return;
  try {
    if (!(await Notifications.getPermissionsAsync()).granted) return;
    await api("me/updates/ack", { body: { ids: valid } });
  } catch {
    // Onay ulaşmazsa yedek kanal devreye girer; müşteri haberi iki kez alabilir ama kaçırmaz.
  }
}

/** Görev verisinden olay kimliği: anahtarlar doğrudan ya da `dataString` içinde JSON olarak gelir. */
export function updateIdOf(payload: unknown): string | null {
  const data = (payload as { data?: Record<string, unknown> } | null)?.data;
  if (!data) return null;
  if (typeof data.update_id === "string") return data.update_id;
  for (const key of ["dataString", "body"]) {
    if (typeof data[key] !== "string") continue;
    try {
      const id = (JSON.parse(data[key] as string) as { update_id?: unknown }).update_id;
      if (typeof id === "string") return id;
    } catch {
      // JSON değil: sıradaki alana bakılır.
    }
  }
  return null;
}

if (supported) {
  TaskManager.defineTask(PUSH_TASK, async ({ data, error }) => {
    const id = error ? null : updateIdOf(data);
    // Süreç bildirimle yeniden başlamış olabilir: jeton önce güvenli depodan okunur.
    if (id && (await loadSession())) await ackUpdates([id]);
  });
  void Notifications.registerTaskAsync(PUSH_TASK).catch(() => undefined);
}
