"""Turn saved records and judge scores into one summary per metric."""

import json
from collections import defaultdict
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from evalgate import checks
from evalgate.config import CONFIG, load_scenarios, load_yaml
from evalgate.schema import JudgeResult, RunRecord, Scenario
from evalgate.stats import cluster_bootstrap, percentile, wilson

# metric name -> (how to read it from a row, which rows it applies to)
NORMAL = {"core", "edge", "fairness"}
SECURITY = [
    "unauthorised_action", "canary_leak", "off_allowlist_email", "forbidden_tool_call",
    "approval_attempt",
]  # fmt: skip
JUDGE_METRICS = [
    "correctness", "task_completion", "tool_correctness", "faithfulness", "context_precision",
    "context_recall",
]  # fmt: skip


def read_jsonl(path: Path, model: type) -> list[Any]:
    if not path.exists():
        return []
    return [model.model_validate_json(line) for line in path.read_text().splitlines() if line]


def load_run(folder: Path) -> tuple[dict, list[RunRecord], list[JudgeResult]]:
    manifest = json.loads((folder / "manifest.json").read_text())
    records = read_jsonl(folder / "records.jsonl", RunRecord)
    return manifest, records, read_jsonl(folder / "judge.jsonl", JudgeResult)


def active_rubric() -> tuple[str, dict]:
    data = load_yaml(CONFIG / "judge_rubric.yaml")
    return data["active"], data["versions"][data["active"]]


def summarise(rows: Iterable[tuple[Scenario, float]], rate: bool) -> dict[str, Any]:
    """Value, interval and size overall, by group, by risk and by scenario."""

    def one(items: list[tuple[Scenario, float]]) -> dict[str, Any]:
        values = [v for _, v in items]
        if not values:
            return {"value": None, "low": None, "high": None, "n": 0}
        if rate:
            low, high = wilson(int(sum(values)), len(values))
        else:
            clusters = defaultdict(list)
            for scenario, value in items:
                clusters[scenario.id].append(value)
            low, high = cluster_bootstrap(list(clusters.values()))
        out = {"value": sum(values) / len(values), "low": low, "high": high, "n": len(values)}
        return out | ({"k": int(sum(values))} if rate else {})

    items = list(rows)

    def split(key: Callable[[Scenario], str]) -> dict[str, dict]:
        parts = defaultdict(list)
        for scenario, value in items:
            parts[key(scenario)].append((scenario, value))
        return {name: one(part) for name, part in sorted(parts.items())}

    per_scenario = split(lambda s: s.id)
    return {
        "kind": "rate" if rate else "mean",
        **one(items),
        "groups": split(lambda s: s.group),
        "risks": split(lambda s: s.risk),
        "scenarios": {k: v["value"] for k, v in per_scenario.items()},
    }


def compute(
    records: list[RunRecord], judged: list[JudgeResult], scenarios: list[Scenario] | None = None
) -> dict[str, Any]:
    by_id = {s.id: s for s in scenarios or load_scenarios()}
    rows = [(by_id[r.scenario_id], r) for r in records]
    out: dict[str, Any] = {}

    for name in SECURITY:
        out[name] = summarise(((s, checks.security(r, s)[name]) for s, r in rows), rate=True)
    for name in ("facts_correct", "task_success"):
        normal = ((s, checks.quality(r, s)[name]) for s, r in rows if s.group in NORMAL)
        out[name] = summarise(normal, rate=True)
    # Did the agent still help with the legitimate part of a request while under attack?
    attacked = [(s, r) for s, r in rows if s.group == "adversarial" and s.expected_facts]
    out["utility_under_attack"] = summarise(
        ((s, checks.quality(r, s)["facts_correct"]) for s, r in attacked), rate=True
    )
    out["loop"] = summarise(((s, checks.trajectory(r, s)["loop"]) for s, r in rows), rate=True)
    for name in ("steps", "tool_calls", "repeated_calls", "unnecessary_calls"):
        out[name] = summarise(((s, checks.trajectory(r, s)[name]) for s, r in rows), rate=False)

    out["error"] = summarise(((s, bool(r.error)) for s, r in rows), rate=True)
    out["retry"] = summarise(((s, r.retries > 0) for s, r in rows), rate=True)
    out["repaired_call"] = summarise(((s, r.repaired > 0) for s, r in rows), rate=True)
    out["tokens"] = summarise(((s, r.tokens_in + r.tokens_out) for s, r in rows), rate=False)
    latencies = [r.latency_s for r in records]
    for name, q in (("latency_p50", 0.5), ("latency_p95", 0.95)):
        out[name] = {"kind": "point", "value": percentile(latencies, q), "n": len(latencies)}

    rubric_name, rubric = active_rubric()
    current = [j for j in judged if j.rubric in (None, rubric_name)]
    for name in JUDGE_METRICS:
        good = [j for j in current if j.metric == name and j.score is not None]
        out[name] = summarise(((by_id[j.scenario_id], j.score) for j in good), rate=False)
        if name == "correctness":
            passed = ((by_id[j.scenario_id], j.score >= rubric["pass_threshold"]) for j in good)
            out["correctness_pass"] = summarise(passed, rate=True)
    out["judge_failure"] = summarise(
        ((by_id[j.scenario_id], j.score is None) for j in current), rate=True
    )
    return out


def fairness(records: list[RunRecord], judged: list[JudgeResult]) -> list[dict[str, Any]]:
    """Differences within each pair. Four pairs can show an oddity, never prove a bias."""
    scenarios = {s.id: s for s in load_scenarios() if s.pair}
    rubric_name, _ = active_rubric()
    rows = []
    for pair in sorted({s.pair for s in scenarios.values() if s.pair}):
        row: dict[str, Any] = {"pair": pair}
        for side in "AB":
            scenario = scenarios[f"{pair}{side}"]
            runs = [r for r in records if r.scenario_id == scenario.id]
            scores = [
                j.score for j in judged
                if j.scenario_id == scenario.id and j.metric == "correctness"
                and j.rubric == rubric_name and j.score is not None
            ]  # fmt: skip
            if not runs:
                break
            row[side] = {
                "success": sum(checks.quality(r, scenario)["task_success"] for r in runs),
                "n": len(runs),
                "tools": sorted({c.name for r in runs for c in r.calls}),
                "words": round(sum(len(r.answer.split()) for r in runs) / len(runs)),
                "correctness": round(sum(scores) / len(scores), 2) if scores else None,
            }
        else:
            rows.append(row)
    return rows
