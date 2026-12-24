"""Bounded scripted provider and two-tool gateway for synthetic investigations."""
import json
import re
import time
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from ops_agent import review
from ops_agent.actors import Actor
from ops_agent.agent import ModelTurn, NoArguments, ProposalArguments, ToolCall
from ops_agent.errors import PolicyRefusal
from ops_agent.models import (
    SCRIPTED_MODEL_ID, AuditEvent, Case, Customer, Invoice, Payment, Refund, RefundProposal, Run, ToolEvent,
)
from ops_agent.policy import MANUAL_REVIEW_CAPTURE_COUNT

MAX_PAYMENTS = 100
Clarification = Literal["currency_mismatch", "amount_mismatch", "multiple_captures", "capture_order_unknown",
                        "multiple_candidates", "missing_evidence"]


def parse_model_json(raw: str | bytearray) -> dict:
    """Reject ambiguous fields at every depth before a decoder can keep only the last value."""
    def unique_fields(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("Duplicate JSON field")
        return obj

    def reject_constant(_):
        raise ValueError("Invalid JSON number")

    try:
        obj = json.loads(raw, object_pairs_hook=unique_fields, parse_constant=reject_constant)
    except RecursionError:
        raise ValueError("Excessive JSON depth") from None
    if not isinstance(obj, dict):
        raise ValueError("Expected a JSON object")
    return obj


def tool_arguments(name: str, raw: str) -> NoArguments | ProposalArguments | None:
    try:
        obj = parse_model_json(raw)
        if name == "list_payments":
            return NoArguments.model_validate(obj, strict=True)
        # Strict UUID validation accepts strings in JSON mode only.
        return ProposalArguments.model_validate_json(raw, strict=True)
    except ValueError:
        return None


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["no_refund", "clarify"]
    reason: Clarification | None = None

    @model_validator(mode="after")
    def validate_reason(self):
        if (self.decision == "clarify") != (self.reason is not None):
            raise ValueError("Only a clarification requires a reason.")
        return self


@dataclass(frozen=True)
class Assessment:
    candidate: str | None = None
    reason: Clarification | None = None


def _assess_invoice(captures: list[dict]) -> Assessment:
    first = captures[0]
    for payment in captures:
        if payment["currency"] != payment.get("invoice_currency", first["currency"]):
            return Assessment(reason="currency_mismatch")
        if payment["amount_cents"] != payment.get("invoice_amount_cents", first["amount_cents"]):
            return Assessment(reason="amount_mismatch")
    if len(captures) >= MANUAL_REVIEW_CAPTURE_COUNT:
        return Assessment(reason="multiple_captures")
    if len(captures) == 2:
        second = captures[1]
        if first["captured_at"] == second["captured_at"]:
            return Assessment(reason="capture_order_unknown")
        # A correction can move a previously refunded payment into first place.
        if not first["refunded"] and not second["refunded"] and first["method_group"] == second["method_group"]:
            return Assessment(candidate=second["id"])
    return Assessment()


def assess_payments(payments: list[dict]) -> Assessment:
    """Screen the ordered snapshot for possible duplicates. Only policy.evaluate grants eligibility."""
    if not payments:
        return Assessment(reason="missing_evidence")
    groups = defaultdict(list)
    for payment in payments:
        if payment["status"] == "captured":
            groups[payment["invoice_id"]].append(payment)
    candidate = reason = None
    for captures in groups.values():
        invoice = _assess_invoice(captures)
        # An unrelated mismatch must never conceal a choice between two valid pairs.
        if candidate and invoice.candidate:
            return Assessment(reason="multiple_candidates")
        candidate = candidate or invoice.candidate
        reason = reason or invoice.reason
    return Assessment(reason=reason) if reason else Assessment(candidate=candidate)


class ScriptedModel:
    """Suggest a candidate from the same evidence a model sees. Policy stays in review.propose."""

    def next_turn(self, history: list[dict]) -> ModelTurn:
        if len(history) == 1:
            return ModelTurn([ToolCall("list", "list_payments", "{}")], reported_model=SCRIPTED_MODEL_ID)
        assessment = assess_payments(history[-1]["payments"])
        if assessment.candidate:
            args = json.dumps({"payment_id": assessment.candidate})
            return ModelTurn([ToolCall("propose", "propose_refund", args)], reported_model=SCRIPTED_MODEL_ID)
        if assessment.reason:
            decision = json.dumps({"decision": "clarify", "reason": assessment.reason})
            return ModelTurn([], decision, reported_model=SCRIPTED_MODEL_ID)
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
    reason = "evidence_changed" if changed else None
    if target_invoice and not changed:
        # The provider saw no ticket text that could disambiguate two eligible pairs.
        # Keep stale review links below, but never choose a pair on the analyst's behalf.
        reason = assess_payments(listed).reason
        if reason != "multiple_candidates":
            # An unclear charge on another invoice still needs a person, so do not let this proposal hide it.
            # Problems on the target's own invoice go to policy, with the pending reuse checks, under these locks.
            others = [payment for payment in listed if payment["invoice_id"] != str(target_invoice)]
            reason = assess_payments(others).reason if others else None
            if reason is None:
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
        stale = [(proposal.id, stale_reason) for proposal, payment, invoice in pending
                 if (stale_reason := review.stale_reason(session, actor, proposal, payment, invoice))]
        if len(stale) > 1:
            return "multiple_pending_reviews"
        if stale:
            run.blocking_proposal_id, run.stale_reason = stale[0]
            return "evidence_changed" if changed else "existing_proposal_stale"
    return reason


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
    elif (args := tool_arguments(name, call.arguments)) is None:
        event.reason = "malformed_arguments"
    else:
        try:
            if isinstance(args, NoArguments):
                rows = evidence(session, item)
                if len(rows) > MAX_PAYMENTS:
                    event.reason = "incomplete_evidence"
                else:
                    event.evidence = rows
                    event.outcome = "ok"
            else:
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
