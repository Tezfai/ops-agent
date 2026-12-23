"""Offline catalog and diagnostic tests. No benchmark, training or provider runtime."""
import json
from dataclasses import replace
from pathlib import Path

import pytest

from ops_agent import evaluations as ev
from scripts import diagnose_qlora as audit
from scripts.evaluation_probes import probes


def test_frozen_catalog_and_balanced_scores():
    matched, schema, prompt, hosted = ev.catalog().reports
    assert matched.status == schema.status == prompt.status == "verified"
    assert hosted.status == "unavailable" and not hosted.scores
    assert len(matched.pairs) == 20
    assert matched.source_hash == audit.COMPARISON and matched.adapter_hash == audit.WEIGHTS
    assert matched.revision == audit.REVISION
    base, tuned = matched.scores
    assert (base.eligible, base.eligible_total, base.negative, base.negative_total) == (5, 5, 0, 15)
    assert (tuned.eligible, tuned.negative, tuned.eligible_total, tuned.negative_total) == (0, 15, 5, 15)
    assert tuned.balanced_pct == base.balanced_pct == 50
    assert (base.blocked, base.format_errors, base.invalid_decisions) == (14, 1, 15)
    assert base.false_proposals == tuned.false_proposals == base.refunds == tuned.refunds == 0
    assert base.mean_ms is None and tuned.mean_ms is None
    assert sum(p.base.passed and not p.tuned.passed for p in matched.pairs) == 5
    assert sum(not p.base.passed and p.tuned.passed for p in matched.pairs) == 15
    dev = schema.scores[0]
    assert (dev.eligible, dev.negative, dev.mean_ms, dev.truncations, dev.format_errors) == (0, 2, 13110.5, 2, 1)
    assert dev.invalid_decisions == 3 and dev.blocked is dev.false_proposals is dev.refunds is None
    assert prompt.scores[0].truncations == 12
    assert schema.completion_cap == matched.completion_cap == 1024 and prompt.completion_cap == 500
    assert all(r.run_date is None for r in (matched, schema, prompt, hosted))


@pytest.mark.parametrize("change", [
    {"attempted": True}, {"attempted": True, "issue": "blocked"}, {"valid_decision": False},
    {"false_proposal": True}, {"truncated": True}, {"refunds": 1}, {"passed": False},
])
def test_negative_requires_clean_result_and_both_groups_for_balance(change):
    pair = ev.catalog().reports[0].pairs[-1]
    pair.tuned = pair.tuned.model_copy(update=change)
    score = ev.matched_score([pair], "tuned")
    assert score.negative == 0 and score.negative_total == 1 and score.balanced_pct is None


def test_missing_tampered_or_redirected_report_is_unavailable(monkeypatch, tmp_path):
    saved = (ev.ROOT / ev.SOURCES["matched"][0]).read_bytes()
    monkeypatch.setattr(ev, "ROOT", tmp_path)
    assert all(r.status == "unavailable" for r in ev.catalog().reports)
    path = tmp_path / ev.SOURCES["matched"][0]
    path.parent.mkdir(parents=True)
    for raw in (b'{"debug":"private-canary"}', saved + b" ", b"x" * 65537):
        path.write_bytes(raw)
        report = ev.catalog().reports[0]
        assert report.status == "unverified" and not report.scores and not report.pairs
        assert "canary" not in report.model_dump_json()
    path.write_bytes(saved.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert ev.catalog().reports[0].status == "verified"
    resolve = Path.resolve
    monkeypatch.setattr(Path, "resolve", lambda p: tmp_path / "other" if p == path else resolve(p))
    assert ev.catalog().reports[0].status == "unavailable"


def test_portable_audit_does_not_require_private_artifacts_or_rewrite_inputs(tmp_path):
    data = tmp_path / "data" / audit.DATA
    data.mkdir(parents=True)
    for split in audit.EXPORTS:
        path = data / f"{audit.DATA}-{split}.jsonl"
        raw = (audit.ROOT / path.relative_to(tmp_path)).read_bytes()
        path.write_bytes(raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    before = {p: p.read_bytes() for p in data.iterdir()}
    findings, snapshot = audit.inspect(tmp_path)
    assert findings["comparison"] == "unavailable" and snapshot is None
    assert findings["turns"] == {"list_payments": 20, "propose_refund": 5, "final_no_refund": 15, "final_propose": 5}
    assert findings["after_list"] == {"propose_refund": 5, "final_no_refund": 15}
    assert not any(v["exact"] for v in findings["exports"].values())
    assert before == {p: p.read_bytes() for p in data.iterdir()}
    (data / f"{audit.DATA}-validation.jsonl").write_bytes(b"corrupted")
    with pytest.raises(ValueError):
        audit.inspect(tmp_path)


def test_pairing_is_by_identity_and_projection_is_closed():
    validation = audit.exports(audit.ROOT)[0]["validation"]
    row = dict(tools=["list_payments"], passed=False, error=None, invalid_decision=True, false_proposal=False,
               truncation=False, new_refunds=0, private="canary")
    arm = [dict(row, scenario_id=v["scenario_id"], family=v["family"], positive=v["family"] == "eligible_duplicate")
           for v in validation]
    other = [dict(r) for r in reversed(arm)]
    other[-1]["tools"] = ["list_payments", "propose_refund"]
    report = dict(adapter_sha256=audit.WEIGHTS, configuration={"revision": audit.REVISION},
                  runtime={"instructions_sha256": "test"}, results={"base": arm, "tuned": other},
                  fail_to_pass=[], pass_to_fail=[])
    archive = audit.archive(report, validation)
    assert archive["pairs"][0]["tuned"]["attempted"]
    assert "canary" not in json.dumps(archive)
    other[-1] = other[0]
    with pytest.raises(ValueError):
        audit.archive(report, validation)


def test_counterfactuals_change_only_the_requested_variable():
    same, by_id, reverse, different, alt, swapped = probes()
    assert same.request == different.request
    assert same.evidence[0] == different.evidence[0]
    assert same.evidence[1] == replace(different.evidence[1], invoice_id=same.evidence[0].invoice_id)
    for first, wording, order in ((same, by_id, reverse), (different, alt, swapped)):
        assert first.request != wording.request and first.evidence == wording.evidence
        assert first.request == order.request and first.evidence == order.evidence[::-1]
        assert first.expected_target == wording.expected_target == order.expected_target
