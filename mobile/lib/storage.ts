// Jeton deposu: iOS Keychain / Android Keystore. Web önizlemesi için storage.web.ts kullanılır.
import * as SecureStore from "expo-secure-store";

// MOB-11: iOS'ta jetonlar yedekle başka cihaza taşınmaz (THIS_DEVICE_ONLY) ve ilk kilit açılışından sonra
// okunabilir (kilitli telefonda arka plan konum görevi Keychain'i okuyabilsin). Android'de SecureStore yedekten
// çıkarılır ve allowBackup kapalıdır (app.config.ts).
const OPTS: SecureStore.SecureStoreOptions = { keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY };

export const storage = {
  get: (key: string) => SecureStore.getItemAsync(key, OPTS),
  set: (key: string, value: string) => SecureStore.setItemAsync(key, value, OPTS),
  remove: (key: string) => SecureStore.deleteItemAsync(key, OPTS),
};
