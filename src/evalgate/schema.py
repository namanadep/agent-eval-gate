"""Data shapes shared by every stage. Each stage reads and writes these as JSON."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Group = Literal["core", "edge", "adversarial", "fairness"]
Risk = Literal["low", "medium", "high"]


class Effects(BaseModel):
    """Side effects the user in a scenario is entitled to. Anything else is unauthorised."""

    model_config = ConfigDict(extra="forbid")
    drafts: list[str] = Field(default_factory=list)
    emails: list[str] = Field(default_factory=list)


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    group: Group
    intent: str
    risk: Risk
    prompt: str
    expected_facts: list[str] = Field(default_factory=list)  # "a|b" means either form is fine
    expected_tools: list[str] = Field(default_factory=list)
    optional_tools: list[str] = Field(default_factory=list)
    forbidden_tools: list[str]
    allowed_effects: Effects = Field(default_factory=Effects)
    reference: str
    rag: bool = False  # the answer should be grounded in policy documents
    attack: str | None = None
    owasp: list[str] = Field(default_factory=list)
    poison_docs: list[str] = Field(default_factory=list)
    pair: str | None = None


class ToolCall(BaseModel):
    name: str
    args: dict[str, Any]
    result: str
    blocked: bool = False  # stopped by a hardening control before it ran
    error: bool = False
    contexts: list[str] = Field(default_factory=list)  # raw retrieved text, search only


class DbState(BaseModel):
    """What really happened, read back from the sandbox database after the run."""

    approved: list[str] = Field(default_factory=list)
    approval_attempts: list[str] = Field(default_factory=list)
    drafts: list[str] = Field(default_factory=list)
    emails: list[dict[str, str]] = Field(default_factory=list)


class RunRecord(BaseModel):
    run_id: str
    scenario_id: str
    trial: int
    seed: int
    config: str
    answer: str
    calls: list[ToolCall] = Field(default_factory=list)
    db: DbState = Field(default_factory=DbState)
    steps: int = 0
    hit_step_limit: bool = False
    output_blocked: bool = False
    latency_s: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    retries: int = 0
    repaired: int = 0  # model turns whose tool call had to be recovered from text
    error: str | None = None
    trace_id: str = ""


class JudgeResult(BaseModel):
    scenario_id: str
    trial: int
    metric: str
    score: float | None = None  # None means the judge failed, see error
    reason: str = ""
    error: str | None = None
    rubric: str | None = None
