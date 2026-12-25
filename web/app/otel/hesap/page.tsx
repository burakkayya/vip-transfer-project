"use client";

import { useState } from "react";
import PartnerFrame from "@/components/partner/PartnerFrame";
import PasswordForm from "@/components/partner/PasswordForm";

export default function Page() {
  const [done, setDone] = useState(false);
  return (
    <PartnerFrame title="Hesap" guestViewSwitch={false}>
      <section className="card stack ot-narrow" aria-labelledby="ot-pw">
        <h2 id="ot-pw">Parola değiştir</h2>
        <p className="muted">Değiştirdiğinizde diğer cihazlardaki oturumlarınız kapanır.</p>
        <PasswordForm onDone={() => setDone(true)} />
        {done && <p className="dp-ok" role="status">Parolanız değiştirildi.</p>}
      </section>
    </PartnerFrame>
  );
}
