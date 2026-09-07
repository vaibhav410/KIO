import { PageHeader } from "@/components/layout/app-shell";

export const metadata = { title: "Security" };

const boundaries: [string, string, string][] = [
  ["GitHub tokens", "Fernet-encrypted at rest; never logged, never sent to a model, never reach the browser", "FR-A2 · NFR-5"],
  ["Login", "Clerk RS256 session JWTs verified against the tenant JWKS on every request", "FR-A1"],
  ["Repository changes", "No code path commits, pushes or opens a pull request - the capability does not exist", "NFR-7"],
  ["Verification sandbox", "Only the repository's own test command, ephemeral workspace, empty environment", "NFR-6"],
  ["AI output", "Schema-validated; hallucinated paths dropped; labelled until a human approves", "NFR-12"],
  ["Audit trail", "Every connect, disconnect, approval and verification is recorded with actor + time", "Design §3.1"],
];

export default function SecurityPage() {
  return (
    <div className="space-y-6">
      <PageHeader title="Security" description="The boundaries KIO enforces in code. Where a feature and a security rule conflict, the rule wins." />
      <ul className="divide-y divide-line overflow-hidden rounded-card border border-line bg-card">
        {boundaries.map(([title, body, ref]) => (
          <li key={title} className="grid gap-1 px-5 py-4 md:grid-cols-[180px_1fr_110px] md:items-start">
            <p className="text-sm font-medium text-ink">{title}</p>
            <p className="text-sm text-ink-muted">{body}</p>
            <p className="font-mono text-[11px] text-ink-muted md:text-right">{ref}</p>
          </li>
        ))}
      </ul>
      <p className="font-mono text-[11px] text-ink-muted">
        Found a security issue? Open a private security advisory on the repository - never a public issue.
      </p>
    </div>
  );
}
