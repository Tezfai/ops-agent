import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Form, Header, HTTPException, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import exists, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from ops_agent import oidc, policy, review
from ops_agent.actors import (
    EVIDENCE, HISTORY, PROPOSE, REVIEW, SESSION_COOKIE, Actor, ActorDenied, csrf_token, resolve_actor,
)
from ops_agent.database import create_database_engine
from ops_agent.errors import PolicyRefusal
from ops_agent.models import Customer, Invoice, Payment, Refund, RefundProposal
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
    model_config = ConfigDict(extra="forbid")
    payment_id: uuid.UUID


class ProposalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    payment_id: uuid.UUID
    status: str
    amount_cents: int
    currency: str
    version: int
    created_by: str | None = None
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
    settings = load_settings()
    settings.require_runtime_ready()
    app.state.settings = settings
    if hasattr(app.state, "session_factory"):
        yield
        return
    engine = create_database_engine(settings.database_url.reveal())
    app.state.session_factory = sessionmaker(engine, expire_on_commit=False)
    try:
        yield
    finally:
        del app.state.session_factory
        engine.dispose()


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


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    # Always server-generated; a client-supplied request ID is never trusted.
    request.state.request_id = uuid.uuid4().hex
    length = request.headers.get("content-length", "0")
    if request.method == "POST" and (not length.isdecimal() or len(length) > 6 or int(length) > 16384
                                     or "transfer-encoding" in request.headers):
        response = JSONResponse(status_code=413, content={"reason": "body_too_large",
                                "detail": "Send a fixed-length body up to 16 KiB.", "request_id": request.state.request_id})
    else:
        response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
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
    logger.warning("Access denied: request_id=%s reason=%s", request_id(request), exc.reason)
    return JSONResponse(status_code=exc.status_code, content={
        "detail": exc.message, "reason": exc.reason, "request_id": request_id(request)})


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, _exc: RequestValidationError):
    # FastAPI's default includes raw rejected inputs, including callback values.
    return JSONResponse(status_code=422, content={"detail": "Invalid request.", "reason": "invalid_request",
                                                   "request_id": request_id(request)})


def current_actor(request: Request, session: Session = Depends(get_session)) -> Actor:
    return resolve_actor(request, session)


def require(capability: str):
    def authorized(actor: Actor = Depends(current_actor)) -> Actor:
        actor.require(capability)
        return actor
    return authorized


reviewer = require(REVIEW)


@app.get("/auth/login")
def login(request: Request, workspace: str = Query(min_length=1, max_length=100)):
    return oidc.login(request, workspace)


@app.post("/auth/callback")
def callback(request: Request, state: str = Form(min_length=1, max_length=256),
             code: str = Form(min_length=1, max_length=8192), session: Session = Depends(get_session)):
    return oidc.callback(request, session, state, code)


@app.post("/auth/logout", status_code=204)
def logout(request: Request, session: Session = Depends(get_session)):
    return oidc.logout(request, session)


@app.get("/api/v1/me")
def me(request: Request, actor: Actor = Depends(current_actor)):
    return {"actor_id": actor.actor_id, "actor_type": actor.actor_type, "role": actor.role,
            "workspace": actor.workspace, "capabilities": sorted(actor.capabilities),
            "simulation": "Synthetic data - simulated refunds",
            "csrf_token": None if actor.local else csrf_token(request.app.state.settings, request.cookies[SESSION_COOKIE])}


def is_duplicate(session: Session, payment: Payment) -> bool:
    """Compatibility wrapper; `ops_agent.policy` owns eligibility."""
    invoice = session.get(Invoice, payment.invoice_id)
    return invoice is not None and policy.evaluate(session, payment, invoice).reason in (
        policy.ELIGIBLE, policy.ALREADY_REFUNDED)


@app.get("/api/v1/payments", response_model=list[PaymentOut])
@app.get("/payments", response_model=list[PaymentOut])
def list_payments(actor: Actor = Depends(require(EVIDENCE)), session: Session = Depends(get_session)):
    refunded = exists(select(Refund.id).where(Refund.payment_id == Payment.id)).label("refunded")
    rows = session.execute(select(Payment, refunded).join(Invoice).join(Customer).where(actor.customer_scope())
                           .order_by(Payment.captured_at, Payment.id)).all()
    return [
        {"id": payment.id, "invoice_id": payment.invoice_id, "amount_cents": payment.amount_cents,
         "currency": payment.currency, "payment_method": payment.payment_method, "status": payment.status,
         "captured_at": payment.captured_at, "refunded": is_refunded}
        for payment, is_refunded in rows
    ]


def visible_proposals(actor: Actor):
    query = select(RefundProposal, Payment).join(Payment).join(Invoice).join(Customer).where(actor.customer_scope())
    if not actor.can(EVIDENCE):
        query = query.where(RefundProposal.status != "pending")
    return query


@app.get("/api/v1/proposals", response_model=list[ProposalOut])
@app.get("/refund-proposals", response_model=list[ProposalOut])
def list_proposals(actor: Actor = Depends(require(HISTORY)), session: Session = Depends(get_session)):
    rows = session.execute(visible_proposals(actor).order_by(RefundProposal.created_at, RefundProposal.id)).all()
    return [review.proposal_view(session, proposal, payment) for proposal, payment in rows]


@app.get("/api/v1/proposals/{proposal_id}", response_model=ProposalDetail)
@app.get("/refund-proposals/{proposal_id}", response_model=ProposalDetail)
def get_proposal(proposal_id: uuid.UUID, actor: Actor = Depends(require(HISTORY)),
                 session: Session = Depends(get_session)):
    """Current state, version, decision and receipt; clients use this after a lost response."""
    row = session.execute(visible_proposals(actor).where(RefundProposal.id == proposal_id)).first()
    if row is None:
        raise review.not_found("Proposal")
    return review.proposal_view(session, *row)


@app.get("/api/v1/refunds", response_model=list[RefundOut])
@app.get("/refunds", response_model=list[RefundOut])
def list_refunds(actor: Actor = Depends(require(HISTORY)), session: Session = Depends(get_session)):
    return session.scalars(
        select(Refund).join(Payment).join(Invoice).join(Customer).where(actor.customer_scope())
        .order_by(Refund.created_at, Refund.id)
    ).all()


@app.post("/api/v1/proposals", response_model=ProposalCreated, status_code=status.HTTP_201_CREATED,
          responses={200: {"description": "An existing pending proposal for this payment was reused."}})
@app.post("/refund-proposals", response_model=ProposalCreated, status_code=status.HTTP_201_CREATED,
          responses={200: {"description": "An existing pending proposal for this payment was reused."}})
def create_proposal(body: ProposalCreate, response: Response, actor: Actor = Depends(require(PROPOSE)),
                    session: Session = Depends(get_session)):
    locked = review.lock_scoped_payment(session, body.payment_id, actor)
    if locked is None:
        raise review.not_found("Payment")
    payment, invoice = locked
    decision = policy.evaluate(session, payment, invoice)
    if not decision.eligible:
        raise PolicyRefusal(409, decision.reason, decision.message)
    existing = review.pending_proposal_for(session, payment.id)
    if existing is None:
        proposal = RefundProposal(payment_id=payment.id, status="pending", created_by=actor.actor_id,
                                  evidence_fingerprint=policy.evidence_fingerprint(session, invoice))
        try:
            with session.begin_nested():
                session.add(proposal)
        except IntegrityError:
            # Backstop for a writer that bypassed the invoice lock: the partial unique index won.
            existing = review.pending_proposal_for(session, body.payment_id)
            if existing is None:
                raise
        else:
            result = review.proposal_view(session, proposal, payment)
            session.commit()
            return {**result, "reused": False}
    stale = review.stale_reason(session, actor, existing, payment, invoice)
    if stale is not None:
        raise PolicyRefusal(409, "existing_proposal_stale",
                            "A pending proposal for this payment can no longer be approved. A reviewer must "
                            "invalidate it before a new proposal can be created.",
                            proposal_id=str(existing.id), stale_reason=stale)
    response.status_code = status.HTTP_200_OK
    return {**review.proposal_view(session, existing, payment), "reused": True}


@app.post("/api/v1/proposals/{proposal_id}/approve", response_model=RefundOut)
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


@app.post("/api/v1/proposals/{proposal_id}/reject", response_model=ProposalDetail)
@app.post("/refund-proposals/{proposal_id}/reject", response_model=ProposalDetail)
def reject_proposal(proposal_id: uuid.UUID, body: RejectRequest, request: Request,
                    actor: Actor = Depends(reviewer), session: Session = Depends(get_session)):
    """Human reviewer only. No ledger change; the record and its reason are kept."""
    return review.reject(session, proposal_id, body.expected_version, body.reason, actor, request_id(request))


@app.post("/api/v1/proposals/{proposal_id}/invalidate", response_model=ProposalDetail)
@app.post("/refund-proposals/{proposal_id}/invalidate", response_model=ProposalDetail)
def invalidate_proposal(proposal_id: uuid.UUID, body: ReviewRequest, request: Request,
                        actor: Actor = Depends(reviewer), session: Session = Depends(get_session)):
    """Human reviewer only. Allowed only when the server finds the proposal stale; records why."""
    return review.invalidate(session, proposal_id, body.expected_version, actor, request_id(request))
