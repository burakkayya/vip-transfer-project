import { notFound } from "next/navigation";

// K-96: otel alan adında olmayan sayfa (`/otel/yok`'a yeniden yazılır): 404 durumu ve otel paneli düzeni.
export default function PartnerCatchAll(): never {
  notFound();
}
