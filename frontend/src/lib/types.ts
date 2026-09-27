// Mirrors backend Pydantic schemas (SRS §5). Keep in sync with app/schemas/*.

/** A connected tool (Slack, Vercel). Never carries a credential - see ADR-0015. */
export interface Connection {
  provider: string;
  target_label: string | null;
  /** "oauth" (Connect button) or "manual" (pasted webhook / token, development only). */
  auth_method: string;
  /** active | pending_selection | reauth_required */
  status: string;
  account_name: string | null;
  selected_id: string | null;
  selected_name: string | null;
  enabled: boolean;
  connected_at: string;
  last_used_at: string | null;
  last_status: string | null;
  last_error: string | null;
}

export interface ConnectionsResponse {
  connections: Connection[];
  oauth_available: Record<string, boolean>;
}

export interface ConnectorResource {
  id: string;
  name: string;
  detail: string | null;
}

export interface Deployment {
  id: string;
  project: string;
  state: string;
  environment: string;
  created_at: string;
  url: string | null;
  inspector_url: string | null;
  commit_sha: string | null;
  commit_ref: string | null;
  commit_message: string | null;
  error_code: string | null;
  error_message: string | null;
  error_step: string | null;
  error_link: string | null;
  framework: string | null;
}

export interface DeploymentsResponse {
  items: Deployment[];
}

export interface SourceLocation {
  file: string;
  line: number | null;
  column: number | null;
}

/** KIO's evidence-based diagnosis of a failed deployment. See ADR-0015. */
export interface DeploymentAnalysis {
  status: "done" | "insufficient_evidence" | "failed";
  category: string | null;
  summary: string | null;
  likely_cause: string | null;
  confidence: "high" | "medium" | "low" | null;
  evidence: string[];
  source_location: SourceLocation | null;
  suggested_action: string | null;
  related_files: string[];
  llm_error: string | null;
  created_at: string;
}

export interface VercelStatus {
  project_name: string | null;
  production: Deployment | null;
  latest: Deployment | null;
}

export interface DeploymentMatch {
  connected: boolean;
  deployment: Deployment | null;
}

export interface GitHubConnection {
  login: string;
  avatar_url: string | null;
  scopes: string[];
  connected_at: string;
}

export interface Me {
  user: {
    id: string;
    clerk_user_id: string;
    email: string | null;
    display_name: string | null;
    created_at: string;
  };
  github: GitHubConnection | null;
}

export interface Repository {
  id: string;
  github_repo_id: number;
  owner: string;
  name: string;
  full_name: string;
  private: boolean;
  default_branch: string;
  html_url: string;
  description: string | null;
  language: string | null;
  analysis_status: "none" | "queued" | "running" | "done" | "failed" | string;
  last_synced_at: string | null;
  created_at: string;
}

export interface AvailableRepo {
  github_repo_id: number;
  owner: string;
  name: string;
  full_name: string;
  private: boolean;
  html_url: string;
  description: string | null;
  language: string | null;
  default_branch: string;
  updated_at: string | null;
  connected: boolean;
}

export interface AvailableReposPage {
  items: AvailableRepo[];
  page: number;
  per_page: number;
  has_more: boolean;
}

export interface Health {
  status: "ok" | "degraded";
  version: string;
  env: string;
  checks: Record<string, string>;
  breakers: Record<string, string>;
}

/* ---------------------------------------------------------------- public explorer (FR-F) */

export type NodeRole = "root" | "frontend" | "backend" | "tests" | "docs" | "infra" | "config" | "source";

export interface MindMapNode {
  id: string;
  label: string;
  type: "root" | "dir" | "file" | "files";
  role: NodeRole | string;
  files: number;
  depth: number;
  path: string;
  language?: string | null;
}

export interface MindMapEdge {
  source: string;
  target: string;
}

export interface MindMap {
  version: number;
  nodes: MindMapNode[];
  edges: MindMapEdge[];
  meta: { node_limit: number; truncated: boolean };
}

export interface RepoStructure {
  version: number;
  repo: {
    full_name: string | null;
    description: string | null;
    default_branch: string;
    stars: number;
    forks: number;
    open_issues: number;
    license: string | null;
    topics: string[];
    primary_language: string | null;
    html_url: string | null;
    pushed_at: string | null;
  };
  stats: { files: number; dirs: number; root_files: number; max_depth: number; truncated: boolean };
  languages: { name: string; bytes: number; percent: number }[];
  frameworks: string[];
  top_level: { path: string; files: number; role: string; depth: number }[];
  key_files: string[];
  generated_at: string;
}

export type Difficulty = "beginner" | "intermediate" | "advanced";

export interface Opportunity {
  number: number;
  title: string;
  issue_url: string;
  difficulty: Difficulty;
  skills_tags: string[];
  labels: string[];
  reason: string | null;
  comments: number;
  created_at: string | null;
  /** Which of the requested skills this issue matched, and how many (FR-F5). */
  matched_skills?: string[];
  match_score?: number;
  has_guidance?: boolean;
}

/** One step of the deterministic contribution plan (FR-F6). */
export interface GuidanceStep {
  id: string;
  title: string;
  /** KIO's own text, always present. */
  detail: string;
  /** The model's issue-specific note; empty when no model was reachable. */
  note: string;
  commands: string[];
  paths: string[];
  links: string[];
}

export interface Guidance {
  version: number;
  prompt_version: string | null;
  ai_generated: boolean;
  issue: { number: number; title: string; url: string; difficulty: Difficulty; reason: string | null };
  repo: { full_name: string; html_url: string; default_branch: string };
  summary: string;
  where_to_look: string[];
  areas: { path: string; role: string; files: number }[];
  steps: GuidanceStep[];
  pitfalls: string[];
  questions: string[];
  generated_at: string;
}

export interface GuidanceResponse {
  repo_url: string;
  cached: boolean;
  guidance: Guidance;
}

export interface PublicAnalysis {
  repo_url: string;
  owner: string;
  name: string;
  cached: boolean;
  cached_at: string;
  structure: RepoStructure;
  mind_map: MindMap;
  opportunities: Opportunity[];
  opportunity_summary: Record<Difficulty | "total", number>;
}

/* ---------------------------------------------------------------- phase 2: jobs, analysis, context */

export type JobStatus = "queued" | "running" | "done" | "failed";

export interface Job {
  id: string;
  kind: string;
  status: JobStatus;
  progress: number;
  message: string | null;
  target_type: string | null;
  target_id: string | null;
  result: Record<string, unknown> | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface AnalysisStats {
  files: number;
  parsed: number;
  languages: Record<string, number>;
  frameworks: string[];
  routes: number;
  defs: number;
  edges: number;
  parse_errors: number;
}

export interface AnalysisSummary {
  repo_id: string;
  status: string;
  error: string | null;
  ref: string | null;
  generated_at: string | null;
  last_synced_at: string | null;
  stats: AnalysisStats | null;
  test_command: string | null;
  test_command_source: string | null;
  key_files: string[];
  routes: { method: string; path: string; handler: string; line: number }[];
  caps: { truncated: boolean; reason: string | null; degraded: string[] } | null;
  roles: Record<string, number>;
  top_dirs: { path: string; files: number }[];
  mind_map: MindMap | null;
}

export interface ContextCandidate {
  path: string;
  weight: number;
  reason: string;
  via: string;
  role: string;
  size: number;
}

export interface ContextBudgetItem {
  path: string;
  mode: "full" | "signatures" | "not_sent";
  tokens: number;
  weight: number;
  reason: string;
  note: string | null;
}

export interface ContextResult {
  pr: { number: number; title: string | null; head_sha: string; base_ref: string | null; changed_files: number; html_url: string | null };
  changed: { path: string; status: string; excluded: boolean; added: number; removed: number; symbols: { name: string; kind: string; line: number; end_line: number }[] }[];
  candidates: ContextCandidate[];
  budget: {
    slots: { system: number; diff: number; context: number; context_budget: number; response: number };
    total_request_tokens: number;
    diff_split_required: boolean;
    quality: string;
    items: ContextBudgetItem[];
  };
  context_quality: "full" | "degraded";
  analysis_ref: string | null;
  context_text: string;
}

/* ---------------------------------------------------------------- phase 3: reviews + findings */

export type ReviewStatus = "draft" | "approved" | "rejected" | "posted";
export type Severity = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW" | "INFO";

export interface Finding {
  id: string;
  file_path: string;
  line_number: number | null;
  severity: Severity;
  issue_type: string;
  title: string;
  explanation: { what?: string; where?: string; why?: string; impact?: string };
  evidence: string[];
  suggested_fix: string | null;
  needs_verification: boolean;
  status: "open" | "needs_verification" | "resolved" | "dismissed";
  created_at: string;
  source: "ai" | "static" | string;
  rule: string | null;
  start_line: number | null;
  end_line: number | null;
  problematic_code: string | null;
  /** Corrected replacement for start_line..end_line. "" means delete those lines; null = no concrete fix. */
  fixed_code: string | null;
}

export interface Review {
  id: string;
  repo_id: string;
  pr_number: number | null;
  target_kind: "pr" | "repo" | string;
  scope: { mode: string; paths?: string[]; commits?: number; skipped?: string[]; base_sha?: string; head_sha?: string } | null;
  pr_title: string | null;
  pr_url: string | null;
  head_sha: string | null;
  status: ReviewStatus;
  summary: string | null;
  model: string | null;
  prompt_version: string | null;
  context_quality: string | null;
  tokens_prompt: number;
  tokens_completion: number;
  dropped_findings: number;
  approved_at: string | null;
  posted_at: string | null;
  posted_comment_url: string | null;
  created_at: string;
  findings: Finding[];
  counts: Record<string, number>;
  llm_error: string | null;
  static_findings: number;
  verdict: string;
  testing: string;
  positives: string[];
  context: { candidates: ContextCandidate[]; budget: ContextResult["budget"]; changed: ContextResult["changed"] } | null;
}

export interface ReviewList {
  items: Review[];
  stats: { reviews: number; findings: number; high: number; posted: number; drafts: number };
}

export interface Pull {
  number: number;
  title: string;
  author: string | null;
  head_sha: string | null;
  updated_at: string | null;
  html_url: string | null;
  draft: boolean;
  changed_files: number | null;
  latest_review_id: string | null;
  latest_review_status: string | null;
}

/* ---------------------------------------------------------------- pull-request inbox */

export interface PullItem {
  repo_full_name: string;
  repo_id: string | null;
  connected: boolean;
  analysis_status: string | null;
  number: number;
  title: string;
  author: string | null;
  state: "open" | "closed" | string;
  merged: boolean;
  draft: boolean;
  head_sha: string | null;
  updated_at: string | null;
  html_url: string | null;
  source: "connected" | "github" | string;
  latest_review_id: string | null;
  latest_review_status: string | null;
}

export interface PullInbox {
  items: PullItem[];
  connected_repos: number;
  github_search_error: string | null;
}

export interface PullFile {
  path: string;
  status: string;
  additions: number;
  deletions: number;
  has_patch: boolean;
}

export interface PullDetail {
  repo_id: string;
  repo_full_name: string;
  analysis_status: string | null;
  number: number;
  title: string;
  body: string | null;
  author: string | null;
  state: string;
  merged: boolean;
  merged_at: string | null;
  draft: boolean;
  base_ref: string | null;
  head_ref: string | null;
  head_sha: string | null;
  html_url: string | null;
  additions: number;
  deletions: number;
  changed_files: number;
  updated_at: string | null;
  files: PullFile[];
  latest_review_id: string | null;
  latest_review_status: string | null;
}

/* ---------------------------------------------------------------- repository-level review */

export interface Hotspot {
  path: string;
  score: number;
  size: number;
  reason: string;
}

export interface Hotspots {
  items: Hotspot[];
  max_files: number;
}

/* ---------------------------------------------------------------- reviewed code (live from GitHub) */

export interface ReviewFile {
  path: string;
  status: string;
  additions: number;
  deletions: number;
  patch: string | null;
  content: string | null;
  truncated: boolean;
  binary: boolean;
  size: number;
  html_url: string | null;
}

export interface ReviewFiles {
  ref: string;
  source: "pr" | "compare" | "files" | string;
  repo_html_url: string | null;
  items: ReviewFile[];
}

/* ---------------------------------------------------------------- fix pipeline (FR-D, ADR-0006) */

export interface VerificationStage {
  stage: string;
  status: "pass" | "fail" | "na" | "skip" | string;
  detail: string;
  new?: { file_path: string; rule: string; title: string; severity: string }[];
  regressions?: string[];
  counts?: Record<string, unknown>;
}

export interface TestCountsOut {
  passed: number;
  failed: number;
  errors: number;
  skipped: number;
  failing: string[];
  parser: string | null;
  complete?: boolean;
  results?: Record<string, string>;
}

/** Baseline vs after, classified per test. Pre-existing failures are never blamed on the fix. */
export interface TestComparison {
  unchanged_pass: number;
  fixed_failures: string[];
  pre_existing_failures: string[];
  new_regressions: string[];
  new_errors: string[];
  counts: {
    unchanged_pass: number;
    fixed_failures: number;
    pre_existing_failures: number;
    new_regressions: number;
    new_errors: number;
  };
  precise: boolean;
  note: string;
}

export interface ReviewIssue {
  severity: string;
  title: string;
  file_path: string;
  line_number: number | null;
  what: string;
}

export interface Verification {
  id: string;
  verdict: "PASS" | "PARTIAL" | "FAIL" | "NEEDS_MANUAL" | string;
  stages: VerificationStage[];
  test_command: string | null;
  baseline: TestCountsOut | null;
  after: TestCountsOut | null;
  regressions: string[];
  comparison: TestComparison | null;
  rereview: {
    original_issue_resolved: boolean;
    reason: string;
    new_issues: ReviewIssue[];
    introduced?: ReviewIssue[];
    pre_existing?: ReviewIssue[];
    counts?: { introduced: number; pre_existing: number };
  } | null;
  output: string;
  workspace_id: string | null;
  duration_ms: number;
  created_at: string;
}

export interface Fix {
  id: string;
  finding_id: string;
  review_id: string;
  status: "draft" | "verified" | "accepted" | "rejected" | "pushed" | string;
  diff: string;
  affected_files: string[];
  rationale: string | null;
  tests_note: string | null;
  apply_clean: boolean;
  apply_error: string | null;
  model: string | null;
  prompt_version: string | null;
  tokens_prompt: number;
  tokens_completion: number;
  base_ref: string | null;
  head_sha: string | null;
  accepted_at: string | null;
  rejected_at: string | null;
  pushed_branch: string | null;
  pushed_commit_sha: string | null;
  pushed_pr_url: string | null;
  pushed_at: string | null;
  created_at: string;
  verifications: Verification[];
  latest_verdict: string | null;
}

export interface FixList {
  items: Fix[];
}

/* ---------------------------------------------------------------- docs & reports (FR-E) */

export interface GeneratedDoc {
  id: string;
  repo_id: string;
  kind: "readme" | "api" | string;
  title: string;
  status: "draft" | "approved" | string;
  content_md: string;
  sections: { overview?: string; architecture?: string; getting_started?: string; modules?: { path: string; purpose: string }[]; notes?: string[] };
  facts: Record<string, unknown> | null;
  model: string | null;
  prompt_version: string | null;
  llm_error: string | null;
  tokens_prompt: number;
  tokens_completion: number;
  analysis_ref: string | null;
  approved_at: string | null;
  created_at: string;
}

export interface DocList {
  items: GeneratedDoc[];
}

export interface ReportMetrics {
  kio: {
    reviews: { created: number; pr_reviews: number; repo_reviews: number; posted: number; by_status: Record<string, number> };
    findings: { total: number; by_severity: Record<string, number>; by_status: Record<string, number>; needs_verification: number; from_static: number };
    fixes: { generated: number; pushed: number; by_status: Record<string, number> };
    verifications: { runs: number; by_verdict: Record<string, number>; regressions: number };
    jobs: { total: number; done: number; failed: number; success_rate: number | null };
    repositories: { connected: number; analyzed: number };
  };
  github: { totals: Record<string, number>; repos: { repo: string; opened: number; merged: number; closed: number; open_issues: number }[]; counted_repos: number };
}

export interface WeeklyReport {
  id: string;
  repo_id: string | null;
  period_start: string;
  period_end: string;
  summary: string | null;
  content_md: string;
  metrics: ReportMetrics | Record<string, never>;
  narrative: { summary?: string; highlights?: string[]; risks?: string[]; next_steps?: string[] } | null;
  model: string | null;
  prompt_version: string | null;
  llm_error: string | null;
  github_error: string | null;
  source: "manual" | "scheduled" | string;
  schedule_id: string | null;
  created_at: string;
}

export interface ReportList {
  items: WeeklyReport[];
}

export interface ReportSchedule {
  id: string;
  repo_id: string | null;
  enabled: boolean;
  day_of_week: number;
  hour_utc: number;
  minute_utc: number;
  next_run_at: string;
  last_run_at: string | null;
  last_status: string | null;
  last_error: string | null;
  runs_total: number;
  runs_failed: number;
  created_at: string;
}

export interface ScheduleList {
  items: ReportSchedule[];
  scheduler: string;
  tick_seconds: number;
}
