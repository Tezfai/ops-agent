"""Bounded scripted provider and two-tool gateway for synthetic investigations."""
import json
import re
import time
import uuid
from collections import Counter, defaultdict
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from ops_agent import review
from ops_agent.actors import Actor
from ops_agent.agent import ModelTurn, NoArguments, ProposalArguments, ToolCall
from ops_agent.errors import PolicyRefusal
from ops_agent.models import (
    SCRIPTED_MODEL_ID, AuditEvent, Case, Customer, Invoice, Payment, Refund, RefundProposal, Run, ToolEvent,
)

MAX_PAYMENTS = 100
Clarification = Literal["currency_mismatch", "amount_mismatch", "multiple_captures", "capture_order_unknown",
                        "multiple_candidates", "missing_evidence"]


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["no_refund", "clarify"]
    reason: Clarification | None = None

    @model_validator(mode="after")
    def validate_reason(self):
        if (self.decision == "clarify") != (self.reason is not None):
            raise ValueError("Only a clarification requires a reason.")
        return self


def clarify(reason: str) -> ModelTurn:
    return ModelTurn([], json.dumps({"decision": "clarify", "reason": reason}), reported_model=SCRIPTED_MODEL_ID)


class ScriptedModel:
    """Suggest a candidate from the same evidence a model sees. Policy stays in review.propose."""

    def next_turn(self, history: list[dict]) -> ModelTurn:
        if len(history) == 1:
            return ModelTurn([ToolCall("list", "list_payments", "{}")], reported_model=SCRIPTED_MODEL_ID)
        payments = history[-1]["payments"]
        groups = defaultdict(list)
        for payment in payments:
            if payment["status"] == "captured":
                groups[payment["invoice_id"]].append(payment)
        candidates = []
        for captures in groups.values():
            first = captures[0]
            for payment in captures:
                if payment["currency"] != payment.get("invoice_currency", first["currency"]):
                    return clarify("currency_mismatch")
                if payment["amount_cents"] != payment.get("invoice_amount_cents", first["amount_cents"]):
                    return clarify("amount_mismatch")
            if len(captures) > 2:
                return clarify("multiple_captures")
            if len(captures) == 2:
                second = captures[1]
                if first["captured_at"] == second["captured_at"]:
                    return clarify("capture_order_unknown")
                if not second["refunded"] and first["method_group"] == second["method_group"]:
                    candidates.append(second["id"])
        if len(candidates) == 1:
            args = json.dumps({"payment_id": candidates[0]})
            return ModelTurn([ToolCall("propose", "propose_refund", args)], reported_model=SCRIPTED_MODEL_ID)
        if candidates or not payments:
            return clarify("multiple_candidates" if candidates else "missing_evidence")
        return ModelTurn([], '{"decision":"no_refund"}', reported_model=SCRIPTED_MODEL_ID)


def evidence(session: Session, item: Case) -> list[dict]:
    refunded = exists(select(Refund.id).where(Refund.payment_id == Payment.id))
    rows = session.execute(select(Payment, Invoice.amount_cents, Invoice.currency, refunded).join(Invoice).where(
        Invoice.customer_id == item.customer_id).order_by(Payment.captured_at, Payment.id).limit(MAX_PAYMENTS + 1))
    groups = {}
    result = []
    for payment, amount, currency, prior in rows:
        result.append({"id": str(payment.id), "invoice_id": str(payment.invoice_id),
                       "status": payment.status, "captured_at": payment.captured_at.isoformat(),
                       "amount_cents": payment.amount_cents, "currency": payment.currency, "refunded": prior,
                       "invoice_amount_cents": amount, "invoice_currency": currency,
                       "method_group": groups.setdefault(payment.payment_method, len(groups))})
    return result


def reconcile_evidence(session: Session, item: Case, run: Run, actor: Actor, previous: ToolEvent,
                       target_invoice: uuid.UUID | None = None) -> str | None:
    """Fence the final decision or proposal against edits and new captures until commit.

    Foreign-key checks on new invoices, payments and refunds take key-share
    locks on these parents. Lock top-down, then read a fresh statement snapshot.
    """
    session.execute(select(Customer.id).where(Customer.id == item.customer_id).with_for_update())
    session.execute(select(Invoice.id).where(Invoice.customer_id == item.customer_id)
                    .order_by(Invoice.id).with_for_update())
    session.execute(select(Payment.id).join(Invoice).where(Invoice.customer_id == item.customer_id)
                    .order_by(Payment.id).limit(MAX_PAYMENTS + 1).with_for_update(of=Payment))
    listed = previous.evidence or []
    changed = listed != evidence(session, item)
    if target_invoice and not changed:
        # The ordinary proposal path checks eligibility and pending reuse under these locks.
        return None

    # Without a target, only invoices with a pair in this run are relevant.
    # Do not pick an arbitrary pending proposal for the customer.
    counts = Counter(uuid.UUID(p["invoice_id"]) for p in listed)
    invoices = [target_invoice] if target_invoice else [i for i, count in counts.items() if count >= 2]
    if invoices:
        pending = session.execute(
            select(RefundProposal, Payment, Invoice)
            .join(Payment, Payment.id == RefundProposal.payment_id).join(Invoice, Invoice.id == Payment.invoice_id)
            .where(Invoice.customer_id == item.customer_id, Invoice.id.in_(invoices),
                   Payment.id.in_([uuid.UUID(p["id"]) for p in listed]), RefundProposal.status == "pending")
            .order_by(RefundProposal.id).with_for_update(of=RefundProposal)
        )
        stale = [(proposal.id, reason) for proposal, payment, invoice in pending
                 if (reason := review.stale_reason(session, actor, proposal, payment, invoice))]
        if len(stale) > 1:
            return "multiple_pending_reviews"
        if stale:
            run.blocking_proposal_id, run.stale_reason = stale[0]
            return "evidence_changed" if changed else "existing_proposal_stale"
    return "evidence_changed" if changed else None


def dispatch(session: Session, item: Case, run: Run, actor: Actor, previous: ToolEvent | None,
             call: ToolCall) -> ToolEvent:
    """One read, then at most one proposal. Never persist unchecked model strings."""
    start = time.monotonic()
    step = 2 if previous else 1
    name = call.name if call.name in ("list_payments", "propose_refund") else "unknown"
    valid_id = isinstance(call.call_id, str) and re.fullmatch(r"[\w.-]{1,80}", call.call_id)
    repeated = previous and previous.call_id == call.call_id
    event = ToolEvent(run_id=run.id, step=step, tool=name, outcome="failed",
                      call_id=call.call_id if valid_id and not repeated else f"!invalid-{step}")
    if not valid_id or not isinstance(call.arguments, str) or len(call.arguments) > 1024:
        event.reason = "malformed_arguments"
    elif name == "unknown":
        event.reason = "unknown_tool"
    elif repeated or (previous and name == "list_payments"):
        event.reason = "repeated_call"
    else:
        try:
            if name == "list_payments":
                NoArguments.model_validate_json(call.arguments, strict=True)
                rows = evidence(session, item)
                if len(rows) > MAX_PAYMENTS:
                    event.reason = "incomplete_evidence"
                else:
                    event.evidence = rows
                    event.outcome = "ok"
            else:
                args = ProposalArguments.model_validate_json(call.arguments, strict=True)
                listed = previous.evidence if previous else None
                target = next((p for p in listed or [] if p["id"] == str(args.payment_id)), None)
                if previous is None or target is None:
                    event.reason = "unseen_payment"
                else:
                    event.target = args.payment_id
                    reason = reconcile_evidence(session, item, run, actor, previous, uuid.UUID(target["invoice_id"]))
                    if reason:
                        event.outcome = "blocked"
                        event.reason = reason
                        run.decision_reason = reason
                    else:
                        result = review.propose(session, args.payment_id, actor, str(run.id), item.customer_id)
                        run.proposal_id = result["id"]
                        event.outcome = "reused" if result["reused"] else "created"
        except ValidationError:
            event.reason = "malformed_arguments"
        except PolicyRefusal as exc:
            event.outcome = "blocked"
            event.reason = exc.reason
            if exc.reason == "existing_proposal_stale":
                run.blocking_proposal_id = uuid.UUID(str(exc.extra["proposal_id"]))
                run.stale_reason = str(exc.extra["stale_reason"])
    event.duration_ms = int((time.monotonic() - start) * 1000)
    session.add(event)
    # Insert while the parent is still running, even for a terminal refusal.
    session.flush()
    session.add(AuditEvent(workspace=item.workspace_id, actor_type="worker", actor_id="investigation-worker",
                           occurred_at=func.clock_timestamp(), action=name, target_type="run",
                           target_id=run.id, outcome=event.outcome,
                           correlation_id=str(run.id), details={"step": step, "reason": event.reason,
                                                                 "duration_ms": event.duration_ms}))
    return event
