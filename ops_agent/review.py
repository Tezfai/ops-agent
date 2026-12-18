"""Human review transactions: approve, reject and invalidate refund proposals.

Each action runs in one transaction that locks invoice -> payment -> proposal
(the same order as proposal creation), checks the expected version, changes
state, appends an audit event and, for approval, stores the idempotent receipt.
Nothing is committed unless all of it is.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ops_agent import policy
from ops_agent.actors import PROPOSE, REVIEW, Actor, ActorDenied
from ops_agent.errors import PolicyRefusal
from ops_agent.models import AuditEvent, Customer, IdempotencyKey, Invoice, Payment, Refund, RefundProposal

APPROVE_OPERATION = "approve_refund_proposal"
REJECTION_REASONS = ("not_a_duplicate", "insufficient_evidence", "customer_withdrew", "other")
IDEMPOTENCY_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{8,200}$")


def not_found(kind: str) -> PolicyRefusal:
    return PolicyRefusal(404, "not_found", f"{kind} not found.")


def lock_scoped_payment(session: Session, payment_id: uuid.UUID, actor: Actor) -> tuple[Payment, Invoice] | None:
    """Lock invoice, then payment, re-reading both. Every writer uses this order.

    The invoice is the serialization point because eligibility depends on sibling
    payments. Scope is checked before anything is locked or returned, so a payment
    outside the caller's scope is indistinguishable from a missing one.
    """
    invoice_id = session.scalar(
        select(Payment.invoice_id).join(Invoice).join(Customer)
        .where(Payment.id == payment_id, actor.customer_scope())
        .with_for_update(read=True, of=Customer)
    )
    if invoice_id is None:
        return None
    invoice = session.scalar(
        select(Invoice).join(Customer).where(Invoice.id == invoice_id, actor.customer_scope())
        .with_for_update(of=Invoice).execution_options(populate_existing=True)
    )
    payment = session.scalar(
        select(Payment).where(Payment.id == payment_id, Payment.invoice_id == invoice_id)
        .with_for_update().execution_options(populate_existing=True)
    )
    if invoice is None or payment is None:
        return None
    return payment, invoice


def pending_proposal_for(session: Session, payment_id: uuid.UUID) -> RefundProposal | None:
    return session.scalar(
        select(RefundProposal).where(RefundProposal.payment_id == payment_id, RefundProposal.status == "pending")
        .with_for_update().execution_options(populate_existing=True)
    )


@dataclass(frozen=True)
class Locked:
    proposal: RefundProposal
    payment: Payment
    invoice: Invoice


def lock_proposal(session: Session, proposal_id: uuid.UUID, actor: Actor) -> Locked:
    actor.require(REVIEW)
    payment_id = session.scalar(
        select(RefundProposal.payment_id).join(Payment).join(Invoice).join(Customer)
        .where(RefundProposal.id == proposal_id, actor.customer_scope())
    )
    locked = lock_scoped_payment(session, payment_id, actor) if payment_id is not None else None
    proposal = session.scalar(
        select(RefundProposal).where(RefundProposal.id == proposal_id, RefundProposal.payment_id == payment_id)
        .with_for_update().execution_options(populate_existing=True)
    ) if locked is not None else None
    if locked is None or proposal is None:
        raise not_found("Proposal")
    if not actor.local and proposal.created_by == actor.actor_id:
        raise ActorDenied(403, "reviewer_separation", "A different operator must review this proposal.")
    return Locked(proposal, *locked)


def stale_reason(session: Session, actor: Actor, proposal: RefundProposal, payment: Payment,
                 invoice: Invoice) -> str | None:
    if not actor.local and proposal.created_by is None:
        return "proposal_initiator_unknown"
    return policy.staleness(session, proposal, payment, invoice)


def review_options(session: Session, actor: Actor, proposal: RefundProposal, payment: Payment,
                   invoice: Invoice) -> dict:
    """Advisory detail only. Mutations independently lock and recheck their target."""
    if proposal.status != "pending":
        return {"review_actions": [], "stale_reason": None, "current_evidence_version": None}
    stale = stale_reason(session, actor, proposal, payment, invoice)
    current = policy.evidence_fingerprint(session, invoice) if stale else proposal.evidence_fingerprint
    actions = []
    if actor.can(REVIEW) and (actor.local or proposal.created_by != actor.actor_id):
        if not stale:
            actions.append("approve")
        if stale != "proposal_initiator_unknown":
            actions.append("reject")
        if stale:
            actions.append("invalidate")
    return {"review_actions": actions, "stale_reason": stale, "current_evidence_version": current}


def refund_receipt(refund: Refund) -> dict:
    return {"id": str(refund.id), "proposal_id": str(refund.proposal_id), "payment_id": str(refund.payment_id),
            "amount_cents": refund.amount_cents, "currency": refund.currency}


def proposal_view(proposal: RefundProposal, payment: Payment, refund: Refund | None = None) -> dict:
    return {
        "id": proposal.id, "payment_id": proposal.payment_id, "status": proposal.status, "created_by": proposal.created_by,
        "amount_cents": payment.amount_cents, "currency": payment.currency, "version": proposal.version,
        "decision_reason": proposal.decision_reason, "decided_by": proposal.decided_by,
        "decided_at": proposal.decided_at,
        "refund": refund_receipt(refund) if refund else None,
    }


def require_pending(proposal: RefundProposal, expected_version: int) -> None:
    if proposal.status != "pending":
        raise PolicyRefusal(409, "proposal_not_pending", f"Proposal is already {proposal.status}.",
                            status=proposal.status, version=proposal.version, decided_by=proposal.decided_by)
    if expected_version != proposal.version:
        raise PolicyRefusal(409, "proposal_version_mismatch",
                            "Proposal changed since you loaded it. Refresh before reviewing.",
                            version=proposal.version)


def record_decision(session: Session, locked: Locked, status: str, reason: str, actor: Actor, action: str,
                    correlation_id: str | None, details: dict) -> None:
    proposal = locked.proposal
    previous_version = proposal.version
    proposal.status = status
    proposal.decision_reason = reason
    proposal.decided_by = actor.actor_id
    proposal.decided_at = datetime.now(timezone.utc)
    proposal.version = previous_version + 1
    session.add(AuditEvent(
        workspace=actor.workspace, actor_type=actor.actor_type, actor_id=actor.actor_id, action=action,
        target_type="refund_proposal", target_id=proposal.id, outcome="committed", correlation_id=correlation_id,
        details={"payment_id": str(locked.payment.id), "reason": reason, "from_version": previous_version,
                 "to_version": proposal.version, **details},
    ))


def approval_request_hash(proposal_id: uuid.UUID, expected_version: int) -> str:
    canonical = json.dumps({"operation": APPROVE_OPERATION, "proposal_id": str(proposal_id),
                            "expected_version": expected_version}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def stored_key(session: Session, actor: Actor, key: str) -> IdempotencyKey | None:
    return session.scalar(select(IdempotencyKey).where(
        IdempotencyKey.workspace == actor.workspace, IdempotencyKey.actor_id == actor.actor_id,
        IdempotencyKey.operation == APPROVE_OPERATION, IdempotencyKey.key == key,
    ))


def replay_or_conflict(stored: IdempotencyKey, request_hash: str) -> tuple[int, dict, bool]:
    if stored.request_hash != request_hash:
        raise PolicyRefusal(409, "idempotency_key_reused",
                            "This Idempotency-Key was already used for a different request. "
                            "Use a new key for a new decision.")
    return stored.response_status, stored.response_body, True


def approve(session: Session, proposal_id: uuid.UUID, expected_version: int, key: str | None, actor: Actor,
            correlation_id: str | None) -> tuple[int, dict, bool]:
    """Returns (HTTP status, receipt, replayed)."""
    if not key or not IDEMPOTENCY_KEY_PATTERN.fullmatch(key):
        raise PolicyRefusal(422, "idempotency_key_required",
                            "Send an Idempotency-Key header of 8-200 characters (letters, digits, . _ : -).")
    request_hash = approval_request_hash(proposal_id, expected_version)
    locked = lock_proposal(session, proposal_id, actor)
    # Checked after the locks so a concurrent request with the same key has either committed or rolled back.
    stored = stored_key(session, actor, key)
    if stored is not None:
        return replay_or_conflict(stored, request_hash)
    require_pending(locked.proposal, expected_version)
    stale = stale_reason(session, actor, locked.proposal, locked.payment, locked.invoice)
    if stale is not None:
        message = ("Proposal initiator is unknown. Invalidate it and investigate again."
                   if stale == "proposal_initiator_unknown" else policy.staleness_message(stale))
        raise PolicyRefusal(409, stale, f"{message} Refresh the case before reviewing.")
    refund = Refund(id=uuid.uuid4(), proposal_id=locked.proposal.id, payment_id=locked.payment.id,
                    amount_cents=locked.payment.amount_cents, currency=locked.payment.currency)
    receipt = refund_receipt(refund)
    try:
        # A uniqueness race must not release the session, membership or scope locks before replay.
        with session.begin_nested():
            session.add(refund)
            record_decision(session, locked, "approved", "approved", actor, "proposal_approved", correlation_id,
                            {"refund_id": receipt["id"], "amount_cents": refund.amount_cents, "currency": refund.currency})
            session.add(IdempotencyKey(workspace=actor.workspace, actor_id=actor.actor_id, operation=APPROVE_OPERATION,
                                       key=key, request_hash=request_hash, response_status=200, response_body=receipt))
    except IntegrityError:
        # Same key raced on another proposal (different invoice lock), or the ledger constraint fired.
        stored = stored_key(session, actor, key)
        if stored is None:
            raise
        return replay_or_conflict(stored, request_hash)
    session.commit()
    return 200, receipt, False


def reject(session: Session, proposal_id: uuid.UUID, expected_version: int, reason: str, actor: Actor,
           correlation_id: str | None) -> dict:
    if reason not in REJECTION_REASONS:
        raise PolicyRefusal(422, "invalid_rejection_reason", "Unknown rejection reason.")
    locked = lock_proposal(session, proposal_id, actor)
    require_pending(locked.proposal, expected_version)
    if not actor.local and locked.proposal.created_by is None:
        raise PolicyRefusal(409, "proposal_initiator_unknown", "Invalidate this proposal and investigate again.")
    record_decision(session, locked, "rejected", reason, actor, "proposal_rejected", correlation_id, {})
    result = proposal_view(locked.proposal, locked.payment)
    session.commit()
    return result


def invalidate(session: Session, proposal_id: uuid.UUID, expected_version: int, actor: Actor,
               correlation_id: str | None) -> dict:
    locked = lock_proposal(session, proposal_id, actor)
    require_pending(locked.proposal, expected_version)
    stale = stale_reason(session, actor, locked.proposal, locked.payment, locked.invoice)
    if stale is None:
        raise PolicyRefusal(409, "proposal_still_valid",
                            "Proposal still matches current evidence; approve or reject it instead.")
    record_decision(session, locked, "invalidated", stale, actor, "proposal_invalidated", correlation_id, {})
    result = proposal_view(locked.proposal, locked.payment)
    session.commit()
    return result


def propose(session: Session, payment_id: uuid.UUID, actor: Actor, correlation_id: str | None,
            customer_id: uuid.UUID | None = None) -> dict:
    """Caller commits the proposal, audit and any run effect in one transaction."""
    actor.require(PROPOSE)
    locked = lock_scoped_payment(session, payment_id, actor)
    if locked is None or (customer_id is not None and locked[1].customer_id != customer_id):
        raise not_found("Payment")
    payment, invoice = locked
    decision = policy.evaluate(session, payment, invoice)
    if not decision.eligible:
        raise PolicyRefusal(409, decision.reason, decision.message)
    existing = pending_proposal_for(session, payment.id)
    if existing is None:
        proposal = RefundProposal(payment_id=payment.id, status="pending", created_by=actor.actor_id,
                                  evidence_fingerprint=policy.evidence_fingerprint(session, invoice))
        try:
            with session.begin_nested():
                session.add(proposal)
        except IntegrityError:
            # Backstop for a writer that bypassed the invoice lock: the partial unique index won.
            existing = pending_proposal_for(session, payment_id)
            if existing is None:
                raise
        else:
            session.add(AuditEvent(workspace=actor.workspace, actor_type=actor.actor_type,
                                   actor_id=actor.actor_id, action="proposal_created", target_type="refund_proposal",
                                   target_id=proposal.id, outcome="committed", correlation_id=correlation_id,
                                   details={"policy": policy.POLICY_VERSION}))
            return {**proposal_view(proposal, payment), "reused": False}
    stale = stale_reason(session, actor, existing, payment, invoice)
    if stale is not None:
        raise PolicyRefusal(409, "existing_proposal_stale",
                            "A pending proposal for this payment can no longer be approved. A reviewer must "
                            "invalidate it before a new proposal can be created.",
                            proposal_id=str(existing.id), stale_reason=stale)
    return {**proposal_view(existing, payment), "reused": True}
