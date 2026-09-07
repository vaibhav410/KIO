/**
 * The KIO wordmark: the name written once.
 *
 * An icon beside the word said "KIO" twice, so there is no separate icon here - the letters
 * are the logo. The only styling is the O, drawn as the brand ring rather than typed, which
 * keeps the mark recognisable without repeating the name.
 *
 * `KI` takes `currentColor`, so the mark sits correctly on any surface; the ring reads from
 * the design token, so it stays right in both themes. The whole thing is one labelled image
 * to a screen reader - the visible letters are hidden from the accessibility tree, or the
 * name would come out as "KI" followed by a second "KIO".
 */
export function KioMark({ className }: { className?: string }) {
  return (
    <span
      role="img"
      aria-label="KIO"
      className={`inline-flex select-none items-baseline font-semibold tracking-tight ${className ?? ""}`}
    >
      <span aria-hidden>KI</span>
      <svg
        viewBox="0 0 20 20"
        className="ml-[0.06em] size-[0.72em] translate-y-[-0.04em] self-center"
        fill="none"
        aria-hidden
      >
        <circle cx="10" cy="10" r="7.6" stroke="var(--color-primary)" strokeWidth="3.6" />
      </svg>
    </span>
  );
}
