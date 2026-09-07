# ADR-0002: Dark-first design tokens (replaces Design v1.0 §6 palette)

- **Status:** Accepted
- **Date:** 2026-09-04
- **Affects:** Technical Design v1.0 §6.2–6.3, CLAUDE.md "Stack & layout", `frontend/src/app/globals.css`

## Context

Design v1.0 specified a light theme: primary indigo `#4F46E5`, Inter + JetBrains Mono, 8px cards.
The product owner extracted design tokens from coderabbit.ai and asked for KIO to adopt that visual
language: a dark, warm-black ground with a green primary, yellow secondary, and Geist typography.

Colour values, typeface choices, radii and shadow recipes are not protected expression; CodeRabbit's
logo, mascot, illustrations, copy and customer logos are, and were **not** used (the downloaded SVG
folder is gitignored and unreferenced).

## Decision

Adopt a dark-first token set. Token *names* are unchanged so components keep working:

| Token | Old | New |
|---|---|---|
| `--color-surface` (page) | #F8FAFC | #1A181D |
| `--color-card` | #FFFFFF | #221F26 |
| `--color-line` | #E2E8F0 | #2F2B35 |
| `--color-ink` (text) | #0B1220 | #FFFFFF |
| `--color-ink-muted` | #5B6472 | #B5B2B9 |
| `--color-ink-inverse` (text on primary) | — | #1A181D |
| `--color-primary` | #4F46E5 | #30A46C |
| `--color-primary-strong` (hover) | #3730A3 | #19D59E |
| `--color-secondary` (accent eyebrows) | — | #FFC53D |
| `--color-sev-high / medium / low` | #DC2626 / #D97706 / #2563EB | #E54666 / #FFC53D / #AAA3AE |
| `--color-success` | #059669 | #19D59E |
| Deep section ground (`.bg-grid-dark`) | ink | #113B29 |
| Fonts | Inter / JetBrains Mono | Geist / Geist Mono (OFL, via next/font) |
| Radius | 8 / 6 px | 6 / 4 px, pills for CTAs |

Severity is still conveyed by icon + text, never colour alone (NFR-11). Contrast targets stay WCAG AA;
primary buttons use dark text on green (≈6:1) rather than white on green.

## Consequences

- Design v1.0 §6.2/6.3 tables updated to these values; PDF re-rendered.
- CLAUDE.md token line updated. Dark mode is now the only mode in v1.0 (the light theme is dropped).
- Clerk components are themed through `appearance.variables` to match.
