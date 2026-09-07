/** Code-built illustration of the nine-stage verification flow (AI Engine Spec §4.2). */
export function VerificationFlowArt() {
  const stages = ["fix", "validate", "static", "baseline", "tests", "regress", "re-review", "verdict", "approve"];
  return (
    <svg viewBox="0 0 360 200" className="w-full max-w-md" aria-hidden>
      <rect x="8" y="8" width="344" height="184" rx="6" fill="#1A181D" stroke="#2F2B35" />
      <text x="24" y="34" fontSize="10" fontFamily="var(--font-geist-mono)" fill="#FFC53D" letterSpacing="2">
        [ VERIFICATION ]
      </text>
      {stages.map((s, i) => {
        const col = i % 3;
        const row = Math.floor(i / 3);
        const x = 24 + col * 110;
        const y = 50 + row * 42;
        const last = i === stages.length - 1;
        return (
          <g key={s}>
            <rect x={x} y={y} width="96" height="28" rx="4" fill={last ? "#113B29" : "#221F26"} stroke={last ? "#30A46C" : "#2F2B35"} />
            <text x={x + 8} y={y + 18} fontSize="10" fontFamily="var(--font-geist-mono)" fill={last ? "#19D59E" : "#B5B2B9"}>
              {String(i + 1).padStart(2, "0")} {s}
            </text>
            {i < stages.length - 1 && col < 2 ? (
              <path d={`M${x + 96} ${y + 14} h 14`} stroke="#30A46C" strokeOpacity="0.6" strokeWidth="1.5" />
            ) : null}
          </g>
        );
      })}
      <rect x="24" y="172" width="312" height="1" fill="#2F2B35" />
      <text x="24" y="186" fontSize="9" fontFamily="var(--font-geist-mono)" fill="#B5B2B9">
        verdict = deterministic rules over evidence · no model confidence decides
      </text>
    </svg>
  );
}
