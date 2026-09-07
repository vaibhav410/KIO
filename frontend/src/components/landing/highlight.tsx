import type { ReactNode } from "react";

/**
 * Deterministic single-line syntax highlighter. Tokenizes once (comment, string, keyword,
 * member, punctuation, text) and emits React spans - identical on server and client, no HTML
 * injection, no regex re-matching of previously inserted markup.
 */
const DEFAULT_KEYWORDS = new Set(["import", "from", "const", "let", "await", "for", "of", "return", "new", "if"]);

type Token = { kind: "comment" | "string" | "keyword" | "member" | "punct" | "text"; value: string };

export function tokenize(line: string, keywords: Set<string> = DEFAULT_KEYWORDS): Token[] {
  const tokens: Token[] = [];
  let i = 0;
  let buf = "";
  const flush = () => {
    if (buf) tokens.push({ kind: "text", value: buf });
    buf = "";
  };
  while (i < line.length) {
    const ch = line[i] ?? "";
    // line comment
    if (ch === "/" && line[i + 1] === "/") {
      flush();
      tokens.push({ kind: "comment", value: line.slice(i) });
      break;
    }
    // strings (', ", `)
    if (ch === "'" || ch === '"' || ch === "`") {
      flush();
      let j = i + 1;
      while (j < line.length && line[j] !== ch) j++;
      tokens.push({ kind: "string", value: line.slice(i, j + 1) });
      i = j + 1;
      continue;
    }
    // identifiers / member access
    if (/[A-Za-z_$]/.test(ch)) {
      let j = i;
      while (j < line.length && /[A-Za-z0-9_$]/.test(line[j] ?? "")) j++;
      const word = line.slice(i, j);
      const isMember = i > 0 && line[i - 1] === ".";
      flush();
      tokens.push({ kind: keywords.has(word) ? "keyword" : isMember ? "member" : "text", value: word });
      i = j;
      continue;
    }
    if ("{}()[]:,".includes(ch)) {
      flush();
      tokens.push({ kind: "punct", value: ch });
      i++;
      continue;
    }
    buf += ch;
    i++;
  }
  flush();
  return tokens;
}

const classes: Record<Token["kind"], string | undefined> = {
  comment: "text-muted-foreground/50",
  string: "text-green-400",
  keyword: "text-primary",
  member: "text-foreground",
  punct: "text-muted-foreground/70",
  text: undefined,
};

export function highlightLine(line: string, keywords?: Set<string>): ReactNode {
  return tokenize(line, keywords).map((t, idx) =>
    classes[t.kind] ? (
      <span key={idx} className={classes[t.kind]}>
        {t.value}
      </span>
    ) : (
      <span key={idx}>{t.value}</span>
    ),
  );
}
