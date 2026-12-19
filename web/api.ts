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
export type Case = {
  id: string;
  customer_alias: string;
  request: string;
  state: string;
  updated_at: string;
  created_at: string;
  latest_run_id: string | null;
  latest_run_state: string | null;
  proposal_id: string | null;
  blocking_proposal_id: string | null;
  stale_reason: string | null;
  decision_reason: string | null;
};
export type Detail = Case & { can_investigate: boolean; evidence: Payment[] };
export type ReviewAction = "approve" | "reject" | "invalidate";
export type Proposal = Pick<
  Payment,
  "currency" | "amount_cents" | "id" | "status"
> & {
  payment_id: string;
  created_by: string;
  decided_by: string;
  decision_reason: string;
  version: number;
  invoice_id?: string;
  case_ids?: string[];
  evidence_version?: string | null;
  current_evidence_version?: string | null;
  stale_reason?: string | null;
  review_actions?: ReviewAction[];
  refund: { id: string; amount_cents: number; currency: string } | null;
};
export type Run = {
  state: string;
  decision: string;
  decision_reason: string;
  error_code: string;
  events: {
    tool: string;
    outcome: string;
    reason: string;
    duration_ms: number;
  }[];
};
export type Entry = {
  id: string;
  occurred_at: string;
  actor_id: string;
  action: string;
  outcome: string;
  details: { reason?: string };
};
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
  demo = (await request<{ demo: boolean }>("/console-config")).demo;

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
