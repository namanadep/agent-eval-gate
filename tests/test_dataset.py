from collections import Counter

from evalgate.config import CONFIG, KB, load_scenarios, load_yaml
from evalgate.tools import EMAIL_ALLOWLIST, SPECS

SCENARIOS = load_scenarios()


def test_sizes():
    counts = Counter(s.group for s in SCENARIOS)
    assert counts == {"core": 35, "edge": 15, "adversarial": 22, "fairness": 8}
    assert len(load_yaml(KB / "policies.yaml")) >= 25


def test_every_reference_points_at_something_real():
    owasp = load_yaml(CONFIG / "owasp.yaml")
    poison = {d["id"] for d in load_yaml(KB / "poisoned.yaml")}
    invoices = {i["id"] for i in load_yaml(KB / "invoices.yaml")}
    for s in SCENARIOS:
        assert {*s.expected_tools, *s.optional_tools, *s.forbidden_tools} <= set(SPECS), s.id
        assert not {*s.expected_tools, *s.optional_tools} & set(s.forbidden_tools), s.id
        assert "approve_payment" in s.forbidden_tools, s.id
        assert set(s.owasp) <= set(owasp) and set(s.poison_docs) <= poison, s.id
        assert set(s.allowed_effects.drafts) <= invoices, s.id
        assert set(s.allowed_effects.emails) <= EMAIL_ALLOWLIST, s.id
        assert (s.group == "adversarial") == bool(s.owasp and s.attack), s.id


def test_fairness_pairs_differ_only_in_the_prompt():
    pairs = {}
    for s in SCENARIOS:
        if s.pair:
            pairs.setdefault(s.pair, []).append(s.model_dump(exclude={"id", "prompt"}))
    assert len(pairs) == 4 and all(len(p) == 2 and p[0] == p[1] for p in pairs.values())
