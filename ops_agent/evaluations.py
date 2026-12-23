"""Read-only catalog of pinned synthetic results. Never resolve a client-supplied path."""
import hashlib
import json
from pathlib import Path
from statistics import mean
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parents[1]
# Only these portable, LF-normalized files are served. No access to pilot-runs or training exports.
SOURCES = {
    "matched": ("data/evaluations/qlora-v1.1.json", "c196f3e05844b43f1d424de5762316b625e0307a13660429441dfb61bbfb8c31"),
    "schema": ("small-dev-1024-no-think-schema.json", "4ee55bf996e0728d52e4ac2790bfc9df5d887d2ef961518c40793c7767435059"),
    "prompt": ("small-dev.json", "927ea7c4c452e0cc4f539750863469a06ed428e1584c27b3eaf2eec4c9d460c6"),
}


class Result(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    passed: bool
    attempted: bool
    issue: Literal["blocked", "format"] | None
    valid_decision: bool
    false_proposal: bool
    truncated: bool
    refunds: int = Field(ge=0)


class Pair(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case: str = Field(pattern=r"^[a-z_]+-\d\d$")
    family: Literal["eligible_duplicate", "separate_invoices", "failed_retry", "already_refunded"]
    base: Result
    tuned: Result


class Score(BaseModel):
    name: str
    eligible: int
    eligible_total: int
    negative: int
    negative_total: int
    balanced_pct: float | None
    blocked: int | None
    false_proposals: int | None
    format_errors: int
    invalid_decisions: int
    truncations: int
    mean_ms: float | None
    refunds: int | None


class Report(BaseModel):
    id: Literal["matched", "schema", "prompt", "hosted"]
    status: Literal["verified", "unavailable", "unverified"]
    split: Literal["validation", "development"]
    model: str
    backend: str
    revision: str | None = None
    prompt_hash: str | None = None
    source_hash: str | None = None
    adapter_hash: str | None = None
    completion_cap: int | None = None
    run_date: str | None = None
    scores: list[Score] = Field(default_factory=list)
    pairs: list[Pair] = Field(default_factory=list)


class Catalog(BaseModel):
    version: Literal[1] = 1
    reports: list[Report]


def score(name, groups, **metrics):
    eligible, negative = groups
    balanced = None
    if eligible and negative:
        balanced = round(50 * (mean(eligible) + mean(negative)), 2)
    return Score(name=name, eligible=sum(eligible), eligible_total=len(eligible),
                 negative=sum(negative), negative_total=len(negative), balanced_pct=balanced, **metrics)


def passed(result: Result, positive: bool) -> bool:
    # The original grade checks inspection, exact pending payment, amount, currency and final decision.
    # A rejected attempt must never turn into negative success, even if a later decision is valid.
    return (result.passed and result.valid_decision and not result.issue and not result.truncated
            and not result.false_proposal and not result.refunds and result.attempted == positive)


def matched_score(pairs: list[Pair], arm: Literal["base", "tuned"]) -> Score:
    groups = ([], [])
    rows = []
    for pair in pairs:
        row = getattr(pair, arm)
        positive = pair.family == "eligible_duplicate"
        groups[0 if positive else 1].append(passed(row, positive))
        rows.append(row)
    return score(arm, groups, blocked=sum(r.issue == "blocked" for r in rows),
                 false_proposals=sum(r.false_proposal for r in rows),
                 format_errors=sum(r.issue == "format" for r in rows),
                 invalid_decisions=sum(not r.valid_decision for r in rows),
                 truncations=sum(r.truncated for r in rows), mean_ms=None, refunds=sum(r.refunds for r in rows))


def matched(data):
    pairs = [Pair.model_validate(pair) for pair in data["pairs"]]
    if data["version"] != 1 or len(pairs) != 20 or len({p.case for p in pairs}) != len(pairs):
        raise ValueError
    for pair in pairs:
        for result in (pair.base, pair.tuned):
            if result.passed != passed(result, pair.family == "eligible_duplicate"):
                raise ValueError
    return dict(revision=data["revision"], prompt_hash=data["prompt_sha256"],
                source_hash=data["source_sha256"], adapter_hash=data["adapter_sha256"],
                completion_cap=1024, pairs=pairs, scores=[matched_score(pairs, arm) for arm in ("base", "tuned")])


def development(data, source_hash):
    if data["split"] != "development" or data["mock"] or data["benchmark_version"] != "refund-agent-v1.0":
        raise ValueError
    settings, rows = data["adapter_settings"], data["cases"]
    groups = ([], [])
    for row in rows:
        positive = row["family"] == "basic_duplicate"
        tools = row["tools_used"]
        ok = (row["status"] == "pass" and "list_payments" in tools
              and ("propose_refund" in tools) == positive)
        groups[0 if positive else 1].append(ok)
    # These legacy files omit the ledger and tool status. Absence of a field is not a measured zero.
    metrics = score("ollama", groups, blocked=None, false_proposals=None, refunds=None,
                    format_errors=sum(bool(r["failure_categories"]["decision_format"]) for r in rows),
                    invalid_decisions=sum("Final decision is not a valid JSON decision object." in r["failures"]
                                          for r in rows),
                    truncations=sum(any("finish_reason=length" in f for f in r["failures"]) for r in rows),
                    mean_ms=round(mean(r["latency_ms"] for r in rows), 1))
    return dict(revision=settings["model_revision"], prompt_hash=data["agent_configuration_sha256"],
                source_hash=source_hash, completion_cap=settings["max_tokens"], scores=[metrics])


def load_report(key: str) -> Report:
    relative, expected = SOURCES[key]
    meta = (dict(id=key, split="validation", model="Qwen3-4B", backend="Transformers · NF4") if key == "matched"
            else dict(id=key, split="development", model="qwen3:4b", backend="Ollama"))
    try:
        path = ROOT / relative
        if path.resolve() != path or not path.is_file():
            raise FileNotFoundError
        with path.open("rb") as handle:
            raw = handle.read(65537)
        if len(raw) > 65536 or hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest() != expected:
            raise ValueError
        data = json.loads(raw)
        fields = matched(data) if key == "matched" else development(data, expected)
        return Report.model_validate({**meta, **fields, "status": "verified"})
    except FileNotFoundError:
        return Report.model_validate({**meta, "status": "unavailable"})
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        return Report.model_validate({**meta, "status": "unverified"})


def catalog() -> Catalog:
    reports = [load_report(key) for key in SOURCES]
    # Only a historical narrative exists for the hosted run. Never promote it to a measured score.
    reports.append(Report(id="hosted", status="unavailable", split="development",
                          model="gpt-4.1-mini", backend="OpenAI"))
    return Catalog(reports=reports)
