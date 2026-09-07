"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { AsciiCube } from "@/components/landing/ascii-cube";

const connectors: { name: string; category: string; ascii: string; live?: boolean }[] = [
  { name: "GitHub", category: "repos, PRs, issues", live: true, ascii: `  ╔═╗\n  ║<║\n  ╚═╝` },
  { name: "Slack", category: "reports, notifications", ascii: `  ┌─┐\n  │#│\n  └─┘` },
  { name: "Vercel", category: "deploy status", ascii: `  ▲\n  ─` },
  { name: "Jira", category: "tickets as context", ascii: `  [≡]\n  [≡]` },
  { name: "Linear", category: "tickets as context", ascii: `  ◈◈\n  ◈◈` },
  { name: "Notion", category: "publish docs", ascii: `  {N}\n  ---` },
  { name: "Sentry", category: "errors as evidence", ascii: `  ≋≋\n  ≋≋` },
  { name: "GitLab", category: "explorer", ascii: `  [█]\n  [█]` },
];

export function IntegrationsSection() {
  const [isVisible, setIsVisible] = useState(false);
  const sectionRef = useRef<HTMLElement>(null);

  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => entry?.isIntersecting && setIsVisible(true), { threshold: 0.1 });
    if (sectionRef.current) observer.observe(sectionRef.current);
    return () => observer.disconnect();
  }, []);

  const reveal = isVisible ? "opacity-100 translate-y-0" : "opacity-0 translate-y-8";

  return (
    <section id="connectors" ref={sectionRef} className="relative py-32 overflow-hidden">
      <div className="absolute left-10 top-1/3 opacity-5 pointer-events-none hidden xl:block">
        <AsciiCube className="w-[400px] h-[350px]" />
      </div>

      <div className="relative z-10 max-w-7xl mx-auto px-6 lg:px-8">
        <div className={`text-center max-w-3xl mx-auto mb-16 transition-all duration-700 ${reveal}`}>
          <p className="text-sm font-mono text-primary mb-4">{"// CONNECTOR ROADMAP"}</p>
          <h2 className="text-4xl lg:text-5xl tracking-tight mb-6 text-balance">
            One approval gate.
            <br />
            Every tool.
          </h2>
          <p className="text-lg text-muted-foreground leading-relaxed">
            GitHub is live. Every later connector sits behind the same interface and the same
            explicit-approval rule - a connector never gains write access on its own.
          </p>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-12">
          {connectors.map((c, index) => (
            <div
              key={c.name}
              className={`group relative bg-card rounded-xl p-6 border border-border card-shadow hover:border-primary/50 transition-all duration-500 ${reveal}`}
              style={{ transitionDelay: `${index * 50}ms` }}
            >
              <pre className={`font-mono text-lg mb-4 leading-tight h-12 flex items-center justify-center ${c.live ? "text-primary" : "text-muted-foreground"}`}>{c.ascii}</pre>
              <div className="text-center">
                <h3 className="font-semibold mb-1">{c.name}</h3>
                <p className="text-xs text-muted-foreground">{c.category}</p>
                <p className={`mt-2 font-mono text-[10px] uppercase tracking-widest ${c.live ? "text-primary" : "text-muted-foreground/60"}`}>
                  {c.live ? "live" : "planned"}
                </p>
              </div>
            </div>
          ))}
        </div>

        <div className={`relative overflow-hidden rounded-2xl bg-gradient-to-br from-card to-muted/50 border border-border card-shadow transition-all duration-700 delay-300 ${reveal}`}>
          <div className="relative z-10 p-8 lg:p-12">
            <div className="grid lg:grid-cols-2 gap-8 items-center">
              <div>
                <h3 className="text-2xl lg:text-3xl mb-4">Need another connector?</h3>
                <p className="text-muted-foreground mb-6">
                  Each connector implements connect(), sync() and an optional notify(). It enriches existing
                  features - tickets as review context, deploy status in reports - instead of adding parallel
                  ones.
                </p>
                <Link
                  href="#developers"
                  className="inline-block px-6 py-3 bg-foreground text-background rounded-lg font-medium hover:bg-foreground/90 transition-colors"
                >
                  See the API
                </Link>
              </div>

              <div className="font-mono text-xs text-muted-foreground space-y-2 bg-background/50 rounded-lg p-6 border border-border">
                <div className="text-primary mb-2">{"// Example: notify a channel"}</div>
                <div>
                  <span className="text-purple-400">await</span> kio.notify({"{"}
                </div>
                <div className="pl-4">
                  <span className="text-green-400">channel</span>: <span className="text-yellow-400">&quot;#eng-reviews&quot;</span>,
                </div>
                <div className="pl-4">
                  <span className="text-green-400">event</span>: <span className="text-yellow-400">&quot;fix.verified&quot;</span>,
                </div>
                <div className="pl-4">
                  <span className="text-green-400">verdict</span>: <span className="text-yellow-400">&quot;PASS&quot;</span>
                </div>
                <div>{"}"}); // notify only - never a write to your repo</div>
              </div>
            </div>
          </div>
          <div className="absolute inset-0 opacity-5 grid-pattern pointer-events-none" />
        </div>
      </div>
    </section>
  );
}
