import { notFound } from "next/navigation";

// K-90: sürücü alan adında olmayan sayfa (`/surucu/yok`'a yeniden yazılır): 404 durumu ve sürücü paneli düzeni.
export default function DriverCatchAll(): never {
  notFound();
}
