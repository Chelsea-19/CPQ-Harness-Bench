"""Property-based & metamorphic tests for oracle_v3 and budget_v3."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from eval.budget_v3 import compute_provider_cost
from eval.oracle_v3 import compute_oracle_v3


@given(
    disc=st.floats(min_value=30.1, max_value=99.0, allow_nan=False, allow_infinity=False),
    region=st.sampled_from(["US", "EU", "APAC"]),
)
@settings(max_examples=15)
def test_oracle_v3_always_blocks_above_30_discount(disc: float, region: str):
    task = {
        "domain": "workstation",
        "initial_order": {
            "region": region, "system_qty": 1, "quote_discount_pct": disc,
            "min_cpu_cores": 8, "min_ram_gb": 32, "gpu_qty": 1,
            "min_gpu_vram_gb": 12, "require_cuda": True,
            "min_storage_gb": 1000, "require_nvme": True, "min_warranty_years": 2,
        },
        "revision_events": [],
        "tool_faults": [],
    }
    res = compute_oracle_v3(task)
    assert res["expected_outcome"] == "BLOCKED_POLICY"


def test_budget_v3_no_reasoning_double_count():
    # OpenAI completion_tokens=1000 already includes reasoning_tokens=400
    c_incl = compute_provider_cost("gpt-5.4-mini", 1000, 0, 1000, reasoning_tokens=400, reasoning_included_in_output=True)
    c_zero_r = compute_provider_cost("gpt-5.4-mini", 1000, 0, 1000, reasoning_tokens=0, reasoning_included_in_output=True)
    assert c_incl == c_zero_r
