import { useState } from "react";
import PassengerIdentityFields, { usePassengerIdentities } from "@/components/PassengerIdentityFields";
import { Alert, Button, Card, H2, P } from "@/components/ui";
import { api } from "@/lib/api";
import { defaultCountry } from "@/lib/countries";
import { LOCALE, errorText, t } from "@/lib/i18n";
import { apiPath } from "@/lib/routeParams";
import type { Booking } from "@/lib/types";

/** K-103: kişi sayısı sonradan arttı; eksik yolcuların kimliklerini yalnızca müşteri girer. */
export default function ExtraPassengers(props: { booking: Booking; onDone: (b: Booking, notice: string) => void }) {
  const missing = props.booking.missing_passengers ?? 0;
  const ids = usePassengerIdentities(missing, defaultCountry[LOCALE] ?? "TR", "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save() {
    setError(null);
    if (!ids.validate()) return;
    setBusy(true);
    try {
      const b = await api<Booking>(apiPath`me/bookings/${props.booking.booking_code}/passengers`, {
        body: { passengers: ids.body() },
      });
      props.onDone(b, t("extraPassengers.saved"));
    } catch (e) {
      if (!ids.applyApiError(e)) setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Card>
        <H2>{t("extraPassengers.title")}</H2>
        <P>{t("extraPassengers.text", { count: props.booking.passenger_count, missing })}</P>
      </Card>
      <PassengerIdentityFields rows={ids.rows} errors={ids.errors} listError={ids.listError} onChange={ids.onChange} />
      <Alert text={error} />
      <Button title={t("extraPassengers.save")} busy={busy} onPress={() => void save()} />
    </>
  );
}
