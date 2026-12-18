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
export async function request<T>(
  path: string,
  body?: object,
  key?: string,
): Promise<T> {
  const headers: Record<string, string> = {};
  if (demo) headers["X-Demo-Persona"] = sessionStorage.persona || "analyst";
  if (body) {
    headers["Content-Type"] = "application/json";
    if (csrf) headers["X-CSRF-Token"] = csrf;
    if (key) headers["Idempotency-Key"] = key;
  }
  const response = await fetch(
    path.startsWith("/auth/") ? path : "/api/v1" + path,
    {
      method: body ? "POST" : "GET",
      headers,
      body: body ? JSON.stringify(body) : undefined,
      cache: "no-store",
    },
  );
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    if (response.status === 401) window.dispatchEvent(new Event("expired"));
    throw new Failure(
      response.status,
      data.reason,
      response.status === 429
        ? "Queue full. Retry in 5 seconds."
        : typeof data.detail === "string"
          ? data.detail
          : "Request failed. Refresh and retry.",
    );
  }
  return response.status === 204 ? (undefined as T) : response.json();
}
export async function identity() {
  demo = (await request<{ demo: boolean }>("/console-config")).demo;
  const user = await request<User>("/me");
  csrf = user.csrf_token || "";
  return user;
}
export async function pages<T>(path: string, retry = true): Promise<T[]> {
  let cursor: string | null = null;
  const rows: T[] = [];
  try {
    do {
      const page: { items: T[]; next_cursor: string | null } = await request(
        path +
          (path.includes("?") ? "&" : "?") +
          "limit=100" +
          (cursor ? "&cursor=" + encodeURIComponent(cursor) : ""),
      );
      rows.push(...page.items);
      cursor = page.next_cursor;
    } while (cursor);
    return rows;
  } catch (e) {
    if (retry && e instanceof Failure && e.reason === "activity_changed")
      return pages<T>(path, false);
    throw e;
  }
}
