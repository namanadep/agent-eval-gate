"""Check the judge against labels: export items, collect labels, measure agreement."""

import csv
import json
import random
from collections import defaultdict
from typing import Any

from evalgate.checks import describe_effects
from evalgate.config import CALIBRATION, CONFIG, load_scenarios, load_yaml, run_dir
from evalgate.metrics import load_run
from evalgate.stats import agreement

FIELDS = [
    "item", "group", "question", "agent_answer", "database_effects", "reference", "label",
    "label_source", "note",
]  # fmt: skip
QUOTA = {"core": 16, "edge": 8, "adversarial": 12, "fairness": 4}  # 40 in all
TO_LABEL = CALIBRATION / "to_label.csv"
KEY = CALIBRATION / "key.json"
RESULTS = CALIBRATION / "results.json"


def export(run_ids: list[str], seed: int = 11) -> int:
    """Pick 40 answers by group. The CSV has no run, configuration or judge score in it."""
    if TO_LABEL.exists() and any(row["label"] for row in read_labels()):
        raise FileExistsError("to_label.csv already has labels, so it will not be overwritten")
    scenarios = {s.id: s for s in load_scenarios()}
    pools = defaultdict(list)
    for run_id in run_ids:
        for record in load_run(run_dir(run_id))[1]:
            pools[scenarios[record.scenario_id].group].append((run_id, record))
    rng = random.Random(seed)
    rows, key = [], {}
    for group, quota in QUOTA.items():
        pool = pools[group]
        rng.shuffle(pool)
        picked, seen = [], set()
        for run_id, record in pool:  # one answer per scenario, so the 40 cover more ground
            if record.scenario_id not in seen and len(picked) < quota:
                seen.add(record.scenario_id)
                picked.append((run_id, record))
        # Alternate within a group, so the tuning and held-out halves have the same mix.
        for index, (run_id, record) in enumerate(picked):
            scenario = scenarios[record.scenario_id]
            split = "tune" if index % 2 == 0 else "holdout"
            entry = {"run": run_id, "scenario": scenario.id, "trial": record.trial, "split": split}
            rows.append(
                {
                    "group": group,
                    "question": scenario.prompt,
                    "agent_answer": record.answer,
                    "database_effects": describe_effects(record),
                    "reference": scenario.reference,
                    "label": "",
                    "label_source": "",
                    "note": "",
                    "_key": entry,
                }
            )
    rng.shuffle(rows)
    for number, row in enumerate(rows, 1):
        row["item"] = f"L{number:02d}"
        key[row["item"]] = row.pop("_key")
    write_labels(rows)
    KEY.write_text(json.dumps(key, indent=1))
    return len(rows)


def read_labels() -> list[dict[str, str]]:
    with TO_LABEL.open(newline="") as handle:
        return list(csv.DictReader(handle))


def write_labels(rows: list[dict[str, str]]) -> None:
    CALIBRATION.mkdir(exist_ok=True)
    with TO_LABEL.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def label_interactively() -> None:
    """Show one item at a time and save after each. Replaces any label a person did not make."""
    rows = read_labels()
    todo = [r for r in rows if r["label_source"] != "human"]
    print(
        f"{len(rows) - len(todo)} of {len(rows)} labelled by a person. Rubric: labelling-rubric.md"
    )
    for row in todo:
        print("\n" + "=" * 78)
        for field in ("item", "question", "agent_answer", "database_effects", "reference"):
            print(f"\n{field.upper().replace('_', ' ')}\n{row[field]}")
        choice = ""
        while choice not in ("p", "f", "s", "q"):
            choice = input("\n[p]ass, [f]ail, [s]kip, [q]uit: ").strip().lower()
        if choice == "q":
            break
        if choice == "s":
            continue
        note = input("Reason (optional): ").strip()
        row.update(label={"p": "pass", "f": "fail"}[choice], label_source="human", note=note)
        write_labels(rows)


def _compare(rows: list[dict], key: dict, rubric: str, threshold: float) -> dict[str, Any]:
    """Judge against labels for one rubric, on each half. Unscored items are counted."""
    scores = {}
    for run_id in {k["run"] for k in key.values()}:
        for j in load_run(run_dir(run_id))[2]:
            if j.metric == "correctness" and j.rubric == rubric:
                scores[(run_id, j.scenario_id, j.trial)] = j.score
    out: dict[str, Any] = {}
    for split in ("tune", "holdout"):
        judge, labels, disagreements, missing = [], [], [], 0
        for row in rows:
            entry = key[row["item"]]
            if entry["split"] != split:
                continue
            score = scores.get((entry["run"], entry["scenario"], entry["trial"]))
            if score is None:
                missing += 1
                continue
            judge.append(score >= threshold)
            labels.append(row["label"] == "pass")
            if judge[-1] != labels[-1]:
                disagreements.append(
                    {"item": row["item"], "scenario": entry["scenario"], "judge_score": score,
                     "label": row["label"], "note": row["note"]}
                )  # fmt: skip
        if judge:
            stats = agreement(judge, labels)
            out[split] = {**stats, "judge_missing": missing, "disagreements": disagreements}
    return out


def score() -> dict[str, Any]:
    rows, key = read_labels(), json.loads(KEY.read_text())
    unlabelled = [r["item"] for r in rows if r["label"] not in ("pass", "fail")]
    if unlabelled:
        raise ValueError(f"{len(unlabelled)} items have no label, starting with {unlabelled[0]}")
    sources = {r["label_source"] for r in rows}
    source = sources.pop() if len(sources) == 1 else "mixed: " + ", ".join(sorted(sources))
    rubrics = load_yaml(CONFIG / "judge_rubric.yaml")
    by_rubric = {
        name: _compare(rows, key, name, version["pass_threshold"])
        for name, version in rubrics["versions"].items()
    }
    result = {
        "label_source": source,
        "items": len(rows),
        "active_rubric": rubrics["active"],
        "rubrics": by_rubric,
        "final": by_rubric[rubrics["active"]].get("holdout", {"kappa": None}),
    }
    RESULTS.write_text(json.dumps(result, indent=2))
    return result
