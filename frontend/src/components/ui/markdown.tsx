import type { ReactNode } from "react";

import { highlightLine } from "@/components/landing/highlight";

/** Inline emphasis, code spans and links for the Markdown subset KIO generates. */
function inline(text: string, key: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const pattern = /(`[^`]+`)|(\*\*[^*]+\*\*)|(\[[^\]]+\]\(https?:\/\/[^)\s]+\))/g;
  let last = 0;
  let match: RegExpExecArray | null;
  let i = 0;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > last) nodes.push(text.slice(last, match.index));
    const token = match[0];
    if (token.startsWith("`")) {
      nodes.push(
        <code key={`${key}-c${i}`} className="rounded bg-white/8 px-1 py-0.5 font-mono text-[0.9em] text-ink">
          {token.slice(1, -1)}
        </code>,
      );
    } else if (token.startsWith("**")) {
      nodes.push(<strong key={`${key}-b${i}`} className="font-semibold text-ink">{token.slice(2, -2)}</strong>);
    } else {
      const label = token.slice(1, token.indexOf("]"));
      const href = token.slice(token.indexOf("(") + 1, -1);
      nodes.push(
        <a key={`${key}-a${i}`} href={href} target="_blank" rel="noreferrer" className="text-primary hover:underline">
          {label}
        </a>,
      );
    }
    last = match.index + token.length;
    i += 1;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

/**
 * Renders the Markdown that KIO itself produces (headings, tables, lists, fenced code,
 * block quotes, rules). Deliberately not a general Markdown engine: it accepts only the
 * constructs the generators emit, so nothing arbitrary is ever turned into markup.
 */
export function Markdown({ source, className = "" }: { source: string; className?: string }) {
  const lines = source.split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;
  let listItems: string[] = [];

  const flushList = () => {
    if (!listItems.length) return;
    const items = listItems;
    listItems = [];
    blocks.push(
      <ul key={`ul-${blocks.length}`} className="my-2 space-y-1 pl-4">
        {items.map((item, n) => (
          <li key={n} className="list-disc text-[13px] leading-6 text-ink-muted marker:text-ink-muted/60">
            {inline(item, `li-${blocks.length}-${n}`)}
          </li>
        ))}
      </ul>,
    );
  };

  while (i < lines.length) {
    const line = lines[i] ?? "";
    const trimmed = line.trim();

    if (trimmed.startsWith("```")) {
      flushList();
      i += 1;
      const code: string[] = [];
      while (i < lines.length && !(lines[i] ?? "").trim().startsWith("```")) {
        code.push(lines[i] ?? "");
        i += 1;
      }
      i += 1;
      blocks.push(
        <pre key={`pre-${blocks.length}`} className="my-3 overflow-x-auto rounded-control border border-line bg-surface px-3 py-2 font-mono text-[12px] leading-5">
          {code.map((c, n) => (
            <div key={n}>{highlightLine(c)}</div>
          ))}
        </pre>,
      );
      continue;
    }

    const next = (lines[i + 1] ?? "").trim();
    if (trimmed.startsWith("|") && next.startsWith("|") && /^[|\-: ]+$/.test(next)) {
      flushList();
      const headers = trimmed.slice(1, -1).split("|").map((c) => c.trim());
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && (lines[i] ?? "").trim().startsWith("|")) {
        rows.push((lines[i] ?? "").trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim()));
        i += 1;
      }
      blocks.push(
        <div key={`tbl-${blocks.length}`} className="my-3 overflow-x-auto">
          <table className="w-full border-collapse text-[12px]">
            <thead>
              <tr>
                {headers.map((h, n) => (
                  <th key={n} className="border border-line bg-surface px-2 py-1 text-left font-medium text-ink">
                    {inline(h, `th-${blocks.length}-${n}`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, r) => (
                <tr key={r}>
                  {headers.map((_, c) => (
                    <td key={c} className="border border-line px-2 py-1 align-top text-ink-muted">
                      {inline(row[c] ?? "", `td-${blocks.length}-${r}-${c}`)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    if (!trimmed) {
      flushList();
      i += 1;
      continue;
    }
    if (trimmed.startsWith("#")) {
      flushList();
      const level = trimmed.length - trimmed.replace(/^#+/, "").length;
      const text = trimmed.slice(level).trim();
      const size = level === 1 ? "text-[18px] font-semibold" : level === 2 ? "mt-4 text-[15px] font-semibold" : "mt-3 text-[13px] font-semibold";
      blocks.push(
        <p key={`h-${blocks.length}`} className={`${size} text-ink`}>
          {inline(text, `h-${blocks.length}`)}
        </p>,
      );
    } else if (trimmed.startsWith(">")) {
      flushList();
      blocks.push(
        <p key={`q-${blocks.length}`} className="my-2 border-l-2 border-primary/50 bg-primary-soft px-3 py-2 text-[12px] leading-5 text-ink">
          {inline(trimmed.replace(/^>\s?/, ""), `q-${blocks.length}`)}
        </p>,
      );
    } else if (trimmed === "---" || trimmed === "***") {
      flushList();
      blocks.push(<hr key={`hr-${blocks.length}`} className="my-4 border-line" />);
    } else if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
      listItems.push(trimmed.slice(2));
    } else {
      flushList();
      blocks.push(
        <p key={`p-${blocks.length}`} className="my-2 text-[13px] leading-6 text-ink-muted">
          {inline(trimmed, `p-${blocks.length}`)}
        </p>,
      );
    }
    i += 1;
  }
  flushList();
  return <div className={className}>{blocks}</div>;
}
