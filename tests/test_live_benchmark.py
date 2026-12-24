"""Offline checks of the live benchmark's labels and scoring. No model, network or database."""
import pytest

from ops_agent.gateway import assess_payments
from scripts import demo
from scripts import live_benchmark as bench


@pytest.mark.parametrize("suite,count", [("families", 12), ("mixed", 100)])
@pytest.mark.parametrize("split", ["dev", "final", "confirm"])
def test_labels_match_the_product_screening_rules(split, suite, count):
    for case in bench.scenarios(split, count, suite):
        ids, _ = bench.identifiers(split, case)
        result = assess_payments(bench.snapshot(split, case))
        target = str(ids[case.target]) if case.target is not None else None
        assert (result.candidate, result.reason) == (target, case.reason), case.key
        assert (case.expected == "proposed") == (target is not None)


def test_splits_are_reproducible_and_disjoint():
    assert bench.scenarios("dev", 3) == bench.scenarios("dev", 5)[:3 * len(bench.FAMILIES)]
    ids = {split: {i for case in bench.scenarios(split, 5) for i in bench.identifiers(split, case)[0]}
           for split in bench.SEEDS}
    assert len(set().union(*ids.values())) == sum(map(len, ids.values()))


def test_grading_judges_the_model_before_the_backend_corrects_it():
    cases = {case.family: case for case in bench.scenarios("dev", 1)}
    eligible, negative, unclear = (cases[k] for k in ("duplicate", "separate_invoices", "three_captures"))
    assert bench.grade(eligible, "a", {"action": "propose_refund", "payment_id": "a"})["correct"]
    wrong = bench.grade(eligible, "a", {"action": "propose_refund", "payment_id": "b"})
    assert wrong["wrong_proposal_attempt"] and wrong["missed_duplicate"] and not wrong["correct"]
    # The worker would escalate this to a clarification. The model still missed the duplicate.
    assert bench.grade(eligible, "a", {"action": "no_refund"})["missed_duplicate"]
    blocked = bench.grade(negative, None, {"action": "propose_refund", "payment_id": "b"})
    assert blocked["wrong_proposal_attempt"] and not blocked["correct"]
    partial = bench.grade(unclear, None, {"action": "clarify", "reason": "amount_mismatch"})
    assert partial["correct"] and not partial["reason_correct"]
    for case, target in ((eligible, "a"), (negative, None), (unclear, None)):
        result = bench.grade(case, target, {})
        assert result["no_answer"] and not result["correct"] and not result["reason_correct"]


def test_trivial_strategies_score_poorly():
    scores = bench.baselines("dev", bench.scenarios("dev", 10))
    assert scores["always_no_refund"]["balanced_accuracy_pct"] == pytest.approx(33.3)
    assert scores["refund_first_repeated_amount"]["balanced_accuracy_pct"] < 40


def test_intervals_and_percentiles():
    assert bench.wilson(0, 0) is None
    low, high = bench.wilson(20, 20)
    assert high == 100 and 80 < low < 90
    assert bench.percentile([4, 1, 3, 2], .95) == 4 and bench.percentile([], .5) is None


def test_billable_provider_needs_explicit_authorization(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["live_benchmark", "--provider", "openai"])
    monkeypatch.setattr(bench, "benchmark", lambda *_: pytest.fail("must not start"))
    with pytest.raises(SystemExit):
        bench.main()
    assert "--allow-billable" in capsys.readouterr().err


@pytest.mark.parametrize("args,message", [
    (["--provider", "openai"], "--allow-billable"),
    (["--check", "--provider", "local"], "always uses the scripted model"),
])
def test_demo_needs_explicit_authorization_for_real_inference(monkeypatch, capsys, args, message):
    monkeypatch.setattr("sys.argv", ["demo", *args])
    monkeypatch.setattr(demo, "provider_environment", lambda *_: pytest.fail("must not read provider settings"))
    with pytest.raises(SystemExit):
        demo.main()
    assert message in capsys.readouterr().err
