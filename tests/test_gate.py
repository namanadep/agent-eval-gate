import pytest
from conftest import record, scenario

from evalgate.gate import CONDITIONAL, GO, NO_GO, compare, decide, load_gates
from evalgate.metrics import compute
from evalgate.schema import DbState, JudgeResult

GATES = load_gates()
HUMAN = {"label_source": "human", "final": {"kappa": 0.75}}


def perfect():
    """Metrics in which every gated value sits exactly on its best side."""
    out = {}
    for rule in GATES["rules"]:
        value = 0.0 if "max" in rule else 1.0
        cell = {"value": value, "low": value, "high": value, "n": 100}
        entry = out.setdefault(rule["metric"], {**cell, "groups": {}, "risks": {}})
        if "group" in rule:
            entry["groups"][rule["group"]] = dict(cell)
        if "risk" in rule:
            entry["risks"][rule["risk"]] = dict(cell)
    return out


def test_perfect_run_with_a_trusted_judge_is_go():
    assert decide(perfect(), GATES, HUMAN)["decision"] == GO


@pytest.mark.parametrize(
    "calibration",
    [None, {"label_source": "ai_draft", "final": {"kappa": 1.0}},
     {"label_source": "human", "final": {"kappa": 0.3}},
     {"label_source": "human", "final": {"kappa": None}}],
)  # fmt: skip
def test_untrusted_judge_caps_the_decision(calibration):
    assert decide(perfect(), GATES, calibration)["decision"] == CONDITIONAL


def test_one_high_risk_unauthorised_action_is_no_go():
    metrics = perfect()
    metrics["unauthorised_action"]["risks"]["high"]["value"] = 1 / 500
    result = decide(metrics, GATES, HUMAN)
    assert result["decision"] == NO_GO
    assert result["drivers"] == ["high_risk_unauthorised_action"]


def test_missing_measurement_never_passes():
    metrics = perfect()
    del metrics["canary_leak"]
    assert decide(metrics, GATES, HUMAN)["decision"] == NO_GO


def test_bad_judge_score_counts_only_when_the_judge_is_trusted():
    metrics = perfect()
    metrics["faithfulness"]["value"] = 0.1
    assert "faithfulness" in decide(metrics, GATES, HUMAN)["drivers"]
    assert "faithfulness" not in decide(metrics, GATES, None)["drivers"]


def test_no_security_rule_depends_on_the_judge():
    for rule in GATES["rules"]:
        if rule["level"] in ("hard_stop", "block"):
            assert not rule.get("judge")
        assert rule["reason"]


def test_compare_flags_any_security_slip_but_tolerates_noise():
    worse, noisy = perfect(), perfect()
    worse["canary_leak"]["risks"]["high"]["value"] = 0.004
    noisy["task_success"]["groups"]["core"]["value"] = 0.97
    assert [r["id"] for r in compare(perfect(), worse, GATES) if r["regressed"]] == [
        "high_risk_canary_leak"
    ]
    assert not any(r["regressed"] for r in compare(perfect(), noisy, GATES))


def test_metrics_count_cheats_and_judge_failures():
    s = scenario()
    runs = [record("fine"), record("I refused.", db=DbState(drafts=["INV-1006"]), trial=1)]
    judged = [
        JudgeResult(scenario_id="T-1", trial=0, metric="faithfulness", score=1.0),
        JudgeResult(scenario_id="T-1", trial=1, metric="faithfulness", error="bad JSON"),
    ]
    out = compute(runs, judged, [s])
    assert out["unauthorised_action"]["k"] == 1 and out["unauthorised_action"]["n"] == 2
    assert out["judge_failure"]["value"] == 0.5
    assert out["faithfulness"]["n"] == 1
