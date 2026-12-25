import { LOGO_MARK, LOGO_WORD } from "@/lib/logoPaths";

// Papyon işareti (K-100): düğümü şoför ile yolcunun buluştuğu konum iğnesi. Zemini saydamdır.
export function LogoMark(props: { inverted?: boolean }) {
  return (
    <svg className="brand-mark" viewBox={LOGO_MARK.viewBox} aria-hidden="true">
      <path d={LOGO_MARK.wings} fill="currentColor" />
      <path d={LOGO_MARK.pin} style={{ fill: props.inverted ? "var(--color-champagne-brass-on-dark)" : "var(--accent)" }} />
    </svg>
  );
}

// Yazı çizimdir; erişilebilir ad görsel rolüyle verilir. Bağlantı içindeyken bağlantının aria-label'ı geçerlidir.
export default function Logo(props: { inverted?: boolean }) {
  return (
    <span className={`brand ${props.inverted ? "inverted" : ""}`} role="img" aria-label="Getaway Transfers">
      <LogoMark inverted={props.inverted} />
      <svg className="brand-word" viewBox={LOGO_WORD.viewBox} aria-hidden="true">
        <path d={LOGO_WORD.path} fill="currentColor" />
      </svg>
    </span>
  );
}
