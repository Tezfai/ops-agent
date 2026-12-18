import React, { useEffect, useState, useRef } from "react";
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
} from "lucide-react";
import "@fontsource-variable/inter/index.css";
import "./style.css";
import {
  identity,
  demo,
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
    timeStyle: "short",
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
  useEffect(() => {
    const d = ref.current!;
    d.showModal();
    return () => d.close();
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
            location.hash = "cases/" + result.id;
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
            autoFocus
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
type Context = { user: User; refresh: () => void };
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
      <div className="heading">
        <div>
          <h1>{activity ? "Case activity" : "Case queue"}</h1>
          <p>
            {activity
              ? "Select a case to inspect its audit trail."
              : "Investigate reported charges and track review decisions."}
          </p>
        </div>
        {!activity && user.role === "analyst" && (
          <button className="primary" onClick={() => create(true)}>
            <Plus />
            New case
          </button>
        )}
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
      <section>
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
            href={"#" + (activity ? "activity" : "cases") + "/" + c.id}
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
          {results.length} of {rows.length} cases
        </div>
      </section>
      {creating && <Create close={() => create(false)} />}
    </>
  );
}

function Decisions(props: { p: Proposal } & Context) {
  const { p } = props;
  // Discard any open confirmation when a background refresh changes its target.
  const key = JSON.stringify([
    p.id, p.version, p.status, p.evidence_version, p.current_evidence_version,
    p.payment_id, p.amount_cents, p.currency, p.stale_reason, p.review_actions,
  ]);
  return <DecisionPanel key={key} {...props} />;
}

function DecisionPanel({ user, p, refresh }: { p: Proposal } & Context) {
  const [selection, choose] = useState<{ action: ReviewAction; target: Proposal }>(),
    [busy, set] = useState(false);
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy || !selection) return;
    const { action, target } = selection;
    const reason = new FormData(e.currentTarget).get("reason");
    set(true);
    const storage = "approval:" + user.actor_id + ":" + target.id + ":" + target.version;
    try {
      const key = sessionStorage.getItem(storage) || crypto.randomUUID();
      if (action === "approve") sessionStorage.setItem(storage, key);
      await request(
        "/proposals/" + target.id + "/" + action,
        { expected_version: target.version, ...(reason ? { reason } : {}) },
        action === "approve" ? key : undefined,
      );
    } catch (e) {
      sessionStorage.reviewNotice =
        (e as Error).message + " Check the current decision below.";
    } finally {
      choose(undefined);
      refresh();
    }
  }
  return (
    <section className="panel">
      <div className="between">
        <h2>Proposal</h2>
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
              <a href={"#cases/" + id}>#{short(id)}</a>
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
          <strong>{money(p.refund)}</strong>{" "}
          <Reference value={p.refund.id} />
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
              <button type="button" disabled={busy} onClick={() => choose(undefined)}>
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
  rows?: Case[];
  proposals?: Proposal[];
  item?: Detail;
  run?: Run;
  proposal?: Proposal;
  events?: Entry[];
};
async function load(view: string, id: string, user: User): Promise<Data> {
  if (id && !/^[a-f0-9-]{36}$/.test(id)) throw Error("Invalid reference");
  if (view === "evaluations") return {};
  if (view === "review" || view === "history" || user.role === "auditor") {
    if (id) return { proposal: await request("/proposals/" + id) };
    if (view === "review" && user.role !== "auditor")
      return { proposals: await pages("/proposals?status=pending") };
    const proposals = await pages<Proposal>("/proposals");
    return { proposals: proposals.filter((p) => p.status !== "pending") };
  }
  if (!id) return { rows: await pages("/cases") };
  const path = "/cases/" + id,
    item = await request<Detail>(path);
  const pid = item.proposal_id || item.blocking_proposal_id;
  const [run, proposal, events] = await Promise.all([
    item.latest_run_id
      ? request<Run>("/runs/" + item.latest_run_id)
      : undefined,
    pid ? request<Proposal>("/proposals/" + pid) : undefined,
    pages<Entry>(path + "/events"),
  ]);
  return { item, run, proposal, events };
}
function Workspace({ data, user, refresh }: { data: Data } & Context) {
  const { item: c, run, proposal: p, events } = data;
  const [busy, set] = useState(false);
  if (!c) return null;
  async function investigate() {
    set(true);
    try {
      await request("/cases/" + c!.id + "/runs", {});
    } catch (e) {
      sessionStorage.reviewNotice = (e as Error).message;
    }
    refresh();
  }
  return (
    <>
      <a className="back" href="#cases">
        <ArrowLeft />
        Case queue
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
          <section className="panel evidence">
            <h2>Payment evidence · {c.evidence.length}</h2>
            {c.evidence.length === 0 && (
              <p>
                Payment records appear when the investigation retrieves them.
              </p>
            )}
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
                  <strong>{c.blocking_proposal_id === p.id ? "Blocking proposal" : "Proposal target"}</strong>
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
                  <dt>Captured</dt>
                  <dd>{date(pay.captured_at)}</dd>
                  <dt>Prior refund</dt>
                  <dd>{pay.refunded ? "Yes" : "No"}</dd>
                </dl>
              </article>
            ))}
          </section>
          <section className="panel timeline">
            <h2>Activity</h2>
            {events?.map((e) => (
              <div key={e.id} className="event">
                <b>{words(e.action)}</b> · {words(e.outcome)}
                <small>
                  {date(e.occurred_at)} · {e.actor_id}
                </small>
                {e.details.reason && <p>{words(e.details.reason)}</p>}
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
            <p>
              <Box /> Scripted model
            </p>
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
            {(c.stale_reason || c.decision_reason) && (
              <p>{words(c.stale_reason || c.decision_reason || "")}</p>
            )}
            {c.can_investigate && (
              <button disabled={busy} onClick={investigate} className="primary">
                <Search />
                Investigate
              </button>
            )}
          </section>
          {p && (
            <div className="decision">
              <Decisions p={p} user={user} refresh={refresh} />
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
  refresh,
}: Context & { view: string; id: string }) {
  const [data, show] = useState<Data>(),
    [error, fail] = useState("");
  const [notice] = useState(() => sessionStorage.reviewNotice);
  useEffect(() => {
    sessionStorage.removeItem("reviewNotice");
    let generation = 0,
      timer: number,
      delay = 750;
    async function get() {
      clearTimeout(timer);
      const seq = ++generation;
      if (document.hidden) return;
      try {
        const result = await load(view, id, user);
        if (seq !== generation) return;
        show(result);
        fail("");
        if (result.item?.state === "investigating") {
          timer = window.setTimeout(get, delay);
          delay = Math.min(delay * 1.5, 5000);
        }
      } catch (e) {
        if (seq === generation) fail((e as Error).message);
      }
    }
    get();
    document.addEventListener("visibilitychange", get);
    return () => {
      generation++;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", get);
    };
  }, [view, id, user]);
  if (error)
    return (
      <section className="panel">
        <p role="alert">{error}</p>
        <button onClick={refresh}>Retry</button>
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
          <div className="heading">
            <h1>
              {view === "review" && user.role !== "auditor"
                ? "Pending review"
                : "Proposal history"}
            </h1>
            {view === "review" && user.role === "reviewer" && (
              <a href="#history">Proposal history</a>
            )}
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
          <Decisions p={data.proposal} user={user} refresh={refresh} />
        </>
      )}
      {view === "evaluations" && (
        <section>
          <Empty
            title="Evaluation reports unavailable"
            hint="The verified report catalog is planned for Feature 8. No live model is connected."
          />
        </section>
      )}
    </>
  );
}

function App() {
  const [hash, route] = useState(location.hash),
    [user, login] = useState<User>(),
    [error, fail] = useState("");
  const [rev, bump] = useState(0);
  const refresh = () => bump((n) => n + 1);
  useEffect(() => {
    const navigate = () => {
      route(location.hash);
      scrollTo(0, 0);
    };
    const expired = () => {
      login(undefined);
      fail("Sign in to continue.");
    };
    addEventListener("hashchange", navigate);
    addEventListener("expired", expired);
    identity()
      .then(login)
      .catch((e) =>
        fail(
          e instanceof Failure && e.status === 401
            ? "Sign in to continue."
            : e.message,
        ),
      );
    return () => {
      removeEventListener("hashchange", navigate);
      removeEventListener("expired", expired);
    };
  }, []);
  if (!user)
    return (
      <main>
        <h1>Ops Agent</h1>
        <p role="status">{error || "Opening workspace…"}</p>
        {error && <button onClick={() => location.reload()}>Retry</button>}
        {error && !demo && (
          <form action="/auth/login">
            <input type="hidden" name="return" value="console" />
            <label>
              Workspace
              <input required name="workspace" />
            </label>
            <button className="primary">Sign in</button>
          </form>
        )}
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
        <nav>
          {nav
            .filter(([key]) => user.role !== "auditor" || key !== "cases")
            .map(([key, title, Icon]) => (
              <a
                key={key}
                aria-current={key === view ? "page" : undefined}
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
          <p>
            <Box /> Scripted model
          </p>
        </div>
      </aside>
      <div className="body">
        <header>
          <div>
            <span className="env">{demo ? "Local demo" : "Shared"}</span>
            <span className="subtitle">
              Synthetic data · simulated refunds
              <span className="mobileModel"> · Scripted model</span>
            </span>
          </div>
          <div>
            <button title="Refresh" aria-label="Refresh" onClick={refresh}>
              <RefreshCw />
            </button>
            {demo ? (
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
            ) : (
              <>
                <span title={user.actor_id}>
                  {words(user.role)} · {user.actor_id.slice(-6)}
                </span>
                <button
                  onClick={async () => {
                    await request("/auth/logout", {});
                    location.reload();
                  }}
                >
                  Sign out
                </button>
              </>
            )}
          </div>
        </header>
        <main>
          <Screen
            key={view + id + rev}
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
