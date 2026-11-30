import * as Notifications from "expo-notifications";
import { clearAuthImageCache } from "@/components/AuthImage";

/**
 * SEC-MOB-3/5: çıkışta ve oturum süresi dolunca cihazda kalan hesap verisini temizler: yetkili görüntü önbelleği,
 * bildirim çekmecesi ve zamanlanmış yerel bildirimler. Hatalar yutulur (çıkış her durumda tamamlanır).
 * Not (SEC-MOB-4): belge seçicinin önbellek kopyalarını silmek expo-file-system gerektirir; açık konu.
 */
export async function clearLocalAccountData(): Promise<void> {
  clearAuthImageCache();
  await Notifications.dismissAllNotificationsAsync().catch(() => undefined);
  await Notifications.cancelAllScheduledNotificationsAsync().catch(() => undefined);
}
