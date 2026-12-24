"""Bounded operational events. No bodies, raw paths, headers, actor IDs or model strings."""
import json
import logging
import sys
import time
import uuid
from datetime import datetime, timezone

from ops_agent.policy import MESSAGES

logger = logging.getLogger("ops_agent.operations")
PROVIDERS = ("mock", "openai", "local")
_seen: set[str] = set()
_REASONS = frozenset(MESSAGES) | frozenset("""
access_revoked active_run amount_mismatch authentication_required body_too_large capability_denied capture_order_unknown csrf_required currency_mismatch
database_unavailable database_wait deadline_exceeded evidence_changed existing_proposal_stale
hosted_opt_in_required idempotency_key_required idempotency_key_reused incomplete_evidence
invalid_request lease_lost local_demo_loopback_only malformed_arguments malformed_response
membership_required missing_evidence multiple_candidates multiple_captures not_found origin_denied payment_not_listed pending_review
policy_refused proposal_initiator_unknown proposal_not_pending proposal_requires_fresh_review
proposal_stale proposal_still_valid proposal_version_mismatch provider_budget_exhausted
provider_config_changed provider_disabled provider_error provider_failure provider_incomplete
provider_refused provider_response_too_large provider_response_unknown provider_timeout
provider_truncated provider_unavailable repeated_call server_error synthetic_only unknown_tool
unseen_payment schema_not_at_head lease_expired database_permissions
worker_missing worker_stale worker_backlog worker_lease_expired
""".split())


def configure():
    if not logger.handlers:
        logger.addHandler(logging.StreamHandler(sys.stdout))
    logger.propagate = False
    logger.setLevel(logging.INFO)


def emit(event, *, result, request_id=None, run_id=None, provider=None, step=None, duration_ms=None,
         reason=None, operation=None, status=None, cold=None):
    """Callers supply static event/operation names and app-owned result categories."""
    fields = {
        "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "event": event, "result": result, "operation": operation, "status": status,
        "request_id": request_id, "run_id": str(run_id) if isinstance(run_id, uuid.UUID) else None,
        "provider": provider if provider in PROVIDERS else None, "step": step,
        "duration_ms": duration_ms, "cold": cold,
        "reason": reason if reason in _REASONS else ("other" if reason else None),
    }
    logger.info(json.dumps({k: v for k, v in fields.items() if v is not None}, separators=(",", ":")))


def request_finished(request, start, status):
    operation = getattr(request.scope.get("route"), "name", "unmatched")
    result = "failed" if status >= 500 else "refused" if status >= 400 else "ok"
    emit("http", request_id=request.state.request_id, run_id=getattr(request.state, "run_id", None),
         operation=operation, status=status, result=result, reason=getattr(request.state, "reason", None),
         duration_ms=round((time.monotonic() - start) * 1000))


def model_finished(run_id, provider, step, elapsed, error):
    # Each worker runs one inference at a time. Cold means first observation in this process.
    cold = provider not in _seen
    _seen.add(provider)
    emit("model", run_id=run_id, provider=provider, step=step, duration_ms=elapsed, cold=cold,
         result="failed" if error else "returned", reason=error)
