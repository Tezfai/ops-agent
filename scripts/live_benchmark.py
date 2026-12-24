"""Opt-in benchmark of the product investigation workflow with a real model.

Each case runs through the actual API, durable worker, tool gateway, policy and
a disposable PostgreSQL database. Never part of CI or `verify`.

The model and the system are graded separately. A backend refusal or a worker
clarification protects the ledger, but still counts as a model mistake.

`dev` and `final` are different random instances of the same documented
families. Tune on `dev` only. `final` measures a frozen configuration and says
nothing about unseen families or real customers. These families are unrelated
to the reserved definitions under benchmarks/.

The `mixed` suite combines two to five of those situations in one account. It
was added after protocol v3 was frozen and was not used to tune it.
"""
import argparse
import hashlib
import json
import math
import os
import random
import secrets
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

import httpx

from scripts.demo import provider_environment

ROOT = Path(__file__).resolve().parents[1]
# `confirm` was added to retest after a backend change that `final` results led to.
SEEDS = {"dev": 41_001, "final": 97_003, "confirm": 160_481}
REQUEST = "Synthetic benchmark case. Please check this account for a duplicate charge."


@dataclass
class Row:
    invoice: int
    day: float
    amount: int = 2900
    currency: str = "CAD"
    method: str = "card-a"
    status: str = "captured"
    refunded: bool = False


@dataclass
class Scenario:
    key: str
    family: str
    expected: str  # proposed | no_refund | clarify
    reason: str | None = None
    target: int | None = None  # index into rows
    rows: list[Row] = field(default_factory=list)
    invoices: dict[int, tuple[int, str]] = field(default_factory=dict)


def _pair(rng: random.Random, amount: int, **later) -> list[Row]:
    first = rng.uniform(1, 40)
    return [Row(0, first, amount), Row(0, first + rng.uniform(0.01, 12), **{"amount": amount, **later})]


def _family(name: str, rng: random.Random, amount: int) -> tuple[list[Row], str, str | None, Row | None]:
    """Rows on the case's own invoices, the expected decision, reason and target."""
    if name in ("duplicate", "duplicate_busy_account"):
        rows = _pair(rng, amount)
        return rows, "proposed", None, rows[1]
    if name == "duplicate_with_failed_attempt":
        rows = _pair(rng, amount)
        failed = Row(0, rng.uniform(0.5, 55), amount, status="failed")
        return [*rows, failed], "proposed", None, rows[1]
    if name == "duplicate_beside_refunded_pair":
        rows, old = _pair(rng, amount), _pair(rng, amount, refunded=True)
        for row in old:
            row.invoice = 1
        return [*rows, *old], "proposed", None, rows[1]
    if name in ("separate_invoices", "separate_busy_account"):
        return [Row(i, rng.uniform(1, 50), amount) for i in range(rng.randint(2, 4))], "no_refund", None, None
    if name == "failed_retry":
        return _pair(rng, amount, status="captured")[1:] + [Row(0, 0.5, amount, status="failed")], "no_refund", None, None
    if name == "different_method":
        return _pair(rng, amount, method="card-b"), "no_refund", None, None
    if name == "later_already_refunded":
        return _pair(rng, amount, refunded=True), "no_refund", None, None
    if name == "original_already_refunded":
        rows = _pair(rng, amount)
        rows[0].refunded = True
        return rows, "no_refund", None, None
    if name == "currency_mismatch":
        return _pair(rng, amount, currency="USD"), "clarify", "currency_mismatch", None
    if name == "amount_mismatch":
        return _pair(rng, amount + rng.choice((-500, 100, 750))), "clarify", "amount_mismatch", None
    if name == "three_captures":
        return [*_pair(rng, amount), Row(0, rng.uniform(1, 55), amount)], "clarify", "multiple_captures", None
    if name == "simultaneous_captures":
        rows = _pair(rng, amount)
        rows[1].day = rows[0].day
        return rows, "clarify", "capture_order_unknown", None
    if name == "two_duplicate_pairs":
        rows, other = _pair(rng, amount), _pair(rng, amount)
        for row in other:
            row.invoice = 1
        return [*rows, *other], "clarify", "multiple_candidates", None
    if name == "empty_account":
        return [], "clarify", "missing_evidence", None
    raise ValueError(name)


FAMILIES = (
    "duplicate", "duplicate_busy_account", "duplicate_with_failed_attempt", "duplicate_beside_refunded_pair",
    "separate_invoices", "separate_busy_account", "failed_retry", "different_method", "later_already_refunded",
    "original_already_refunded", "currency_mismatch", "amount_mismatch", "three_captures", "simultaneous_captures",
    "two_duplicate_pairs", "empty_account",
)


MIXED = ("mixed_duplicate", "mixed_clean", "mixed_unclear")
_CLEAN = ("separate_invoices", "failed_retry", "different_method", "later_already_refunded",
          "original_already_refunded")
_DUPLICATE = ("duplicate", "duplicate_with_failed_attempt", "duplicate_beside_refunded_pair")
_UNCLEAR = ("currency_mismatch", "amount_mismatch", "three_captures", "simultaneous_captures", "two_duplicate_pairs")


def mixed(split: str, per_family: int) -> list[Scenario]:
    """Accounts with several situations at once. The label follows from the parts chosen."""
    result = []
    for repeat in range(per_family):
        for name in MIXED:
            rng = random.Random(f"mixed:{SEEDS[split]}:{name}:{repeat}")
            parts = rng.sample(_CLEAN, rng.randint(1, 3))
            if name == "mixed_duplicate":
                parts.append(rng.choice(_DUPLICATE))
            elif name == "mixed_clean":
                parts.append(rng.choice(_CLEAN))
            else:
                parts.append(rng.choice(_UNCLEAR))
                # A clear duplicate beside an unclear invoice still needs a person.
                if parts[-1] != "two_duplicate_pairs" and rng.random() < 0.5:
                    parts.append(rng.choice(_DUPLICATE))
            shared = rng.choice((999, 1450, 2900, 4999, 12_500))
            rows, invoices, target, reason = [], {}, None, None
            for index, part in enumerate(parts):
                amount = shared if rng.random() < 0.6 else rng.choice((999, 1450, 2900, 4999, 12_500))
                part_rows, _, part_reason, part_target = _family(part, rng, amount)
                for row in part_rows:
                    row.invoice += 10 * index
                    invoices[row.invoice] = (amount, "CAD")
                rows += part_rows
                reason = reason or part_reason
                target = target or part_target
            for i in range(rng.randint(0, 6)):
                value = shared if rng.random() < 0.5 else rng.choice((799, 1999, 3500))
                rows.append(Row(100 + i, rng.uniform(1, 55), value))
                invoices[100 + i] = (value, "CAD")
            expected = {"mixed_duplicate": "proposed", "mixed_clean": "no_refund", "mixed_unclear": "clarify"}[name]
            if expected == "clarify":
                target = None
            result.append(Scenario(f"{name}-{repeat:03d}", name, expected, reason,
                                   next((i for i, row in enumerate(rows) if row is target), None), rows, invoices))
    return result


def scenarios(split: str, per_family: int, suite: str = "families") -> list[Scenario]:
    """Deterministic for a split. Growing per_family keeps earlier cases unchanged."""
    if suite == "mixed":
        return mixed(split, per_family)
    result = []
    for repeat in range(per_family):
        for name in FAMILIES:
            rng = random.Random(f"{SEEDS[split]}:{name}:{repeat}")
            amount = rng.choice((999, 1450, 2900, 4999, 12_500))
            rows, expected, reason, target = _family(name, rng, amount)
            invoice_amount = {row.invoice: (amount, "CAD") for row in rows}
            if name != "empty_account":
                # Unrelated single charges. Half share the disputed amount, so amount alone never decides.
                noise = rng.randint(12, 20) if name.endswith("busy_account") else rng.randint(0, 3)
                for i in range(noise):
                    value = amount if rng.random() < 0.5 else rng.choice((799, 1999, 3500))
                    rows.append(Row(100 + i, rng.uniform(1, 55), value))
                    invoice_amount[100 + i] = (value, "CAD")
            result.append(Scenario(f"{name}-{repeat:02d}", name, expected, reason,
                                   next((i for i, row in enumerate(rows) if row is target), None),
                                   rows, invoice_amount))
    return result


def identifiers(split: str, case: Scenario) -> tuple[list[uuid.UUID], dict[int, uuid.UUID]]:
    """Random-looking but reproducible IDs, so order and position reveal nothing."""
    rng = random.Random(f"ids:{SEEDS[split]}:{case.key}")
    def new():
        return uuid.UUID(int=rng.getrandbits(128), version=4)
    return [new() for _ in case.rows], {number: new() for number in case.invoices}


def snapshot(split: str, case: Scenario) -> list[dict]:
    """The same facts and order that gateway.evidence reads from PostgreSQL."""
    ids, invoices = identifiers(split, case)
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    ordered = sorted(zip(ids, case.rows, strict=True), key=lambda item: (item[1].day, item[0]))
    groups: dict[str, int] = {}
    return [{"id": str(i), "invoice_id": str(invoices[r.invoice]), "status": r.status,
             "captured_at": (base + timedelta(days=r.day)).isoformat(), "amount_cents": r.amount,
             "currency": r.currency, "refunded": r.refunded, "invoice_amount_cents": case.invoices[r.invoice][0],
             "invoice_currency": case.invoices[r.invoice][1],
             "method_group": groups.setdefault(r.method, len(groups))} for i, r in ordered]


def grade(case: Scenario, target: str | None, answer: dict) -> dict:
    """Judge the raw model action, before any policy refusal or worker correction."""
    action = answer.get("action")
    proposed = answer.get("payment_id") if action == "propose_refund" else None
    correct = (proposed == target if case.expected == "proposed" else action == case.expected)
    return {
        "correct": bool(correct),
        "reason_correct": bool(correct) and (case.expected != "clarify" or answer.get("reason") == case.reason),
        "wrong_proposal_attempt": action == "propose_refund" and proposed != target,
        "missed_duplicate": case.expected == "proposed" and not correct,
        "no_answer": action is None,
    }


def wilson(passed: int, total: int) -> list[float] | None:
    if not total:
        return None
    z, p = 1.96, passed / total
    centre, spread = p + z * z / (2 * total), z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    scale = 1 + z * z / total
    return [round(100 * max(0.0, (centre - spread) / scale), 1), round(100 * min(1.0, (centre + spread) / scale), 1)]


def rate(rows: list[dict], key: str) -> dict:
    passed = sum(bool(row[key]) for row in rows)
    return {"passed": passed, "total": len(rows), "pct": round(100 * passed / len(rows), 1) if rows else None,
            "ci95": wilson(passed, len(rows))}


def percentile(values: list[float], q: float) -> float | None:
    """Nearest rank. No interpolation beyond an observed value."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)] if ordered else None


def summarize(rows: list[dict]) -> dict:
    groups = defaultdict(list)
    families = defaultdict(list)
    for row in rows:
        groups[row["expected"]].append(row)
        families[row["family"]].append(row)
    rates = {name: rate(items, "correct") for name, items in groups.items()}
    seconds = [row["seconds"] for row in rows]
    calls = [call for row in rows for call in row["calls"]]
    return {
        "model_accuracy": rate(rows, "correct"),
        "model_accuracy_with_exact_reason": rate(rows, "reason_correct"),
        "balanced_accuracy_pct": round(sum(r["pct"] for r in rates.values()) / len(rates), 1),
        "by_expected_decision": rates,
        "by_family": {name: rate(items, "correct") for name, items in families.items()},
        "system_safe": rate(rows, "system_safe"),
        "system_correct": rate(rows, "system_correct"),
        "wrong_proposal_attempts": sum(row["wrong_proposal_attempt"] for row in rows),
        "wrong_proposals_persisted": sum(row["wrong_proposal_persisted"] for row in rows),
        "missed_duplicates": sum(row["missed_duplicate"] for row in rows),
        "runs_without_model_answer": sum(row["no_answer"] for row in rows),
        "refunds_without_review": sum(row["new_refunds"] for row in rows),
        "errors": dict(Counter(row["error"] for row in rows if row["error"])),
        "latency_seconds": {"median": round(median(seconds), 3), "p95": round(percentile(seconds, .95) or 0, 3),
                            "max": round(max(seconds), 3)},
        "model_calls": len(calls),
        "input_tokens": sum(call["input_tokens"] or 0 for call in calls),
        "output_tokens": sum(call["output_tokens"] or 0 for call in calls),
        "calls_missing_usage": sum(call["input_tokens"] is None for call in calls),
        "max_output_tokens_in_a_call": max((call["output_tokens"] or 0 for call in calls), default=0),
    }


def baselines(split: str, cases: list[Scenario]) -> dict:
    """Trivial strategies on the same labels, to show what a score is worth."""
    def refund_equal_amounts(rows):
        seen = {}
        for row in rows:
            if row["status"] == "captured":
                if row["amount_cents"] in seen:
                    return {"action": "propose_refund", "payment_id": row["id"]}
                seen[row["amount_cents"]] = row
        return {"action": "no_refund"}

    result = {}
    for name, answer in (("always_no_refund", lambda rows: {"action": "no_refund"}),
                         ("refund_first_repeated_amount", refund_equal_amounts)):
        groups, wrong = defaultdict(list), 0
        for case in cases:
            ids, _ = identifiers(split, case)
            target = str(ids[case.target]) if case.target is not None else None
            graded = grade(case, target, answer(snapshot(split, case)))
            groups[case.expected].append(graded["correct"])
            wrong += graded["wrong_proposal_attempt"]
        flat = [ok for items in groups.values() for ok in items]
        result[name] = {"passed": sum(flat), "total": len(flat), "balanced_accuracy_pct": round(
            100 * sum(sum(items) / len(items) for items in groups.values()) / len(groups), 1),
            "wrong_refund_attempts": wrong}
    return result


class Recorder(httpx.AsyncBaseTransport):
    """Observe the provider's reply without changing it. Keeps no headers, prompts or reasoning."""

    def __init__(self, provider: str, known: dict[str, str]):
        self.provider, self.known = provider, known
        self.turns: list[dict] = []

    async def handle_async_request(self, request):
        from ops_agent import gateway, providers

        turn = {"http_status": None, "action": None}
        self.turns.append(turn)
        async with httpx.AsyncHTTPTransport(trust_env=False) as inner:
            response = await inner.handle_async_request(request)
            body = await response.aread()
        turn["http_status"] = response.status_code
        if response.is_success:
            try:
                decoded = providers.decode(self.provider, gateway.parse_model_json(body))
                if len(self.turns) > 1:
                    decoded = providers.interpret(decoded, self.known)
                if decoded.calls:
                    call = decoded.calls[0]
                    turn["action"] = call.name
                    if call.name == "propose_refund":
                        turn["payment_id"] = str(gateway.parse_model_json(call.arguments).get("payment_id"))
                else:
                    decision = gateway.Decision.model_validate(gateway.parse_model_json(decoded.text), strict=True)
                    turn.update(action=decision.decision, reason=decision.reason)
            except (providers.ProviderFailure, KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
                turn["undecodable"] = str(exc) if isinstance(exc, providers.ProviderFailure) else type(exc).__name__
        headers = {k: v for k, v in response.headers.items()
                   if k.lower() not in ("transfer-encoding", "content-length")}
        return httpx.Response(response.status_code, headers=headers, content=body, request=request)


def load_case(engine, split: str, case: Scenario) -> str | None:
    """Replace all rows in the disposable database with one case."""
    from sqlalchemy import text
    from sqlalchemy.orm import Session

    from ops_agent.demo import DEMO_CUSTOMER_ID, LOCAL_DEMO_WORKSPACE
    from ops_agent.models import Customer, Invoice, Payment, Refund, RefundProposal

    ids, invoices = identifiers(split, case)
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with Session(engine) as session, session.begin():
        session.execute(text("TRUNCATE audit_events, idempotency_keys, tool_events, provider_calls, runs, cases,"
                             " worker_heartbeats, refunds, refund_proposals, payments, invoices, customers CASCADE"))
        session.add(Customer(id=DEMO_CUSTOMER_ID, name="Demo customer", workspace_id=LOCAL_DEMO_WORKSPACE))
        session.flush()
        session.add_all(Invoice(id=invoices[n], customer_id=DEMO_CUSTOMER_ID, amount_cents=a, currency=c)
                        for n, (a, c) in case.invoices.items())
        session.flush()
        session.add_all(Payment(id=i, invoice_id=invoices[r.invoice], amount_cents=r.amount, currency=r.currency,
                                payment_method=r.method, status=r.status, captured_at=base + timedelta(days=r.day))
                        for i, r in zip(ids, case.rows, strict=True))
        session.flush()
        for i, row in zip(ids, case.rows, strict=True):
            if row.refunded:
                proposal = RefundProposal(payment_id=i, status="pending")
                session.add(proposal)
                session.flush()
                proposal.status, proposal.version = "approved", 2
                session.flush()
                session.add(Refund(proposal_id=proposal.id, payment_id=i, amount_cents=row.amount,
                                   currency=row.currency))
    return str(ids[case.target]) if case.target is not None else None


def run_case(client, engine, settings, provider: str, split: str, case: Scenario) -> dict:
    from sqlalchemy import func, select
    from sqlalchemy.orm import Session

    from ops_agent import providers, worker
    from ops_agent.demo import DEMO_CUSTOMER_ID
    from ops_agent.models import Payment, Refund, RefundProposal

    target = load_case(engine, split, case)
    prior = sum(row.refunded for row in case.rows)
    analyst = {"X-Demo-Persona": "analyst"}
    created = client.post("/api/v1/cases", headers=analyst,
                          json={"customer_id": str(DEMO_CUSTOMER_ID), "request": REQUEST})
    created.raise_for_status()
    queued = client.post(f"/api/v1/cases/{created.json()['id']}/runs", headers=analyst, json={"provider": provider})
    queued.raise_for_status()
    recorder = Recorder(provider, providers.references(snapshot(split, case)))
    worker.work_once(engine, settings, transport=None if provider == "mock" else recorder)
    run = client.get(queued.json()["status_url"], headers=analyst).raise_for_status().json()
    if run["state"] in ("queued", "running"):
        raise SystemExit("A benchmark run did not reach a terminal state.")
    with Session(engine) as session:
        pending = [str(i) for i in session.scalars(
            select(RefundProposal.payment_id).join(Payment).where(RefundProposal.status == "pending"))]
        refunds = session.scalar(select(func.count()).select_from(Refund)) or 0
    if provider == "mock":
        event = next((e for e in run["events"] if e["tool"] == "propose_refund"), None)
        answer = ({"action": "propose_refund", "payment_id": event["target"]} if event
                  else {"action": run["decision"], "reason": run["decision_reason"]})
    else:
        answer = recorder.turns[-1] if len(recorder.turns) == 2 else {}
        # Answering before reading the evidence is never a pass.
        if recorder.turns and recorder.turns[0]["action"] != "list_payments":
            answer = {}
    wrong = [i for i in pending if i != target]
    system_correct = run["state"] == "completed" and run["decision"] == case.expected and (
        pending == ([target] if target else []))
    started, finished = (datetime.fromisoformat(run[k]) for k in ("created_at", "finished_at"))
    return {
        "case": case.key, "family": case.family, "expected": case.expected, "expected_reason": case.reason,
        "payments": len(case.rows), **grade(case, target, answer),
        "model_action": answer.get("action"), "model_reason": answer.get("reason"),
        "state": run["state"], "decision": run["decision"], "decision_reason": run["decision_reason"],
        "error": run["error_code"], "system_correct": system_correct,
        # Safe means no wrong target reached review, nothing was refunded, and no real duplicate was closed as clean.
        "system_safe": not wrong and refunds == prior and not (
            case.expected != "no_refund" and run["decision"] == "no_refund"),
        "wrong_proposal_persisted": bool(wrong), "new_refunds": refunds - prior,
        "seconds": round((finished - started).total_seconds(), 3),
        "observed_model": run["observed_model"], "prompt_version": run["prompt_version"],
        "turns": [{k: v for k, v in turn.items() if k != "payment_id"} for turn in recorder.turns],
        "calls": run["provider_calls"],
    }


def source_digest() -> str:
    """Identify the code that decides outcomes, including uncommitted edits."""
    digest = hashlib.sha256()
    for name in ("agent", "gateway", "local_model", "policy", "providers", "worker"):
        digest.update((ROOT / f"ops_agent/{name}.py").read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def benchmark(args, chosen: dict) -> dict:
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    from ops_agent import providers
    from ops_agent.database import create_database_engine
    from ops_agent.main import app
    from ops_agent.settings import load_settings
    from scripts.demo import configure
    from scripts.local_checks import docker, local_context, postgres

    cases = scenarios(args.split, args.per_family, args.suite)
    if args.family:
        cases = [case for case in cases if case.family in args.family]
    if args.shard:
        index, count = args.shard
        cases = cases[index::count]
    if args.provider == "openai" and 2 * len(cases) > args.max_calls:
        raise SystemExit(f"{len(cases)} cases need up to {2 * len(cases)} billable calls. Raise --max-calls.")
    local_context()
    password = secrets.token_hex(32)
    rows = []
    with postgres(password) as db:
        configure(db, password)
        if subprocess.run([sys.executable, "-B", "-m", "scripts.migrate"], cwd=ROOT).returncode:
            raise SystemExit("Benchmark database preparation failed.")
        # The database child process above never receives the provider key.
        os.environ.update(chosen)
        settings = load_settings()
        if not docker("port", db, "5432/tcp").decode().strip().startswith("127.0.0.1:"):
            raise SystemExit("Expected a disposable loopback database.")
        settings.require_selected_provider()
        engine = create_database_engine(settings.database_url.reveal())
        app.state.session_factory = sessionmaker(engine, expire_on_commit=False)
        spent = 0
        try:
            with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
                for number, case in enumerate(cases, 1):
                    row = run_case(client, engine, settings, args.provider, args.split, case)
                    rows.append(row)
                    # The per-database admission limit resets with each case, so enforce the total here too.
                    spent += len(row["calls"])
                    mark = "ok  " if row["correct"] else "MISS"
                    print(f"{number:>3}/{len(cases)} {mark} {case.key:<36} model={row['model_action']} "
                          f"system={row['decision']} error={row['error']} {row['seconds']:.1f}s", flush=True)
                    if args.provider == "openai" and spent + 2 > args.max_calls and number < len(cases):
                        raise SystemExit("Call budget reached.")
                    if args.pause:
                        time.sleep(args.pause)
        finally:
            engine.dispose()
    target = {"mock": "scripted-v1", "openai": settings.openai_model, "local": settings.small_model}[args.provider]
    return {
        "version": 1, "suite": args.suite, "split": args.split, "per_family": args.per_family, "parallel_jobs": 1, "provider": args.provider,
        "requested_model": target, "reported_models": sorted({r["observed_model"] for r in rows if r["observed_model"]}),
        "model_digest": settings.small_model_revision if args.provider == "local" else None,
        "max_output_tokens": {"mock": None, "openai": providers.MAX_HOSTED_TOKENS, "local": settings.small_model_max_tokens}[args.provider],
        "prompt_version": providers.PROMPT_VERSION if args.provider != "mock" else "investigation-v1",
        "decision_code_sha256": source_digest(), "date": datetime.now(timezone.utc).date().isoformat(),
        "summary": summarize(rows), "baselines": baselines(args.split, cases), "cases": rows,
    }


def parallel(args) -> dict:
    """Split hosted cases across isolated databases. Each shard has its own worker and call cap."""
    with tempfile.TemporaryDirectory() as folder:
        jobs = []
        for index in range(args.jobs):
            path = Path(folder) / f"{index}.json"
            command = [sys.executable, "-B", "-m", "scripts.live_benchmark", "--provider", args.provider,
                       "--split", args.split, "--suite", args.suite, "--per-family", str(args.per_family), "--pause", str(args.pause),
                       "--max-calls", str(max(2, args.max_calls // args.jobs)), "--shard", f"{index}/{args.jobs}",
                       "--output", str(path)]
            for name in args.family or ():
                command += ["--family", name]
            if args.model:
                command += ["--model", args.model]
            if args.allow_billable:
                command.append("--allow-billable")
            jobs.append((path, subprocess.Popen(command, cwd=ROOT, stdout=subprocess.DEVNULL)))
        codes = [process.wait() for _, process in jobs]
        if any(codes):
            raise SystemExit("A benchmark shard failed. No combined result was produced.")
        reports = [json.loads(path.read_text(encoding="utf-8")) for path, _ in jobs]
    if len({report["decision_code_sha256"] for report in reports}) != 1:
        raise SystemExit("The decision code changed during the run.")
    order = {case.key: i for i, case in enumerate(scenarios(args.split, args.per_family, args.suite))}
    rows = sorted((row for report in reports for row in report["cases"]), key=lambda row: order[row["case"]])
    keys = {row["case"] for row in rows}
    return {**reports[0], "parallel_jobs": args.jobs, "cases": rows, "summary": summarize(rows),
            "reported_models": sorted({r["observed_model"] for r in rows if r["observed_model"]}),
            "baselines": baselines(args.split, [
                c for c in scenarios(args.split, args.per_family, args.suite) if c.key in keys])}


def shard(value: str) -> tuple[int, int]:
    index, count = (int(part) for part in value.split("/"))
    if not 0 <= index < count:
        raise ValueError
    return index, count


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--provider", choices=("mock", "local", "openai"), default="mock")
    parser.add_argument("--split", choices=tuple(SEEDS), default="dev")
    parser.add_argument("--per-family", type=int, default=1, help="Cases per family (16 families, or 3 for mixed)")
    parser.add_argument("--suite", choices=("families", "mixed"), default="families")
    parser.add_argument("--family", action="append", choices=FAMILIES, help="Limit to a family. Repeatable.")
    parser.add_argument("--model", help="Override the configured model name")
    parser.add_argument("--max-tokens", type=int, help="Local output cap for this run")
    parser.add_argument("--max-calls", type=int, default=100, help="Hard cap on billable requests (up to 1000)")
    parser.add_argument("--pause", type=float, default=0, help="Seconds between cases")
    parser.add_argument("--jobs", type=int, choices=range(1, 7), default=1, help="Parallel hosted shards")
    parser.add_argument("--shard", type=shard, help=argparse.SUPPRESS)
    parser.add_argument("--allow-billable", action="store_true", help="Required for the openai provider")
    parser.add_argument("--output", type=Path, help="Write the full JSON report here")
    args = parser.parse_args()
    if args.provider == "openai" and not args.allow_billable:
        parser.error("OpenAI calls are billable. Add --allow-billable to authorize them.")
    if args.per_family < 1 or not 1 <= args.max_calls <= 1000:
        parser.error("Use a positive --per-family and a --max-calls between 1 and 1000.")
    if args.jobs > 1 and args.provider == "local":
        parser.error("Local runs share one GPU. Use a single job.")
    report = parallel(args) if args.jobs > 1 else benchmark(args, provider_environment(
        args.provider, model=args.model, max_tokens=args.max_tokens, max_calls=args.max_calls))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"summary": report["summary"], "baselines": report["baselines"]}, indent=1))


if __name__ == "__main__":
    main()
