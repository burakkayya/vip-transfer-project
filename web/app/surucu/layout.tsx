import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import Link from "next/link";
import ErrorReporter from "@/components/ErrorReporter";
import Logo from "@/components/Logo";
import { company } from "@/lib/site";
import "../tokens.css";
import "../globals.css";
import "./driver.css";

// K-89 sürücü paneli: müşteri sitesinden ayrı kök düzen; yalnızca Türkçe, dil yönlendirmesi yok.
const sans = Inter({ subsets: ["latin", "latin-ext"], variable: "--font-sans", display: "swap" });

// CSP nonce'ı istek başına üretilir (middleware); sayfalar her istekte çizilir.
export const dynamic = "force-dynamic";

export const viewport: Viewport = { themeColor: "#ffffff" };

export const metadata: Metadata = {
  title: { default: "Sürücü paneli · Getaway Transfers", template: "%s · Getaway sürücü paneli" },
  description: "Getaway Transfers sürücüleri için başvuru, hakediş dökümü, belgeler ve hesap.",
  icons: { icon: "/icon.svg", apple: "/apple-touch-icon.png" },
  robots: { index: false, follow: false },
};

export default function DriverLayout({ children }: { children: React.ReactNode }) {
  const year = new Date().getFullYear();
  return (
    <html lang="tr" className={sans.variable}>
      <body className="dp">
        <ErrorReporter base="/bff/driver/" />
        <header className="header dp-header">
          <div className="container header-inner">
            <Link href="/" className="brand-link" aria-label="Getaway Transfers sürücü paneli">
              <Logo />
            </Link>
            <span className="dp-badge">Sürücü paneli</span>
          </div>
        </header>
        <main>{children}</main>
        <footer className="dp-footer">
          <div className="container row spread">
            <span className="muted">© {year} {company.name}</span>
            <a className="text-link" href={`mailto:${company.email}`}>{company.email}</a>
          </div>
        </footer>
      </body>
    </html>
  );
}
