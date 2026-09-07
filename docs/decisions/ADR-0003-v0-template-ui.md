# ADR-0003: Adopt the v0-generated "Nexus" UI system as KIO's visual layer

- **Status:** Accepted (supersedes ADR-0002 palette)
- **Date:** 2026-09-04
- **Affects:** `frontend/src/app/globals.css`, `frontend/src/app/layout.tsx`, `frontend/src/components/landing/*`, Design v1.0 §6

## Context

The product owner generated a full landing-page project with v0.dev ("Nexus SaaS AI Platform") and
asked for KIO to use exactly that UI, with all content and behaviour adapted to KIO's niche. The
project is the owner's own generated output (no third-party brand assets), so reusing it wholesale is
appropriate.

## Decision

- The template's **token system** (oklch CSS variables, `.dark` class, shadcn-style `@theme inline`
  mapping), **fonts** (Inter body, JetBrains Mono code, Geist Pixel Line headings) and **utilities**
  (`card-shadow`, `grid-pattern`, `glow`, `noise-bg`, `text-gradient`, `tw-animate-css`) become KIO's
  global design layer. KIO's older token names (`--color-ink`, `--color-surface`, `--color-line`, …)
  are kept as aliases onto the same palette so the dashboard and auth screens restyle automatically.
- The landing page is the template's section set 1:1 — navigation, hero, features, how-it-works,
  infrastructure, metrics, integrations, security, developers, CTA, footer — including its ASCII canvas
  animations (wave, cube, torus, DNA, sphere). Every string, number and code sample is KIO's own.
- Template code ported into `src/components/landing/` was tightened to the repo's strict TypeScript
  settings (`noUncheckedIndexedAccess`) and lint rules; two template bugs were fixed on the way
  (`AsciiCube` rendered `null`; the clock caused a hydration mismatch).
- The original template folder stays gitignored as a design reference only.

## Consequences

- Design v1.0 §6 colour/typography tables are superseded by `globals.css` (source of truth).
- Honest-content rule preserved: no fabricated customers, certifications, uptime or usage numbers -
  metrics shown are the SRS/PRD engineering budgets and free-tier limits.
- New runtime deps: `geist`, `tw-animate-css`, `class-variance-authority`, `@radix-ui/react-slot`.
