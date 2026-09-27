import { Github } from "lucide-react";
import Link from "next/link";

import { KioMark } from "@/components/layout/kio-mark";
import { AUTHOR, GITHUB_URL } from "@/lib/brand";

/**
 * Every link here goes somewhere different. The old "Roadmap" column pointed three of its
 * four entries at #features, and "Security" pointed at an anchor that did not exist.
 */
const footerLinks: Record<string, { name: string; href: string }[]> = {
  Product: [
    { name: "Platform", href: "/#features" },
    { name: "How it works", href: "/#how-it-works" },
    { name: "Budgets", href: "/#metrics" },
    { name: "Security", href: "/#security" },
    { name: "Connectors", href: "/#connectors" },
  ],
  // The backend's interactive /docs is switched off in production, so it is not linked here.
  Developers: [
    { name: "API", href: "/#developers" },
    { name: "Open-source explorer", href: "/explore" },
    { name: "Privacy", href: "/privacy" },
  ],
};

export function FooterSection() {
  return (
    <footer className="relative border-t border-border">
      <div className="max-w-7xl mx-auto px-6 lg:px-8">
        <div className="py-16">
          <div className="grid grid-cols-2 gap-8 md:grid-cols-4">
            <div className="col-span-2">
              <Link href="/" className="mb-6 inline-flex items-center">
                <KioMark className="text-lg" />
              </Link>
              <p className="text-sm text-muted-foreground leading-relaxed mb-6">
                AI engineering intelligence and open-source contribution platform. Context-aware review,
                verified fixes, human approval.
              </p>
              <a
                href={GITHUB_URL}
                target="_blank"
                rel="noreferrer"
                aria-label={`${AUTHOR} on GitHub`}
                className="inline-flex items-center gap-2 text-sm text-muted-foreground transition-colors hover:text-foreground"
              >
                <Github className="w-5 h-5" aria-hidden /> GitHub
              </a>
            </div>

            {Object.entries(footerLinks).map(([title, links]) => (
              <div key={title}>
                <h3 className="text-sm font-medium mb-4">{title}</h3>
                <ul className="space-y-3">
                  {links.map((link) => (
                    <li key={link.name}>
                      <Link href={link.href} className="text-sm text-muted-foreground hover:text-foreground transition-colors">
                        {link.name}
                      </Link>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>

        <div className="py-6 border-t border-border flex flex-col md:flex-row items-center justify-between gap-4">
          <p className="text-sm text-muted-foreground">
            © 2026 KIO. Made by{" "}
            <a href={GITHUB_URL} target="_blank" rel="noreferrer" className="hover:text-foreground">
              {AUTHOR}
            </a>
            .
          </p>
          <div className="flex items-center gap-4 text-sm text-muted-foreground">
            <span className="flex items-center gap-2">
              <span className="w-1.5 h-1.5 rounded-full bg-primary" />
              free-tier by design
            </span>
          </div>
        </div>
      </div>
    </footer>
  );
}
