import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import { company } from "@/lib/site";

// Metinler hukukçu onayından geçmeli (yasal_ve_guvenlik.md). Sürüm, onay kaydındaki sürümle aynı tutulur.
const PAGES = {
  cancellation: {
    key: "cancellation",
    version: "1.1",
    paragraphs: ["intro", "standardTitle", "standard", "tier1", "tier2", "tier3", "plusTitle", "plus", "specialTitle", "eachTrip", "ourCancel", "flightCancel", "changes", "noShow", "hotel", "guarantee", "coupon", "processTitle", "process", "howTo"],
  },
  privacy: {
    key: "privacy",
    version: "1.2",
    paragraphs: ["controller", "dataTitle", "data", "method", "identity", "location", "purposeTitle", "purpose", "transferTitle", "transfer", "ministry", "hotel", "abroad", "retentionTitle", "retention", "device", "driversTitle", "drivers", "partners", "rightsTitle", "rights"],
  },
  "distance-sales": {
    key: "distanceSales",
    version: "1.2",
    paragraphs: ["seller", "service", "price", "extra", "documents", "performance", "withdrawal", "complaints"],
  },
  cookies: { key: "cookies", version: "1.2", paragraphs: ["text", "list"] },
} as const;

type Slug = keyof typeof PAGES;
type Props = { params: Promise<{ locale: string; slug: string }> };

// `in` kalıtılan anahtarları da kabul eder (`constructor`, `toString` → 500); yalnızca kendi anahtarları geçerli.
const isSlug = (s: string): s is Slug => Object.prototype.hasOwnProperty.call(PAGES, s);

/** Ardışık `tier*` anahtarlarını tek listede toplar; diğer anahtarlar olduğu gibi kalır. */
function blocks(keys: readonly string[]): (string | string[])[] {
  const out: (string | string[])[] = [];
  for (const k of keys) {
    const last = out[out.length - 1];
    if (k.startsWith("tier") && Array.isArray(last)) last.push(k);
    else out.push(k.startsWith("tier") ? [k] : k);
  }
  return out;
}

export function generateStaticParams() {
  return Object.keys(PAGES).map((slug) => ({ slug }));
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale, slug } = await params;
  if (!isSlug(slug)) return {};
  const t = await getTranslations({ locale, namespace: `legal.${PAGES[slug].key}` });
  return { title: `${t("title")} | ${company.name}` };
}

export default async function LegalPage({ params }: Props) {
  const { locale, slug } = await params;
  setRequestLocale(locale);
  if (!isSlug(slug)) notFound();
  const page = PAGES[slug];
  const t = await getTranslations(`legal.${page.key}`);
  const common = await getTranslations("legal");
  const values = {
    company: company.legalName,
    address: company.address,
    email: slug === "privacy" ? company.kvkkEmail : company.email,
    tursab: company.tursabNo,
    phone: company.phone,
    mersis: company.mersis,
  };
  const sections = page.paragraphs.filter((p) => p.endsWith("Title"));

  // Yalnızca düzen: anahtarlar, metin ve sıra `PAGES`'tekiyle aynı kalır. Bölüm başlıkları bağlantı hedefi olur
  // (`dataTitle` → `#data`).
  return (
    <article className="container narrow page legal" aria-labelledby="legal-title">
      <div className="legal-head">
        <h1 id="legal-title" className="page-title">{t("title")}</h1>
        <p className="alert info legal-draft">{common("draft")}</p>
        {locale !== "tr" ? <p className="hint legal-translation" lang={locale}>{common("translationNotice")}</p> : null}
        <p className="hint">{common("updated", { version: page.version })}</p>
      </div>
      {sections.length >= 3 && (
        // İçindekiler yalnızca mevcut bölüm başlıklarından kurulur; adı sayfa başlığıdır (üst bilgideki "Bölümler"
        // menüsüyle aynı adı taşımaz).
        <nav className="legal-toc" aria-labelledby="legal-title">
          <ol>
            {sections.map((k) => (
              <li key={k}>
                <a href={`#${k.slice(0, -"Title".length)}`}>{t(k)}</a>
              </li>
            ))}
          </ol>
        </nav>
      )}
      <div className="legal-body">
        {blocks(page.paragraphs).map((b) =>
          Array.isArray(b) ? (
            // İptal kademeleri (K-14) ayrı bir liste olarak taranır; metin ve sıra aynı kalır.
            <ul key={b[0]} className="legal-tiers">
              {b.map((k) => (
                <li key={k}>{t(k, values)}</li>
              ))}
            </ul>
          ) : b.endsWith("Title") ? (
            <h2 key={b} id={b.slice(0, -"Title".length)}>{t(b)}</h2>
          ) : (
            <p key={b}>{t(b, values)}</p>
          ),
        )}
      </div>
    </article>
  );
}
