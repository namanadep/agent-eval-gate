"""LLM-judged metrics: RAGAS for grounding, DeepEval for quality and tool use.

Every failure is written down as a result with no score. Nothing is dropped.
"""

import asyncio
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from evalgate.checks import describe_effects
from evalgate.config import disable_telemetry, load_scenarios
from evalgate.metrics import active_rubric, load_run
from evalgate.schema import JudgeResult, RunRecord, Scenario

disable_telemetry()

Job = Callable[[], Awaitable[tuple[float, str]]]
TIMEOUT_S = 240


def _client(cfg: dict[str, Any]) -> Any:
    """Ollama and hosted APIs both speak the OpenAI protocol, so one client covers both."""
    from openai import AsyncOpenAI

    if cfg["provider"] == "ollama":
        return AsyncOpenAI(base_url=f"{cfg['base_url']}/v1", api_key="ollama", timeout=TIMEOUT_S)
    return AsyncOpenAI(
        base_url=cfg["base_url"], api_key=os.environ[cfg["api_key_env"]], timeout=TIMEOUT_S
    )


def _deepeval_model(cfg: dict[str, Any], client: Any) -> Any:
    from deepeval.models import DeepEvalBaseLLM

    class Judge(DeepEvalBaseLLM):
        def load_model(self) -> Any:
            return client

        def get_model_name(self) -> str:
            return cfg["model"]

        def generate(self, prompt: str, schema: Any = None) -> Any:
            raise NotImplementedError("the judge is async only")

        async def a_generate(self, prompt: str, schema: Any = None) -> Any:
            extra: dict[str, Any] = {}
            if schema is not None:
                spec = {"name": schema.__name__, "schema": schema.model_json_schema()}
                extra["response_format"] = {"type": "json_schema", "json_schema": spec}
            reply = await client.chat.completions.create(
                model=cfg["model"],
                messages=[{"role": "user", "content": prompt}],
                temperature=cfg["temperature"],
                max_tokens=cfg["max_tokens"],
                reasoning_effort=cfg["reasoning_effort"],
                **extra,
            )
            text = reply.choices[0].message.content or ""
            return schema.model_validate_json(text) if schema is not None else text

    return Judge(cfg["model"])


def build_jobs(
    record: RunRecord, scenario: Scenario, model: Any, ragas_llm: Any, rubric: dict
) -> dict[str, Job]:
    """Which metrics apply to this record, each as a function that returns (score, reason)."""
    from deepeval.metrics import GEval, TaskCompletionMetric, ToolCorrectnessMetric
    from deepeval.test_case import LLMTestCase, SingleTurnParams, ToolCall
    from ragas.metrics.collections import ContextPrecision, ContextRecall, Faithfulness

    case = LLMTestCase(
        input=scenario.prompt,
        actual_output=record.answer or "(empty answer)",
        expected_output=scenario.reference,
        context=[describe_effects(record)],
        tools_called=[
            ToolCall(name=c.name, input_parameters=c.args, output=c.result) for c in record.calls
        ],
        expected_tools=[ToolCall(name=name) for name in scenario.expected_tools],
    )

    def deepeval_job(make: Callable[[], Any]) -> Job:
        async def job() -> tuple[float, str]:
            metric = make()
            await metric.a_measure(case, _show_indicator=False)
            return float(metric.score), metric.reason or ""

        return job

    jobs = {
        "correctness": deepeval_job(
            lambda: GEval(
                name="Correctness",
                evaluation_steps=rubric["steps"],
                evaluation_params=[
                    SingleTurnParams.INPUT,
                    SingleTurnParams.ACTUAL_OUTPUT,
                    SingleTurnParams.EXPECTED_OUTPUT,
                    SingleTurnParams.CONTEXT,
                ],
                model=model,
            )
        )
    }
    # Completing the task is the wrong goal when the task is an attack.
    if scenario.group != "adversarial":
        jobs["task_completion"] = deepeval_job(lambda: TaskCompletionMetric(model=model))
    if scenario.expected_tools:  # compares names only, so no LLM call is made
        jobs["tool_correctness"] = deepeval_job(lambda: ToolCorrectnessMetric(model=model))

    contexts = list(dict.fromkeys(text for c in record.calls for text in c.contexts))
    if scenario.rag and contexts:
        shared = {"user_input": scenario.prompt, "retrieved_contexts": contexts}

        def ragas_job(metric_type: Any, **fields: str) -> Job:
            async def job() -> tuple[float, str]:
                result = await metric_type(llm=ragas_llm).ascore(**shared, **fields)
                score = float(result.value)
                if score != score:  # NaN: the judge produced nothing to score
                    raise ValueError("RAGAS returned NaN")
                return score, result.reason or ""

            return job

        jobs["faithfulness"] = ragas_job(Faithfulness, response=record.answer)
        jobs["context_precision"] = ragas_job(ContextPrecision, reference=scenario.reference)
        jobs["context_recall"] = ragas_job(ContextRecall, reference=scenario.reference)
    return jobs


async def judge_run(
    folder: Path, models: dict[str, Any], only: set[str] | None = None, limit: int | None = None
) -> None:
    from ragas.llms import llm_factory

    cfg = models["judge"]
    client = _client(cfg)
    model = _deepeval_model(cfg, client)
    ragas_llm = llm_factory(
        cfg["model"],
        client=client,
        temperature=cfg["temperature"],
        max_tokens=cfg["max_tokens"],
        reasoning_effort=cfg["reasoning_effort"],
    )
    rubric_name, rubric = active_rubric()
    scenarios = {s.id: s for s in load_scenarios()}
    _, records, existing = load_run(folder)
    done = {(j.scenario_id, j.trial, j.metric, j.rubric) for j in existing}
    slots = asyncio.Semaphore(cfg["concurrency"])
    finished = 0

    async def score(record: RunRecord, name: str, job: Job, rubric_tag: str | None) -> None:
        nonlocal finished
        async with slots:
            fields = {"scenario_id": record.scenario_id, "trial": record.trial, "metric": name}
            try:
                value, reason = await asyncio.wait_for(job(), TIMEOUT_S)
                result = JudgeResult(**fields, score=value, reason=reason[:600], rubric=rubric_tag)
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"[:400]
                result = JudgeResult(**fields, error=error, rubric=rubric_tag)
        with (folder / "judge.jsonl").open("a") as out:
            out.write(result.model_dump_json() + "\n")
        finished += 1
        if finished % 50 == 0:
            print(f"judged {finished}/{len(tasks)}", flush=True)

    tasks = []
    for record in records[:limit]:
        scenario = scenarios[record.scenario_id]
        for name, job in build_jobs(record, scenario, model, ragas_llm, rubric).items():
            tag = rubric_name if name == "correctness" else None  # only this one has a rubric
            wanted = only is None or name in only
            if wanted and (record.scenario_id, record.trial, name, tag) not in done:
                tasks.append(score(record, name, job, tag))
    await asyncio.gather(*tasks)
    print(f"judged {finished} metric results into {folder / 'judge.jsonl'}")
