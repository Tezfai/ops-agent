import React, { useLayoutEffect, useRef, useState } from "react";
import { CircleCheck, CreditCard, FileText, ReceiptText } from "lucide-react";
import { request, type Payment, type Proposal, type ReviewAction, type User } from "./api";
import { Badge, Modal, Reference, date, money, proposalMoney, queueQuery, short, words } from "./display";

type Context = { user: User; refresh: (notice?: string) => void };

export function Decisions({
  evidence,
  ...props
}: { p: Proposal; evidence?: Payment[] } & Context) {
  const { p } = props;
  // Require a visible comparison. The server alone decides eligibility.
  const invoicePayments = evidence?.filter((pay) =>
    p.invoice_id && pay.invoice_id === p.invoice_id && pay.status === "captured"
  );
  const missing = p.review_actions?.includes("approve") &&
    (!invoicePayments?.some((pay) => pay.id === p.payment_id) ||
      !invoicePayments.some((pay) => pay.id !== p.payment_id));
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
    invoicePayments,
  ]);
  const previous = useRef(key);
  useLayoutEffect(() => {
    if (previous.current !== key)
      document.getElementById("decision-result")?.focus();
    previous.current = key;
  }, [key]);
  return (
    <div className="decisionContent">
      {missing && (
        <p role="status">
          Approval unavailable without both captures on the target invoice. Ask an analyst to
          investigate this payment in a case, then reopen the proposal.
        </p>
      )}
      <DecisionPanel key={key} {...props} p={visible} />
    </div>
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
    <section className={"panel proposal " + (p.refund ? "withReceipt" : "")}>
      <div className="between">
        <h2
          className="iconTitle"
          id="decision-result"
          tabIndex={-1}
          aria-label={"Proposal " + words(p.status) + " " + proposalMoney(p)}
        >
          <FileText /> Proposal
        </h2>
        <Badge state={p.status} />
      </div>
      <h3>{proposalMoney(p)}</h3>
      {p.status === "pending" && p.review_actions?.includes("approve") && (
        <p className="reviewHint">Check the invoice, capture order and prior refunds before deciding.</p>
      )}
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
        {p.decided_at && (
          <>
            <dt>Decision time</dt>
            <dd><time dateTime={p.decided_at}>{date(p.decided_at)}</time></dd>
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
        <div className="receipt" role="group" aria-label="Original receipt">
          <CircleCheck className="seal" />
          <b>Simulated refund receipt</b>
          <strong>{money(p.refund)}</strong>
          <div className="receiptNumber">
            <small>Receipt ID</small>
            <Reference value={p.refund.id} />
          </div>
          {p.refund.payment_id && <small>Issued for payment #{short(p.refund.payment_id)}</small>}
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
            <p className="confirmPayment">Payment {selection.target.payment_id}</p>
            {selection.action === "approve" && (
              <p>Confirming records one simulated refund. This decision is final.</p>
            )}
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
        <p className="invoiceSummary">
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

export function Evidence({
  c,
  p,
}: {
  c: { evidence: Payment[]; blocking_proposal_id?: string | null };
  p?: Proposal;
}) {
  // Keep payment order within each invoice. Only the server picks the target.
  const sameInvoice = c.evidence.filter((pay) => pay.invoice_id === p?.invoice_id);
  const others = c.evidence.filter((pay) => pay.invoice_id !== p?.invoice_id);
  function cards(payments: Payment[]) {
    return (
      <div className="paymentGrid">
        {payments.map((pay) => (
          <PaymentCard key={pay.id} pay={pay} p={p} blocking={!!p && c.blocking_proposal_id === p.id} />
        ))}
      </div>
    );
  }
  return (
    <section className="panel evidence">
      <h2 className="iconTitle"><CreditCard />Payment evidence · {c.evidence.length}</h2>
      {c.evidence.length === 0 && (
        <p>Payment records appear when the investigation retrieves them.</p>
      )}
      <Comparison payments={c.evidence} p={p} />
      {sameInvoice.length > 0 && cards(sameInvoice)}
      {sameInvoice.length > 0 && others.length > 0 && (
        <div className="otherInvoices">
          <ReceiptText />Other invoices
          {p?.status === "pending" && (
            <button className="jumpDecision linkButton" onClick={() => {
              const result = document.getElementById("decision-result");
              result?.focus({ preventScroll: true });
              result?.scrollIntoView({ block: "start" });
            }}>Go to proposal</button>
          )}
        </div>
      )}
      {others.length > 0 && cards(others)}
    </section>
  );
}

function PaymentCard({ pay, p, blocking }: { pay: Payment; p?: Proposal; blocking: boolean }) {
  return (
    <article
      className={pay.id === p?.payment_id ? "target" : ""}
    >
      <div className="between">
        <b>{money(pay)}</b>
        <Badge state={pay.refunded ? "refunded" : pay.status} />
      </div>
      {pay.id === p?.payment_id && (
        <strong>
          {blocking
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
        <dd><time dateTime={pay.captured_at}>{date(pay.captured_at)}</time></dd>
        <dt>Prior refund</dt>
        <dd>{pay.refunded ? "Yes" : "No"}</dd>
      </dl>
    </article>
  );
}
