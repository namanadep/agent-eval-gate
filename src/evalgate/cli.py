"""Command line entry point."""

import asyncio
import json
from datetime import datetime
from typing import Annotated

import typer

from evalgate import calibrate as cal
from evalgate import gate as gates
from evalgate import metrics as m
from evalgate.config import CONFIG, disable_telemetry, load_scenarios, load_yaml, run_dir

app = typer.Typer(add_completion=False, no_args_is_help=True, pretty_exceptions_enable=False)


def _models() -> dict:
    return load_yaml(CONFIG / "models.yaml")


def _measure(run: str) -> dict:
    _, records, judged = m.load_run(run_dir(run))
    return m.compute(records, judged)


@app.command()
def run(
    config: Annotated[str, typer.Option(help="baseline or hardened")],
    trials: Annotated[int | None, typer.Option(help="Trials per scenario")] = None,
    only: Annotated[str | None, typer.Option(help="Comma-separated scenario IDs")] = None,
    run_id: Annotated[str | None, typer.Option(help="Defaults to config and time")] = None,
) -> None:
    """Run the agent over the scenarios and save records and traces."""
    disable_telemetry()
    from evalgate.runner import run_scenarios

    models = _models()
    scenarios = load_scenarios()
    if only:
        wanted = set(only.split(","))
        scenarios = [s for s in scenarios if s.id in wanted]
        if missing := wanted - {s.id for s in scenarios}:
            raise typer.BadParameter(f"unknown scenarios: {sorted(missing)}")
    run_id = run_id or f"{config}-{datetime.now():%Y%m%d-%H%M%S}"
    folder = run_scenarios(scenarios, config, models, trials or models["run"]["trials"], run_id)
    typer.echo(f"saved {folder}")


@app.command()
def judge(
    run_id: str,
    only: Annotated[str | None, typer.Option(help="Comma-separated metric names")] = None,
    limit: Annotated[int | None, typer.Option(help="Judge the first N records only")] = None,
) -> None:
    """Score a saved run with the judge model. Safe to stop and restart."""
    from evalgate.judge import judge_run

    names = set(only.split(",")) if only else None
    asyncio.run(judge_run(run_dir(run_id), _models(), names, limit))


@app.command()
def calibrate(
    action: Annotated[str, typer.Argument(help="export, label or score")],
    runs: Annotated[list[str] | None, typer.Argument(help="Run IDs, for export")] = None,
) -> None:
    """Compare the judge with labels."""
    if action == "export":
        typer.echo(f"wrote {cal.export(runs or [])} items to {cal.TO_LABEL}")
    elif action == "label":
        cal.label_interactively()
    elif action == "score":
        result = cal.score()
        typer.echo(f"label source: {result['label_source']}")
        for rubric, splits in result["rubrics"].items():
            for split, s in splits.items():
                kappa = "undefined" if s["kappa"] is None else f"{s['kappa']:.2f}"
                typer.echo(
                    f"{rubric} {split}: agreement {s['agreement']:.0%}, kappa {kappa}, n={s['n']}"
                )
    else:
        raise typer.BadParameter("use export, label or score")


@app.command()
def gate(run_id: str) -> None:
    """Decide GO, CONDITIONAL GO or NO GO. Exits with 1 on NO GO."""
    result = gates.decide(_measure(run_id), gates.load_gates(), gates.load_calibration())
    (run_dir(run_id) / "gate.json").write_text(json.dumps(result, indent=2))
    for r in result["rules"]:
        mark = "pass" if r["passed"] else "FAIL"
        value = "missing" if r["value"] is None else f"{r['value']:.3f}"
        limit = f"<= {r['max']}" if "max" in r else f">= {r['min']}"
        typer.echo(
            f"{mark:4} {r['id']:32} {value:>8} {limit:>8}{' advisory' if r['advisory'] else ''}"
        )
    typer.echo(f"\n{result['decision']}  drivers: {', '.join(result['drivers']) or 'none'}")
    raise typer.Exit(1 if result["decision"] == gates.NO_GO else 0)


@app.command()
def report(
    run_id: str,
    against: Annotated[str | None, typer.Option(help="Second run to compare with")] = None,
) -> None:
    """Write report.md and report.html into the run folder."""
    from evalgate.report import build, to_html

    folder, measured, calibration = run_dir(run_id), _measure(run_id), gates.load_calibration()
    decision = gates.decide(measured, gates.load_gates(), calibration)
    other = None
    if against:
        other = (m.load_run(run_dir(against))[0]["config"], _measure(against))
    text = build(folder, measured, decision, calibration, other)
    (folder / "metrics.json").write_text(json.dumps(measured, indent=1))
    (folder / "gate.json").write_text(json.dumps(decision, indent=2))
    (folder / "report.md").write_text(text)
    (folder / "report.html").write_text(to_html(text, f"Release evaluation {folder.name}"))
    typer.echo(f"{decision['decision']}: wrote {folder / 'report.md'} and report.html")


@app.command()
def compare(run_a: str, run_b: str) -> None:
    """Show movement from run A to run B. Exits with 1 if B is worse on any gated metric."""
    rows = gates.compare(_measure(run_a), _measure(run_b), gates.load_gates())
    for r in rows:
        before, after = (
            ("missing" if v is None else f"{v:.3f}") for v in (r["before"], r["after"])
        )
        typer.echo(
            f"{r['id']:32} {before:>8} -> {after:>8} {'REGRESSED' if r['regressed'] else ''}"
        )
    raise typer.Exit(1 if any(r["regressed"] for r in rows) else 0)


if __name__ == "__main__":
    app()
