import { eur } from "@/lib/partner";

/** Otelin ödeyeceği, misafir fiyatı ve kazanç. Müşteri Görünümünde yalnızca misafir fiyatı. */
export default function Prices(props: { cost: string; sale: string; earning: string; currency: string; guestView: boolean }) {
  const { cost, sale, earning, currency, guestView } = props;
  return (
    <span className="ot-prices">
      <span className="ot-sale"><span className="hint">{guestView ? "Transfer ücreti" : "Misafir fiyatı"}</span> <strong className="tabular">{eur(sale, currency)}</strong></span>
      {!guestView && (
        <span className="ot-cost tabular">Bize ödeyeceğiniz {eur(cost, currency)}, kazancınız {eur(earning, currency)}</span>
      )}
    </span>
  );
}
