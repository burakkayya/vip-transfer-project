/**
 * Yenileme jetonu tek kullanımlıktır. Erişim çerezi dolmuş bir sayfa aynı anda birçok istek atar (araç başına bir
 * teklif); her biri ayrı yenileme yaparsa yalnızca ilki başarılı olur, diğerleri oturumsuz kalır ve +90 müşteri bazı
 * araçlarda euro görür (K-105). Bu yüzden aynı jetonla yenileme bir kez yapılır, başarılı sonuç kısa süre paylaşılır.
 */
export const SHARE_MS = 10_000;

const inFlight = new Map<string, Promise<unknown>>();

export function shareRefresh<T>(refreshToken: string, run: () => Promise<T | null>, shareMs = SHARE_MS): Promise<T | null> {
  const existing = inFlight.get(refreshToken) as Promise<T | null> | undefined;
  if (existing) return existing;
  const p = run();
  inFlight.set(refreshToken, p);
  const drop = () => {
    if (inFlight.get(refreshToken) === p) inFlight.delete(refreshToken);
  };
  // Başarısız sonuç saklanmaz: geçici hata sonraki isteği etkilemez.
  p.then((r) => (r ? void setTimeout(drop, shareMs) : drop()), drop);
  return p;
}
