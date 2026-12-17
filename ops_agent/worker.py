"""Single-process PostgreSQL worker. No session survives a provider call."""
import logging
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta

from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.orm import Session

from ops_agent.actors import PROPOSE, Actor, ActorDenied, membership_actor
from ops_agent.agent import Model, ModelFailure, ModelTurn, ToolCall
from ops_agent.database import create_database_engine
from ops_agent.demo import DEMO_CUSTOMER_ID, LOCAL_DEMO_WORKSPACE
from ops_agent.gateway import Decision, ScriptedModel, dispatch, reconcile_evidence
from ops_agent.models import AuditEvent, Case, Run, ToolEvent
from ops_agent.settings import load_settings

LEASE = timedelta(seconds=30)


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


def claim(engine) -> Claim | None:
    with Session(engine) as session, session.begin():
        bound_waits(session, LEASE)
        run = session.scalar(select(Run).where(
            (Run.state == "queued") | ((Run.state == "running") & (Run.lease_until <= func.clock_timestamp()))
        ).order_by(Run.created_at, Run.id).limit(1).with_for_update(skip_locked=True))
        if run is None:
            return None
        now = session.execute(select(func.clock_timestamp())).scalar_one()
        token = uuid.uuid4()
        run.state = "running"
        run.started_at = run.started_at or now
        run.lease_token = token
        run.lease_until = min(now + LEASE, run.deadline) if run.deadline > now else now + LEASE
        return Claim(run.id, token)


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


def execute(engine, job: Claim, model: Model, settings):
    while True:
        with fenced(engine, job, settings) as context:
            if context is None:
                return
            session, run, item, actor = context
            previous = session.get(ToolEvent, (run.id, 1))
            history: list[dict] = [{"request": item.request}]
            if previous:
                history.append({"payments": previous.evidence, "complete": True})
        # A stuck or crashed provider cannot pin a connection or prevent another claim.
        error = None
        turn = None
        try:
            turn = model.next_turn(history)
        except TimeoutError:
            error = "provider_timeout"
        except ModelFailure:
            error = "provider_failure"
        except Exception:
            error = "provider_error"
        with fenced(engine, job, settings) as context:
            if context is None:
                return
            session, run, item, actor = context
            if error:
                finish(session, run, item, "timed_out" if error == "provider_timeout" else "failed", error=error)
                return
            run.observed_model = "scripted-v1"
            previous = session.get(ToolEvent, (run.id, 1))
            if not isinstance(turn, ModelTurn) or not isinstance(turn.calls, list) or not isinstance(turn.text, str):
                finish(session, run, item, "failed", error="malformed_response")
                return
            if turn.calls:
                if len(turn.calls) != 1 or turn.text or not isinstance(turn.calls[0], ToolCall):
                    finish(session, run, item, "failed", error="malformed_response")
                    return
                event = dispatch(session, item, run, actor, previous, turn.calls[0])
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
                result = Decision.model_validate_json(turn.text, strict=True)
            except ValidationError:
                finish(session, run, item, "failed", error="malformed_response")
                return
            if not previous:
                finish(session, run, item, "failed", error="missing_evidence")
            else:
                reason = reconcile_evidence(session, item, run, actor, previous)
                run.decision_reason = reason or result.reason
                finish(session, run, item, "completed", decision="clarify" if reason else result.decision)
            return


def work_once(engine, settings, model=None) -> bool:
    job = claim(engine)
    if job is None:
        return False
    try:
        execute(engine, job, model or ScriptedModel(), settings)
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) not in ("55P03", "57014", "25P04"):
            raise
        # The failed transaction rolled back. Keep its lease as a short
        # backoff so the next claim can process another case.
        logging.info("Database wait budget exceeded for run %s", job.run_id)
    except LostLease:
        logging.info("Lease lost for run %s", job.run_id)
    return True


def main():
    settings = load_settings()
    settings.require_runtime_ready()
    engine = create_database_engine(settings.database_url.reveal())
    try:
        while True:
            try:
                if not work_once(engine, settings):
                    time.sleep(1)
            except SQLAlchemyError:
                logging.error("Database operation failed. Retrying after delay.")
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
