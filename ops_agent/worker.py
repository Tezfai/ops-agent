"""Single-process PostgreSQL worker. No session survives a provider call."""
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.orm import Session

from ops_agent import providers, telemetry, worker_health
from ops_agent.actors import PROPOSE, Actor, ActorDenied, membership_actor
from ops_agent.agent import Model, ModelFailure, ModelTurn, ToolCall
from ops_agent.database import create_database_engine
from ops_agent.demo import DEMO_CUSTOMER_ID, LOCAL_DEMO_WORKSPACE
from ops_agent.gateway import Decision, ScriptedModel, assess_payments, dispatch, parse_model_json, reconcile_evidence
from ops_agent.errors import PolicyRefusal
from ops_agent.models import AuditEvent, Case, ProviderCall, Run, ToolEvent
from ops_agent.runtime_access import permissions_ok
from ops_agent.settings import Settings, load_settings

LEASE = timedelta(seconds=30)
# Stay below the 90-second worker silence alert.
LOCAL_CALL_SECONDS = 75


@dataclass(frozen=True)
class Claim:
    run_id: uuid.UUID
    token: uuid.UUID


class LostLease(Exception):
    pass


def bound_waits(session: Session, remaining: timedelta):
    # SET LOCAL disappears on commit/rollback. Zero would disable the timeout.
    budget = max(1, int(remaining.total_seconds() * 1000))
    session.execute(text(f"SET LOCAL lock_timeout = {min(500, max(1, budget // 2))}"))
    session.execute(text(f"SET LOCAL statement_timeout = {min(3000, max(1, budget * 3 // 4))}"))
    if (session.get_bind().dialect.server_version_info or ()) >= (17,):
        session.execute(text(f"SET LOCAL transaction_timeout = {budget}"))


def claim(engine, *, poll_settings=None) -> Claim | None:
    with Session(engine) as session, session.begin():
        bound_waits(session, LEASE)
        if poll_settings and poll_settings.app_env == "shared" and not permissions_ok(session, "worker"):
            raise SystemExit("Worker database permissions do not match the shared role.")
        run = session.scalar(select(Run).where(
            (Run.state == "queued") | ((Run.state == "running") & (Run.lease_until <= func.clock_timestamp()))
        ).order_by(Run.created_at, Run.id).limit(1).with_for_update(skip_locked=True))
        if poll_settings:
            worker_health.heartbeat(session, poll_settings)
        if run is None:
            return None
        now = session.execute(select(func.clock_timestamp())).scalar_one()
        token = uuid.uuid4()
        reclaimed, provider = run.state == "running", run.provider
        run.state = "running"
        run.started_at = run.started_at or now
        run.lease_token = token
        run.lease_until = min(now + LEASE, run.deadline) if run.deadline > now else now + LEASE
        job = Claim(run.id, token)
    if reclaimed:
        telemetry.emit("worker", run_id=job.run_id, provider=provider, result="retry", reason="lease_expired")
    return job


def principal(session: Session, run: Run, item: Case, settings) -> Actor:
    if run.issuer and run.subject and settings.auth_mode == "oidc" and settings.oidc_issuer == run.issuer:
        actor = membership_actor(session, run.issuer, run.subject, item.workspace_id)
        actor.require(PROPOSE)
        if actor.actor_id == run.actor_id:
            return actor
    elif (run.issuer is None and settings.app_env in ("local", "test") and settings.auth_mode == "local_demo"
          and run.actor_id == "local-demo:analyst" and item.workspace_id == LOCAL_DEMO_WORKSPACE
          and item.customer_id == DEMO_CUSTOMER_ID):
        return Actor("human", run.actor_id, item.workspace_id, "analyst", local=True)
    raise ActorDenied(403, "access_revoked", "Investigation access denied.")


def finish(session, run, item, state, *, decision=None, error=None):
    run.state, run.decision, run.error_code = state, decision, error
    run.finished_at = func.clock_timestamp()
    run.lease_token = run.lease_until = None
    item.updated_at = func.clock_timestamp()
    item.version += 1
    session.add(AuditEvent(workspace=item.workspace_id, actor_type="worker", actor_id="investigation-worker",
                           occurred_at=func.clock_timestamp(), action="run_finished", target_type="run",
                           target_id=run.id, outcome=state, correlation_id=str(run.id),
                           details={"decision": decision, "reason": run.decision_reason, "error": error}))


@contextmanager
def fenced(engine, job: Claim, settings):
    """Lock before checking time. Recheck after any blocking permission or payment locks."""
    with Session(engine) as session, session.begin():
        bound_waits(session, LEASE)
        run = session.get_one(Run, job.run_id, with_for_update={"nowait": True})
        now = session.execute(select(func.clock_timestamp())).scalar_one()
        if (run.state != "running" or run.lease_token != job.token
                or run.lease_until is None or run.lease_until <= now):
            raise LostLease
        expiry = min(run.lease_until, run.deadline) if now < run.deadline else run.lease_until
        bound_waits(session, expiry - now)
        item = session.get_one(Case, run.case_id)
        if now >= run.deadline:
            # Expired work must terminate even if the membership row is busy.
            finish(session, run, item, "timed_out", error="deadline_exceeded")
            yield None
        else:
            try:
                actor = principal(session, run, item, settings)
            except ActorDenied:
                finish(session, run, item, "failed", error="access_revoked")
                yield None
            else:
                if run.proposal_id:
                    finish(session, run, item, "completed", decision="proposed")
                    yield None
                else:
                    run.lease_until = min(now + LEASE, run.deadline)
                    yield session, run, item, actor
        session.flush()
        end = session.execute(select(func.clock_timestamp())).scalar_one()
        # Roll back an effect if its transaction crossed either boundary.
        if end >= expiry:
            raise LostLease
        # Snapshot inside the transaction, publish only once COMMIT has succeeded.
        provider, state, error = run.provider, run.state, run.error_code
        tool = session.info.get("tool_summary")
    if tool:
        telemetry.emit("tool", provider=provider, run_id=job.run_id, **tool)
    if state != "running":
        telemetry.emit("run", run_id=job.run_id, provider=provider, result=state, reason=error)


def reserve_call(session: Session, run: Run, step: int, settings: Settings) -> float | None:
    """Commit before sending. A crash cannot make a possibly billed turn replayable."""
    if session.get(ProviderCall, (run.id, step)) is not None:
        raise providers.ProviderFailure("provider_response_unknown")
    hosted = run.provider == "openai"
    # Serialize admission across processes, never hold the lock during inference.
    session.execute(select(func.pg_advisory_xact_lock(507, 1 if hosted else 2)))
    now = session.execute(select(func.clock_timestamp())).scalar_one()
    calls = select(func.count()).select_from(ProviderCall).join(Run).where(Run.provider == run.provider)
    if hosted:
        count = session.execute(calls.where(ProviderCall.reserved_at > now - timedelta(hours=24))).scalar_one()
        if count >= settings.hosted_daily_call_limit:
            raise providers.ProviderFailure("provider_budget_exhausted")
    elif session.scalar(calls.where(Run.state == "running", Run.lease_until > now,
                                    ProviderCall.finish_reason.is_(None))):
        # Another worker is using the local GPU. Yield this claim for a later poll.
        run.lease_until = min(now + timedelta(seconds=2), run.deadline)
        return None
    seconds = min(30 if hosted else LOCAL_CALL_SECONDS, (run.deadline - now).total_seconds() - 2)
    if seconds <= 0:
        raise providers.ProviderFailure("deadline_exceeded")
    run.lease_until = min(now + timedelta(seconds=seconds + 2), run.deadline)
    session.add(ProviderCall(run_id=run.id, step=step))
    worker_health.heartbeat(session, settings)
    return time.monotonic() + seconds


def execute(engine, job: Claim, model: Model | None, settings: Settings, *, transport=None):
    while True:
        with fenced(engine, job, settings) as context:
            if context is None:
                return
            session, run, item, actor = context
            previous = session.get(ToolEvent, (run.id, 1))
            step = 2 if previous else 1
            try:
                target = providers.resolve(settings, run.provider, item.workspace_id, item.customer_id)
                if not providers.matches(run, target):
                    raise providers.ProviderFailure("provider_config_changed")
                if target.provider == "mock":
                    history: list[dict] = [{"request": item.request}]
                    if previous:
                        history.append({"payments": previous.evidence, "complete": True})
                    cutoff = known = None
                else:
                    history = providers.conversation(previous)
                    known = providers.references(previous.evidence or []) if previous else None
                    cutoff = reserve_call(session, run, step, settings)
                    if cutoff is None:
                        return
            except (PolicyRefusal, providers.ProviderFailure) as exc:
                code = exc.reason if isinstance(exc, PolicyRefusal) else str(exc)
                state = "timed_out" if code == "deadline_exceeded" else "failed"
                finish(session, run, item, state, error=code)
                return
        # A stuck or crashed provider cannot pin a connection or prevent another claim.
        error = None
        turn = None
        started = time.monotonic()
        try:
            if cutoff is None:
                turn = (model or ScriptedModel()).next_turn(history)
            else:
                if started >= cutoff:
                    raise TimeoutError
                turn = providers.invoke(target, history, settings, cutoff - started, transport, known)
        except providers.ProviderFailure as exc:
            error = str(exc)
        except TimeoutError:
            error = "provider_timeout"
        except ModelFailure:
            error = "provider_failure"
        except Exception:
            error = "provider_error"
        elapsed = (time.monotonic() - started) * 1000
        telemetry.model_finished(job.run_id, target.provider, step, round(elapsed, 3), error)
        with fenced(engine, job, settings) as context:
            if context is None:
                return
            session, run, item, actor = context
            if cutoff is not None:
                call = session.get_one(ProviderCall, (run.id, step))
                call.duration_ms = int(elapsed)
                call.finish_reason = error
                if isinstance(turn, ModelTurn):
                    call.finish_reason = turn.finish_reason
                    call.input_tokens, call.output_tokens = turn.input_tokens, turn.output_tokens
                # The history guard accepts one outcome while the run is still running.
                session.flush()
            if error:
                finish(session, run, item, "timed_out" if error == "provider_timeout" else "failed", error=error)
                return
            if not isinstance(turn, ModelTurn) or not isinstance(turn.calls, list) or not isinstance(turn.text, str):
                finish(session, run, item, "failed", error="malformed_response")
                return
            # Keep the latest reported ID across turns and lease recovery. A
            # missing or invalid report cannot establish or erase an observation.
            reported = turn.reported_model
            if settings.safe_identifier(reported):
                run.observed_model = reported
            previous = session.get(ToolEvent, (run.id, 1))
            if turn.calls:
                if len(turn.calls) != 1 or turn.text or not isinstance(turn.calls[0], ToolCall):
                    finish(session, run, item, "failed", error="malformed_response")
                    return
                event = dispatch(session, item, run, actor, previous, turn.calls[0])
                session.info["tool_summary"] = dict(operation=event.tool, step=step, result=event.outcome,
                                                    reason=event.reason, duration_ms=event.duration_ms)
                if run.decision_reason:
                    finish(session, run, item, "completed", decision="clarify")
                    return
                if event.reason:
                    code = "policy_refused" if event.outcome == "blocked" else event.reason
                    finish(session, run, item, "failed", error=code)
                    return
                # Commit the tool separately, then reconcile on the next iteration or restart.
                continue
            try:
                result = Decision.model_validate(parse_model_json(turn.text), strict=True)
            except ValueError:
                finish(session, run, item, "failed", error="malformed_response")
                return
            if not previous:
                finish(session, run, item, "failed", error="missing_evidence")
            else:
                reason = reconcile_evidence(session, item, run, actor, previous)
                if reason is None and result.decision == "no_refund":
                    # A provider's negative cannot close a case with ambiguous or contrary evidence.
                    # Escalate without inventing a proposal or dispatching another model call.
                    assessment = assess_payments(previous.evidence or [])
                    reason = "possible_duplicate" if assessment.candidate else assessment.reason
                run.decision_reason = reason or result.reason
                finish(session, run, item, "completed", decision="clarify" if reason else result.decision)
            return


def work_once(engine, settings, model=None, *, transport=None, report_poll=False) -> bool:
    job = claim(engine, poll_settings=settings if report_poll else None)
    if job is None:
        return False
    try:
        execute(engine, job, model, settings, transport=transport)
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) not in ("55P03", "57014", "25P04"):
            raise
        # The failed transaction rolled back. Keep its lease as a short
        # backoff so the next claim can process another case.
        telemetry.emit("worker", run_id=job.run_id, result="retry", reason="database_wait")
    except LostLease:
        telemetry.emit("worker", run_id=job.run_id, result="abandoned", reason="lease_lost")
    return True


def main():
    telemetry.configure()
    settings = load_settings()
    settings.require_runtime_ready()
    engine = create_database_engine(settings.database_url.reveal())
    next_poll = 0.0
    try:
        while True:
            try:
                now = time.monotonic()
                report = now >= next_poll
                busy = work_once(engine, settings, report_poll=report)
                if report:
                    next_poll = now + worker_health.POLL_SECONDS
                if not busy:
                    time.sleep(1)
            except SQLAlchemyError:
                telemetry.emit("worker", result="retry", reason="database_unavailable")
                time.sleep(5)
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception:
        raise SystemExit("Worker startup failed. Check local configuration.") from None
