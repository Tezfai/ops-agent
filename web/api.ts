export type User = {
  actor_id: string;
  role: string;
  workspace: string;
  csrf_token: string | null;
};
export type Payment = {
  id: string;
  invoice_id: string;
  amount_cents: number;
  currency: string;
  status: string;
  captured_at: string;
  refunded: boolean;
  method_group: number;
  invoice_amount_cents?: number | null;
  invoice_currency?: string | null;
};
type InvestigationResult = {
  proposal_id: string | null;
  blocking_proposal_id: string | null;
  stale_reason: string | null;
  decision_reason: string | null;
};
export type Case = InvestigationResult & {
  id: string;
  customer_alias: string;
  request: string;
  state: string;
  updated_at: string;
  created_at: string;
  latest_run_id: string | null;
  latest_run_state: string | null;
};
type ProviderOption = {
  name: "mock" | "local" | "openai";
  label: string;
  available: boolean;
  reason: string | null;
  model: string | null;
};
export type Detail = Case & {
  can_investigate: boolean;
  evidence: Payment[];
  providers?: ProviderOption[];
};
export type ReviewAction = "approve" | "reject" | "invalidate";
export type Proposal = Pick<
  Payment,
  "currency" | "amount_cents" | "id" | "status"
> & {
  payment_id: string;
  created_by?: string | null;
  decided_by?: string | null;
  decided_at?: string | null;
  decision_reason?: string | null;
  version: number;
  invoice_id?: string | null;
  case_ids?: string[] | null;
  evidence_version?: string | null;
  current_evidence_version?: string | null;
  stale_reason?: string | null;
  review_actions?: ReviewAction[];
  refund?: {
    id: string;
    payment_id: string;
    proposal_id: string;
    amount_cents: number;
    currency: string;
  } | null;
};
export type Run = InvestigationResult & {
  id: string;
  case_id: string;
  attempt: number;
  state: "queued" | "running" | "completed" | "failed" | "timed_out" | "cancelled";
  provider: string;
  label: string;
  requested_model: string;
  requested_revision: string | null;
  observed_model: string | null;
  provider_calls: {
    step: number;
    finish_reason: string | null;
    duration_ms: number | null;
    input_tokens: number | null;
    output_tokens: number | null;
  }[];
  prompt_version: string;
  initiated_by: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  deadline: string;
  decision: "proposed" | "no_refund" | "clarify" | null;
  error_code: string | null;
  events: {
    step: number;
    tool: string;
    target: string | null;
    outcome: string;
    reason: string | null;
    duration_ms: number;
    occurred_at: string;
  }[];
};
export type Entry = {
  id: string;
  occurred_at: string;
  actor_id: string;
  action: string;
  outcome: string;
  details: Record<string, string | number | null>;
};
type AssertAssignable<Expected extends Contract, Contract> = Expected;
type NullableRunContract = {
  state: "queued";
  started_at: null;
  finished_at: null;
  requested_revision: null;
  provider_calls: [{
    step: 1;
    finish_reason: null;
    duration_ms: null;
    input_tokens: null;
    output_tokens: null;
  }];
  observed_model: null;
  decision: null;
  decision_reason: null;
  error_code: null;
  proposal_id: null;
  blocking_proposal_id: null;
  stale_reason: null;
};
type RunContractCheck = AssertAssignable<NullableRunContract, Partial<Run>>;
type NullableToolContract = { target: null; reason: null };
type ToolContractCheck = AssertAssignable<
  NullableToolContract,
  Partial<Run["events"][number]>
>;
type NullableActivityContract = { reason: null; step: 1 };
type ActivityContractCheck = AssertAssignable<
  NullableActivityContract,
  Entry["details"]
>;
type NullableProposalContract = {
  id: "proposal";
  payment_id: "payment";
  status: "pending";
  version: 1;
  amount_cents: 2900;
  currency: "CAD";
  created_by: null;
  decided_by: null;
  decided_at: null;
  decision_reason: null;
  refund: null;
};
type ProposalContractCheck = AssertAssignable<
  NullableProposalContract,
  Proposal
>;
type NullableProposalDetailContract = NullableProposalContract & {
  invoice_id: null;
  case_ids: null;
  evidence_version: null;
  current_evidence_version: null;
  stale_reason: null;
};
type ProposalDetailContractCheck = AssertAssignable<
  NullableProposalDetailContract,
  Proposal
>;
export class Failure extends Error {
  constructor(
    public status: number,
    public reason: string,
    message: string,
  ) {
    super(message);
  }
}
export let demo = false;
export let defaultProvider: string | null = null;
let csrf = "";
// Session changes invalidate data; identity checks only supersede other checks.
let generation = 0;
let identityGeneration = 0;
export class StaleRequest extends Error {
  constructor() {
    super("This response belongs to an obsolete view.");
  }
}
export class StaleIdentity extends StaleRequest {
  constructor() {
    super();
    this.message = "A newer identity check owns the current response.";
  }
}
export function invalidateRequests() {
  generation++;
}
export function requestGeneration() {
  return generation;
}

export async function request<T>(
  path: string,
  body?: object,
  key?: string,
  logoutToken?: string,
  owner?: number,
  signal?: AbortSignal,
): Promise<T> {
  const identity = path === "/me";
  const requestOwner = owner ?? generation;
  if (requestOwner !== generation || signal?.aborted) throw new StaleRequest();
  const identityOwner = identity ? ++identityGeneration : undefined;
  function assertCurrent() {
    if (requestOwner !== generation || signal?.aborted) throw new StaleRequest();
    if (identityOwner !== undefined && identityOwner !== identityGeneration)
      throw new StaleIdentity();
  }

  const headers: Record<string, string> = {};
  if (demo) headers["X-Demo-Persona"] = sessionStorage.persona || "analyst";
  if (body) {
    headers["Content-Type"] = "application/json";
    const token = logoutToken ?? csrf;
    if (token) headers["X-CSRF-Token"] = token;
    if (key) headers["Idempotency-Key"] = key;
  }
  const timeout =
    identity || path === "/auth/logout" ? AbortSignal.timeout(8000) : undefined;
  const requestSignal =
    signal && timeout
      ? AbortSignal.any([signal, timeout])
      : signal ?? timeout;
  let response: Response;
  try {
    response = await fetch(
      path.startsWith("/auth/") ? path : "/api/v1" + path,
      {
        signal: requestSignal,
        method: body ? "POST" : "GET",
        headers,
        body: body ? JSON.stringify(body) : undefined,
        cache: "no-store",
      },
    );
  } catch (error) {
    assertCurrent();
    throw error;
  }
  assertCurrent();
  if (response.status === 204) return undefined as T;

  // Headers can arrive long before the body. Check ownership again even if
  // decoding failed, before returning data or acting on an HTTP denial.
  const data = await response.json().catch(() => undefined);
  assertCurrent();
  if (response.ok) {
    if (data === undefined)
      throw new Error("Could not read the response. Refresh and retry.");
    return data as T;
  }

  const reason = typeof data?.reason === "string" ? data.reason : "";
  if (
    response.status === 401 ||
    (response.status === 403 && (identity || reason === "membership_required"))
  ) {
    invalidateRequests();
    csrf = "";
    window.dispatchEvent(
      new CustomEvent("expired", { detail: response.status }),
    );
  }
  throw new Failure(
    response.status,
    reason,
    response.status === 429
      ? "Queue full. Retry in 5 seconds."
      : typeof data?.detail === "string"
        ? data.detail
        : "Request failed. Refresh and retry.",
  );
}
export async function identity() {
  const config = await request<{ demo: boolean; default_provider?: string }>(
    "/console-config",
  );
  demo = config.demo;
  defaultProvider = config.default_provider ?? null;

  const user = await request<User>("/me");
  csrf = user.csrf_token || "";
  return user;
}
export async function pages<T>(
  path: string,
  retry = true,
  owner?: number,
  signal?: AbortSignal,
): Promise<T[]> {
  let cursor: string | null = null;
  const rows: T[] = [];
  try {
    do {
      const page: { items: T[]; next_cursor: string | null } = await request(
        path +
          (path.includes("?") ? "&" : "?") +
          "limit=100" +
          (cursor ? "&cursor=" + encodeURIComponent(cursor) : ""),
        undefined,
        undefined,
        undefined,
        owner,
        signal,
      );
      rows.push(...page.items);
      cursor = page.next_cursor;
    } while (cursor);
    return rows;
  } catch (e) {
    if (retry && e instanceof Failure && e.reason === "activity_changed")
      return pages<T>(path, false, owner, signal);
    throw e;
  }
}
