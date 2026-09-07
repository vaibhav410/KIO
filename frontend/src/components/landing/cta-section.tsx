"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { AsciiCube } from "@/components/landing/ascii-cube";
import { Button } from "@/components/ui/shadcn-button";

/**
 * Closing call to action.
 *
 * It used to paint the panel with `bg-foreground`, which in a dark-first theme inverts to a
 * near-white slab that belongs to no other section on the page. The panel now uses the same
 * card surface as the rest of the site, with the brand green doing the emphasis.
 */
export function CtaSection() {
  const [isVisible, setIsVisible] = useState(false);
  const sectionRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const observer = new IntersectionObserver(
      ([entry]) => entry?.isIntersecting && setIsVisible(true),
      { threshold: 0.2 },
    );
    if (sectionRef.current) observer.observe(sectionRef.current);
    return () => observer.disconnect();
  }, []);

  return (
    <section id="get-started" ref={sectionRef} className="relative py-24 lg:py-32 overflow-hidden">
      <div className="max-w-7xl mx-auto px-6 lg:px-8">
        <div
          className={`relative overflow-hidden rounded-2xl border border-border bg-card transition-all duration-1000 ${
            isVisible ? "opacity-100 translate-y-0" : "opacity-0 translate-y-8"
          }`}
        >
          <div className="absolute inset-0 grid-pattern opacity-[0.06]" />
          {/* a single green wash instead of a second, unrelated background colour */}
          <div className="pointer-events-none absolute -right-24 -top-24 size-[420px] rounded-full bg-primary/10 blur-3xl" />
          <div className="pointer-events-none absolute right-0 top-1/2 hidden -translate-y-1/2 opacity-20 lg:block">
            <AsciiCube className="w-[420px] h-[380px]" />
          </div>

          <div className="relative z-10 px-6 py-14 sm:px-10 lg:px-16 lg:py-20">
            <div className="max-w-2xl">
              <p className="font-mono text-sm text-primary mb-3">{"// GET STARTED"}</p>
              <h2 className="text-3xl lg:text-5xl tracking-tight mb-6 text-balance">
                Review with context. Ship with proof.
              </h2>
              <p className="text-lg text-muted-foreground mb-8 leading-relaxed max-w-lg">
                Free to run, built on free tiers, and never changes your repository without you.
              </p>
              <Button
                size="lg"
                className="h-12 px-6 text-sm font-medium bg-primary text-primary-foreground hover:bg-primary/90 group"
                asChild
              >
                <Link href="/sign-up">
                  Start free
                  <ArrowRight
                    className="w-4 h-4 ml-2 transition-transform group-hover:translate-x-0.5"
                    aria-hidden
                  />
                </Link>
              </Button>
              <p className="text-sm text-muted-foreground/70 mt-6 font-mono">
                No credit card. No trial. $0.
              </p>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
