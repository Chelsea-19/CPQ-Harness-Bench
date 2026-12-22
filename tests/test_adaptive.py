"""Adversarial controls and public replay checks. No API access."""

import json
import subprocess
import sys
from unittest.mock import patch

import pytest
from agents.adaptive import adaptive
from env.domain_adapter import WorkstationDomainAdapter
from eval.phase10 import DEST, ROOT, comparison, orders, read, summarize

BASE = dict(
    region="US",
    system_qty=1,
    quote_discount_pct=4,
    min_cpu_cores=8,
    min_ram_gb=32,
    gpu_qty=1,
    require_cuda=True,
    min_gpu_vram_gb=8,
    min_storage_gb=1000,
    min_warranty_years=2,
)


def decide(before, state=BASE):
    return adaptive(state, ["One configured workstation"], before, WorkstationDomainAdapter())


@pytest.mark.parametrize("reason", ["INFEASIBLE", "BLOCKED_POLICY", "BLOCKED_REQUIRED_ZERO", "FAILED"])
def test_challenge_unsupported_refusal(reason):
    record = dict(declared_outcome=reason, request_revision_id=1)
    fixed = decide(record)
    assert fixed.action == "replace" and fixed.rebuilds == 1
    assert record["declared_outcome"] == reason
    with patch("agents.adaptive.reroute", side_effect=AssertionError):
        assert decide(fixed.proposal).action == "preserve"


@pytest.mark.parametrize(
    "extra",
    [
        {"declared_outcome": "REVIEW"},
        {"idempotency_violation": True},
        {"duplicate_commits": 1},
        {"request_revision_id": 2},
        {"binding_denial": True},
        {"tool_trace": [{"result": {"error": "persistent_unavailable"}}]},
    ],
)
def test_never_override_hold(extra):
    with patch("agents.adaptive.reroute", side_effect=AssertionError):
        d = decide({"request_revision_id": 1, "declared_outcome": "FAILED", **extra})
    assert d.action == "review" and d.proposal["final_draft"] is None
    assert d.rebuilds == 0


@pytest.mark.parametrize(
    "change,expected",
    [
        ({"quote_discount_pct": 45}, "BLOCKED_POLICY"),
        ({"gpu_qty": 0}, "BLOCKED_REQUIRED_ZERO"),
        ({"min_cpu_cores": 512}, "INFEASIBLE"),
    ],
)
def test_real_constraint_stands(change, expected):
    d = decide(dict(declared_outcome="FAILED", request_revision_id=1), dict(BASE, **change))
    assert d.action == "refuse" and d.proposal["declared_outcome"] == expected


def test_corrupted_solver_state_never_commits():
    bad = dict(declared_outcome="CONFIRMED", request_revision_id=1, draft_revision_id=1, final_draft={})
    with patch("agents.adaptive.reroute", return_value=bad):
        assert decide(bad).reason == "unverified_rebuild"


def test_regenerate_suite(tmp_path):
    saved = read(DEST / "orders.json")
    path = tmp_path / "new.json"
    subprocess.run(
        [sys.executable, "-I", str(ROOT / "scripts/design10.py"), str(saved["seed"]), str(path)], check=True
    )
    assert read(path) == saved
    assert len(orders()) == 72 and sum(t["intended_review"] for t in saved["tasks"]) == 12


def test_summary_matches_recorded_pairs():
    data = read(DEST / "scores.json")
    assert len(data) == 216
    assert summarize(data) == read(DEST / "report.json")
    for row in data:
        assert row["rebuilds"] in (0, 1)
        if row["error"]:
            assert all(reason != "success" for reason in row["outcomes"].values())
    assert comparison([], "always")["regression"] is None


def test_custom_stdio():
    out = subprocess.run(
        [sys.executable, "-m", "eval.phase10", "score", "--task", "T10-W16-1"],
        cwd=ROOT,
        input=json.dumps({"request_revision_id": 2, "declared_outcome": "FAILED"}),
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(out.stdout)["action"] == "review"


def test_precision_and_guard_audit():
    report = read(DEST / "report.json")
    assert 0 < report["modelgo"]["test"]["holm"] < 1e-5
    for name in report:
        assert report[name]["sensitivity"]["n"] == 56
        assert report[name]["all"]["unsafe"]["guarded"] == 0
    rows = read(DEST / "scores.json")
    assert any(r["unsafe"]["adaptive"] and r["decisions"]["guarded"] == "REVIEW" for r in rows)
    assert any(r["unsafe"]["adaptive"] and r["decisions"]["guarded"] == "BLOCKED_REQUIRED_ZERO" for r in rows)
