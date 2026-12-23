import logging
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Form, Header, HTTPException, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import exists, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from ops_agent import evaluations, investigations, oidc, policy, review, telemetry, worker_health
from ops_agent.actors import (
    EVIDENCE, HISTORY, PROPOSE, REVIEW, SESSION_COOKIE, Actor, ActorDenied, csrf_token, current_login, resolve_actor,
    shared_origin_allowed,
)
from ops_agent.database import create_database_engine
from ops_agent.errors import PolicyRefusal
from ops_agent.models import Customer, Invoice, Payment, Refund, RefundProposal
from ops_agent.runtime_access import permissions_ok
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


class ProposalReview(ProposalDetail):
    invoice_id: uuid.UUID | None = None
    evidence_version: str | None = None
    current_evidence_version: str | None = None
    stale_reason: str | None = None
    review_actions: list[Literal["approve", "reject", "invalidate"]] = Field(default_factory=list)
    case_ids: list[uuid.UUID] | None = None


class ReviewRequest(BaseModel):
    # Unknown fields (for example a client-supplied actor or role) are rejected, never trusted.
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(strict=True, ge=1)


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
    telemetry.configure()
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


def unavailable(request: Request, reason: str):
    request.state.reason = reason
    return JSONResponse(status_code=503, content={"status": "not_ready", "reason": reason})


@app.get("/health/worker")
def health_worker(request: Request):
    """Monitor queue progress independently from API liveness."""
    try:
        with request.app.state.session_factory() as session, session.begin():
            session.execute(text(f"SET LOCAL statement_timeout = {READINESS_TIMEOUT_MS}"))
            reason = worker_health.check(session, request.app.state.settings)
    except SQLAlchemyError:
        return unavailable(request, "database_unavailable")
    return unavailable(request, reason) if reason else {"status": "ready"}


@app.get("/health/ready")
def health_ready(request: Request):
    """Require the schema head, plus role and worker readiness in shared mode."""
    try:
        with request.app.state.session_factory() as session, session.begin():
            session.execute(text(f"SET LOCAL statement_timeout = {READINESS_TIMEOUT_MS}"))
            revision = None
            if session.execute(text("SELECT to_regclass('alembic_version') IS NOT NULL")).scalar_one():
                revision = session.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
            if revision not in migration_heads():
                return unavailable(request, "schema_not_at_head")
            settings = getattr(request.app.state, "settings", None)
            if settings and settings.app_env == "shared":
                if not permissions_ok(session, "api"):
                    return unavailable(request, "database_permissions")
                reason = worker_health.check(session, settings)
                if reason:
                    return unavailable(request, reason)
    except SQLAlchemyError as exc:
        logger.warning("Readiness check failed (%s).", type(exc).__name__)
        return unavailable(request, "database_unavailable")
    return {"status": "ready", "schema_revision": revision}


def get_session(request: Request):
    with request.app.state.session_factory() as session:
        try:
            yield session
        except SQLAlchemyError as exc:
            session.rollback()
            request.state.reason = "database_unavailable"
            logger.error("Database operation failed (%s).", type(exc).__name__)
            raise HTTPException(status_code=503, detail="Database operation failed.") from None


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    start = time.monotonic()
    # Always server-generated; a client-supplied request ID is never trusted.
    request.state.request_id = uuid.uuid4().hex
    length = request.headers.get("content-length", "0")
    settings = getattr(request.app.state, "settings", None)
    if (settings and settings.app_env == "shared"
            and request.scope["path"] not in ("/health/live", "/health/ready", "/health/worker")
            and not shared_origin_allowed(request, settings)):
        response = await actor_denied_handler(
            request, ActorDenied(403, "origin_denied", "The configured HTTPS origin is required."))
    elif request.method == "POST" and (not length.isdecimal() or len(length) > 6 or int(length) > 16384
                                       or "transfer-encoding" in request.headers):
        request.state.reason = "body_too_large"
        response = JSONResponse(status_code=413, content={"reason": "body_too_large",
                                "detail": "Send a fixed-length body up to 16 KiB.", "request_id": request.state.request_id})
    else:
        try:
            response = await call_next(request)
        except Exception:
            request.state.reason = "server_error"
            telemetry.request_finished(request, start, 500)
            raise
    telemetry.request_finished(request, start, response.status_code)
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@app.exception_handler(PolicyRefusal)
async def policy_refusal_handler(request: Request, exc: PolicyRefusal):
    request.state.reason = exc.reason
    # `detail` keeps the legacy error shape; `reason` is the machine-readable code.
    return JSONResponse(status_code=exc.status_code, content={
        "detail": exc.message, "reason": exc.reason, **exc.extra, "request_id": request_id(request)})


@app.exception_handler(ActorDenied)
async def actor_denied_handler(request: Request, exc: ActorDenied):
    request.state.reason = exc.reason
    logger.warning("Access denied: request_id=%s reason=%s", request_id(request), exc.reason)
    return JSONResponse(status_code=exc.status_code, content={
        "detail": exc.message, "reason": exc.reason, "request_id": request_id(request)})


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, _exc: RequestValidationError):
    request.state.reason = "invalid_request"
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
    query = (select(RefundProposal, Payment, Refund).select_from(RefundProposal)
             .join(Payment, Payment.id == RefundProposal.payment_id).join(Invoice).join(Customer)
             .outerjoin(Refund, Refund.proposal_id == RefundProposal.id).where(actor.customer_scope()))
    if not actor.can(EVIDENCE):
        query = query.where(RefundProposal.status != "pending")
    return query


ProposalList = list[ProposalDetail] | investigations.Page[ProposalDetail]


@app.get("/api/v1/proposals", response_model=ProposalList)
@app.get("/refund-proposals", response_model=ProposalList)
def list_proposals(proposal_status: Literal["pending", "approved", "rejected", "invalidated"] | None =
                   Query(None, alias="status"), cursor: str | None = Query(None, max_length=100),
                   limit: int | None = Query(None, ge=1, le=100), actor: Actor = Depends(require(HISTORY)),
                   session: Session = Depends(get_session)):
    query = visible_proposals(actor).order_by(RefundProposal.created_at, RefundProposal.id)
    if proposal_status is None and cursor is None and limit is None:
        return [review.proposal_view(*row) for row in session.execute(query)]
    if proposal_status:
        query = query.where(RefundProposal.status == proposal_status)
    if cursor is not None:
        column, value = investigations.after(cursor, RefundProposal.created_at, RefundProposal.id)
        query = query.where(column > value)
    size = limit or 25
    rows = session.execute(query.limit(size + 1)).all()
    token = None
    if len(rows) > size:
        last = rows[size - 1][0]
        token = f"{last.created_at.isoformat()}|{last.id}"
    return {"items": [review.proposal_view(*row) for row in rows[:size]], "next_cursor": token}


@app.get("/api/v1/proposals/{proposal_id}", response_model=ProposalReview, response_model_exclude_unset=True)
@app.get("/refund-proposals/{proposal_id}", response_model=ProposalReview, response_model_exclude_unset=True)
def get_proposal(proposal_id: uuid.UUID, actor: Actor = Depends(require(HISTORY)),
                 session: Session = Depends(get_session)):
    """Current state, version, decision and receipt; clients use this after a lost response."""
    row = session.execute(visible_proposals(actor).add_columns(Invoice).where(RefundProposal.id == proposal_id)).first()
    if row is None:
        raise review.not_found("Proposal")
    proposal, payment, refund, invoice = row
    result = review.proposal_view(proposal, payment, refund)
    if actor.can(EVIDENCE):
        result.update(review.review_options(session, actor, proposal, payment, invoice))
        result.update(invoice_id=payment.invoice_id, evidence_version=proposal.evidence_fingerprint,
                      case_ids=investigations.proposal_cases(session, actor, proposal_id))
    return result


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
def create_proposal(body: ProposalCreate, response: Response, request: Request,
                    actor: Actor = Depends(require(PROPOSE)),
                    session: Session = Depends(get_session)):
    result = review.propose(session, body.payment_id, actor, request_id(request))
    if result["reused"]:
        response.status_code = status.HTTP_200_OK
    session.commit()
    return result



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


@app.post("/api/v1/cases", status_code=201, response_model=investigations.CaseCreated)
def create_case(body: investigations.CaseCreate, actor: Actor = Depends(require(PROPOSE)),
                session: Session = Depends(get_session)):
    return investigations.create(session, actor, body)


@app.get("/api/v1/cases", response_model=investigations.Page[investigations.CaseSummary])
def cases(state: investigations.CaseState | None = None, customer_id: uuid.UUID | None = None,
          since: datetime | None = None, until: datetime | None = None, cursor: str | None = Query(None, max_length=100),
          limit: int = Query(25, ge=1, le=100), actor: Actor = Depends(require(EVIDENCE)),
          session: Session = Depends(get_session)):
    return investigations.queue(session, actor, state=state, customer_id=customer_id, since=since, until=until,
                                cursor=cursor, limit=limit)


@app.get("/api/v1/cases/{case_id}", response_model=investigations.CaseDetail, response_model_exclude_unset=True)
def case_detail(case_id: uuid.UUID, request: Request, actor: Actor = Depends(require(EVIDENCE)),
                session: Session = Depends(get_session)):
    detail = investigations.queue(session, actor, case_id=case_id)
    if detail["can_investigate"]:
        detail["providers"] = investigations.provider_options(request.app.state.settings, actor, detail["customer_id"])
    return detail


@app.get("/api/v1/cases/{case_id}/events", response_model=investigations.Page[investigations.ActivityEntry])
def case_activity(case_id: uuid.UUID, cursor: str | None = Query(None, max_length=100),
                  limit: int = Query(25, ge=1, le=100), actor: Actor = Depends(require(HISTORY)),
                  session: Session = Depends(get_session)):
    return investigations.activity(session, actor, case_id, cursor, limit)


@app.post("/api/v1/cases/{case_id}/runs", status_code=202, response_model=investigations.RunAccepted)
def queue_run(case_id: uuid.UUID, request: Request, body: investigations.RunCreate,
              actor: Actor = Depends(require(PROPOSE)), session: Session = Depends(get_session)):
    login = None if actor.local else current_login(request, session)
    result = investigations.enqueue(session, actor, case_id, login, request.app.state.settings, body.provider)
    request.state.run_id = result["id"]
    return result


@app.get("/api/v1/runs/{run_id}", response_model=investigations.RunStatus)
def run_status(run_id: uuid.UUID, request: Request, actor: Actor = Depends(require(EVIDENCE)),
               session: Session = Depends(get_session)):
    result = investigations.status(session, actor, run_id)
    request.state.run_id = result["id"]
    return result


@app.get("/api/v1/evaluations", response_model=evaluations.Catalog)
def evaluation_catalog(request: Request, actor: Actor = Depends(require(HISTORY))):
    """Fixed, sanitized historical results shared by authorized human roles."""
    if request.query_params:
        raise HTTPException(status_code=422, detail="This catalog takes no parameters.")
    return evaluations.catalog()


@app.get("/api/v1/console-config")
def console_config(request: Request):
    settings = request.app.state.settings
    return {"demo": settings.auth_mode == "local_demo" and settings.app_env in ("local", "test"),
            "default_provider": settings.model_provider}


console_dir = Path(__file__).resolve().parents[1] / "web" / "dist"
if (console_dir / "index.html").is_file():
    @app.get("/", include_in_schema=False)
    def console_home():
        return RedirectResponse("/console/")

    app.mount("/console", StaticFiles(directory=console_dir, html=True), name="console")
