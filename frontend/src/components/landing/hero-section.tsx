"use client";

import { ClerkLoading, SignedIn, SignedOut } from "@clerk/nextjs";
import { ArrowRight } from "lucide-react";
import Link from "next/link";

import { AsciiWave } from "@/components/landing/ascii-wave";
import { Button } from "@/components/ui/shadcn-button";

const stats = [
  { value: "$0", label: "infrastructure per month.", tag: "FREE TIER" },
  { value: "9", label: "verification stages per fix.", tag: "PIPELINE" },
  { value: "≤12K", label: "context tokens per review.", tag: "CONTEXT ENGINE" },
  { value: "0", label: "auto-commits, ever.", tag: "APPROVAL GATE" },
];

export function HeroSection() {
  // A CSS animation, not a state flip after hydration: the hero starts fading in on first
  // paint instead of waiting for React, which is what held the page's LCP at ~4s.
  // Literal class names so Tailwind's scanner generates every delay.
  const DELAYS = {
    0: "",
    200: "[animation-delay:200ms]",
    300: "[animation-delay:300ms]",
    400: "[animation-delay:400ms]",
  } as const;
  const reveal = (delayMs: keyof typeof DELAYS) => `hero-reveal ${DELAYS[delayMs]}`;

  return (
    <section className="relative min-h-screen flex flex-col justify-center overflow-hidden pt-20">
      <div className="absolute inset-0 grid-pattern opacity-50" />
      <div className="absolute inset-0 opacity-30 pointer-events-none overflow-hidden">
        <AsciiWave className="w-full h-full" />
      </div>

      <div className="relative z-10 max-w-7xl mx-auto px-6 lg:px-8 py-12 lg:py-24">
        <div className={`flex justify-center mb-10 ${reveal(0)}`}>
          <span className="font-mono text-xs text-primary tracking-widest">{"// CONTEXT-AWARE CODE REVIEW · VERIFIED FIXES · HUMAN APPROVAL"}</span>
        </div>

        <div className="text-center max-w-5xl mx-auto mb-10">
          <h1
            className="text-5xl md:text-7xl tracking-tight leading-[0.95] mb-8 hero-rise"
            style={{ fontFamily: "var(--font-geist-pixel-line), monospace" }}
          >
            <span className="text-balance">The code reviewer that</span>
            <br />
            <span className="text-balance">reads the</span> <span className="text-primary">whole story.</span>
          </h1>

          <p className={`text-lg text-muted-foreground max-w-xl mx-auto leading-relaxed ${reveal(200)}`}>
            KIO reviews every pull request with the code around it, proves each fix in a sandbox, and never
            changes your repository without you.
          </p>
        </div>

        <div className={`flex flex-col sm:flex-row items-center justify-center gap-3 mb-20 ${reveal(300)}`}>
          {/*
            Clerk needs a couple of round trips before it knows who is visiting, and <SignedOut>
            renders nothing until then - the main call to action used to appear ~3.5s late.
            While Clerk loads (and in the server HTML) show the signed-out button, which is what
            almost every visitor to this page sees anyway.
          */}
          <ClerkLoading>
            <StartFreeButton />
          </ClerkLoading>
          <SignedOut>
            <StartFreeButton />
          </SignedOut>
          <SignedIn>
            <Button size="lg" className="bg-foreground hover:bg-foreground/90 text-background px-6 h-11 text-sm font-medium group" asChild>
              <Link href="/dashboard">
                Open dashboard
                <ArrowRight className="w-4 h-4 ml-2 transition-transform group-hover:translate-x-0.5" />
              </Link>
            </Button>
          </SignedIn>
          <Button size="lg" variant="outline" className="h-11 px-6 text-sm font-medium border-border hover:bg-secondary/50 bg-transparent" asChild>
            <a href="#features">Explore the product</a>
          </Button>
        </div>

        <div className={`grid grid-cols-2 lg:grid-cols-4 gap-px bg-border rounded-xl overflow-hidden card-shadow ${reveal(400)}`}>
          {stats.map((stat) => (
            <div key={stat.tag} className="p-6 lg:p-8 flex justify-between min-h-[140px] bg-background flex-col">
              <div>
                <span className="text-xl lg:text-2xl font-semibold">{stat.value}</span>
                <span className="text-muted-foreground text-sm lg:text-base"> {stat.label}</span>
              </div>
              <div className="font-mono text-xs text-muted-foreground tracking-widest mt-4">{stat.tag}</div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

function StartFreeButton() {
  return (
    <Button size="lg" className="bg-foreground hover:bg-foreground/90 text-background px-6 h-11 text-sm font-medium group" asChild>
      <Link href="/sign-up">
        Start free
        <ArrowRight className="w-4 h-4 ml-2 transition-transform group-hover:translate-x-0.5" />
      </Link>
    </Button>
  );
}
