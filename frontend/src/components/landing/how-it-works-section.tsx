"use client";

import { useEffect, useRef, useState } from "react";

import { highlightLine } from "@/components/landing/highlight";

const steps = [
  {
    number: "01",
    title: "Connect",
    description: "Sign in with Clerk. Connect GitHub separately, only for repository access - the token is encrypted at rest and never leaves the backend.",
    code: `// connect a repository
await kio.post('/api/repos', {
  github_repo_id: 1002
})`,
  },
  {
    number: "02",
    title: "Analyze",
    description: "KIO indexes the repository once: files, symbols, imports, routes and tests become the graph every review reads from.",
    code: `// build analysis_json
await kio.post('/api/repos/{id}/analyze')

// -> symbols, import_graph,
//    reverse_imports, test_map`,
  },
  {
    number: "03",
    title: "Review & verify",
    description: "Every PR gets context-aware findings. A fix is generated on your click, verified through nine stages, and waits for your approval.",
    code: `const review = await kio.post('/api/pr/review', {
  repo_id, pr_number: 412
})
const verdict = await kio.post('/api/pr/verify', {
  fix_id
}) // PASS | PARTIAL | FAIL | NEEDS_MANUAL`,
  },
];

export function HowItWorksSection() {
  const [activeStep, setActiveStep] = useState(0);
  const [isVisible, setIsVisible] = useState(false);
  const sectionRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => entry?.isIntersecting && setIsVisible(true), { threshold: 0.1 });
    if (sectionRef.current) observer.observe(sectionRef.current);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const interval = setInterval(() => setActiveStep((prev) => (prev + 1) % steps.length), 4000);
    return () => clearInterval(interval);
  }, []);

  const active = steps[activeStep] ?? steps[0]!;

  return (
    <section id="how-it-works" ref={sectionRef} className="relative py-32 overflow-hidden bg-secondary/30">
      <div className="max-w-7xl mx-auto px-6 lg:px-8">
        <div className="mb-20">
          <p className="text-sm font-mono text-primary mb-3">{"// HOW IT WORKS"}</p>
          <h2
            className={`text-3xl lg:text-5xl tracking-tight mb-6 transition-all duration-700 ${
              isVisible ? "opacity-100 translate-y-0" : "opacity-0 translate-y-4"
            }`}
          >
            <span className="text-balance">Three steps from</span>
            <br />
            <span className="text-balance">repo to verified fix.</span>
          </h2>
        </div>

        <div className="grid lg:grid-cols-2 gap-16 items-start">
          <div className="space-y-2">
            {steps.map((step, index) => (
              <button
                key={step.number}
                type="button"
                onClick={() => setActiveStep(index)}
                className={`w-full text-left p-6 rounded-xl border transition-all duration-300 ${
                  activeStep === index ? "bg-card border-primary/50 card-shadow" : "bg-transparent border-transparent hover:bg-card/50"
                }`}
              >
                <div className="flex items-start gap-4">
                  <span className={`font-mono text-sm transition-colors ${activeStep === index ? "text-primary" : "text-muted-foreground"}`}>
                    {step.number}
                  </span>
                  <div className="flex-1">
                    <h3 className="text-lg font-semibold mb-1">{step.title}</h3>
                    <p className={`text-sm leading-relaxed transition-colors ${activeStep === index ? "text-foreground/80" : "text-muted-foreground"}`}>
                      {step.description}
                    </p>
                  </div>
                </div>
                {activeStep === index && (
                  <div className="mt-4 ml-8">
                    <div className="h-0.5 bg-border rounded-full overflow-hidden">
                      <div className="h-full bg-primary rounded-full animate-[progress_4s_linear]" style={{ width: "100%" }} />
                    </div>
                  </div>
                )}
              </button>
            ))}
          </div>

          {/* min-w-0: without it this grid item grows to the code block's min-content width. */}
          <div className="min-w-0 lg:sticky lg:top-32">
            <div className="rounded-xl overflow-hidden bg-card border border-border card-shadow">
              <div className="px-4 py-3 border-b border-border flex items-center gap-3 bg-secondary/30">
                <div className="flex gap-1.5">
                  <div className="w-3 h-3 rounded-full bg-muted-foreground/20" />
                  <div className="w-3 h-3 rounded-full bg-muted-foreground/20" />
                  <div className="w-3 h-3 rounded-full bg-muted-foreground/20" />
                </div>
                <span className="text-xs font-mono text-muted-foreground">review.ts</span>
              </div>

              <div className="overflow-x-auto p-6 font-mono text-sm min-h-[200px]">
                <pre className="text-muted-foreground">
                  {active.code.split("\n").map((line, i) => (
                    <div key={`${activeStep}-${i}`} className="leading-relaxed animate-in fade-in slide-in-from-left-2" style={{ animationDelay: `${i * 50}ms` }}>
                      <span aria-hidden="true" className="text-muted-foreground/40 select-none w-6 inline-block">{i + 1}</span>
                      <span>{highlightLine(line)}</span>
                    </div>
                  ))}
                </pre>
              </div>

              <div className="border-t border-border p-4 bg-secondary/20 font-mono text-xs">
                <div className="flex items-center gap-2 text-primary">
                  <span className="w-2 h-2 rounded-full bg-primary animate-pulse" />
                  {activeStep === 2 ? "verdict: PASS · waiting for your approval" : "Ready"}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <style jsx>{`
        @keyframes progress {
          from {
            width: 0%;
          }
          to {
            width: 100%;
          }
        }
      `}</style>
    </section>
  );
}
