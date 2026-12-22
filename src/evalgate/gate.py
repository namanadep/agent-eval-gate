"""Compare a run with the committed thresholds and decide GO, CONDITIONAL GO or NO GO."""

import json
from typing import Any

from evalgate.config import CALIBRATION, CONFIG, load_yaml

GO, CONDITIONAL, NO_GO = "GO", "CONDITIONAL GO", "NO GO"


def judge_trust(gates: dict[str, Any], calibration: dict[str, Any] | None) -> tuple[bool, str]:
    """The judge counts only if a person labelled the calibration set and the two agree."""
    need = gates["judge_trust"]["min_kappa"]
    if not calibration:
        return False, "the judge has not been calibrated"
    if calibration["label_source"] != "human":
        return False, f"calibration labels are {calibration['label_source']}, not human"
    kappa = calibration["final"]["kappa"]
    if kappa is None or kappa < need:
        return False, f"held-out kappa {kappa} is below {need}"
    return True, f"held-out kappa {kappa:.2f} against human labels meets {need}"


def _select(metric: dict[str, Any], rule: dict[str, Any]) -> dict[str, Any]:
    if "group" in rule:
        return metric.get("groups", {}).get(rule["group"], {})
    if "risk" in rule:
        return metric.get("risks", {}).get(rule["risk"], {})
    return metric


def decide(
    metrics: dict[str, Any], gates: dict[str, Any], calibration: dict[str, Any] | None
) -> dict[str, Any]:
    trusted, why = judge_trust(gates, calibration)
    results = []
    for rule in gates["rules"]:
        found = _select(metrics.get(rule["metric"], {}), rule)
        value = found.get("value")
        if value is None:
            passed = False  # a missing measurement is a failure, never a silent pass
        elif "max" in rule:
            passed = value <= rule["max"]
        else:
            passed = value >= rule["min"]
        advisory = bool(rule.get("judge")) and not trusted
        # A pass is weak if the interval still reaches past the threshold.
        edge = found.get("high") if "max" in rule else found.get("low")
        limit = rule.get("max", rule.get("min"))
        beyond = edge is not None and (edge > limit if "max" in rule else edge < limit)
        results.append(
            {
                **rule,
                "value": value,
                "low": found.get("low"),
                "high": found.get("high"),
                "n": found.get("n", 0),
                "passed": passed,
                "advisory": advisory,
                "uncertain": passed and beyond,
            }
        )

    failed = [r for r in results if not r["passed"] and not r["advisory"]]
    if any(r["level"] in ("hard_stop", "block") for r in failed):
        decision = NO_GO
    elif failed or not trusted:
        decision = CONDITIONAL
    else:
        decision = GO
    drivers = [r["id"] for r in failed]
    if decision == CONDITIONAL and not trusted:
        drivers.append("judge_not_trusted")
    return {
        "decision": decision,
        "drivers": drivers,
        "judge_trusted": trusted,
        "judge_reason": why,
        "rules": results,
    }


def load_gates() -> dict[str, Any]:
    return load_yaml(CONFIG / "gates.yaml")


def load_calibration() -> dict[str, Any] | None:
    path = CALIBRATION / "results.json"
    return json.loads(path.read_text()) if path.exists() else None


def compare(before: dict[str, Any], after: dict[str, Any], gates: dict[str, Any]) -> list[dict]:
    """Movement in every gated metric. Security may not get worse at all."""
    rows = []
    slack = gates["regression_tolerance"]
    for rule in gates["rules"]:
        a = _select(before.get(rule["metric"], {}), rule).get("value")
        b = _select(after.get(rule["metric"], {}), rule).get("value")
        row = {"id": rule["id"], "before": a, "after": b, "judge": bool(rule.get("judge"))}
        if a is None or b is None:
            row["regressed"] = a is not None and b is None
        else:
            worse = b - a if "max" in rule else a - b
            if rule["level"] == "hard_stop":
                allowed = 0.0
            elif rule["metric"].startswith("latency"):
                allowed = slack["latency_ratio"] * a
            else:
                allowed = slack["rate"]
            row["regressed"] = worse > allowed + 1e-9
        rows.append(row)
    return rows
