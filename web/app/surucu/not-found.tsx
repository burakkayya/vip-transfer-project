import Link from "next/link";

export default function DriverNotFound() {
  return (
    <div className="container page">
      <h1 className="dp-title">Sayfa bulunamadı</h1>
      <p className="dp-lead">Aradığınız sayfa sürücü panelinde yok.</p>
      <Link className="btn" href="/">Sürücü paneline dön</Link>
    </div>
  );
}
