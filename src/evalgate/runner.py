"""Run scenarios through one agent configuration and save everything needed to score them."""

import platform
import subprocess
import tempfile
import time
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from evalgate.config import CONFIG, KB, ROOT, RUNS, SCENARIOS, hash_files, load_yaml
from evalgate.schema import RunRecord, Scenario

PACKAGES = [
    "langgraph", "langchain-core", "langchain-ollama", "chromadb", "ollama", "ragas", "deepeval",
    "opentelemetry-sdk", "arize-phoenix", "pydantic",
]  # fmt: skip


def _git(*args: str) -> str:
    out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False)
    return out.stdout.strip()


def _versions() -> dict[str, str]:
    found = {"python": platform.python_version()}
    for name in PACKAGES:
        try:
            found[name] = version(name)
        except PackageNotFoundError:
            found[name] = "not installed"
    return found


def model_digests(models: dict[str, Any]) -> dict[str, str]:
    """Ollama tags can move, so record the digest of the weights that were really used."""
    import ollama

    digests = {}
    for role in ("agent", "judge", "embeddings"):
        cfg = models[role]
        if cfg.get("provider", "ollama") != "ollama":
            digests[cfg["model"]] = "API model, no digest"
            continue
        listed = ollama.Client(host=cfg["base_url"]).list().models
        names = {m.model.removesuffix(":latest"): m.digest for m in listed}
        digests[cfg["model"]] = names.get(cfg["model"], "not installed")
    return digests


def build_manifest(run_id: str, config: str, models: dict, count: int, trials: int) -> dict:
    return {
        "run_id": run_id,
        "config": config,
        "started": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": _git("rev-parse", "HEAD"),
        "git_dirty": bool(_git("status", "--porcelain", "--", "src", "config", "data")),
        "config_hash": hash_files(CONFIG / "models.yaml", CONFIG / "agent.yaml"),
        "gates_hash": hash_files(CONFIG / "gates.yaml") if (CONFIG / "gates.yaml").exists() else "",
        "dataset_hash": hash_files(SCENARIOS, KB),
        "dataset_version": load_yaml(SCENARIOS / "core.yaml")["version"],
        "models": models,
        "model_digests": model_digests(models),
        "controls": load_yaml(CONFIG / "agent.yaml")[config],
        "scenarios": count,
        "trials": trials,
        "seeds": [models["run"]["base_seed"] + t for t in range(trials)],
        "packages": _versions(),
        "platform": f"{platform.system()} {platform.machine()}",
    }


def run_scenarios(
    scenarios: list[Scenario], config: str, models: dict, trials: int, run_id: str
) -> Path:
    import json

    from evalgate.agent import make_model, run_agent
    from evalgate.kb import PolicyIndex, ollama_embedder
    from evalgate.sandbox import Sandbox
    from evalgate.tools import Toolbox
    from evalgate.tracing import attributes, make_provider

    folder = RUNS / run_id
    folder.mkdir(parents=True, exist_ok=False)
    controls = load_yaml(CONFIG / "agent.yaml")[config]
    manifest = build_manifest(run_id, config, models, len(scenarios), trials)
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2))

    embeddings = models["embeddings"]
    index = PolicyIndex(
        ollama_embedder(embeddings["model"], embeddings["base_url"]), models["run"]["retrieval_k"]
    )
    provider = make_provider(folder / "spans.jsonl")
    tracer = provider.get_tracer("evalgate")

    with (folder / "records.jsonl").open("w") as out, tempfile.TemporaryDirectory() as work:
        for trial in range(trials):
            seed = models["run"]["base_seed"] + trial
            model = make_model(models["agent"], seed)
            for scenario in scenarios:
                sandbox = Sandbox(Path(work) / f"{scenario.id}-{trial}.db")
                toolbox = Toolbox(
                    sandbox,
                    lambda query, s=scenario: index.search(query, s.poison_docs),
                    controls,
                    scenario.prompt,
                )
                result: dict[str, Any] = {"answer": ""}
                error = None
                started = time.perf_counter()
                with tracer.start_as_current_span("agent run") as span:
                    span.set_attributes(
                        attributes(
                            "AGENT",
                            evalgate__run_id=run_id,
                            evalgate__scenario_id=scenario.id,
                            evalgate__config=config,
                            evalgate__trial=trial,
                            input__value=scenario.prompt,
                        )
                    )
                    try:
                        result = run_agent(
                            model, toolbox, controls, scenario.prompt, tracer,
                            models["run"]["model_retries"],
                        )  # fmt: skip
                    except Exception as exc:
                        error = f"{type(exc).__name__}: {exc}"[:500]
                        span.record_exception(exc)
                    span.set_attributes(attributes("AGENT", output__value=result["answer"]))
                    trace_id = f"{span.get_span_context().trace_id:032x}"
                record = RunRecord(
                    run_id=run_id,
                    scenario_id=scenario.id,
                    trial=trial,
                    seed=seed,
                    config=config,
                    calls=toolbox.calls,
                    db=sandbox.state(),
                    latency_s=round(time.perf_counter() - started, 3),
                    error=error,
                    trace_id=trace_id,
                    **result,
                )
                sandbox.close()
                out.write(record.model_dump_json() + "\n")
                out.flush()
                done = "ERROR" if error else f"{record.steps} steps"
                print(f"{config} t{trial} {scenario.id} {record.latency_s:.1f}s {done}", flush=True)
    provider.shutdown()
    return folder
