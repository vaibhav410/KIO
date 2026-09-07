"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { Check, Download, ExternalLink, FlaskConical, GitBranch, Loader2, Wand2, X } from "lucide-react";
import { useEffect, useState } from "react";

import { highlightLine } from "@/components/landing/highlight";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Notice } from "@/components/ui/notice";
import { RunReviewButton } from "@/components/pulls/run-review-button";
import { ApiError } from "@/lib/api";
import type { Finding, Fix, FixList, Job, Verification } from "@/lib/types";
import { useApi } from "@/lib/use-api";

const verdictTone: Record<string, "success" | "warning" | "danger" | "neutral"> = {
  PASS: "success",
  PASS_WITH_PRE_EXISTING_FAILURES: "success",
  PARTIAL: "warning",
  FAIL: "danger",
  NEEDS_MANUAL: "neutral",
};
const verdictLabel = (v: string) => v.replaceAll("_", " ").toLowerCase();
const stageLabel: Record<string, string> = {
  ai_fix: "1 · AI fix",
  patch_validation: "2 · Patch validation",
  static_checks: "3 · Static checks",
  baseline_tests: "4 · Baseline tests",
  patch_and_tests: "5 · Patch + tests",
  regression_check: "6 · Regression check",
  ai_rereview: "7 · AI re-review",
  verdict: "8 · Verdict",
};
const stageMark: Record<string, string> = { pass: "text-success", fail: "text-sev-high", na: "text-sev-medium", skip: "text-ink-muted" };

function DiffView({ diff }: { diff: string }) {
  return (
    <pre className="max-h-72 overflow-auto rounded-control border border-line bg-surface font-mono text-[12px] leading-5">
      {diff.split("\n").map((l, i) => {
        const cls = l.startsWith("+++") || l.startsWith("---") || l.startsWith("diff ") ? "text-ink-muted" : l.startsWith("@@") ? "bg-white/5 text-ink-muted" : l.startsWith("+") ? "bg-success/10 text-ink" : l.startsWith("-") ? "bg-sev-high/10 text-ink" : "text-ink";
        return <div key={i} className={`whitespace-pre px-3 ${cls}`}>{l.startsWith("+") || l.startsWith("-") ? l : highlightLine(l)}</div>;
      })}
    </pre>
  );
}

function VerificationView({ v }: { v: Verification }) {
  const c = v.comparison;
  return (
    <div className="space-y-2 rounded-control border border-line bg-surface p-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={verdictTone[v.verdict] ?? "neutral"}>{verdictLabel(v.verdict)}</Badge>
        <span className="font-mono text-[11px] text-ink-muted">
          {v.test_command ? `test command: ${v.test_command}` : "no test command detected"} · {(v.duration_ms / 1000).toFixed(1)}s · workspace {v.workspace_id ?? "-"} (destroyed)
        </span>
      </div>
      <ul className="grid gap-1 text-[12px] sm:grid-cols-2">
        {v.stages.map((s) => (
          <li key={s.stage} className="flex min-w-0 items-start gap-2">
            <span className={`font-mono ${stageMark[s.status] ?? "text-ink-muted"}`}>{s.status === "pass" ? "✓" : s.status === "fail" ? "✗" : s.status === "na" ? "?" : "–"}</span>
            <span className="text-ink">{stageLabel[s.stage] ?? s.stage}</span>
            <span className="min-w-0 break-words text-ink-muted">{s.detail}</span>
          </li>
        ))}
      </ul>
      {v.baseline && v.after ? (
        <div className="space-y-2 rounded-control border border-line bg-card p-3">
          <p className="eyebrow text-ink-muted">Test results</p>
          <div className="grid gap-3 sm:grid-cols-2">
            {([["Baseline", v.baseline], ["After fix", v.after]] as const).map(([label, t]) => (
              <div key={label}>
                <p className="text-[12px] font-medium text-ink">{label}</p>
                <p className="font-mono text-[11px] text-success">✓ {t.passed} passed</p>
                {t.failed + t.errors > 0 ? (
                  <p className="font-mono text-[11px] text-sev-medium">
                    ⚠ {t.failed + t.errors} failing
                    {label === "Baseline" ? " (pre-existing)" : ""}
                  </p>
                ) : (
                  <p className="font-mono text-[11px] text-ink-muted">no failures</p>
                )}
              </div>
            ))}
          </div>
          {c ? (
            <div className="border-t border-line pt-2">
              <p className="text-[12px] font-medium text-ink">Regression analysis</p>
              <ul className="mt-0.5 space-y-0.5 font-mono text-[11px]">
                <li className={c.counts.new_regressions ? "text-sev-high" : "text-success"}>
                  {c.counts.new_regressions ? "✗" : "✓"} {c.counts.new_regressions} new regression(s)
                </li>
                <li className={c.counts.new_errors ? "text-sev-high" : "text-success"}>
                  {c.counts.new_errors ? "✗" : "✓"} {c.counts.new_errors} new error(s)
                </li>
                <li className="text-ink-muted">
                  {c.counts.pre_existing_failures} pre-existing failure(s) — already failing before the fix, not caused by it
                </li>
                {c.counts.fixed_failures ? (
                  <li className="text-success">✓ {c.counts.fixed_failures} previously failing test(s) now pass</li>
                ) : null}
              </ul>
              {c.counts.new_regressions || c.counts.new_errors ? (
                <p className="mt-1 break-words font-mono text-[11px] text-sev-high">
                  {[...c.new_regressions, ...c.new_errors].slice(0, 5).join(", ")}
                </p>
              ) : null}
              {!c.precise ? (
                <p className="mt-1 text-[11px] text-ink-muted">{c.note}</p>
              ) : null}
            </div>
          ) : v.regressions.length ? (
            <p className="font-mono text-[11px] text-sev-high">regressions: {v.regressions.join(", ")}</p>
          ) : null}
        </div>
      ) : null}
      {v.rereview ? (
        <div className="space-y-1 text-[12px] text-ink">
          <p>
            <span className="font-medium">Re-review:</span>{" "}
            {v.rereview.original_issue_resolved ? "original issue resolved" : "original issue NOT confirmed resolved"}
            {v.rereview.reason ? ` — ${v.rereview.reason}` : ""}
          </p>
          {(
            [
              ["Introduced by this patch", v.rereview.introduced ?? v.rereview.new_issues, "text-sev-high"],
              ["Pre-existing, not caused by this patch", v.rereview.pre_existing ?? [], "text-ink-muted"],
            ] as const
          ).map(([label, issues, tone]) =>
            issues?.length ? (
              <div key={label}>
                <p className="text-ink-muted">{label}:</p>
                <ul className="mt-0.5 space-y-0.5">
                  {issues.map((i, n) => (
                    <li key={`${i.file_path}-${n}`} className={`flex flex-wrap gap-x-1.5 ${tone}`}>
                      <span className="font-mono text-[10px] uppercase">[{i.severity}]</span>
                      <span className="min-w-0">{i.title}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null,
          )}
          {!v.rereview.introduced?.length && !v.rereview.pre_existing?.length && !v.rereview.new_issues?.length ? (
            <p className="text-ink-muted">No new issues introduced by the patch.</p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

/**
 * Generate Fix → Verify (nine stages in the sandbox) → Accept / Reject → Download patch or push
 * to a kio/fix-* branch as a PR (ADR-0006). Every step is a click; nothing happens on its own.
 */
export function FixPanel({ finding, reviewId, repoId }: { finding: Finding; reviewId: string; repoId: string }) {
  const { request } = useApi();
  const [jobId, setJobId] = useState<string | null>(null);
  const [phase, setPhase] = useState<"generate" | "verify" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const fixes = useQuery({
    queryKey: ["fixes", reviewId],
    queryFn: () => request<FixList>(`/api/fixes?review_id=${reviewId}`),
    staleTime: 15_000,
  });
  const fix: Fix | undefined = fixes.data?.items.find((f) => f.finding_id === finding.id);

  const job = useQuery({
    queryKey: ["job", jobId],
    queryFn: () => request<Job>(`/api/jobs/${jobId}`),
    enabled: Boolean(jobId),
    refetchInterval: (q) => (q.state.data?.status === "done" || q.state.data?.status === "failed" ? false : 1000),
  });
  useEffect(() => {
    const j = job.data;
    if (!j) return;
    if (j.status === "done" || j.status === "failed") {
      if (j.status === "failed") setError(j.error ?? "Job failed");
      setJobId(null);
      setPhase(null);
      fixes.refetch();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.data]);

  const generate = useMutation({
    mutationFn: () => request<Job>("/api/fixes", { method: "POST", body: { finding_id: finding.id } }),
    onMutate: () => {
      setPhase("generate");
      setError(null);
    },
    onSuccess: (j) => (j.status === "done" || j.status === "failed" ? (setPhase(null), j.status === "failed" ? setError(j.error ?? "failed") : fixes.refetch()) : setJobId(j.id)),
    onError: (e) => {
      setPhase(null);
      setError(e instanceof ApiError ? e.message : "Could not start fix generation.");
    },
  });
  const verify = useMutation({
    mutationFn: () => request<Job>(`/api/fixes/${fix?.id}/verify`, { method: "POST" }),
    onMutate: () => {
      setPhase("verify");
      setError(null);
    },
    onSuccess: (j) => (j.status === "done" || j.status === "failed" ? (setPhase(null), j.status === "failed" ? setError(j.error ?? "failed") : fixes.refetch()) : setJobId(j.id)),
    onError: (e) => {
      setPhase(null);
      setError(e instanceof ApiError ? e.message : "Could not start verification.");
    },
  });
  const decide = useMutation({
    mutationFn: (action: "accept" | "reject" | "push") => request<Fix>(`/api/fixes/${fix?.id}/${action}`, { method: "POST" }),
    onSuccess: () => {
      setError(null);
      fixes.refetch();
    },
    onError: (e) => setError(e instanceof ApiError ? e.message : "Action failed."),
  });

  const pushedPrNumber = Number(fix?.pushed_pr_url?.split("/pull/")[1] ?? "") || null;
  const busy = phase !== null;
  const progress = job.data?.message ?? (phase === "generate" ? "generating" : phase === "verify" ? "verifying" : "");

  return (
    <div className="mt-3 space-y-3 border-t border-line pt-3">
      <div className="flex flex-wrap items-center gap-2">
        <p className="eyebrow text-ink-muted">Fix pipeline</p>
        {fix ? <Badge tone={fix.status === "pushed" ? "success" : fix.status === "accepted" ? "success" : fix.status === "rejected" ? "neutral" : "info"}>{fix.status}</Badge> : null}
        {fix?.latest_verdict ? <Badge tone={verdictTone[fix.latest_verdict] ?? "neutral"}>{verdictLabel(fix.latest_verdict)}</Badge> : null}
        {fix && !fix.apply_clean ? <Badge tone="warning">manual patch - review carefully</Badge> : null}
        <span className="ml-auto flex flex-wrap gap-2">
          {!fix || fix.status === "rejected" ? (
            <Button size="sm" loading={phase === "generate"} disabled={busy} onClick={() => generate.mutate()}>
              <Wand2 className="size-3.5" aria-hidden /> {fix ? "Regenerate fix" : "Generate fix"}
            </Button>
          ) : null}
          {fix && fix.status !== "pushed" && fix.status !== "rejected" ? (
            <Button size="sm" variant="secondary" loading={phase === "verify"} disabled={busy} onClick={() => verify.mutate()}>
              <FlaskConical className="size-3.5" aria-hidden /> {fix.verifications.length ? "Verify again" : "Verify in sandbox"}
            </Button>
          ) : null}
          {fix && fix.status === "verified" ? (
            <>
              <Button size="sm" onClick={() => decide.mutate("accept")} loading={decide.isPending} disabled={busy}><Check className="size-3.5" aria-hidden /> Accept</Button>
              <Button size="sm" variant="danger" onClick={() => decide.mutate("reject")} loading={decide.isPending} disabled={busy}><X className="size-3.5" aria-hidden /> Reject</Button>
            </>
          ) : null}
          {fix && fix.status === "draft" ? (
            <Button size="sm" variant="ghost" onClick={() => decide.mutate("reject")} disabled={busy}>Discard</Button>
          ) : null}
          {fix && (fix.status === "accepted" || fix.status === "pushed") ? (
            <a href={`/api/fixes/${fix.id}/patch`} onClick={(e) => { e.preventDefault(); void downloadPatch(fix); }} className="inline-flex h-8 items-center gap-1 rounded-control border border-line px-3 text-[13px] text-ink hover:bg-white/5">
              <Download className="size-3.5" aria-hidden /> Download patch
            </a>
          ) : null}
          {fix && fix.status === "accepted" && fix.apply_clean ? (
            <Button
              size="sm"
              loading={decide.isPending}
              disabled={busy}
              onClick={() => {
                if (window.confirm(`Push this fix to a new branch kio/fix-… and open a pull request against ${fix.base_ref ?? "the reviewed branch"}? KIO never touches the default branch and never merges.`)) decide.mutate("push");
              }}
            >
              <GitBranch className="size-3.5" aria-hidden /> Push as PR
            </Button>
          ) : null}
        </span>
      </div>

      {busy ? <p className="flex items-center gap-2 font-mono text-[11px] text-ink-muted"><Loader2 className="size-3 animate-spin" aria-hidden /> {progress}</p> : null}
      {error ? <Notice tone="danger">{error}</Notice> : null}

      {fix ? (
        <div className="space-y-3">
          {fix.rationale ? <p className="text-[13px] leading-5 text-ink">{fix.rationale}</p> : null}
          {fix.apply_error ? <Notice tone="warning" title="Patch does not apply cleanly">{fix.apply_error}</Notice> : null}
          {fix.diff ? <DiffView diff={fix.diff} /> : <p className="text-[12px] text-ink-muted">No diff was produced.</p>}
          <p className="font-mono text-[11px] text-ink-muted">
            {fix.affected_files.join(", ")} · {fix.model} · {fix.prompt_version} · {fix.tokens_prompt + fix.tokens_completion} tokens
            {fix.tests_note ? ` · ${fix.tests_note}` : ""}
          </p>
          {fix.verifications.length ? <VerificationView v={fix.verifications[fix.verifications.length - 1] as Verification} /> : null}
          {fix.status === "pushed" && fix.pushed_pr_url ? (
            <Notice tone="success" title={`Pushed to ${fix.pushed_branch}`}>
              <div className="space-y-2">
                <p>
                  <a href={fix.pushed_pr_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-primary hover:underline">
                    Open the pull request on GitHub <ExternalLink className="size-3" aria-hidden />
                  </a>
                  <span className="block font-mono text-[11px]">commit {fix.pushed_commit_sha?.slice(0, 7)} · merge it yourself when ready</span>
                </p>
                {pushedPrNumber ? (
                  <div className="space-y-1">
                    <RunReviewButton repoId={repoId} prNumber={pushedPrNumber} label="Re-review the fix PR" onError={setError} />
                    <p className="text-[12px] leading-5">Reviews the new commit, so the fix is checked the same way the original change was.</p>
                  </div>
                ) : null}
              </div>
            </Notice>
          ) : null}
        </div>
      ) : (
        <p className="text-[12px] text-ink-muted">Generate a patch for this finding, verify it in an ephemeral sandbox against the repository&apos;s own tests, then accept and push it as a pull request. Nothing runs or is written without your click.</p>
      )}
    </div>
  );

  async function downloadPatch(f: Fix) {
    try {
      const text = await request<string>(`/api/fixes/${f.id}/patch`, { raw: true });
      const url = URL.createObjectURL(new Blob([text], { type: "text/x-diff" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = `kio-fix-${f.id.slice(0, 8)}.patch`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not download the patch.");
    }
  }
}

