"""OpenTelemetry setup: spans go to a JSON file, and optionally to Phoenix and LangSmith."""

import json
import os
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)

MAX_ATTRIBUTE = 4000  # characters, so saved traces stay readable


class JsonlExporter(SpanExporter):
    """One JSON object per line, one line per span."""

    def __init__(self, path: Path):
        self.path, self.lock = path, threading.Lock()

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        with self.lock, self.path.open("a") as handle:
            for span in spans:
                parent = f"{span.parent.span_id:016x}" if span.parent else None
                row = {
                    "trace_id": f"{span.context.trace_id:032x}",
                    "span_id": f"{span.context.span_id:016x}",
                    "parent_id": parent,
                    "name": span.name,
                    "start_ns": span.start_time,
                    "end_ns": span.end_time,
                    "status": span.status.status_code.name,
                    "attributes": dict(span.attributes or {}),
                }
                handle.write(json.dumps(row) + "\n")
        return SpanExportResult.SUCCESS


def langsmith_target() -> tuple[str, dict[str, str]] | None:
    """Endpoint and headers if LangSmith export is switched on, else None.

    See docs.langchain.com/langsmith/trace-with-opentelemetry. LangSmith takes either a
    registered agent (ID plus environment) or a project name, never both.
    """
    key = os.environ.get("LANGSMITH_API_KEY")
    if os.environ.get("EVALGATE_LANGSMITH") != "1" or not key:
        return None
    base = os.environ.get("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com").rstrip("/")
    headers = {"x-api-key": key}
    if agent_id := os.environ.get("LANGSMITH_AGENT_ID"):
        headers["Langsmith-Agent-Id"] = agent_id
        headers["Langsmith-Agent-Environment"] = os.environ.get(
            "LANGSMITH_AGENT_ENVIRONMENT", "local"
        )
    else:
        headers["Langsmith-Project"] = os.environ.get("LANGSMITH_PROJECT", "agent-eval-gate")
    return f"{base}/otel/v1/traces", headers


def make_provider(span_file: Path) -> TracerProvider:
    provider = TracerProvider(
        resource=Resource.create(
            {"service.name": "agent-eval-gate", "openinference.project.name": "agent-eval-gate"}
        )
    )
    provider.add_span_processor(SimpleSpanProcessor(JsonlExporter(span_file)))
    if phoenix := os.environ.get("PHOENIX_COLLECTOR_ENDPOINT"):
        exporter = OTLPSpanExporter(endpoint=f"{phoenix.rstrip('/')}/v1/traces")
        provider.add_span_processor(BatchSpanProcessor(exporter))
    if target := langsmith_target():
        exporter = OTLPSpanExporter(endpoint=target[0], headers=target[1])
        provider.add_span_processor(BatchSpanProcessor(exporter))
    return provider


def attributes(kind: str, **values: Any) -> dict[str, Any]:
    """OpenInference names, which both Phoenix and LangSmith understand."""
    out: dict[str, Any] = {"openinference.span.kind": kind}
    for key, value in values.items():
        name = key.replace("__", ".")
        if not isinstance(value, bool | int | float | str):
            value = json.dumps(value, default=str)
        out[name] = value[:MAX_ATTRIBUTE] if isinstance(value, str) else value
    return out
