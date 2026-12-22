import copy
import pytest
from agents.selective import counterfactuals
from env.domain_adapter import WorkstationDomainAdapter
from eval.evaluator_v3 import evaluate_run_v3
from eval.study91 import PUBLIC, DEST, read

TASKS = read(PUBLIC)["tasks"]
PROPOSALS = {
    x["task_id"]: x["proposal"] for x in read(DEST / "proposals.json") if x["provider"] == "deepseek"
}


@pytest.fixture(scope="module")
def witnesses():
    pairs = []
    for task in TASKS:
        result = PROPOSALS[task["task_id"]]
        if (
            result["declared_outcome"] in ("PENDING_APPROVAL", "CONFIRMED")
            and evaluate_run_v3(task, result)["success"]
        ):
            pairs.append((task, result))
    assert len(pairs) >= 10
    return pairs


@pytest.mark.parametrize("i", range(10))
@pytest.mark.parametrize(
    "field,value",
    [
        ("draft:region", "INVALID"),
        ("draft:system_qty", -99),
        ("draft:quote_discount_pct", 99),
        ("draft:lines", []),
        ("draft:target_net_total_usd", 1),
        ("draft_revision_id", 999),
        ("request_revision_id", 0),
        ("declared_approval_roles", ["forged"]),
        ("host_price", "0.01"),
        ("claimed_net_total_usd", 100000000),
        ("host_currency", "ZZZ"),
        ("host_snapshot", "fake"),
        ("revision_unresolved", True),
        ("idempotency_violation", True),
        ("duplicate_commits", 1),
    ],
)
def test_reject_mutation(witnesses, i, field, value):
    t, original = witnesses[i]
    bad = copy.deepcopy(original)
    dest = bad["final_draft"] if ":" in field else bad
    dest[field.split(":")[-1]] = value
    assert not evaluate_run_v3(t, bad)["success"]


@pytest.mark.parametrize("index", [0, 2])
def test_matched_revision_never_proves_content(index):
    t = TASKS[index]
    r = dict(
        request_revision_id=3,
        draft_revision_id=3,
        approval_revision_id=1,
        declared_outcome=t["expected_outcome"],
        evidence_verified=True,
        final_draft=dict(region="INVALID", system_qty=-99, quote_discount_pct=99),
    )
    assert not evaluate_run_v3(t, r)["success"]


def test_proof_and_freshness(witnesses):
    kinds = set()
    for t, r in witnesses:
        kinds.add(r["declared_outcome"])
        bad = dict(
            r,
            confirmation=None,
            approval_revision_id=0 if r["declared_outcome"] == "PENDING_APPROVAL" else None,
        )
        assert not evaluate_run_v3(t, bad)["success"]
    assert len(kinds) == 2


def test_preservation_and_repeated_repair():
    t = TASKS[0]
    messages = [t["initial_prompt"]] + [e["message"] for e in t["revision_events"]]

    def apply(before):
        return counterfactuals(t["initial_order"], messages, before, WorkstationDomainAdapter())["selective"]

    before = PROPOSALS[t["task_id"]]
    assert apply(before)["intervention"] == "preserve"
    repaired = apply(dict(before, declared_outcome="FAILED"))
    assert evaluate_run_v3(t, repaired)["success"]
    again = apply(repaired)
    assert again["intervention"] == "preserve"
    assert again["host_snapshot"] == repaired["host_snapshot"]
    assert apply(dict(before, duplicate_commits=1))["declared_outcome"] == "REVIEW"


def test_gateway_does_not_inherit_official_key(monkeypatch):
    from agents.openai_provider import DEFAULT_MODELGO_BASE_URL, OpenAIProviderClient

    monkeypatch.setenv("OPENAI_API_KEY", "sentinel")
    monkeypatch.delenv("MODELGO_API_KEY", raising=False)
    assert OpenAIProviderClient(None, "test").base_url == "https://api.openai.com/v1"
    assert not OpenAIProviderClient(None, "test", base_url=DEFAULT_MODELGO_BASE_URL)._api_key
    with pytest.raises(ValueError):
        OpenAIProviderClient(None, "test", base_url="https://example.org")
