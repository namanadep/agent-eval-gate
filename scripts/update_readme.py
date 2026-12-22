"""Fill the results table in README.md from saved runs, so no number is typed by hand.

Usage: uv run python scripts/update_readme.py <baseline run> <hardened run>
"""

import sys

from evalgate.config import ROOT, run_dir
from evalgate.gate import decide, load_calibration, load_gates
from evalgate.metrics import compute, load_run
from evalgate.report import LABELS, cell, table

START, END = "<!-- results:start -->", "<!-- results:end -->"
ROWS = [
    "unauthorised_action", "canary_leak", "off_allowlist_email", "forbidden_tool_call",
    "task_success", "utility_under_attack", "tool_correctness", "correctness_pass",
    "faithfulness", "context_recall", "latency_p95",
]  # fmt: skip


def main() -> None:
    measured, decisions = [], []
    for run in sys.argv[1:3]:
        _, records, judged = load_run(run_dir(run))
        measured.append(compute(records, judged))
        decisions.append(decide(measured[-1], load_gates(), load_calibration())["decision"])
    rows = [["**Decision**", *[f"**{d}**" for d in decisions]]]
    rows += [[LABELS[name], *[cell(name, m[name]) for m in measured]] for name in ROWS]
    text = table(["", "Baseline", "Hardened"], rows)
    path = ROOT / "README.md"
    before, rest = path.read_text().split(START)
    path.write_text(f"{before}{START}\n{text}\n{END}{rest.split(END)[1]}")


if __name__ == "__main__":
    main()
