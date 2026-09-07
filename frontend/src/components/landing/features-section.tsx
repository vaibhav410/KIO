"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { AsciiCube } from "@/components/landing/ascii-cube";

const asciiAnimations = {
  graph: (frame: number) => {
    const states = ["◉", "◎", "○", "◎"];
    const c = (offset: number) => states[(frame + offset) % states.length];
    return `  ┌───────┐
  │ ${c(0)} ${c(1)} ${c(2)} │
  │ ${c(3)} ${c(4)} ${c(5)} │
  │ ${c(6)} ${c(7)} ${c(8)} │
  └───────┘`;
  },
  findings: (frame: number) => {
    const heights = [
      [1, 2, 3, 2],
      [2, 3, 2, 3],
      [3, 2, 3, 1],
      [2, 1, 2, 2],
    ];
    const h = heights[frame % heights.length] ?? [1, 1, 1, 1];
    const bar = (n: number) => (n === 3 ? "█" : n === 2 ? "▄" : "▁");
    return `  │${h.map((n) => (n === 3 ? "▄" : " ")).join("")}
  │${h.map(bar).join(" ")}
  │█ █ █ █
  └────────`;
  },
  pipeline: (frame: number) => {
    const arrows = ["─", "═", "━", "═"];
    const pulse = ["►", "▸", "▹", "▸"];
    const a = arrows[frame % arrows.length];
    const p = pulse[frame % pulse.length];
    return `  ┌─┐   ┌─┐
  │F├${a}${a}${p}│V│
  └─┘   └┬┘
        ┌▼┐
        │✓│
        └─┘`;
  },
  gate: (frame: number) => {
    const lock = ["◈", "◇", "◆", "◇"];
    const bars = ["░", "▒", "▓", "▒"];
    const l = lock[frame % lock.length];
    const b = bars[frame % bars.length];
    return `   ╔═══╗
   ║ ${l} ║
  ┌╨───╨┐
  │${b}${b}${b}${b}${b}│
  └─────┘`;
  },
  globe: (frame: number) => {
    const rotations = [
      `    .--.
   /    \\
  | (  ) |
   \\    /
    '--'`,
      `    .--.
   /    \\
  |  () |
   \\    /
    '--'`,
      `    .--.
   /    \\
  |  (  )|
   \\    /
    '--'`,
      `    .--.
   /    \\
  | ()  |
   \\    /
    '--'`,
    ];
    return rotations[frame % rotations.length] ?? "";
  },
  api: (frame: number) => {
    const methods = ["POST", "GET", "POST", "GET"];
    const arrows = ["────────►", "═══════►", "━━━━━━━►", "────────►"];
    const m = methods[frame % methods.length];
    const a = arrows[frame % arrows.length];
    return `  ${m} /api/pr
  ${a}
  ◄────────
  { findings }`;
  },
};

type Key = keyof typeof asciiAnimations;

const features: { title: string; description: string; animationKey: Key }[] = [
  {
    title: "Context Engine",
    description: "Every changed file is reviewed with its tests, imports, dependents, models and routes - chosen by a deterministic graph, budgeted to ~12K tokens.",
    animationKey: "graph",
  },
  {
    title: "Functional Issue Detection",
    description: "Findings carry severity, file, line, what / where / why / impact and the files used as evidence. Thin evidence is labelled, never asserted.",
    animationKey: "findings",
  },
  {
    title: "Verified Fixes",
    description: "Patch validation, static checks, baseline tests, regression check and AI re-review before a deterministic verdict: PASS, PARTIAL, FAIL or NEEDS MANUAL.",
    animationKey: "pipeline",
  },
  {
    title: "Human Approval Gate",
    description: "Reviews stay drafts until you approve. Patches are diffs you apply. No code path commits, pushes or opens a pull request.",
    animationKey: "gate",
  },
  {
    title: "Open-Source Explorer",
    description: "Paste a public repo URL: mind map, difficulty-tagged issues and step-by-step contribution guidance. No account needed.",
    animationKey: "globe",
  },
  {
    title: "API First",
    description: "Every capability is a documented endpoint with a consistent error envelope. OpenAPI generated from the code, at /docs.",
    animationKey: "api",
  },
];

function AnimatedAscii({ animationKey }: { animationKey: Key }) {
  const [frame, setFrame] = useState(0);
  useEffect(() => {
    const interval = setInterval(() => setFrame((f) => f + 1), 400);
    return () => clearInterval(interval);
  }, []);
  const getAscii = useCallback(() => asciiAnimations[animationKey](frame), [animationKey, frame]);
  return <pre className="font-mono text-xs text-primary leading-tight whitespace-pre">{getAscii()}</pre>;
}

function FeatureCard({ feature, index }: { feature: (typeof features)[number]; index: number }) {
  const [isVisible, setIsVisible] = useState(false);
  const cardRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => entry?.isIntersecting && setIsVisible(true), { threshold: 0.2 });
    if (cardRef.current) observer.observe(cardRef.current);
    return () => observer.disconnect();
  }, []);

  return (
    <div
      ref={cardRef}
      className={`group relative rounded-xl p-8 card-shadow transition-all duration-700 bg-transparent ${
        isVisible ? "opacity-100 translate-y-0" : "opacity-0 translate-y-8"
      }`}
      style={{ transitionDelay: `${index * 100}ms` }}
    >
      <div className="mb-6 h-20 flex items-center">
        <AnimatedAscii animationKey={feature.animationKey} />
      </div>
      <h3 className="text-lg font-semibold mb-2">{feature.title}</h3>
      <p className="text-sm text-muted-foreground leading-relaxed">{feature.description}</p>
    </div>
  );
}

export function FeaturesSection() {
  const [isVisible, setIsVisible] = useState(false);
  const sectionRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => entry?.isIntersecting && setIsVisible(true), { threshold: 0.1 });
    if (sectionRef.current) observer.observe(sectionRef.current);
    return () => observer.disconnect();
  }, []);

  return (
    <section id="features" ref={sectionRef} className="relative py-32 overflow-hidden">
      <div className="max-w-7xl mx-auto px-6 lg:px-8">
        <div className="grid lg:grid-cols-2 gap-16 items-center mb-20">
          <div>
            <p className="text-sm font-mono text-primary mb-3">{"// PLATFORM"}</p>
            <h2
              className={`text-3xl lg:text-5xl tracking-tight mb-6 transition-all duration-700 ${
                isVisible ? "opacity-100 translate-y-0" : "opacity-0 translate-y-4"
              }`}
            >
              <span className="text-balance">Everything a review needs.</span>
              <br />
              <span className="text-balance">Nothing it doesn&apos;t.</span>
            </h2>
            <p
              className={`text-lg text-muted-foreground leading-relaxed max-w-lg transition-all duration-700 delay-100 ${
                isVisible ? "opacity-100 translate-y-0" : "opacity-0 translate-y-4"
              }`}
            >
              One platform for engineering teams and open-source contributors: repository intelligence,
              context-aware review, verified fixes, docs and weekly reports - all behind one approval gate.
            </p>
          </div>
          {/* Decorative only, and wider than a phone - shown once there is room for it. */}
          <div className="hidden justify-center lg:flex lg:justify-end">
            <AsciiCube className="w-[420px] h-[420px]" />
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {features.map((feature, index) => (
            <FeatureCard key={feature.title} feature={feature} index={index} />
          ))}
        </div>
      </div>
    </section>
  );
}
