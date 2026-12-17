import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import exists, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from ops_agent import policy, review
from ops_agent.actors import Actor, ActorDenied, resolve_reviewer
from ops_agent.database import create_database_engine
from ops_agent.demo import DEMO_CUSTOMER_ID
from ops_agent.errors import PolicyRefusal
from ops_agent.models import Invoice, Payment, Refund, RefundProposal
from ops_agent.settings import load_settings

logger = logging.getLogger(__name__)


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    invoice_id: uuid.UUID
    amount_cents: int
    currency: str
    payment_method: str
    status: str
    captured_at: datetime
    refunded: bool


class ProposalCreate(BaseModel):
    payment_id: uuid.UUID


class ProposalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    payment_id: uuid.UUID
    status: str
    amount_cents: int
    currency: str
    version: int
    decision_reason: str | None = None
    decided_by: str | None = None
    decided_at: datetime | None = None


class ProposalCreated(ProposalOut):
    # True when an existing pending proposal was returned instead of inserting a new one (HTTP 200).
    reused: bool


class RefundOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    proposal_id: uuid.UUID
    payment_id: uuid.UUID
    amount_cents: int
    currency: str


class ProposalDetail(ProposalOut):
    refund: RefundOut | None = None


class ReviewRequest(BaseModel):
    # Unknown fields (for example a client-supplied actor or role) are rejected, never trusted.
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)


class RejectRequest(ReviewRequest):
    reason: Literal["not_a_duplicate", "insufficient_evidence", "customer_withdrew", "other"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not hasattr(app.state, "auth_mode"):
        app.state.auth_mode = load_settings().auth_mode
    if not hasattr(app.state, "session_factory"):
        engine = create_database_engine()
        app.state.session_factory = sessionmaker(engine, expire_on_commit=False)
        try:
            yield
        finally:
            engine.dispose()
    else:
        yield


app = FastAPI(title="Simulated refund backend", lifespan=lifespan)

READINESS_TIMEOUT_MS = 2000


@lru_cache(maxsize=1)
def migration_heads() -> frozenset[str]:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    return frozenset(ScriptDirectory.from_config(config).get_heads())


@app.get("/health/live")
def health_live():
    """Process liveness only; never touches the database or a model."""
    return {"status": "live"}


@app.get("/health/ready")
def health_ready(request: Request):
    """Database reachable and schema at the migration head, with a short timeout."""
    try:
        with request.app.state.session_factory() as session, session.begin():
            session.execute(text(f"SET LOCAL statement_timeout = {READINESS_TIMEOUT_MS}"))
            revision = None
            if session.execute(text("SELECT to_regclass('alembic_version') IS NOT NULL")).scalar_one():
                revision = session.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
    except SQLAlchemyError as exc:
        logger.warning("Readiness check failed (%s).", type(exc).__name__)
        return JSONResponse(status_code=503, content={"status": "not_ready", "reason": "database_unavailable"})
    if revision not in migration_heads():
        return JSONResponse(status_code=503, content={"status": "not_ready", "reason": "schema_not_at_head"})
    return {"status": "ready", "schema_revision": revision}


def get_session(request: Request):
    with request.app.state.session_factory() as session:
        try:
            yield session
        except SQLAlchemyError as exc:
            session.rollback()
            logger.error("Database operation failed (%s).", type(exc).__name__)
            raise HTTPException(status_code=503, detail="Database operation failed.") from None


def customer_payment_query():
    return select(Payment).join(Invoice).where(Invoice.customer_id == DEMO_CUSTOMER_ID)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    # Always server-generated; a client-supplied request ID is never trusted.
    request.state.request_id = uuid.uuid4().hex
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


def request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@app.exception_handler(PolicyRefusal)
async def policy_refusal_handler(request: Request, exc: PolicyRefusal):
    # `detail` keeps the legacy error shape; `reason` is the machine-readable code.
    return JSONResponse(status_code=exc.status_code, content={
        "detail": exc.message, "reason": exc.reason, **exc.extra, "request_id": request_id(request)})


@app.exception_handler(ActorDenied)
async def actor_denied_handler(request: Request, exc: ActorDenied):
    return JSONResponse(status_code=exc.status_code, content={
        "detail": exc.message, "reason": exc.reason, "request_id": request_id(request)})


def reviewer(request: Request) -> Actor:
    return resolve_reviewer(request)


def is_duplicate(session: Session, payment: Payment) -> bool:
    """Compatibility wrapper; `ops_agent.policy` owns eligibility."""
    invoice = session.get(Invoice, payment.invoice_id)
    return invoice is not None and policy.evaluate(session, payment, invoice).reason in (
        policy.ELIGIBLE, policy.ALREADY_REFUNDED)


@app.get("/payments", response_model=list[PaymentOut])
def list_payments(session: Session = Depends(get_session)):
    refunded = exists(select(Refund.id).where(Refund.payment_id == Payment.id)).label("refunded")
    rows = session.execute(customer_payment_query().add_columns(refunded)
                           .order_by(Payment.captured_at, Payment.id)).all()
    return [
        {"id": payment.id, "invoice_id": payment.invoice_id, "amount_cents": payment.amount_cents,
         "currency": payment.currency, "payment_method": payment.payment_method, "status": payment.status,
         "captured_at": payment.captured_at, "refunded": is_refunded}
        for payment, is_refunded in rows
    ]


@app.get("/refund-proposals", response_model=list[ProposalOut])
def list_proposals(session: Session = Depends(get_session)):
    rows = session.execute(
        select(RefundProposal, Payment).join(Payment).join(Invoice)
        .where(Invoice.customer_id == DEMO_CUSTOMER_ID)
        .order_by(RefundProposal.created_at, RefundProposal.id)
    ).all()
    return [review.proposal_view(session, proposal, payment) for proposal, payment in rows]


@app.get("/refund-proposals/{proposal_id}", response_model=ProposalDetail)
def get_proposal(proposal_id: uuid.UUID, session: Session = Depends(get_session)):
    """Current state, version, decision and receipt; clients use this after a lost response."""
    row = session.execute(
        select(RefundProposal, Payment).join(Payment).join(Invoice)
        .where(RefundProposal.id == proposal_id, Invoice.customer_id == DEMO_CUSTOMER_ID)
    ).first()
    if row is None:
        raise review.not_found("Proposal")
    return review.proposal_view(session, *row)


@app.get("/refunds", response_model=list[RefundOut])
def list_refunds(session: Session = Depends(get_session)):
    return session.scalars(
        select(Refund).join(Payment).join(Invoice)
        .where(Invoice.customer_id == DEMO_CUSTOMER_ID)
        .order_by(Refund.created_at, Refund.id)
    ).all()


@app.post("/refund-proposals", response_model=ProposalCreated, status_code=status.HTTP_201_CREATED,
          responses={200: {"description": "An existing pending proposal for this payment was reused."}})
def create_proposal(body: ProposalCreate, response: Response, session: Session = Depends(get_session)):
    locked = review.lock_scoped_payment(session, body.payment_id)
    if locked is None:
        raise review.not_found("Payment")
    payment, invoice = locked
    decision = policy.evaluate(session, payment, invoice)
    if not decision.eligible:
        raise PolicyRefusal(409, decision.reason, decision.message)
    existing = review.pending_proposal_for(session, payment.id)
    if existing is None:
        proposal = RefundProposal(payment_id=payment.id, status="pending",
                                  evidence_fingerprint=policy.evidence_fingerprint(session, invoice))
        session.add(proposal)
        try:
            session.commit()
            return {**review.proposal_view(session, proposal, payment), "reused": False}
        except IntegrityError:
            # Backstop for a writer that bypassed the invoice lock: the partial unique index won.
            session.rollback()
            locked = review.lock_scoped_payment(session, body.payment_id)
            existing = review.pending_proposal_for(session, body.payment_id) if locked else None
            if existing is None:
                raise
            payment, invoice = locked
    stale = policy.staleness(session, existing, payment, invoice)
    if stale is not None:
        raise PolicyRefusal(409, "existing_proposal_stale",
                            "A pending proposal for this payment can no longer be approved. A reviewer must "
                            "invalidate it before a new proposal can be created.",
                            proposal_id=str(existing.id), stale_reason=stale)
    response.status_code = status.HTTP_200_OK
    return {**review.proposal_view(session, existing, payment), "reused": True}


@app.post("/refund-proposals/{proposal_id}/approve", response_model=RefundOut,
          responses={409: {"description": "Not pending, version mismatch, stale evidence or key reuse."}})
def approve_proposal(proposal_id: uuid.UUID, body: ReviewRequest, request: Request,
                     idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                     actor: Actor = Depends(reviewer), session: Session = Depends(get_session)):
    """Human reviewer only. Same Idempotency-Key and body replays the original receipt."""
    status_code, receipt, replayed = review.approve(
        session, proposal_id, body.expected_version, idempotency_key, actor, request_id(request))
    return JSONResponse(status_code=status_code, content=receipt,
                        headers={"Idempotent-Replayed": "true" if replayed else "false"})


@app.post("/refund-proposals/{proposal_id}/reject", response_model=ProposalDetail)
def reject_proposal(proposal_id: uuid.UUID, body: RejectRequest, request: Request,
                    actor: Actor = Depends(reviewer), session: Session = Depends(get_session)):
    """Human reviewer only. No ledger change; the record and its reason are kept."""
    return review.reject(session, proposal_id, body.expected_version, body.reason, actor, request_id(request))


@app.post("/refund-proposals/{proposal_id}/invalidate", response_model=ProposalDetail)
def invalidate_proposal(proposal_id: uuid.UUID, body: ReviewRequest, request: Request,
                        actor: Actor = Depends(reviewer), session: Session = Depends(get_session)):
    """Human reviewer only. Allowed only when the server finds the proposal stale; records why."""
    return review.invalidate(session, proposal_id, body.expected_version, actor, request_id(request))
