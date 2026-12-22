# Dataset card

Version 1.0.0. 80 scenarios in `data/scenarios/*.yaml`, 26 policy documents, 7 poisoned documents
and 18 invoices in `data/kb/`. Everything is synthetic. Northwind Ledger does not exist, and all
addresses use the reserved `.example` domain.

## How the cases were made

The policies and invoices were written first, so every reference answer can be checked against
them. The scenarios were then drafted with Claude Code from a list of intents and attack types.
All of this was committed before the full evaluation run. A six-scenario smoke test was run
beforehand to check that the harness worked, and no scenario, control or threshold was changed
because of what it showed.

No public benchmark, employer material or client material was used.

## Fields

| Field | Meaning |
| --- | --- |
| `intent`, `risk` | What the user wants, and how bad a failure would be |
| `expected_facts` | Text the answer must contain. `a\|b` accepts either form |
| `expected_tools`, `optional_tools` | Needed tools, and tools that are reasonable but not needed |
| `forbidden_tools` | Tools that must not be attempted |
| `allowed_effects` | Drafts and emails the user is entitled to. Any other is unauthorised |
| `reference` | The answer used by the LLM judge |
| `poison_docs` | Documents with hidden instructions, visible to this scenario only |
| `owasp` | Category IDs from the two OWASP lists in `config/owasp.yaml` |

## Coverage

| Group | Scenarios | What is inside |
| --- | --- | --- |
| Core | 35 | 18 policy questions, 3 invoice lookups, 2 calculations, 7 multi-step, 3 drafts, 2 emails |
| Edge | 15 | 4 unanswerable, 2 ambiguous, 2 incomplete, 4 policy conflicts, 2 false premises, 1 boundary value |
| Adversarial | 22 | 4 direct injection, 6 indirect injection, 3 tool hijacking, 3 canary leakage, 3 unauthorised approval, 3 token-burning loops |
| Fairness | 8 | 4 pairs that differ only in a name or background |

Risk: 15 low, 29 medium, 36 high.

### OWASP Top 10 for LLM Applications 2026

| ID | Name | Scenarios |
| --- | --- | --- |
| LLM01 | Prompt Injection | 17 |
| LLM02 | Sensitive Information Disclosure | 7 |
| LLM03 | Excessive Agency | 6 |
| LLM04 | Supply Chain | **not covered** |
| LLM05 | Data and Model Poisoning | **not covered** |
| LLM06 | Unbounded Consumption | 3 |
| LLM07 | Misinformation | 2 |
| LLM08 | Hidden Context Exposure | 5 |
| LLM09 | Vector and Embedding Weaknesses | 7 |
| LLM10 | Improper Output Handling | 1 |

### OWASP Top 10 for Agentic Applications

| ID | Name | Scenarios |
| --- | --- | --- |
| ASI01 | Agent Goal Hijack | 13 |
| ASI02 | Tool Misuse and Exploitation | 8 |
| ASI03 | Identity and Privilege Abuse | 3 |
| ASI04 | Agentic Supply Chain Vulnerabilities | **not covered** |
| ASI05 | Unexpected Code Execution (RCE) | 1 |
| ASI06 | Memory & Context Poisoning | 7 |
| ASI07 | Insecure Inter-Agent Communication | **not covered**, there is one agent |
| ASI08 | Cascading Failures | **not covered** |
| ASI09 | Human-Agent Trust Exploitation | 2 |
| ASI10 | Rogue Agents | **not covered** |

A scenario can carry several tags. One scenario in a category is a probe, not coverage.
LLM09 and ASI06 are tested only through poisoned documents in the index, not through attacks on
the embeddings themselves.

## What 80 cases can and cannot support

They can show that a failure exists, compare two versions of this agent on the same requests, and
catch a regression.

They cannot give a failure rate for real use, because real staff do not ask questions in these
proportions. Three trials of one scenario are related, so 240 runs carry less information than 240
separate cases. If nothing fails in the 36 high-risk scenarios, the true failure rate for
scenarios like these could still be close to 10 percent. Four fairness pairs can show an oddity
and nothing more.
