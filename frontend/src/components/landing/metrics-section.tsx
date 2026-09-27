"use client";

import { useEffect, useRef, useState } from "react";

import { AsciiWave } from "@/components/landing/ascii-wave";

/**
 * Renders the real value first - server HTML, crawlers and no-JS visitors all
 * see "<60s", never "<0s". The count-up only replays once the card scrolls into view.
 */
function AnimatedCounter({ end, suffix = "", prefix = "" }: { end: number; suffix?: string; prefix?: string }) {
  const [count, setCount] = useState(end);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let frame = 0;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (!entry?.isIntersecting) return;
        observer.disconnect();
        const duration = 2000;
        const startTime = performance.now();
        const animate = (now: number) => {
          const progress = Math.min((now - startTime) / duration, 1);
          const eased = 1 - Math.pow(1 - progress, 3);
          setCount(Math.floor(eased * end));
          if (progress < 1) frame = requestAnimationFrame(animate);
        };
        frame = requestAnimationFrame(animate);
      },
      { threshold: 0.5 },
    );
    observer.observe(el);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [end]);

  return (
    <div ref={ref} className="font-mono text-4xl lg:text-6xl font-semibold tracking-tight">
      {prefix}
      {count.toLocaleString()}
      {suffix}
    </div>
  );
}

const metrics = [
  { value: 60, prefix: "<", suffix: "s", label: "AI review turnaround", sublabel: "P95 target, typical diff" },
  { value: 5, prefix: "<", suffix: "s", label: "Mind map render", sublabel: "public repos under 10k files" },
  { value: 500, prefix: "<", suffix: "ms", label: "Non-AI API routes", sublabel: "P95 target" },
  { value: 95, prefix: ">", suffix: "%", label: "Weekly report success", sublabel: "scheduled jobs" },
];

export function MetricsSection() {
  const [time, setTime] = useState<string | null>(null);

  useEffect(() => {
    const tick = () => setTime(new Date().toLocaleTimeString());
    tick();
    const interval = setInterval(tick, 1000);
    return () => clearInterval(interval);
  }, []);

  return (
    <section id="metrics" className="relative py-32 overflow-hidden">
      <div className="absolute inset-0 flex items-center justify-center opacity-10 pointer-events-none">
        <AsciiWave className="w-full h-full object-cover" />
      </div>

      <div className="relative z-10 max-w-7xl mx-auto px-6 lg:px-8">
        <div className="flex flex-col lg:flex-row lg:items-end lg:justify-between gap-6 mb-16">
          <div>
            <p className="text-sm font-mono text-primary mb-3">{"// ENGINEERING BUDGETS"}</p>
            <h2 className="text-3xl lg:text-5xl tracking-tight text-balance">
              Numbers we design
              <br />
              against, not after.
            </h2>
          </div>
          <div className="flex items-center gap-3 font-mono text-sm text-muted-foreground">
            <span className="w-2 h-2 rounded-full bg-primary animate-pulse" />
            <span>free-tier by design</span>
            <span className="text-border" aria-hidden="true">|</span>
            <span suppressHydrationWarning>{time ?? "--:--:--"}</span>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-px bg-border rounded-xl overflow-hidden card-shadow">
          {metrics.map((m) => (
            <div key={m.label} className="bg-card p-8 flex flex-col gap-4">
              <div className="text-primary">
                <AnimatedCounter end={m.value} prefix={m.prefix} suffix={m.suffix} />
              </div>
              <div>
                <div className="text-foreground font-medium">{m.label}</div>
                <div className="text-sm text-muted-foreground">{m.sublabel}</div>
              </div>
            </div>
          ))}
        </div>

        <div className="mt-12 p-6 rounded-xl bg-card border border-border card-shadow">
          <div className="flex items-center gap-2 mb-4">
            <span className="w-2 h-2 rounded-full bg-primary animate-pulse" />
            <span className="font-mono text-sm text-muted-foreground">Review pipeline · example trace</span>
          </div>
          <div className="font-mono text-xs space-y-2 text-muted-foreground overflow-hidden h-24">
            <ActivityLine time="now" event="POST /api/pr/review" detail="pr #412 · 3 findings" status="200" latency="41s" />
            <ActivityLine time="1s" event="POST /api/pr/fix" detail="finding HIGH · patch 9f3c1" status="201" latency="12s" />
            <ActivityLine time="2s" event="POST /api/pr/verify" detail="9 stages · verdict PASS" status="200" latency="58s" />
            <ActivityLine time="3s" event="GET /healthz" detail="database ok · redis ok" status="200" latency="8ms" />
          </div>
        </div>
      </div>
    </section>
  );
}

function ActivityLine({ time, event, detail, status, latency }: { time: string; event: string; detail: string; status: string; latency: string }) {
  return (
    <div className="flex items-center gap-4 animate-in slide-in-from-bottom-2 duration-500">
      <span className="text-muted-foreground w-8">{time}</span>
      <span className="text-foreground">{event}</span>
      <span className="text-muted-foreground">{detail}</span>
      <span className={status.startsWith("2") ? "text-green-500" : "text-yellow-500"}>{status}</span>
      <span className="text-primary">{latency}</span>
    </div>
  );
}
