"use client";

import { SignedIn, SignedOut } from "@clerk/nextjs";
import { Menu, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { KioMark } from "@/components/layout/kio-mark";
import { Button } from "@/components/ui/shadcn-button";

const navLinks = [
  // "/#..." rather than "#...": the nav is also rendered on /explore, where a bare fragment
  // pointed at sections that only exist on the homepage.
  { name: "Platform", href: "/#features" },
  { name: "How it works", href: "/#how-it-works" },
  { name: "Budgets", href: "/#metrics" },
  { name: "Developers", href: "/#developers" },
  { name: "Explore", href: "/explore" },
];

export function Navigation() {
  const [isScrolled, setIsScrolled] = useState(false);
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
  const [closingCtaInView, setClosingCtaInView] = useState(false);
  // Only the homepage has a hero with its own "Start free"; elsewhere the header is the CTA.
  const hasHeroCta = usePathname() === "/";

  useEffect(() => {
    const handleScroll = () => setIsScrolled(window.scrollY > 20);
    window.addEventListener("scroll", handleScroll);
    return () => window.removeEventListener("scroll", handleScroll);
  }, []);

  /*
   * The page offers the same call to action in three places: the hero at the top, this header
   * once you scroll, and the closing section at the bottom. Only ever one of them should be on
   * screen - so the header's button waits for the hero to leave, and steps aside again when the
   * closing section arrives.
   */
  useEffect(() => {
    const closing = document.getElementById("get-started");
    if (!closing) return;
    const observer = new IntersectionObserver(
      ([entry]) => setClosingCtaInView(Boolean(entry?.isIntersecting)),
      { threshold: 0.2 },
    );
    observer.observe(closing);
    return () => observer.disconnect();
  }, []);

  const showHeaderCta = (isScrolled || !hasHeroCta) && !closingCtaInView;

  return (
    <header
      className={`fixed top-0 left-0 right-0 z-50 transition-all duration-500 ${
        isScrolled || isMobileMenuOpen ? "bg-background/95 backdrop-blur-xl border-b border-border/50" : "bg-transparent"
      }`}
    >
      <nav className="max-w-7xl mx-auto px-6 lg:px-8">
        <div className="flex items-center justify-between h-20">
          <Link href="/" className="flex items-center" aria-label="KIO home">
            <KioMark className="text-xl" />
          </Link>

          <div className="hidden md:flex items-center gap-1">
            {navLinks.map((link) => (
              <a
                key={link.name}
                href={link.href}
                className="px-4 py-2 text-sm text-muted-foreground hover:text-foreground transition-colors duration-200 rounded-lg hover:bg-secondary/50"
              >
                {link.name}
              </a>
            ))}
          </div>

          <div className="hidden md:flex items-center gap-3">
            <SignedOut>
              <Button variant="ghost" size="sm" className="text-muted-foreground" asChild>
                <Link href="/sign-in">Sign in</Link>
              </Button>
              {/*
                The hero already shows "Start free" above the fold; two of the same button on
                one screen is noise. This one takes over once the hero has scrolled away, so
                the call to action is still always one click from anywhere on the page.
              */}
              <Button
                size="sm"
                className={`bg-foreground hover:bg-foreground/90 text-background transition-opacity duration-300 ${
                  showHeaderCta ? "opacity-100" : "pointer-events-none opacity-0"
                }`}
                aria-hidden={!showHeaderCta}
                tabIndex={showHeaderCta ? undefined : -1}
                asChild
              >
                <Link href="/sign-up">Start free</Link>
              </Button>
            </SignedOut>
            <SignedIn>
              <Button
                size="sm"
                className={`bg-foreground hover:bg-foreground/90 text-background transition-opacity duration-300 ${
                  showHeaderCta ? "opacity-100" : "pointer-events-none opacity-0"
                }`}
                aria-hidden={!showHeaderCta}
                tabIndex={showHeaderCta ? undefined : -1}
                asChild
              >
                <Link href="/dashboard">Open dashboard</Link>
              </Button>
            </SignedIn>
          </div>

          <button
            onClick={() => setIsMobileMenuOpen(!isMobileMenuOpen)}
            className="md:hidden p-2 rounded-lg hover:bg-secondary/50 transition-colors"
            aria-label="Toggle menu"
          >
            {isMobileMenuOpen ? <X className="w-6 h-6" /> : <Menu className="w-6 h-6" />}
          </button>
        </div>

        <div className={`md:hidden overflow-hidden transition-all duration-300 ${isMobileMenuOpen ? "max-h-[500px] pb-6" : "max-h-0"}`}>
          <div className="flex flex-col gap-2 pt-4 border-t border-border/50">
            {navLinks.map((link) => (
              <a
                key={link.name}
                href={link.href}
                onClick={() => setIsMobileMenuOpen(false)}
                className="px-4 py-3 text-muted-foreground hover:text-foreground hover:bg-secondary/50 rounded-lg transition-colors"
              >
                {link.name}
              </a>
            ))}
            <div className="flex flex-col gap-2 pt-4 mt-2 border-t border-border/50">
              <SignedOut>
                <Button variant="ghost" className="justify-start text-muted-foreground" asChild>
                  <Link href="/sign-in">Sign in</Link>
                </Button>
                <Button className="bg-primary hover:bg-primary/90 text-primary-foreground" asChild>
                  <Link href="/sign-up">Start free</Link>
                </Button>
              </SignedOut>
              <SignedIn>
                <Button className="bg-primary hover:bg-primary/90 text-primary-foreground" asChild>
                  <Link href="/dashboard">Open dashboard</Link>
                </Button>
              </SignedIn>
            </div>
          </div>
        </div>
      </nav>
    </header>
  );
}
