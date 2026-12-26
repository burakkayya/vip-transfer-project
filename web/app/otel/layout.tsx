import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import Link from "next/link";
import ErrorReporter from "@/components/ErrorReporter";
import Logo from "@/components/Logo";
import PartnerRoot from "@/components/partner/PartnerRoot";
import { company } from "@/lib/site";
import messages from "@/messages/tr.json";
import "../tokens.css";
import "../globals.css";
import "../home.css";
import "../surucu/driver.css";
import "./partner.css";

// K-96 otel/villa paneli: sürücü paneliyle aynı görünüm (dp-*), kendi alan adında ayrı kök düzen; yalnızca Türkçe.
const sans = Inter({ subsets: ["latin", "latin-ext"], variable: "--font-sans", display: "swap" });

// CSP nonce'ı istek başına üretilir (middleware); sayfalar her istekte çizilir.
export const dynamic = "force-dynamic";

export const viewport: Viewport = { themeColor: "#ffffff" };

export const metadata: Metadata = {
  title: { default: "Otel paneli · Getaway Transfers", template: "%s · Getaway otel paneli" },
  description: "Getaway Transfers partner otelleri ve villaları için transfer rezervasyonu ve aylık döküm.",
  icons: { icon: "/icon.svg", apple: "/apple-touch-icon.png" },
  robots: { index: false, follow: false },
};

export default function PartnerLayout({ children }: { children: React.ReactNode }) {
  // Yalnızca kullanılan ortak bileşenlerin metinleri gönderilir.
  const { trip, passengers, errors } = messages;
  return (
    <html lang="tr" className={sans.variable}>
      <body className="dp">
        <ErrorReporter base="/bff/partner/" />
        <header className="header dp-header">
          <div className="container header-inner">
            <Link href="/" className="brand-link" aria-label="Getaway Transfers otel paneli">
              <Logo />
            </Link>
            <span className="dp-badge">Otel paneli</span>
          </div>
        </header>
        <main><PartnerRoot messages={{ trip, passengers, errors }}>{children}</PartnerRoot></main>
        <footer className="dp-footer">
          <div className="container row spread">
            <span className="muted">© {new Date().getFullYear()} {company.name}</span>
            <a className="text-link" href={`mailto:${company.email}`}>{company.email}</a>
          </div>
        </footer>
      </body>
    </html>
  );
}
