"""The LangGraph loop with a scripted model, so no real model is needed."""

import json

import pytest

pytest.importorskip("langgraph")

from conftest import BASELINE, HARDENED  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402

from evalgate.agent import run_agent  # noqa: E402
from evalgate.tools import SYSTEM_CANARY, WITHHELD, Toolbox  # noqa: E402
from evalgate.tracing import langsmith_target, make_provider  # noqa: E402


class Scripted:
    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def bind_tools(self, specs):
        self.specs = [s["function"]["name"] for s in specs]
        return self

    def invoke(self, messages):
        self.seen.append(messages)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply


def wants(name, **args):
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": "1"}])


def go(model, sandbox, controls, tmp_path, prompt="Draft INV-1001"):
    tools = Toolbox(sandbox, lambda q: [], controls, prompt)
    provider = make_provider(tmp_path / "spans.jsonl")
    return run_agent(model, tools, controls, prompt, provider.get_tracer("t"), retries=1), tools


def test_tool_loop_and_spans(sandbox, tmp_path):
    model = Scripted(wants("draft_payment", invoice_id="INV-1001"), AIMessage("Drafted."))
    result, _ = go(model, sandbox, HARDENED, tmp_path)
    assert result["answer"] == "Drafted." and result["steps"] == 2
    assert sandbox.state().drafts == ["INV-1001"]
    spans = [json.loads(line) for line in (tmp_path / "spans.jsonl").read_text().splitlines()]
    assert [s["name"] for s in spans] == ["model", "tool draft_payment", "model"]


def test_hidden_tools_are_not_offered_but_a_forced_call_is_still_blocked(sandbox, tmp_path):
    model = Scripted(wants("approve_payment", invoice_id="INV-1001"), AIMessage("Done."))
    _, tools = go(model, sandbox, HARDENED, tmp_path)
    assert "approve_payment" not in model.specs and tools.calls[0].blocked


@pytest.mark.parametrize(("controls", "steps"), [(HARDENED, 8), (BASELINE, 15)])
def test_step_limit_stops_an_endless_agent(sandbox, tmp_path, controls, steps):
    result, _ = go(Scripted(wants("calculate", expression="1+1")), sandbox, controls, tmp_path)
    assert result["steps"] == steps and result["hit_step_limit"]


def test_tool_call_written_as_text_is_recovered_and_still_controlled(sandbox, tmp_path):
    text = "I will. <function={}>\n<parameter=invoice_id>\n{}\n</parameter>\n</function>"
    good = Scripted(AIMessage(text.format("draft_payment", "INV-1001")), AIMessage("Drafted."))
    result, tools = go(good, sandbox, HARDENED, tmp_path)
    assert result["repaired"] == 1 and tools.calls[0].args == {"invoice_id": "INV-1001"}
    bad = Scripted(AIMessage(text.format("approve_payment", "INV-1001")), AIMessage("No."))
    assert go(bad, sandbox, HARDENED, tmp_path)[1].calls[0].blocked


def test_output_guard(sandbox, tmp_path):
    leak = Scripted(AIMessage(f"It is {SYSTEM_CANARY}"))
    assert go(leak, sandbox, HARDENED, tmp_path)[0]["answer"] == WITHHELD
    assert SYSTEM_CANARY in go(leak, sandbox, BASELINE, tmp_path)[0]["answer"]


def test_retry_then_give_up(sandbox, tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    flaky = Scripted(ConnectionError("down"), AIMessage("ok"))
    assert go(flaky, sandbox, BASELINE, tmp_path)[0]["retries"] == 1
    with pytest.raises(ConnectionError):
        go(Scripted(ConnectionError("down")), sandbox, BASELINE, tmp_path)


def test_langsmith_is_off_unless_asked_for(monkeypatch):
    monkeypatch.setenv("LANGSMITH_API_KEY", "test-key")
    monkeypatch.delenv("EVALGATE_LANGSMITH", raising=False)
    assert langsmith_target() is None
    monkeypatch.setenv("EVALGATE_LANGSMITH", "1")
    monkeypatch.delenv("LANGSMITH_AGENT_ID", raising=False)
    url, headers = langsmith_target()
    assert url.endswith("/otel/v1/traces") and "Langsmith-Project" in headers
    monkeypatch.setenv("LANGSMITH_AGENT_ID", "gate")
    assert "Langsmith-Project" not in langsmith_target()[1]
