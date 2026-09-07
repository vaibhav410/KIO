"use client";

import { useEffect, useRef, useState } from "react";

import { AsciiTorus } from "@/components/landing/ascii-torus";

const securityFeatures = [
  { title: "Tokens encrypted at rest", description: "GitHub tokens are Fernet-encrypted, never logged, never sent to a model, never reach the browser", ascii: `  ╔═══╗\n  ║ ◈ ║\n  ╚═══╝` },
  { title: "Clerk-verified sessions", description: "Every authenticated request carries an RS256 JWT verified against the tenant JWKS", ascii: `  ┌───┐\n  │ ✓ │\n  └───┘` },
  { title: "Sandboxed verification", description: "Only the repository's own test command runs, in an ephemeral workspace with an empty environment", ascii: `  ╭───╮\n  │ ▣ │\n  ╰───╯` },
  { title: "Human approval gate", description: "No code path commits, pushes or opens a PR - the capability does not exist", ascii: `  [===]\n  [===]` },
  { title: "Audit logs", description: "Every approval, verification and integration change is recorded with actor and timestamp", ascii: `  ▪ ▪ ▪\n  ▪ ▪ ▪` },
  { title: "Deterministic verdicts", description: "PASS / FAIL decided by rules over evidence - never by a model's confidence score", ascii: `  ◉─◉─◉\n  │ │ │` },
];

const guarantees = [
  { name: "Fernet", status: "at rest" },
  { name: "Empty env", status: "sandbox" },
  { name: "0", status: "auto-commits" },
  { name: "$0", status: "per month" },
];

export function SecuritySection() {
  const [isVisible, setIsVisible] = useState(false);
  const sectionRef = useRef<HTMLElement>(null);

  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => entry?.isIntersecting && setIsVisible(true), { threshold: 0.1 });
    if (sectionRef.current) observer.observe(sectionRef.current);
    return () => observer.disconnect();
  }, []);

  const reveal = isVisible ? "opacity-100 translate-y-0" : "opacity-0 translate-y-8";

  return (
    <section id="security" ref={sectionRef} className="relative py-32 bg-muted/30 overflow-hidden">
      <div className="absolute right-0 bottom-0 opacity-5 pointer-events-none">
        <AsciiTorus className="w-[500px] h-[450px]" />
      </div>

      <div className="relative z-10 max-w-7xl mx-auto px-6 lg:px-8">
        <div className={`text-center max-w-3xl mx-auto mb-16 transition-all duration-700 ${reveal}`}>
          <p className="text-sm font-mono text-primary mb-4">{"// SECURITY BY DESIGN"}</p>
          <h2 className="text-4xl lg:text-5xl tracking-tight mb-6 text-balance">Built like it will be audited.</h2>
          <p className="text-lg text-muted-foreground leading-relaxed">
            Security boundaries are invariants, not settings. Where a feature and a security rule conflict, the
            security rule wins.
          </p>
        </div>

        <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-6 mb-16">
          {securityFeatures.map((f, index) => (
            <div
              key={f.title}
              className={`bg-card rounded-xl p-6 border border-border card-shadow transition-all duration-500 hover:border-primary/50 ${reveal}`}
              style={{ transitionDelay: `${index * 50}ms` }}
            >
              <pre className="font-mono text-sm text-primary mb-4 leading-tight h-12 flex items-center">{f.ascii}</pre>
              <h3 className="font-semibold mb-2">{f.title}</h3>
              <p className="text-sm text-muted-foreground">{f.description}</p>
            </div>
          ))}
        </div>

        <div className={`rounded-xl bg-card border border-border card-shadow p-8 transition-all duration-700 delay-300 ${reveal}`}>
          <div className="flex flex-col md:flex-row items-center justify-between gap-6">
            <div>
              <h3 className="font-semibold text-lg mb-2">Engineering guarantees</h3>
              <p className="text-sm text-muted-foreground">Enforced in code and covered by tests - not claims on a slide</p>
            </div>
            <div className="flex flex-wrap gap-4 justify-center md:justify-end">
              {guarantees.map((g) => (
                <div key={g.status} className="flex flex-col items-center gap-2 px-6 py-4 rounded-lg bg-muted/50 border border-border">
                  <span className="font-mono text-xs text-primary">{g.name}</span>
                  <span className="text-xs text-muted-foreground">{g.status}</span>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className={`mt-8 p-6 rounded-xl bg-foreground/5 border border-primary/20 transition-all duration-700 delay-400 ${reveal}`}>
          <div className="flex items-start gap-4">
            <pre className="font-mono text-2xl text-primary mt-1">🔒</pre>
            <div>
              <h4 className="font-semibold mb-2">AI output is untrusted by default</h4>
              <p className="text-sm text-muted-foreground leading-relaxed">
                Every model response is validated against a schema, hallucinated file paths are dropped before
                you see them, and every AI-generated artifact stays labelled until a human approves it.
              </p>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
