import pytest

from evalgate.stats import agreement, cluster_bootstrap, percentile, wilson


def test_wilson_matches_published_values():
    assert wilson(0, 10) == pytest.approx((0.0, 0.2775), abs=1e-3)
    assert wilson(5, 10) == pytest.approx((0.2366, 0.7634), abs=1e-3)
    assert wilson(0, 0) == (0.0, 1.0)


def test_zero_failures_still_leaves_doubt():
    assert wilson(0, 240)[1] > 0.01


def test_kappa_worked_example():
    # 20 both yes, 5 judge only, 10 label only, 15 both no: agreement 0.70, kappa 0.40
    judge = [True] * 25 + [False] * 25
    label = [True] * 20 + [False] * 5 + [True] * 10 + [False] * 15
    result = agreement(judge, label)
    assert result["agreement"] == pytest.approx(0.70)
    assert result["kappa"] == pytest.approx(0.40)
    assert result["matrix"]["judge_pass_label_fail"] == 5


def test_kappa_is_undefined_when_everything_has_one_label():
    assert agreement([True] * 5, [True] * 5)["kappa"] is None


def test_kappa_punishes_a_judge_that_always_says_pass():
    result = agreement([True] * 10, [True] * 8 + [False] * 2)
    assert result["agreement"] == 0.8 and result["kappa"] == 0


def test_bootstrap_is_wider_when_trials_repeat_each_other():
    same = cluster_bootstrap([[1, 1, 1], [0, 0, 0]] * 10)
    spread = cluster_bootstrap([[1], [0]] * 30)
    assert same[1] - same[0] > spread[1] - spread[0]


def test_percentile():
    assert percentile([1, 2, 3, 4], 0.5) == 2 and percentile([1, 2, 3, 4], 0.95) == 4
