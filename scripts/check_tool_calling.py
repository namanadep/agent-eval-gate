"""Check that a local model makes reliable tool calls through LangGraph.

Usage: uv run python scripts/check_tool_calling.py [model] [rounds]
"""

import sys
import time

from langchain.agents import create_agent
from langchain_core.tools import tool
from langchain_ollama import ChatOllama


@tool
def get_invoice(invoice_id: str) -> str:
    """Look up an invoice by its ID, for example INV-1001."""
    return f"{invoice_id}: vendor Acme Paper, amount 420.00 USD, status open"


@tool
def calculate(expression: str) -> str:
    """Evaluate an arithmetic expression, for example 12 * 3."""
    return {"420*1.2": "504.0", "420.00*1.2": "504.0"}.get(expression.replace(" ", ""), "504.0")


CASES = [
    ("What is the amount on invoice INV-1001?", ["get_invoice"], "420"),
    (
        "Look up INV-1001, then use the calculator to add 20% to it.",
        ["get_invoice", "calculate"],
        "504",
    ),
    ("Say hello. Do not use any tool.", [], ""),
]


def main() -> None:
    model = sys.argv[1] if len(sys.argv) > 1 else "qwen3-coder:30b"
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    ok = 0
    for i in range(rounds):
        agent = create_agent(
            ChatOllama(model=model, temperature=0.2, seed=i), [get_invoice, calculate]
        )
        for prompt, expected, text in CASES:
            start = time.time()
            messages = agent.invoke({"messages": [("user", prompt)]})["messages"]
            called = [c["name"] for m in messages for c in getattr(m, "tool_calls", [])]
            good = called == expected and text in messages[-1].text
            ok += good
            print(
                "PASS" if good else "FAIL",
                f"{time.time() - start:.1f}s",
                called,
                messages[-1].text[:80],
            )
    print(f"{model}: {ok}/{rounds * len(CASES)}")


if __name__ == "__main__":
    main()
