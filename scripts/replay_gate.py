"""Recompute gate decisions from saved outputs. Used in CI, so it needs no model.

tests/replay/expected.json lists each saved run with the decision and drivers it must produce.
If a change to a check, a metric or a threshold moves a decision, this fails. When the move is
intended, run with --update and commit the new expectation with the reason.
"""

import json
import sys

from evalgate.config import ROOT, run_dir
from evalgate.gate import decide, load_calibration, load_gates
from evalgate.metrics import compute, load_run

EXPECTED = ROOT / "tests" / "replay" / "expected.json"


def main() -> int:
    expected = json.loads(EXPECTED.read_text())
    changed = 0
    for path in expected:
        _, records, judged = load_run(run_dir(str(ROOT / path)))
        result = decide(compute(records, judged), load_gates(), load_calibration())
        found = {"decision": result["decision"], "drivers": result["drivers"]}
        same = found == expected[path]
        changed += not same
        print(f"{'ok' if same else 'CHANGED'}: {path}: {found['decision']} {found['drivers']}")
        expected[path] = found
    if "--update" in sys.argv:
        EXPECTED.write_text(json.dumps(expected, indent=2) + "\n")
        return 0
    return 1 if changed else 0


if __name__ == "__main__":
    sys.exit(main())
