import { LOGO_MARK, LOGO_WORD } from "@/lib/logoPaths";

// getawaytransfers logosu (web sitesindekiyle aynı, K-100).
export default function Logo() {
  return (
    <span className="brand" role="img" aria-label="Getaway Transfers Admin">
      <svg className="brand-mark" viewBox={LOGO_MARK.viewBox} aria-hidden="true">
        <path d={LOGO_MARK.wings} fill="currentColor" />
        <path d={LOGO_MARK.pin} style={{ fill: "var(--accent)" }} />
      </svg>
      <span className="brand-text" aria-hidden="true">
        <svg className="brand-word" viewBox={LOGO_WORD.viewBox}>
          <path d={LOGO_WORD.path} fill="currentColor" />
        </svg>
        <span className="brand-sub">ADMIN</span>
      </span>
    </span>
  );
}
