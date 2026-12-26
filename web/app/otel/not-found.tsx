import Link from "next/link";

export default function PartnerNotFound() {
  return (
    <div className="container page">
      <h1 className="dp-title">Sayfa bulunamadı</h1>
      <p className="dp-lead">Aradığınız sayfa otel panelinde yok.</p>
      <Link className="btn" href="/">Otel paneline dön</Link>
    </div>
  );
}
