import * as Notifications from "expo-notifications";
import { clearAuthImageCache } from "@/components/AuthImage";
import { clearOffline } from "./offlineTrips";
import { clearPendingArrival } from "./pendingArrival";

/**
 * SEC-MOB-3/5: çıkışta ve oturum süresi dolunca cihazda kalan hesap verisini temizler: yetkili görüntü önbelleği,
 * bildirim çekmecesi ve zamanlanmış yerel bildirimler. Hatalar yutulur (çıkış her durumda tamamlanır).
 * Not (SEC-MOB-4): belge seçicinin önbellek kopyalarını silmek expo-file-system gerektirir; açık konu.
 */
export async function clearLocalAccountData(): Promise<void> {
  clearAuthImageCache();
  // K-102: çevrimdışı yolculuk kopyaları ve gönderilmeyi bekleyen "Vardım".
  await clearOffline().catch(() => undefined);
  await clearPendingArrival().catch(() => undefined);
  await Notifications.dismissAllNotificationsAsync().catch(() => undefined);
  await Notifications.cancelAllScheduledNotificationsAsync().catch(() => undefined);
}
