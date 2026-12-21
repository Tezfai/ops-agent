"""Workspace-scoped case queue and durable investigation read models."""
import uuid
from datetime import datetime, timedelta
from typing import Generic, Literal, TypeVar

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, func, select, tuple_
from sqlalchemy.orm import Session, aliased

from ops_agent import providers, review
from ops_agent.actors import EVIDENCE, HISTORY, Actor, ActorDenied
from ops_agent.errors import PolicyRefusal
from ops_agent.settings import MODEL_PROVIDERS, Settings
from ops_agent.models import (
    AuditEvent, Case, Customer, LoginSession, ProviderCall, RefundProposal, Run, ToolEvent,
)

ACTIVE = ("queued", "running")
CaseState = Literal["open", "investigating", "awaiting_review", "needs_information", "resolved"]
T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None


class CaseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    customer_id: uuid.UUID
    request: str = Field(min_length=1, max_length=500, pattern=r"^[^\x00]+$")


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: providers.Provider | None = None


class CaseCreated(BaseModel):
    id: uuid.UUID
    state: Literal["open"]


class InvestigationResult(BaseModel):
    proposal_id: uuid.UUID | None
    blocking_proposal_id: uuid.UUID | None
    stale_reason: str | None
    decision_reason: str | None


class CaseSummary(InvestigationResult):
    customer_alias: str
    latest_run_state: str | None
    id: uuid.UUID
    customer_id: uuid.UUID
    request: str
    state: CaseState
    updated_at: datetime
    created_at: datetime
    version: int
    latest_run_id: uuid.UUID | None
    proposal_status: str | None


class ListedPayment(BaseModel):
    id: uuid.UUID
    invoice_id: uuid.UUID
    status: str
    captured_at: str
    amount_cents: int
    currency: str
    refunded: bool
    method_group: int
    # Snapshots from before the review corrections lack invoice totals.
    invoice_amount_cents: int | None = None
    invoice_currency: str | None = None


class ProviderOption(BaseModel):
    name: providers.Provider
    label: str
    available: bool
    reason: str | None
    model: str | None


class CaseDetail(CaseSummary):
    can_investigate: bool
    evidence: list[ListedPayment]
    providers: list[ProviderOption] = Field(default_factory=list)


class RunAccepted(BaseModel):
    id: uuid.UUID
    state: Literal["queued", "running"]
    status_url: str


class ToolSummary(BaseModel):
    step: int
    tool: str
    target: uuid.UUID | None
    outcome: str
    reason: str | None
    duration_ms: int
    occurred_at: datetime


class CallSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    step: int
    finish_reason: str | None
    duration_ms: int | None
    input_tokens: int | None
    output_tokens: int | None


class RunStatus(InvestigationResult):
    id: uuid.UUID
    case_id: uuid.UUID
    attempt: int
    state: Literal["queued", "running", "completed", "failed", "timed_out", "cancelled"]
    provider: str
    label: str
    requested_model: str
    requested_revision: str | None
    observed_model: str | None
    provider_calls: list[CallSummary]
    prompt_version: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    deadline: datetime
    error_code: str | None
    decision: Literal["proposed", "no_refund", "clarify"] | None
    initiated_by: str
    events: list[ToolSummary]


class ActivityEntry(BaseModel):
    id: uuid.UUID
    occurred_at: datetime
    action: str
    target_id: uuid.UUID
    actor_id: str
    actor_type: str
    outcome: str
    details: dict[str, str | int | None]


def analyst(actor: Actor):
    if actor.role != "analyst":
        raise ActorDenied(403, "analyst_required", "An analyst must initiate an investigation.")


def create(session: Session, actor: Actor, body: CaseCreate):
    analyst(actor)
    if session.scalar(select(Customer.id).where(actor.customer_scope(), Customer.id == body.customer_id)
                      .with_for_update(read=True)) is None:
        raise review.not_found("Customer")
    item = Case(workspace_id=actor.workspace, created_by=actor.actor_id, **body.model_dump())
    session.add(item)
    session.flush()
    session.add(AuditEvent(workspace=actor.workspace, actor_type="human", actor_id=actor.actor_id,
                           action="case_created", target_type="case", target_id=item.id, outcome="committed"))
    result = {"id": item.id, "state": "open"}
    session.commit()
    return result


def evidence_reader(actor: Actor):
    actor.require(HISTORY)
    actor.require(EVIDENCE)


def scoped(actor: Actor):
    return select(Case).join(Customer).where(actor.customer_scope(), Case.workspace_id == actor.workspace)


def proposal_cases(session: Session, actor: Actor, proposal_id: uuid.UUID):
    evidence_reader(actor)
    query = scoped(actor).join(Run, Run.case_id == Case.id).where(
        (Run.proposal_id == proposal_id) | (Run.blocking_proposal_id == proposal_id)
    ).with_only_columns(Case.id).distinct().order_by(Case.id)
    return session.scalars(query).all()


def admit(session: Session, actor: Actor, settings: Settings):
    # Serialize count + insert across API processes. Under READ COMMITTED
    # the count sees the prior holder's commit after the advisory lock wait.
    session.execute(select(func.pg_advisory_xact_lock(506, func.hashtext(actor.workspace))))
    workspace, personal = session.execute(select(
        func.count(Run.id), func.count(Run.id).filter(Run.actor_id == actor.actor_id)
    ).join(Case).where(Case.workspace_id == actor.workspace, Run.state.in_(ACTIVE))).one()
    if personal >= settings.run_actor_limit or workspace >= settings.run_workspace_limit:
        raise HTTPException(429, "Investigation capacity reached. Retry shortly.", headers={"Retry-After": "5"})


def enqueue(session: Session, actor: Actor, case_id: uuid.UUID, login: LoginSession | None,
            settings: Settings, selection: providers.Provider | None = None):
    analyst(actor)
    item = session.scalar(scoped(actor).where(Case.id == case_id).with_for_update(of=Case))
    if item is None:
        raise review.not_found("Case")
    target = providers.resolve(settings, selection or settings.model_provider, item.workspace_id, item.customer_id)
    if target.provider == "openai" and selection is None:
        raise PolicyRefusal(422, "hosted_opt_in_required", "Select OpenAI explicitly to authorize billable calls.")
    latest = session.scalar(select(Run).where(Run.case_id == case_id).order_by(Run.attempt.desc()).limit(1))
    if latest and latest.state in ACTIVE:
        if not providers.matches(latest, target):
            raise PolicyRefusal(409, "active_run", "This case already has a different active investigation.")
        run = latest
    else:
        linked = (latest.proposal_id or latest.blocking_proposal_id) if latest else None
        if linked and session.scalar(select(RefundProposal.status).where(RefundProposal.id == linked)) == "pending":
            raise PolicyRefusal(409, "pending_review", "Review the existing proposal first.")
        admit(session, actor, settings)
        run = Run(case_id=item.id, actor_id=actor.actor_id, attempt=latest.attempt + 1 if latest else 1,
                  provider=target.provider, requested_model=target.model, requested_revision=target.revision,
                  prompt_version=target.prompt, deadline=func.clock_timestamp() + timedelta(seconds=target.seconds),
                  issuer=login.issuer if login else None, subject=login.subject if login else None)
        session.add(run)
        item.version += 1
        item.updated_at = func.clock_timestamp()
        session.flush()
        session.add(AuditEvent(workspace=actor.workspace, actor_type="human", actor_id=actor.actor_id,
                               action="run_queued", target_type="run", target_id=run.id, outcome="committed",
                               correlation_id=str(run.id), details={"attempt": run.attempt, "provider": run.provider}))
    result = {"id": run.id, "state": run.state, "status_url": f"/api/v1/runs/{run.id}"}
    session.commit()
    return result


def after(cursor: str, time_column, key_column):
    try:
        timestamp, key = cursor.split("|")
        parsed = datetime.fromisoformat(timestamp)
        if parsed.tzinfo is None:
            raise ValueError
        return tuple_(time_column, key_column), (parsed, uuid.UUID(key))
    except ValueError:
        raise HTTPException(422, "Invalid cursor.") from None


def queue(session: Session, actor: Actor, *, case_id=None, state=None, customer_id=None,
          since=None, until=None, cursor=None, limit=25):
    evidence_reader(actor)
    # Derive review state from the live proposal, even for a legacy review or a recovered run.
    latest = aliased(Run)
    latest_id = select(latest.id).where(latest.case_id == Case.id).order_by(
        latest.attempt.desc()).limit(1).correlate(Case).scalar_subquery()
    display = case(
        (Run.id.is_(None), "open"), (Run.state.in_(ACTIVE), "investigating"),
        (RefundProposal.status == "pending", "awaiting_review"),
        (RefundProposal.status.in_(("approved", "rejected")), "resolved"),
        (Run.decision == "no_refund", "resolved"), else_="needs_information")
    updated = func.greatest(Case.updated_at, RefundProposal.decided_at)
    query = scoped(actor).outerjoin(Run, Run.id == latest_id).outerjoin(
        RefundProposal, RefundProposal.id == func.coalesce(Run.proposal_id, Run.blocking_proposal_id)).add_columns(
            display, updated, Run.id, Run.proposal_id, RefundProposal.status, Run.blocking_proposal_id,
            Run.stale_reason, Run.decision_reason, Customer.name, Run.state)
    if case_id:
        query = query.where(Case.id == case_id)
    if customer_id:
        query = query.where(Case.customer_id == customer_id)
    if state:
        query = query.where(display == state)
    if since:
        query = query.where(updated >= since)
    if until:
        query = query.where(updated < until)
    if cursor:
        column, value = after(cursor, updated, Case.id)
        query = query.where(column < value)
    rows = session.execute(query.order_by(updated.desc(), Case.id.desc()).limit(limit + 1)).all()
    items = [{"id": c.id, "customer_alias": alias, "latest_run_state": run_state, "customer_id": c.customer_id, "request": c.request, "state": status,
              "updated_at": stamp, "created_at": c.created_at, "version": c.version,
              "latest_run_id": rid, "proposal_id": pid, "proposal_status": proposal_status,
              "blocking_proposal_id": blocker, "stale_reason": stale, "decision_reason": reason}
             for c, status, stamp, rid, pid, proposal_status, blocker, stale, reason, alias, run_state in rows[:limit]]
    if case_id:
        if not items:
            raise review.not_found("Case")
        detail = items[0]
        detail["can_investigate"] = actor.role == "analyst" and detail["state"] not in (
            "investigating", "awaiting_review")
        detail["evidence"] = session.scalar(select(ToolEvent.evidence).where(
            ToolEvent.run_id == detail["latest_run_id"], ToolEvent.step == 1)) or []
        return detail
    token = f"{items[-1]['updated_at'].isoformat()}|{items[-1]['id']}" if len(rows) > limit else None
    return {"items": items, "next_cursor": token}


def provider_label(provider: str) -> str:
    return {
        "mock": "Simulation · scripted model",
        "local": "Local model",
        "openai": "OpenAI",
    }.get(provider, "Unknown provider")


def provider_options(settings: Settings, actor: Actor, customer_id: uuid.UUID) -> list[ProviderOption]:
    analyst(actor)
    options = []
    for name in MODEL_PROVIDERS:
        try:
            target = providers.resolve(settings, name, actor.workspace, customer_id)
        except PolicyRefusal as exc:
            model, reason = None, exc.message
        else:
            model, reason = target.model, None
        options.append(ProviderOption(name=name, label=provider_label(name), available=reason is None,
                                      model=model, reason=reason))
    return options


def status(session: Session, actor: Actor, run_id: uuid.UUID):
    evidence_reader(actor)
    run = session.scalar(select(Run).join(Case).join(Customer).where(
        actor.customer_scope(), Case.workspace_id == actor.workspace, Run.id == run_id))
    if run is None:
        raise review.not_found("Run")
    events = session.scalars(select(ToolEvent).where(ToolEvent.run_id == run.id).order_by(ToolEvent.step))
    calls = session.scalars(select(ProviderCall).where(ProviderCall.run_id == run.id).order_by(ProviderCall.step))
    return {"id": run.id, "case_id": run.case_id, "attempt": run.attempt, "state": run.state,
            "provider": run.provider, "label": provider_label(run.provider), "requested_model": run.requested_model,
            "requested_revision": run.requested_revision, "provider_calls": list(calls),
            "observed_model": run.observed_model, "prompt_version": run.prompt_version,
            "created_at": run.created_at, "started_at": run.started_at, "finished_at": run.finished_at,
            "deadline": run.deadline, "error_code": run.error_code, "decision": run.decision,
            "proposal_id": run.proposal_id, "initiated_by": run.actor_id,
            "blocking_proposal_id": run.blocking_proposal_id, "stale_reason": run.stale_reason,
            "decision_reason": run.decision_reason,
            "events": [{"step": e.step, "tool": e.tool, "target": e.target, "outcome": e.outcome,
                        "reason": e.reason, "duration_ms": e.duration_ms, "occurred_at": e.occurred_at}
                       for e in events]}


def activity(session: Session, actor: Actor, case_id: uuid.UUID, cursor: str | None, limit: int):
    if session.scalar(scoped(actor).where(Case.id == case_id)) is None:
        raise review.not_found("Case")
    ids = select(Run.id).where(Run.case_id == case_id)
    proposals = select(func.coalesce(Run.proposal_id, Run.blocking_proposal_id)).where(Run.case_id == case_id)
    query = select(AuditEvent).where(AuditEvent.workspace == actor.workspace,
        ((AuditEvent.target_type == "case") & (AuditEvent.target_id == case_id)) |
        ((AuditEvent.target_type == "run") & AuditEvent.target_id.in_(ids)) |
        ((AuditEvent.target_type == "refund_proposal") & AuditEvent.target_id.in_(proposals)))
    if not actor.can(EVIDENCE):
        # Auditors see only the same terminal proposal history as /proposals.
        query = query.where(AuditEvent.target_type == "refund_proposal",
                            AuditEvent.action.in_(("proposal_approved", "proposal_rejected", "proposal_invalidated")),
                            AuditEvent.target_id.in_(select(RefundProposal.id).where(RefundProposal.status != "pending")))
    # Linking a reused proposal can make older events visible behind a cursor.
    # Check the anchor's position in the same scoped snapshot as the next page.
    order = (AuditEvent.occurred_at, AuditEvent.id)
    ranked = query.add_columns(func.row_number().over(order_by=order).label("position")).subquery()
    entry = aliased(AuditEvent, ranked)
    page = select(entry, ranked.c.position).order_by(entry.occurred_at, entry.id)
    if cursor is not None:
        anchor, _, position = cursor.rpartition("|")
        if not position.isascii() or not position.isdecimal():
            raise HTTPException(422, "Invalid cursor.")
        column, value = after(anchor, entry.occurred_at, entry.id)
        records = session.execute(page.where(column >= value).limit(limit + 2)).all()
        if not records or records[0][0].id != value[1] or records[0][1] != int(position):
            raise PolicyRefusal(409, "activity_changed", "Earlier activity changed. Reload from the first page.")
        records = records[1:]
    else:
        records = session.execute(page.limit(limit + 1)).all()
    token = None
    if len(records) > limit:
        last, index = records[limit - 1]
        token = f"{last.occurred_at.isoformat()}|{last.id}|{index}"
    safe_keys = {"attempt", "provider", "step", "reason", "duration_ms", "policy", "decision", "error",
                 "from_version", "to_version"}
    return {"items": [{"id": e.id, "occurred_at": e.occurred_at, "action": e.action, "target_id": e.target_id,
                       "actor_id": e.actor_id, "actor_type": e.actor_type, "outcome": e.outcome,
                       "details": {k: v for k, v in e.details.items() if k in safe_keys}}
                      for e, _ in records[:limit]], "next_cursor": token}
