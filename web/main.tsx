import React, { useEffect, useLayoutEffect, useState, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  Layers,
  Inbox,
  ClipboardCheck,
  History,
  ChartColumn,
  Plus,
  RefreshCw,
  Search,
  TriangleAlert,
  ChevronRight,
  Box,
  Copy,
  ArrowLeft,
  Check,
  FolderOpen,
  Clock3,
  CircleUserRound,
} from "lucide-react";
import "@fontsource-variable/inter/index.css";
import "./style.css";
import { Evaluations, type Catalog } from "./evaluations";
import {
  identity,
  demo,
  defaultProvider,
  request,
  pages,
  Failure,
  User,
  Case,
  Proposal,
  ReviewAction,
  Detail,
  Run,
  Entry,
  invalidateRequests,
  requestGeneration,
  StaleRequest,
  StaleIdentity,
  Payment,
} from "./api";

const nav = [
  ["cases", "Cases", Inbox],
  ["review", "Review", ClipboardCheck],
  ["activity", "Activity", History],
  ["evaluations", "Evaluations", ChartColumn],
] as const;
const short = (id: string) => id.slice(0, 8).toUpperCase();
const words = (s: string) =>
  s.replaceAll("_", " ").replace(/^./, (x) => x.toUpperCase());
const date = (s: string) =>
  new Date(s).toLocaleString("en-CA", {
    dateStyle: "medium",
    timeStyle: "medium",
  });
const money = (p: Pick<Payment, "currency" | "amount_cents">) =>
  p.currency + " " + (p.amount_cents / 100).toFixed(2);
const proposalMoney = (p: Proposal) =>
  p.status !== "approved"
    ? money(p)
    : p.refund
      ? money(p.refund)
      : "Receipt unavailable";
function age(s: string) {
  const min = Math.floor((Date.now() - Date.parse(s)) / 60000);
  return min < 1
    ? "Just now"
    : min < 60
      ? min + "m"
      : min < 1440
        ? Math.floor(min / 60) + "h"
        : Math.floor(min / 1440) + "d";
}
function Badge({ state }: { state: string }) {
  return <span className={"badge " + state}>{words(state)}</span>;
}
function Empty({ title, hint }: { title: string; hint: string }) {
  return (
    <div className="empty">
      <div className="art">
        <FolderOpen size={36} />
      </div>
      <h2>{title}</h2>
      <p>{hint}</p>
    </div>
  );
}
function Reference({ value }: { value: string }) {
  const [full, toggle] = useState(false),
    [copied, mark] = useState(false);
  return (
    <span className="ref">
      <button title="Expand reference" onClick={() => toggle(!full)}>
        {full ? value : short(value)}
      </button>
      <button
        title="Copy reference"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(value);
            mark(true);
            setTimeout(() => mark(false), 1500);
          } catch {
            toggle(true);
          }
        }}
      >
        {copied ? <Check /> : <Copy />}
      </button>
    </span>
  );
}
function Modal({
  close,
  children,
}: {
  close: () => void;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const d = ref.current!;
    const opener = document.activeElement;
    d.showModal();
    d.querySelector("textarea")?.focus();
    return () => {
      d.close();
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);
  return (
    <dialog
      ref={ref}
      aria-labelledby="question"
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
    >
      {children}
    </dialog>
  );
}
function Create({ close }: { close: () => void }) {
  const [busy, set] = useState(false),
    [error, fail] = useState("");
  return (
    <Modal close={() => !busy && close()}>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          if (busy) return;
          set(true);
          try {
            const result = await request<{ id: string }>(
              "/cases",
              Object.fromEntries(new FormData(e.currentTarget)),
            );
            location.hash = "cases/" + result.id + queueQuery();
          } catch (e) {
            fail((e as Error).message);
            set(false);
          }
        }}
      >
        <h2 id="question">New case</h2>
        <p>Only enter synthetic customer information.</p>
        <label>
          Customer ID
          <input
            name="customer_id"
            required
            defaultValue={demo ? "11111111-1111-4111-8111-111111111111" : ""}
            readOnly={demo}
          />
        </label>
        <label>
          Customer request
          <textarea
            required
            name="request"
            maxLength={500}
            placeholder="Describe the reported charges…"
          />
        </label>
        {error && <p role="alert">{error}</p>}
        <footer>
          <button disabled={busy} type="button" onClick={close}>
            Cancel
          </button>
          <button className="primary" disabled={busy}>
            Create case
          </button>
        </footer>
      </form>
    </Modal>
  );
}
type Context = { user: User; refresh: (notice?: string) => void };
function queueQuery() {
  const search = location.hash.split("?")[1];
  return search ? "?" + search : "";
}

function Queue({
  user,
  rows,
  activity,
}: {
  user: User;
  rows: Case[];
  activity: boolean;
}) {
  const [creating, create] = useState(false);
  const query = new URLSearchParams(location.hash.split("?")[1]);
  const filter = query.get("state") || "",
    search = query.get("q") || "";
  const cards = [
    ["open", "Open cases", Inbox],
    ["awaiting_review", "Awaiting review", Clock3],
    ["failed", "Unsuccessful runs", TriangleAlert],
  ] as const;
  function match(c: Case, k: string) {
    return (
      !k ||
      (k === "failed"
        ? ["failed", "timed_out", "cancelled"].includes(
            c.latest_run_state || "",
          )
        : c.state === k)
    );
  }
  function change(k: string, v: string) {
    if (v) query.set(k, v);
    else query.delete(k);
    history.replaceState(
      null,
      "",
      (location.hash.split("?")[0] || "#cases") + "?" + query,
    );
    window.dispatchEvent(new Event("hashchange"));
  }
  const results = rows.filter(
    (c) =>
      match(c, filter) &&
      [c.id, c.customer_alias, c.request]
        .join(" ")
        .toLowerCase()
        .includes(search.toLowerCase()),
  );
  return (
    <>
      <div className="heading feature">
        <div>
          <span className="eyebrow">{activity ? "Audit trail" : "Operations"}</span>
          <h1>{activity ? "Case activity" : "Case queue"}</h1>
          <p>
            {activity
              ? "Select a case to inspect its audit trail."
              : "Investigate reported charges and track review decisions."}
          </p>
          {!activity && user.role === "analyst" && (
            <button className="primary" onClick={() => create(true)}>
              <Plus />
              New case
            </button>
          )}
        </div>
      </div>
      {!activity && (
        <div className="cards">
          {cards.map(([key, title, Icon]) => (
            <button
              key={key}
              aria-pressed={filter === key}
              onClick={() => change("state", filter === key ? "" : key)}
            >
              <span className={"tile " + key}>
                <Icon />
              </span>
              <span>
                {title}
                <strong>{rows.filter((c) => match(c, key)).length}</strong>
              </span>
              <ChevronRight />
            </button>
          ))}
        </div>
      )}
      <section className="queue">
        <div className="bar">
          <label className="search">
            <Search />
            <input
              aria-label="Search cases"
              placeholder="Search cases or customers"
              value={search}
              onChange={(e) => change("q", e.target.value)}
            />
          </label>
          <select
            aria-label="Case state"
            value={filter}
            onChange={(e) => change("state", e.target.value)}
          >
            <option value="">All states</option>
            {[
              "open",
              "investigating",
              "awaiting_review",
              "needs_information",
              "resolved",
              "failed",
            ].map((x) => (
              <option key={x} value={x}>
                {x === "failed" ? "Unsuccessful runs" : words(x)}
              </option>
            ))}
          </select>
        </div>
        <div className="grid labels">
          <span>Case</span>
          <span>Customer</span>
          <span>Request</span>
          <span>Last action</span>
          <span>State</span>
          <span>Age</span>
        </div>
        {results.map((c) => (
          <a
            className="grid row"
            href={
              "#" +
              (activity ? "activity" : "cases") +
              "/" +
              c.id +
              queueQuery()
            }
            key={c.id}
          >
            <b>#{short(c.id)}</b>
            <span>{c.customer_alias}</span>
            <span>{c.request}</span>
            <small>{date(c.updated_at)}</small>
            <Badge state={c.state} />
            <small>{age(c.created_at)}</small>
          </a>
        ))}
        {!results.length && (
          <Empty
            title={rows.length ? "No matching cases" : "No cases yet"}
            hint={
              rows.length
                ? "Try another search or state."
                : user.role === "analyst"
                  ? "Create a case to investigate a reported charge."
                  : "Cases opened by analysts will appear here."
            }
          />
        )}
        <div className="foot">
          {results.length} of {rows.length} {rows.length === 1 ? "case" : "cases"}
        </div>
      </section>
      {creating && <Create close={() => create(false)} />}
    </>
  );
}

function Decisions({
  evidence,
  ...props
}: { p: Proposal; evidence?: Payment[] } & Context) {
  const { p } = props;
  const missing =
    p.review_actions?.includes("approve") &&
    !evidence?.some((pay) => pay.id === p.payment_id);
  const visible = missing
    ? {
        ...p,
        review_actions: p.review_actions?.filter(
          (action) => action !== "approve",
        ),
      }
    : p;
  // Discard any open confirmation when a background refresh changes its target.
  const key = JSON.stringify([
    p.id,
    p.version,
    p.status,
    p.evidence_version,
    p.current_evidence_version,
    p.payment_id,
    p.amount_cents,
    p.currency,
    p.stale_reason,
    visible.review_actions,
  ]);
  const previous = useRef(key);
  useLayoutEffect(() => {
    if (previous.current !== key)
      document.getElementById("decision-result")?.focus();
    previous.current = key;
  }, [key]);
  return (
    <>
      {missing && (
        <p role="status">
          Approval unavailable without payment evidence. Ask an analyst to
          investigate this payment in a case, then reopen the proposal.
        </p>
      )}
      <DecisionPanel key={key} {...props} p={visible} />
    </>
  );
}

function DecisionPanel({ user, p, refresh }: { p: Proposal } & Context) {
  const [selection, choose] = useState<{
      action: ReviewAction;
      target: Proposal;
    }>(),
    [busy, set] = useState(false);
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy || !selection) return;
    const { action, target } = selection;
    const reason = new FormData(e.currentTarget).get("reason");
    set(true);
    let message = "";
    const storage =
      "approval:" + user.actor_id + ":" + target.id + ":" + target.version;
    try {
      const key = sessionStorage.getItem(storage) || crypto.randomUUID();
      if (action === "approve") sessionStorage.setItem(storage, key);
      await request(
        "/proposals/" + target.id + "/" + action,
        { expected_version: target.version, ...(reason ? { reason } : {}) },
        action === "approve" ? key : undefined,
      );
    } catch (e) {
      message = (e as Error).message + " Check the current decision below.";
    } finally {
      choose(undefined);
      refresh(message);
    }
  }
  return (
    <section className="panel">
      <div className="between">
        <h2
          id="decision-result"
          tabIndex={-1}
          aria-label={"Proposal " + words(p.status) + " " + proposalMoney(p)}
        >
          Proposal
        </h2>
        <Badge state={p.status} />
      </div>
      <h3>{proposalMoney(p)}</h3>
      <dl>
        {p.status === "approved" && (
          <>
            <dt>Current payment</dt>
            <dd>{money(p)}</dd>
          </>
        )}
        <dt>Payment</dt>
        <dd>
          <Reference value={p.payment_id} />
        </dd>
        {p.invoice_id && (
          <>
            <dt>Invoice</dt>
            <dd>
              <Reference value={p.invoice_id} />
            </dd>
          </>
        )}
        <dt>Initiated by</dt>
        <dd>{p.created_by || "Unknown"}</dd>
        <dt>Version</dt>
        <dd>{p.version}</dd>
        {p.invoice_id && (
          <>
            <dt>Evidence</dt>
            <dd>
              {p.evidence_version ? (
                <Reference value={p.evidence_version} />
              ) : (
                "Unavailable"
              )}
            </dd>
          </>
        )}
        {p.case_ids?.map((id) => (
          <React.Fragment key={id}>
            <dt>Case</dt>
            <dd>
              {location.hash.split("?")[0].endsWith("/" + id) ? (
                <span>#{short(id)} (current case)</span>
              ) : (
                <a
                  href={
                    /^(#cases|#activity)\//.test(location.hash)
                      ? location.hash.split("/")[0] + "/" + id + queueQuery()
                      : "#cases/" + id
                  }
                >
                  #{short(id)}
                </a>
              )}
            </dd>
          </React.Fragment>
        ))}
        {p.decided_by && (
          <>
            <dt>Reviewed by</dt>
            <dd>{p.decided_by}</dd>
          </>
        )}
        {p.decision_reason && (
          <>
            <dt>Reason</dt>
            <dd>{words(p.decision_reason)}</dd>
          </>
        )}
      </dl>
      {p.refund && (
        <div className="receipt">
          Simulated refund receipt
          <br />
          <strong>{money(p.refund)}</strong> <Reference value={p.refund.id} />
        </div>
      )}
      {p.stale_reason && (
        <p role="status">Approval blocked: {words(p.stale_reason)}.</p>
      )}
      {p.status === "pending" &&
        (!p.review_actions?.length ? (
          <p>A separate reviewer must decide.</p>
        ) : (
          <div className="actions">
            {p.review_actions.map((a) => (
              <button
                key={a}
                disabled={busy}
                className={a === "approve" ? "primary" : ""}
                onClick={() => choose({ action: a, target: { ...p } })}
              >
                {words(a)}
              </button>
            ))}
          </div>
        ))}
      {selection && (
        <Modal close={() => !busy && choose(undefined)}>
          <form onSubmit={submit}>
            <h2 id="question">
              {selection.action === "approve"
                ? "Approve simulated refund of " + money(selection.target) + "?"
                : words(selection.action) + " proposal?"}
            </h2>
            <p>Payment {selection.target.payment_id}</p>
            {selection.action === "reject" && (
              <label>
                Reason
                <select name="reason" required defaultValue="">
                  <option value="">Choose a reason</option>
                  {[
                    "not_a_duplicate",
                    "insufficient_evidence",
                    "customer_withdrew",
                    "other",
                  ].map((r) => (
                    <option key={r} value={r}>
                      {words(r)}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {selection.action === "invalidate" && (
              <p>Only stale proposals can be invalidated.</p>
            )}
            <footer>
              <button
                type="button"
                disabled={busy}
                onClick={() => choose(undefined)}
              >
                Cancel
              </button>
              <button disabled={busy} className="primary">
                Confirm {selection.action}
              </button>
            </footer>
          </form>
        </Modal>
      )}
    </section>
  );
}

type Data = {
  catalog?: Catalog;
  evidence?: Payment[];
  evidenceError?: string;
  rows?: Case[];
  proposals?: Proposal[];
  item?: Detail;
  run?: Run;
  proposal?: Proposal;
  events?: Entry[];
};
async function load(
  view: string,
  id: string,
  user: User,
  owner = requestGeneration(),
  signal?: AbortSignal,
): Promise<Data> {
  if (id && !/^[a-f0-9-]{36}$/.test(id)) throw Error("Invalid reference");
  if (view === "evaluations") {
    return {
      catalog: await request<Catalog>("/evaluations", undefined, undefined, undefined, owner, signal),
    };
  }
  if (view === "review" || view === "history" || user.role === "auditor") {
    if (id) {
      const proposal = await request<Proposal>(
        "/proposals/" + id,
        undefined,
        undefined,
        undefined,
        owner,
        signal,
      );
      const linked = proposal.case_ids?.[0];
      let evidence: Payment[] | undefined;
      let evidenceError: string | undefined;
      if (
        linked &&
        user.role === "reviewer" &&
        proposal.status === "pending"
      ) {
        try {
          evidence = (
            await request<Detail>(
              "/cases/" + linked,
              undefined,
              undefined,
              undefined,
              owner,
              signal,
            )
          ).evidence;
        } catch (e) {
          if (
            e instanceof Failure &&
            e.status < 500 &&
            e.status !== 408 &&
            e.status !== 429
          )
            throw e;
          if (e instanceof StaleRequest) throw e;
          evidenceError = (e as Error).message;
        }
      }
      return { proposal, evidence, evidenceError };
    }
    if (view === "review" && user.role !== "auditor")
      return {
        proposals: await pages(
          "/proposals?status=pending",
          true,
          owner,
          signal,
        ),
      };
    const proposals = await pages<Proposal>(
      "/proposals",
      true,
      owner,
      signal,
    );
    return { proposals: proposals.filter((p) => p.status !== "pending") };
  }
  if (!id) return { rows: await pages("/cases", true, owner, signal) };
  const path = "/cases/" + id,
    item = await request<Detail>(
      path,
      undefined,
      undefined,
      undefined,
      owner,
      signal,
    );
  const pid = item.proposal_id || item.blocking_proposal_id;
  const [run, proposal, events] = await Promise.all([
    item.latest_run_id
      ? request<Run>(
          "/runs/" + item.latest_run_id,
          undefined,
          undefined,
          undefined,
          owner,
          signal,
        )
      : undefined,
    pid
      ? request<Proposal>(
          "/proposals/" + pid,
          undefined,
          undefined,
          undefined,
          owner,
          signal,
        )
      : undefined,
    pages<Entry>(path + "/events", true, owner, signal),
  ]);
  return { item, run, proposal, events };
}
function Comparison({ payments, p }: { payments: Payment[]; p?: Proposal }) {
  const captures = payments.filter((p) => p.status === "captured");
  if (captures.length < 2) return null;
  const groups = new Map<string, Payment[]>();
  for (const payment of captures) {
    const key = payment.currency + payment.amount_cents;
    const group = groups.get(key) ?? [];
    group.push(payment);
    groups.set(key, group);
  }
  return (
    <>
      {new Set(captures.map((x) => x.currency)).size > 1 && (
        <p>Different currencies · compare captures separately</p>
      )}
      {p?.invoice_id && (
        <p>
          Target invoice #{short(p.invoice_id)} ·{" "}
          {
            captures.filter(
              (x) =>
                x.invoice_id === p.invoice_id &&
                x.currency === p.currency &&
                x.amount_cents === p.amount_cents,
            ).length
          }{" "}
          matching captures of {money(p)}
        </p>
      )}
      {Array.from(groups, ([key, group]) => {
        if (group.length < 2) return null;
        const invoices = new Set(group.map((p) => p.invoice_id)).size;
        const methods = new Set(group.map((p) => p.method_group)).size;
        return (
          <p key={key} className="comparison">
            {group.length} captures of {money(group[0])} ·{" "}
            {invoices === 1 ? "Same invoice" : invoices + " different invoices"}{" "}
            ·{" "}
            {methods === 1
              ? "Same payment method"
              : methods + " different payment methods"}
          </p>
        );
      })}
    </>
  );
}

const providerHelp: Record<string, string> = {
  provider_budget_exhausted:
    "The hosted call limit for the last 24 hours has been reached. Try again later or select the simulation.",
  provider_response_unknown:
    "The worker stopped before confirming a response. The call may have been billed. Check the case before starting a new run.",
  provider_config_changed:
    "The worker settings changed after this run was queued. Check the model and revision on the API and worker.",
  provider_disabled:
    "The worker has this provider disabled. Check MODEL_PROVIDER on the API and worker.",
  provider_unavailable:
    "Check the worker’s provider settings with the local doctor command.",
  provider_failure:
    "Check provider access and connectivity before retrying. The investigation is incomplete.",
  provider_timeout:
    "The provider did not respond in time. Check the service before retrying.",
  provider_truncated:
    "The model reached its output limit. No decision was confirmed.",
};

function RunSource({ run }: { run: Run }) {
  const active = run.state === "queued" || run.state === "running";
  return (
    <>
      <p>
        <Box /> {run.label || run.provider || "Unknown provider"}
      </p>
      <dl>
        <dt>Requested model</dt>
        <dd>{run.requested_model || "Unknown"}</dd>
        {run.requested_revision && (
          <>
            <dt>Requested revision</dt>
            <dd>{run.requested_revision}</dd>
          </>
        )}
        <dt>Last reported model</dt>
        <dd>
          {run.observed_model ||
            (active ? "Not yet reported" : "Not reported")}
        </dd>
        <dt>Prompt version</dt>
        <dd>{run.prompt_version || "Unknown"}</dd>
        <dt>Initiated by</dt>
        <dd>{run.initiated_by || "Unknown"}</dd>
      </dl>
      {!!run.provider_calls?.length && (
        <details className="providerInfo">
          <summary>Model calls ({run.provider_calls.length})</summary>
          {run.provider_calls.map((call) => (
            <div key={call.step} className="event">
              Call {call.step} · {call.finish_reason
                ? words(call.finish_reason)
                : active ? "Awaiting response" : "Response unconfirmed"}
              <small>
                {call.duration_ms === null ? "Time unknown" : call.duration_ms + " ms"}
                {" · "}Input tokens {call.input_tokens ?? "unknown"}
                {" · "}Output tokens {call.output_tokens ?? "unknown"}
              </small>
            </div>
          ))}
        </details>
      )}
    </>
  );
}

function StartRun({ item, refresh }: { item: Detail; refresh: Context["refresh"] }) {
  const [selected, select] = useState(defaultProvider ?? "");
  const [confirmed, confirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const options = item.providers ?? [];
  const choice = options.find((option) => option.name === selected);
  const hosted = selected === "openai";
  const disabled = busy || !choice?.available || (hosted && !confirmed);
  async function investigate() {
    if (disabled) return;
    setBusy(true);
    confirm(false);
    try {
      await request("/cases/" + item.id + "/runs", { provider: selected });
      refresh();
    } catch (e) {
      setBusy(false);
      refresh((e as Error).message);
    }
  }
  return (
    <div className="startRun">
      <label>
        Investigation provider
        <select
          value={selected}
          disabled={busy}
          onChange={(event) => {
            select(event.target.value);
            confirm(false);
          }}
        >
          {!choice && <option value="">Choose a provider</option>}
          {options.map((option) => (
            <option key={option.name} value={option.name} disabled={!option.available}>
              {option.label}{option.available ? "" : " (disabled)"}
            </option>
          ))}
        </select>
      </label>
      {choice?.available && (
        <small>Model · {choice.model}</small>
      )}
      {choice?.reason && <p role="alert">{choice.reason}</p>}
      {!options.length && <p role="alert">Provider settings unavailable. Refresh to retry.</p>}
      {hosted && choice?.available && (
        <label className="billing">
          <input
            type="checkbox"
            checked={confirmed}
            disabled={busy}
            onChange={(event) => confirm(event.target.checked)}
          />
          I authorize up to two billable OpenAI calls using synthetic payment evidence.
        </label>
      )}
      <button disabled={disabled} onClick={investigate} className="primary">
        <Search />
        Investigate
      </button>
    </div>
  );
}

function Workspace({ data, user, refresh }: { data: Data } & Context) {
  const { item: c, run, proposal: p, events } = data;
  if (!c) return null;
  const reason =
    run?.stale_reason ||
    c.stale_reason ||
    run?.decision_reason ||
    c.decision_reason;
  return (
    <>
      <a className="back" href={location.hash.split("/")[0] + queueQuery()}>
        <ArrowLeft />
        {location.hash.startsWith("#activity/")
          ? "Case activity"
          : "Case queue"}
      </a>
      <div className="heading">
        <div>
          <h1>Case #{short(c.id)}</h1>
          <p>
            {c.customer_alias} · {date(c.created_at)}
          </p>
        </div>
        <Badge state={c.state} />
      </div>
      <div className="workspace">
        <div className="stack">
          <section className="panel request">
            <h2>Customer request</h2>
            <p>{c.request}</p>
          </section>
          <Evidence c={c} p={p} />
          <section className="panel timeline">
            <h2>Activity</h2>
            {events?.map((e) => (
              <div key={e.id} className="event">
                <b>{words(e.action)}</b> · {words(e.outcome)}
                <small>
                  {date(e.occurred_at)} · {e.actor_id}
                </small>
                {typeof e.details.reason === "string" && e.details.reason && (
                  <p>{words(e.details.reason)}</p>
                )}
              </div>
            ))}
          </section>
        </div>
        <div className="stack">
          <section className="panel investigation">
            <div className="between">
              <h2>Investigation</h2>
              {run && <Badge state={run.state} />}
            </div>
            {run && <RunSource run={run} />}
            {run?.events.map((event, i) => (
              <div key={i} className="event">
                {words(event.tool)} · {words(event.outcome)} ·{" "}
                {event.duration_ms} ms
                {event.reason && <p>{words(event.reason)}</p>}
              </div>
            ))}
            <h3>
              {run
                ? words(run.error_code || run.decision || run.state)
                : "Ready to investigate"}
            </h3>
            {reason && <p>{words(reason)}</p>}
            {run?.error_code && providerHelp[run.error_code] && (
              <p>{providerHelp[run.error_code]}</p>
            )}
            {c.can_investigate && (
              <StartRun
                key={JSON.stringify([c.id, c.latest_run_id, c.providers, defaultProvider])}
                item={c}
                refresh={refresh}
              />
            )}
          </section>
          {p && (
            <div className="decision">
              <Decisions
                p={p}
                evidence={c.evidence}
                user={user}
                refresh={refresh}
              />
            </div>
          )}
        </div>
      </div>
    </>
  );
}

function Screen({
  view,
  id,
  user,
  refresh: retry,
  focusRoute,
}: Context & {
  view: string;
  id: string;
  focusRoute: React.RefObject<string | null>;
}) {
  const [data, show] = useState<Data>(),
    [error, fail] = useState("");
  const [notice, notify] = useState("");
  const [revision, reload] = useState(0);
  function refresh(message = "") {
    notify(message);
    show(undefined);
    reload((n) => n + 1);
  }
  useLayoutEffect(() => {
    if (!data) return;
    if ((revision || focusRoute.current === location.hash) && data.proposal)
      document.getElementById("decision-result")?.focus();
    focusRoute.current = null;
  }, [revision, !!data]);
  useEffect(() => {
    const controller = new AbortController();
    let generation = 0,
      timer: number,
      delay = 750;
    async function get() {
      clearTimeout(timer);
      const seq = ++generation;
      if (document.hidden) return;
      try {
        if (!demo) {
          const current = await request<User>(
            "/me",
            undefined,
            undefined,
            undefined,
            undefined,
            controller.signal,
          );
          if (seq !== generation) return;
          if (
            current.actor_id !== user.actor_id ||
            current.role !== user.role ||
            current.workspace !== user.workspace ||
            current.csrf_token !== user.csrf_token
          ) {
            invalidateRequests();
            location.reload();
            return;
          }
        }
        const result = await load(
          view,
          id,
          user,
          requestGeneration(),
          controller.signal,
        );
        if (seq !== generation) return;
        show(result);
        fail("");
        if (result.item?.state === "investigating") {
          timer = window.setTimeout(get, delay);
          delay = Math.min(delay * 1.5, 5000);
        }
      } catch (e) {
        if (e instanceof StaleIdentity) {
          if (seq === generation && !controller.signal.aborted)
            timer = window.setTimeout(get, 0);
          return;
        }
        if (e instanceof StaleRequest) return;
        if (seq === generation) fail((e as Error).message);
      }
    }
    get();
    if (demo) document.addEventListener("visibilitychange", get);
    return () => {
      controller.abort();
      generation++;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", get);
    };
  }, [view, id, user, revision]);
  if (error)
    return (
      <section className="panel">
        <p role="alert">{error}</p>
        <button onClick={() => retry()}>Retry</button>
      </section>
    );
  if (!data) return <p role="status">Loading workspace…</p>;
  return (
    <>
      {notice && <p role="alert">{notice}</p>}
      {data.rows && (
        <Queue user={user} rows={data.rows} activity={view === "activity"} />
      )}
      {data.item && <Workspace data={data} user={user} refresh={refresh} />}
      {data.proposals && (
        <>
          <div className="heading feature">
            <div>
              <span className="eyebrow">Review</span>
              <h1>
                {view === "review" && user.role !== "auditor"
                  ? "Pending review"
                  : "Proposal history"}
              </h1>
              {view === "review" && user.role === "reviewer" && (
                <a className="historyLink" href="#history">Proposal history <ChevronRight /></a>
              )}
            </div>
          </div>
          <section>
            {data.proposals.map((p) => (
              <a key={p.id} className="list" href={"#" + view + "/" + p.id}>
                <b>#{short(p.id)}</b>
                {proposalMoney(p)}
                <Badge state={p.status} />
                <ChevronRight />
              </a>
            ))}
            {!data.proposals.length && (
              <Empty
                title="No proposals"
                hint="Refresh to check for new decisions."
              />
            )}
          </section>
        </>
      )}
      {!data.item && data.proposal && (
        <>
          <a href={"#" + view} className="back">
            <ArrowLeft />
            Proposals
          </a>
          {data.proposal.status === "pending" ? (
            <>
              {data.evidenceError && (
                <>
                  <p role="alert">Evidence unavailable. {data.evidenceError}</p>
                  <button onClick={() => refresh()}>Retry evidence</button>
                </>
              )}
              {data.evidence?.length ? (
                <Evidence c={{ evidence: data.evidence }} p={data.proposal} />
              ) : (
                !data.evidenceError && <p>Linked case evidence unavailable.</p>
              )}
            </>
          ) : (
            <p>
              Historical decision
              {data.proposal.refund &&
                " · receipt values reflect the original refund"}
            </p>
          )}
          <Decisions
            p={data.proposal}
            evidence={data.evidence}
            user={user}
            refresh={refresh}
          />
        </>
      )}
      {data.catalog && <Evaluations catalog={data.catalog} />}
    </>
  );
}

function App() {
  const [hash, route] = useState(location.hash),
    [user, login] = useState<User>(),
    [error, fail] = useState("");
  const [rev, bump] = useState(0);
  const [gate, lock] = useState<
    "" | "revoked" | "checking" | "retry" | "failed" | "logout" | "changed"
  >("checking");
  const epoch = useRef(0);
  const focusRoute = useRef<string | null>(null);
  const originalSessionLogout = useRef(false);
  const sameActor = (a: User, b: User) =>
    a.actor_id === b.actor_id &&
    a.workspace === b.workspace &&
    a.role === b.role;
  async function signOut() {
    if (!user) return;
    focusRoute.current = null;
    invalidateRequests();
    const seq = ++epoch.current;
    const original = gate === "revoked" || originalSessionLogout.current;
    originalSessionLogout.current = original;
    lock("logout");
    try {
      // Membership is unnecessary for logout. Only the original session's
      // CSRF token can authorize this POST, even if the cookie changes.
      if (!original) {
        let current: User;
        try {
          current = await request<User>("/me");
        } catch (e) {
          if (!(e instanceof StaleIdentity)) throw e;
          current = await request<User>("/me");
        }
        if (seq !== epoch.current) return;
        if (
          !sameActor(current, user) ||
          current.csrf_token !== user.csrf_token
        ) {
          originalSessionLogout.current = false;
          invalidateRequests();
          lock("changed");
          return;
        }
      }
      if (!user.csrf_token) throw Error("Missing original session");
      await request("/auth/logout", {}, undefined, user.csrf_token);
      if (seq === epoch.current) location.reload();
    } catch {
      if (seq === epoch.current) lock("retry");
    }
  }
  const refresh = () => bump((n) => n + 1);
  useEffect(() => {
    const navigate = (event: Event) => {
      focusRoute.current = null;
      route(location.hash);
      // Preserve the case explorer's position when stepping through pairs.
      if (event instanceof HashChangeEvent) {
        const withinPairs = (url: string) => {
          const [path, query] = new URL(url, location.href).hash.split("?");
          return path === "#evaluations" && !new URLSearchParams(query).has("report");
        };
        if (withinPairs(event.oldURL) && withinPairs(event.newURL)) return;
      }
      scrollTo(0, 0);
    };
    const expired = (event: Event) => {
      epoch.current++;
      focusRoute.current = null;
      if ((event as CustomEvent).detail === 403) {
        lock("revoked");
        return;
      }
      login(undefined);
      lock("");
      fail("Sign in to continue.");
    };
    addEventListener("hashchange", navigate);
    addEventListener("expired", expired);
    const seq = ++epoch.current;
    identity()
      .then((u) => {
        if (seq !== epoch.current) return;
        login(u);
        lock("");
      })
      .catch(() => {
        if (seq === epoch.current) {
          lock("");
          fail("Unable to verify access. Retry.");
        }
      });
    return () => {
      removeEventListener("hashchange", navigate);
      removeEventListener("expired", expired);
    };
  }, []);
  useEffect(() => {
    if (!user || demo || (gate && gate !== "checking")) return;
    async function verify(conceal: boolean) {
      const seq = ++epoch.current;
      if (conceal) {
        invalidateRequests();
        if (
          document.querySelector("dialog[open]") &&
          document.getElementById("decision-result")
        )
          focusRoute.current = location.hash;
        lock("checking");
      }
      if (document.hidden) return;
      try {
        const current = await request<User>("/me");
        if (seq !== epoch.current) return;
        if (
          !sameActor(current, user!) ||
          current.csrf_token !== user!.csrf_token
        ) {
          invalidateRequests();
          lock("checking");
          location.reload();
          return;
        }
        lock("");
      } catch (e) {
        if (e instanceof StaleIdentity) return;
        if (seq === epoch.current) lock("failed");
      }
    }
    const visibility = () => void verify(true);
    document.addEventListener("visibilitychange", visibility);
    const timer = setInterval(() => {
      if (!gate && !document.hidden) void verify(false);
    }, 60000);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [user, gate]);
  if (gate)
    return (
      <main>
        <h1>Ops Agent</h1>
        {gate === "revoked" ? (
          <>
            <p role="alert">
              Workspace access denied. Your session may still be active.
              Sign-out was not confirmed.
            </p>
            {user?.csrf_token ? (
              <button onClick={signOut}>End original session</button>
            ) : (
              <>
                <button onClick={() => location.reload()}>Retry</button>
                {!demo && <SharedLogin />}
              </>
            )}
          </>
        ) : gate === "retry" ? (
          <>
            <p role="alert">
              Sign-out was not confirmed. Your session may still be active.
            </p>
            <button onClick={signOut}>Retry sign out</button>
          </>
        ) : gate === "changed" || gate === "failed" ? (
          <>
            <p role="alert">
              {gate === "changed"
                ? "Account changed. Sign-out was not confirmed."
                : "Access could not be verified."}
            </p>
            <button onClick={() => location.reload()}>Retry</button>
          </>
        ) : (
          <p role="status">
            {gate === "logout" ? "Signing out…" : "Checking access…"}
          </p>
        )}
      </main>
    );
  if (!user)
    return (
      <main>
        <h1>Ops Agent</h1>
        <p role="status">{error || "Opening workspace…"}</p>
        {error && <button onClick={() => location.reload()}>Retry</button>}
        {error && !demo && <SharedLogin />}
      </main>
    );
  const [page, id] = hash.slice(1).split("?")[0].split("/");
  const view =
    user.role === "auditor" && (!page || page === "cases")
      ? "activity"
      : page || "cases";
  return (
    <div className="shell">
      <aside>
        <div className="logo">
          <span>
            <Layers />
          </span>
          Ops Agent
        </div>
        <nav aria-label="Main">
          {nav
            .filter(([key]) => user.role !== "auditor" || key !== "cases")
            .map(([key, title, Icon]) => (
              <a
                key={key}
                aria-current={key === view || (key === "review" && view === "history") ? "page" : undefined}
                href={"#" + key}
              >
                <Icon />
                {title}
              </a>
            ))}
        </nav>
        <div className="meta">
          <small>Workspace</small>
          <b>{user.workspace}</b>
          {defaultProvider && (
            <p>
              <Box /> Default provider · {defaultProvider}
            </p>
          )}
        </div>
      </aside>
      <div className="body">
        <header>
          <div>
            <span className="env">{demo ? "Local demo" : "Shared"}</span>
            <span className="subtitle">
              Synthetic data · simulated refunds
              {defaultProvider && (
                <span className="mobileModel">
                  Default provider · {defaultProvider}
                </span>
              )}
            </span>
          </div>
          <div>
            <button title="Refresh" aria-label="Refresh" onClick={refresh}>
              <RefreshCw />
            </button>
            {demo ? (
              <div className="persona">
                <CircleUserRound aria-hidden="true" />
                <select
                  aria-label="Demo persona"
                  value={user.role}
                  onChange={(e) => {
                    sessionStorage.persona = e.target.value;
                    location.href = location.pathname + "#cases";
                    location.reload();
                  }}
                >
                  <option value="analyst">Analyst</option>
                  <option value="reviewer">Reviewer</option>
                  <option value="auditor">Auditor</option>
                </select>
              </div>
            ) : (
              <>
                <span title={user.actor_id}>
                  {words(user.role)} · {user.actor_id.slice(-6)}
                </span>
                <button onClick={signOut}>Sign out</button>
              </>
            )}
          </div>
        </header>
        <main>
          {error && <p role="alert">{error}</p>}
          <Screen
            key={view + id + rev}
            focusRoute={focusRoute}
            view={view}
            id={id}
            user={user}
            refresh={refresh}
          />
        </main>
      </div>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);

function SharedLogin() {
  return (
    <form action="/auth/login">
      <input type="hidden" name="return" value="console" />
      <label>
        Workspace
        <input required name="workspace" />
      </label>
      <button className="primary">Sign in</button>
    </form>
  );
}

function Evidence({
  c,
  p,
}: {
  c: { evidence: Payment[]; blocking_proposal_id?: string | null };
  p?: Proposal;
}) {
  return (
    <section className="panel evidence">
      <h2>Payment evidence · {c.evidence.length}</h2>
      {c.evidence.length === 0 && (
        <p>Payment records appear when the investigation retrieves them.</p>
      )}
      <Comparison payments={c.evidence} p={p} />
      {c.evidence.map((pay) => (
        <article
          key={pay.id}
          className={pay.id === p?.payment_id ? "target" : ""}
        >
          <div className="between">
            <b>{money(pay)}</b>
            <Badge state={pay.refunded ? "refunded" : pay.status} />
          </div>
          {pay.id === p?.payment_id && (
            <strong>
              {c.blocking_proposal_id === p.id
                ? "Blocking proposal"
                : "Proposal target"}
            </strong>
          )}
          {p?.invoice_id === pay.invoice_id && (
            <small>{pay.id === p?.payment_id && " · "}Target invoice</small>
          )}
          <dl>
            <dt>Payment</dt>
            <dd>
              <Reference value={pay.id} />
            </dd>
            <dt>Invoice</dt>
            <dd>
              <Reference value={pay.invoice_id} />
            </dd>
            <dt>Invoice total</dt>
            <dd>
              {pay.invoice_amount_cents != null && pay.invoice_currency
                ? money({
                    amount_cents: pay.invoice_amount_cents,
                    currency: pay.invoice_currency,
                  })
                : "Not recorded"}
            </dd>
            <dt>Payment method</dt>
            <dd>Group {pay.method_group + 1}</dd>
            <dt>Captured</dt>
            <dd>{date(pay.captured_at)}</dd>
            <dt>Prior refund</dt>
            <dd>{pay.refunded ? "Yes" : "No"}</dd>
          </dl>
        </article>
      ))}
    </section>
  );
}
