// The browser only talks to the Next.js gateway (it checks your session, then calls the API).
export const API_URL = "/api/tp";

// ---------- types (mirror backend/app/schemas.py) ----------

export type JobStatus = "queued" | "running" | "completed" | "failed" | "cancelled" | "timed_out";
/** `flaky` = failed, then passed when re-run. It is neither a pass nor a confirmed defect. */
export type ExecStatus = "passed" | "failed" | "error" | "skipped" | "needs_review" | "flaky";
/** One word for a whole run, so a CI gate can tell "the site is broken" from "our side broke". */
export type RunVerdict = "queued" | "running" | "passed" | "failed" | "partially_failed" | "infrastructure_error" | "timed_out" | "cancelled";
/** How far a finding can be trusted; see backend/app/executor/reliability.py. */
export type BugClassification = "confirmed" | "suspected" | "flaky" | "needs_clarification" | "works_as_intended";
export type Severity = "critical" | "high" | "medium" | "low";
export type BugStatus = "open" | "resolved" | "ignored" | "needs_review";

export interface Project {
  /** Random UUID; the only project id that appears in URLs. */
  id: string;
  name: string;
  base_url: string;
  description: string;
  created_at: string;
  updated_at: string;
  pages: number;
  test_cases: number;
  runs: number;
  open_bugs: number;
  last_exploration_status: JobStatus | null;
  last_run_status: JobStatus | null;
}

export interface Job {
  id: number;
  project_id: string;
  status: JobStatus;
  progress: number;
  current_action: string;
  log: string[];
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}
export interface Exploration extends Job {
  pages_found: number;
}
export interface Run extends Job {
  project_name: string;
  total: number;
  passed: number;
  failed: number;
  errored: number;
  needs_review: number;
  flaky: number;
  /** Was the browser isolated by the operating system? null = not recorded. */
  os_isolated: boolean | null;
  verdict: RunVerdict;
  current_test: string;
  current_url: string;
  test_case_ids: number[] | null;
  last_screenshot_url: string | null;
}
export interface Execution {
  id: number;
  test_case_id: number | null;
  test_key: string;
  test_title: string;
  status: ExecStatus;
  step_results: { index: number; action: string; description: string; status: string; detail: string }[];
  /** Every attempt, first to last. The first one is what the fields below describe. */
  attempts: { status: ExecStatus; failed_step: number | null; error: string | null; duration_ms: number }[];
  reproducibility: "reproducible" | "intermittent" | "inconclusive" | "infrastructure" | null;
  failed_step: number | null;
  error_message: string | null;
  final_url: string;
  console_errors: string[];
  network_failures: NetworkEvent[];
  screenshot_url: string | null;
  bug_id: number | null;
  duration_ms: number;
}
export interface NetworkEvent {
  url: string;
  method: string;
  status: number | null;
  resource_type?: string;
  failure?: string | null;
}

export interface PageSummary {
  id: number;
  url: string;
  title: string;
  page_type: string;
  depth: number;
  http_status: number | null;
  discovered_at: string;
  counts: Record<string, number>;
}
export interface Field {
  selector: string;
  type: string;
  name: string;
  label: string;
  required: boolean;
  maxlength: number | null;
  minlength: number | null;
}
export interface PageDetail extends Omit<PageSummary, "counts"> {
  exploration_id: number;
  headings: { level: number; text: string }[];
  links: { href: string; text: string; selector: string; in_nav: boolean; visible: boolean }[];
  forms: { selector: string; method: string; action: string; fields: Field[]; submit: { selector: string; text: string } | null }[];
  buttons: { selector: string; text: string; type: string; disabled: boolean; visible: boolean }[];
  inputs: Field[];
  navigation: { selector: string; label: string; items: number }[];
  accessibility_tree: string;
  a11y_violations: { id: string; impact: string; help: string; help_url: string; nodes: number }[];
  console_errors: string[];
  failed_requests: NetworkEvent[];
  screenshot_url: string | null;
}

export interface TestStep {
  action: string;
  description?: string;
  url?: string;
  selector?: string;
  value?: string;
  key?: string;
  text?: string;
  width?: number;
  height?: number;
  match?: string;
  state?: string;
}
export interface TestCase {
  id: number;
  key: string;
  page_id: number | null;
  title: string;
  description: string;
  category: string;
  priority: Severity;
  preconditions: string[];
  start_url: string;
  steps: TestStep[];
  expected_result: string;
  required_capabilities: string[];
  source: "rule" | "ai";
  enabled: boolean;
  last_status: ExecStatus | null;
  created_at: string;
}
export interface LoginStatus {
  saved: boolean;
  saved_at: string | null;
  saved_url: string | null;
  /** Is a login browser open right now? */
  open: boolean;
  problem: string | null;
}
export interface SiteNode {
  id: number;
  url: string;
  title: string;
  http_status: number | null;
  depth: number;
  signed_in: boolean;
}
export interface Tally {
  cases: number;
  passed: number;
  failed: number;
  error: number;
  flaky: number;
  needs_review: number;
  skipped: number;
  not_run: number;
  pass_rate: number | null;
}
export interface Analytics {
  totals: Tally;
  sections: (Tally & { name: string; open_bugs: number })[];
  categories: (Tally & { name: string })[];
  severities: Record<Severity, number>;
  open_bugs: number;
  pages: number;
  signed_in_pages: number;
  runs: { id: number; created_at: string; total: number; passed: number; failed: number; flaky: number; errored: number; needs_review: number }[];
}
export interface GenerateResult {
  created: number;
  rule_based: number;
  ai_generated: number;
  ai_rejected: number;
  ai_error: string | null;
}

export interface AiAnalysis {
  summary: string;
  failure_type: string;
  confirmed_facts: string[];
  hypotheses: string[];
  suggested_fixes: string[];
  confidence: string;
  evidence_used: string[];
  model: string;
  generated_at: string;
}
export interface Bug {
  id: number;
  project_id: string;
  run_id: number | null;
  test_key: string | null;
  title: string;
  description: string;
  category: string;
  severity: Severity;
  status: BugStatus;
  affected_url: string;
  failed_step: string | null;
  reproduction_steps: string[];
  console_logs: string[];
  network_logs: NetworkEvent[];
  screenshot_url: string | null;
  ai_analysis: AiAnalysis | null;
  /** What the engine thinks a silent control should do: a proposal for the owner to confirm. */
  proposal: string | null;
  /** The owner's answer to "what should it do?". */
  expected_behavior: string | null;
  classification: BugClassification;
  /** 0..1, from how often the failure reproduced (not from the AI). Null for questions. */
  confidence: number | null;
  occurrences: number;
  first_seen: string;
  last_seen: string;
}
export interface Paged<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}
export interface TestCasePage extends Paged<TestCase> {
  enabled_total: number;
  categories: string[];
}
export interface Dashboard {
  projects: number;
  explorations: number;
  test_runs: number;
  test_cases: number;
  passed: number;
  failed: number;
  errored: number;
  needs_review: number;
  open_bugs: number;
  success_rate: number | null;
  bugs_by_severity: Record<string, number>;
  recent_activity: { kind: "run" | "exploration"; id: number; project_id: string; project: string; status: JobStatus; summary: string; at: string }[];
}
export interface Settings {
  llm_enabled: boolean;
  llm_model: string;
  llm_base_url: string;
  llm_model_available: boolean | null;
  llm_models: string[];
  browser_engine: string;
  engines: Record<string, { name: string; capabilities: string[]; verified: boolean; notes: string }>;
  allow_private_targets: boolean;
  /** OS-level isolation of the browser (docs/SECURE_BROWSER_NETWORKING.md, layer 4). */
  browser_isolation: { mode: "required" | "auto" | "off"; available: boolean; resource_limits: boolean; reason: string };
  max_pages: number;
  max_depth: number;
  max_concurrent_jobs: number;
  database: string;
}

// ---------- API tokens ----------

export type TokenStatus = "active" | "expired" | "revoked";

export interface Token {
  id: string;
  name: string;
  /** Recognisable, not usable: tp_<key id> */
  prefix: string;
  scopes: string[];
  project_id: string | null;
  project_name: string | null;
  created_at: string;
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
  status: TokenStatus;
}

/** Returned once, by create and rotate. `token` is never available again. */
export interface TokenCreated extends Token {
  token: string;
}

// ---------- client ----------

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

function detailOf(body: unknown): string {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) return d.map((e) => (e as { msg?: string }).msg ?? JSON.stringify(e)).join("; ");
  }
  return "Request failed";
}

export async function api<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  let res: Response;
  try {
    res = await fetch(API_URL + path, {
      ...init,
      headers: init?.json !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: init?.json !== undefined ? JSON.stringify(init.json) : init?.body,
    });
  } catch {
    throw new ApiError("No response from TestPilot. Check that the app server and the API are both running.", 0);
  }
  if (res.status === 401 && typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
    window.location.replace(`/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`);
    throw new ApiError("Your session ended. Enter your email again to continue.", 401);
  }
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(detailOf(body), res.status);
  return body as T;
}

export const evidence = (url: string | null) => (url ? API_URL + url : null);

export const isActive = (s?: JobStatus | null) => s === "queued" || s === "running";
