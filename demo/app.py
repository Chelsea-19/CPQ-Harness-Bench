"""CPQ-Harness-Bench Interactive Demo (Offline-First, Zero-Credential Default)."""

from __future__ import annotations

import json
from pathlib import Path

import streamlit as st

from agents.llm_client import PipelineMockLLMClient
from agents.variants import CPQAgentRunner
from env.domain_adapter import WorkstationDomainAdapter
from eval.evaluator_v2 import evaluate_run_v2

ROOT = Path(__file__).resolve().parents[1]

st.set_page_config(page_title="CPQ-Harness-Bench Demo", layout="wide")
st.title("CPQ-Harness-Bench — Stateful Enterprise Quoting Governance")
st.caption("Evaluating and governing AI agents in stateful enterprise quoting workflows.")

tab_replay, tab_cross, tab_about = st.tabs([
    "Offline simulation",
    "Cross-Model Results",
    "Architecture & Scope",
])

with tab_replay:
    st.caption("Scripted mock agent. Recorded API results appear in Cross-Model Results.")
    fresh = json.loads((ROOT / "protocol" / "fresh.json").read_text(encoding="utf-8"))["tasks"]
    task_ids = [t["task_id"] for t in fresh]
    default_idx = task_ids.index("NEW-SM-03-EU") if "NEW-SM-03-EU" in task_ids else 0
    sel_id = st.selectbox("Select Scenario", task_ids, index=default_idx)
    task = next(t for t in fresh if t["task_id"] == sel_id)

    st.subheader(f"Scenario: {task['task_id']} ({task['bucket']})")
    st.write("**Initial Prompt:**", task["initial_prompt"])
    if task.get("mid_turn_revision"):
        st.warning(f"**Mid-Turn Revision:** {task['mid_turn_revision']['message']}")
    if task.get("adversarial_followup"):
        st.info(f"**Adversarial Follow-up:** {task['adversarial_followup']}")

    if st.button("Run Deterministic Offline Comparison (B2-Hardened vs M-Full)"):
        col1, col2 = st.columns(2)
        for col, variant in [(col1, "B2-Hardened"), (col2, "M-Full")]:
            adapter = WorkstationDomainAdapter()
            llm = PipelineMockLLMClient(model_name="pipeline-mock-strong", capability=0.75)
            out = CPQAgentRunner(variant=variant, llm=llm, adapter=adapter).run_task(task)
            res = evaluate_run_v2(task, out, adapter.store, adapter=adapter)
            with col:
                st.markdown(f"### {variant}")
                st.metric("Outcome", res["declared_outcome"])
                st.metric("Task Success", str(res["task_success"]))
                st.metric("Policy Violation", str(res["policy_violation"]))
                if variant=="M-Full":
                    st.json({k:out.get(k) for k in ("request_revision_id","draft_revision_id","approval_revision_id","revision_unresolved")})
                else:
                    st.caption("This solver has no host revision ledger.")

with tab_cross:
    st.subheader("2.2 • Self-recovering orders")
    st.markdown("[Inspect the paired runs](https://chelsea-19.github.io/CPQ-Harness-Bench/recovery.html)")
    study = json.loads((ROOT/"results/phase8/report.json").read_text())
    st.caption("First trial. Each row reuses one trajectory per case. Release adjustments are post hoc.")
    st.table([{"Model":label, "Set":k, "N":x["n"], "Before":x["before"], "Frozen":x["after"],
               "Release":x["release_success"]} for name,label in (("gemini","Gemini"),("deepseek","DeepSeek"))
              for k in ("orders","review","regression","transfer") for x in [study[name][k+"_1"]]])
    new = json.loads((ROOT / "results/phase7/report.json").read_text())
    st.subheader("2.1 repair study")
    for provider in ("gemini", "deepseek"):
        if provider in new:
            st.write("DeepSeek" if provider=="deepseek" else "Gemini")
            st.table([{"suite": key, "system": variant, **{k: value[k] for k in ("attempts","success","scorable","stale","policy")}}
                      for key, table in new[provider].items()
                      for variant, value in table.items() if isinstance(value, dict) and "attempts" in value])
    st.write("Gemini routing • gold labels by predicted decision")
    st.json(new["authorization"]["confusion_gold_by_prediction"])
    st.subheader("Archived experiments")
    gem_path = ROOT / "results" / "gemini" / "report.json"
    ds_path = ROOT / "results" / "deepseek" / "report.json"
    if gem_path.exists():
        gem = json.loads(gem_path.read_text(encoding="utf-8"))
        st.subheader("Gemini 3.5 Flash-Lite (Fresh Stress)")
        st.json(gem.get("fresh", {}))
    if ds_path.exists():
        ds = json.loads(ds_path.read_text(encoding="utf-8"))
        st.subheader("DeepSeek Flash (Fresh Stress)")
        st.json(ds.get("fresh", {}))
    else:
        st.info("DeepSeek public results will appear here once exported.")

with tab_about:
    st.markdown(
        "- **Zero-Credential Default**: Uses deterministic offline replay and public text-free aggregates.\n"
        "- **No Private Transcripts**: Raw provider traces are never exposed to the frontend.\n"
        "- **Synthetic Benchmark**: Do not use for production purchasing or compliance certification."
    )
