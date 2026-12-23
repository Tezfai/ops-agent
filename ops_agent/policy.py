"""Server-owned refund eligibility policy for simulated duplicate captures.

Only this module decides whether a payment is an eligible duplicate. The model
can point at evidence; proposal creation and approval both call `evaluate`.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ops_agent.models import Invoice, Payment, Refund, RefundProposal

POLICY_VERSION = "duplicate-capture-v3"
# The payment snapshot format is unchanged. Recheck live refunds under the
# invoice lock without invalidating unrelated pending v2 fingerprints.
EVIDENCE_FORMAT = "duplicate-capture-v2"
# An invoice with this many successful captures has no unique duplicate target.
MANUAL_REVIEW_CAPTURE_COUNT = 3

ELIGIBLE = "eligible"
NOT_CAPTURED = "payment_not_captured"
MULTIPLE_CAPTURES = "manual_review_multiple_captures"
INVOICE_MISMATCH = "payment_does_not_match_invoice"
NO_EARLIER_CAPTURE = "no_matching_earlier_capture"
ALREADY_REFUNDED = "payment_already_refunded"
ORIGINAL_REFUNDED = "original_already_refunded"

MESSAGES = {
    ELIGIBLE: "Payment is an eligible duplicate capture.",
    NOT_CAPTURED: "Payment was not successfully captured.",
    MULTIPLE_CAPTURES: ("Invoice has three or more successful captures; the duplicate target is ambiguous. "
                        "Send to manual review; no proposal was created."),
    INVOICE_MISMATCH: "Payment amount or currency does not match its invoice.",
    NO_EARLIER_CAPTURE: ("No earlier successful capture on the same invoice with the same amount, currency "
                         "and payment method."),
    ALREADY_REFUNDED: "Payment has already been refunded.",
    ORIGINAL_REFUNDED: "The other capture on this invoice has already been refunded.",
}


@dataclass(frozen=True)
class Decision:
    reason: str

    @property
    def eligible(self) -> bool:
        return self.reason == ELIGIBLE

    @property
    def message(self) -> str:
        return MESSAGES[self.reason]


def evaluate(session: Session, payment: Payment, invoice: Invoice) -> Decision:
    """Decide eligibility from current database state. Callers lock the invoice first."""
    if payment.status != "captured":
        return Decision(NOT_CAPTURED)
    captures = session.execute(
        select(func.count()).select_from(Payment)
        .where(Payment.invoice_id == invoice.id, Payment.status == "captured")
    ).scalar_one()
    if captures >= MANUAL_REVIEW_CAPTURE_COUNT:
        return Decision(MULTIPLE_CAPTURES)
    if (payment.amount_cents, payment.currency) != (invoice.amount_cents, invoice.currency):
        return Decision(INVOICE_MISMATCH)
    original = session.scalar(
        select(Payment.id).where(
            Payment.invoice_id == payment.invoice_id,
            Payment.amount_cents == payment.amount_cents,
            Payment.currency == payment.currency,
            Payment.payment_method == payment.payment_method,
            Payment.status == "captured",
            Payment.captured_at < payment.captured_at,
        ).limit(1)
    )
    if original is None:
        return Decision(NO_EARLIER_CAPTURE)
    # A corrected timestamp can reverse the order after an approval.
    refunded = session.scalars(select(Refund.payment_id).where(Refund.payment_id.in_((payment.id, original)))).all()
    if payment.id in refunded:
        return Decision(ALREADY_REFUNDED)
    if original in refunded:
        return Decision(ORIGINAL_REFUNDED)
    return Decision(ELIGIBLE)


def evidence_fingerprint(session: Session, invoice: Invoice) -> str:
    """Hash of the invoice and every payment on it; any change makes a pending proposal stale."""
    payments = session.scalars(select(Payment).where(Payment.invoice_id == invoice.id).order_by(Payment.id)).all()
    parts = [EVIDENCE_FORMAT, str(invoice.id), str(invoice.customer_id), str(invoice.amount_cents), invoice.currency]
    for payment in payments:
        parts.extend((str(payment.id), str(payment.amount_cents), payment.currency, payment.payment_method,
                      payment.status, payment.captured_at.astimezone(timezone.utc).isoformat()))
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


FRESH_REVIEW_REQUIRED = "proposal_requires_fresh_review"
PROPOSAL_STALE = "proposal_stale"
STALE_MESSAGES = {
    FRESH_REVIEW_REQUIRED: ("Proposal predates evidence fingerprints, so its original evidence is unknown. "
                            "Invalidate it and run a fresh investigation."),
    PROPOSAL_STALE: "Payment evidence changed since the proposal was created.",
}


def staleness(session: Session, proposal: RefundProposal, payment: Payment, invoice: Invoice) -> str | None:
    """Why a pending proposal can no longer be approved, or None if it still matches current evidence.

    Fails closed: a proposal without a fingerprint is never treated as matching current evidence.
    """
    if proposal.evidence_fingerprint is None:
        return FRESH_REVIEW_REQUIRED
    decision = evaluate(session, payment, invoice)
    if not decision.eligible:
        return decision.reason
    if proposal.evidence_fingerprint != evidence_fingerprint(session, invoice):
        return PROPOSAL_STALE
    return None


def staleness_message(reason: str) -> str:
    return STALE_MESSAGES.get(reason) or MESSAGES[reason]
