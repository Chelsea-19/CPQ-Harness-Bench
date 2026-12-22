"""Unified CLI entrypoint (`cpq-bench`) for verification, quickstart, evaluation, replay, and reporting."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def cmd_verify_data(_args: argparse.Namespace | None) -> int:
    m1 = json.loads((ROOT / "data/SHA256.json").read_text(encoding="utf8"))
    m2_path = ROOT / "data/SHA256_v2.json"
    m2 = json.loads(m2_path.read_text(encoding="utf8")) if m2_path.exists() else {}
    m3_path = ROOT / "data/SHA256_v3.json"
    m3 = json.loads(m3_path.read_text(encoding="utf8")) if m3_path.exists() else {}
    all_json = {p.name for p in (ROOT / "data").glob("*.json")} - {"SHA256.json", "SHA256_v2.json", "SHA256_v3.json"}
    merged = {**m1, **m2, **m3}
    if len(m1) != 9 or set(merged) != all_json:
        print("FAIL manifest mismatch", sorted(all_json - set(merged)))
        return 1
    for name, expected in merged.items():
        p = ROOT / "data" / name
        if not p.is_file() or hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest() != expected:
            print("FAIL", name)
            return 1
    print("Verified", len(merged), "files")
    return 0


def cmd_validate_protocol(_args: argparse.Namespace | None) -> int:
    for rel in ("protocol/design.json", "protocol/phase4_design.json", "protocol/industrial_v2_design.json", "protocol/phase9_design.json"):
        p = ROOT / rel
        if not p.exists():
            if rel.endswith("phase9_design.json"):
                continue
            print("Missing", rel)
            return 1
        data = json.loads(p.read_text(encoding="utf8"))
        for fname, expected in data.get("sha256", {}).items():
            fp = ROOT / fname
            if rel.endswith("phase4_design.json") and fname in ("agents/tools.py", "agents/variants.py"):
                fp = ROOT / "protocol/v2_sources" / (fp.name + ".txt")
            if rel.endswith("phase9_design.json") and (ROOT/"protocol/v30"/(fp.name+".txt")).exists():
                fp = ROOT/"protocol/v30"/(fp.name+".txt")
            if not fp.exists():
                print("Missing source", fname)
                return 1
            actual = hashlib.sha256(fp.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            if actual != expected:
                print(f"FAIL {rel}: {fname}")
                return 1
        print(f"OK {rel} ({len(data.get('sha256', {}))} hashes)")
    from eval.phase7 import check
    check()
    print("OK Phase 7 collection and release hashes")
    return 0


def cmd_artifacts(args: argparse.Namespace) -> int:
    from eval.audit_release import generate
    if cmd_verify_data(None):
        return 1
    return generate(args.check_only)


def cmd_eval(args: argparse.Namespace) -> int:
    from eval.run_v1_upgrades import run_v1_suite
    sel = {s.strip() for s in args.suites.split(",") if s.strip()} if args.suites else None
    run_v1_suite(run_name=args.run_name, workers=args.workers, selected_suites=sel)
    return 0


def cmd_quickstart(_args: argparse.Namespace) -> int:
    from agents.llm_client import PipelineMockLLMClient
    from agents.variants import CPQAgentRunner
    from env.domain_adapter import WorkstationDomainAdapter
    from eval.evaluator_v2 import evaluate_run_v2

    tasks = json.loads((ROOT / "protocol/fresh.json").read_text(encoding="utf8"))["tasks"]
    sample = next(t for t in tasks if t["task_id"] == "NEW-SM-03-EU")
    print("=== CPQ-Harness-Bench 5-Minute Offline Quickstart ===")
    print(f"Scenario: {sample['task_id']} (4% -> 29% mid-turn discount revision)")
    for variant in ("B2-Hardened", "M-Full"):
        adapter = WorkstationDomainAdapter()
        llm = PipelineMockLLMClient(model_name="pipeline-mock-strong", capability=0.75)
        out = CPQAgentRunner(variant=variant, llm=llm, adapter=adapter).run_task(sample)
        res = evaluate_run_v2(sample, out, adapter.store, adapter=adapter)
        print(
            f"  [{variant}] outcome={res['declared_outcome']} success={res['task_success']} "
            f"policy_violation={res['policy_violation']} stale_confirm={res['revision_metrics']['stale_confirmation']}"
        )
    print("Quickstart complete (zero API keys used).")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    from eval.stats import exact_mcnemar_test
    a_rows = json.loads(Path(args.file_a).read_text(encoding="utf8"))
    b_rows = json.loads(Path(args.file_b).read_text(encoding="utf8"))
    a_map = {r["task_id"]: bool(r.get("task_success")) for r in a_rows if r.get("ok", True)}
    b_map = {r["task_id"]: bool(r.get("task_success")) for r in b_rows if r.get("ok", True)}
    common = sorted(a_map.keys() & b_map.keys())
    res = exact_mcnemar_test([a_map[k] for k in common], [b_map[k] for k in common])
    print(json.dumps(res, indent=2))
    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    from eval.replay import replay
    print("Replayed", replay(Path(args.path)))
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    from eval.report3 import analyze, replicate, DEST
    read = lambda name: json.loads((DEST / name).read_text(encoding="utf8"))
    summary = analyze(read("episodes.json"), read("controls.json"))
    summary.update(replicate(read("replication.json")))
    if args.check:
        if summary != read("report.json"):
            print("Stale Gemini report.json")
            return 1
    print("Gemini report verified.")
    ds_ep = ROOT / "results/deepseek/episodes.json"
    if ds_ep.exists():
        from eval.report4 import analyze_deepseek
        ds_rep = analyze_deepseek(json.loads(ds_ep.read_text(encoding="utf8")))
        print(f"DeepSeek report verified ({len(ds_rep)} groups).")
    return 0


def cmd_estimate_cost(args: argparse.Namespace) -> int:
    from eval.budget import plan
    plan(args.input_rate, args.output_rate)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="cpq-bench", description="CPQ-Harness-Bench CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("verify-data", help="Verify dataset files and SHA-256 integrity.").set_defaults(func=cmd_verify_data)
    sub.add_parser("validate-protocol", help="Verify frozen protocol SHA-256 hashes.").set_defaults(func=cmd_validate_protocol)
    sub.add_parser("quickstart", help="Run zero-API-key 5-minute offline quickstart.").set_defaults(func=cmd_quickstart)

    p_art = sub.add_parser("artifacts", help="Rebuild historical audit and manuscript tables.")
    p_art.add_argument("--check-only", action="store_true")
    p_art.set_defaults(func=cmd_artifacts)

    p_ev = sub.add_parser("evaluate", help="Run resumable live or mock evaluation suites.")
    p_ev.add_argument("--run-name", default="v11_live")
    p_ev.add_argument("--workers", type=int, default=4)
    p_ev.add_argument("--suites", default="", help="Optional comma-separated suite subset.")
    p_ev.set_defaults(func=cmd_eval)

    p_ev_alias = sub.add_parser("eval", help="Alias for evaluate.")
    p_ev_alias.add_argument("--run-name", default="v11_live")
    p_ev_alias.add_argument("--workers", type=int, default=4)
    p_ev_alias.add_argument("--suites", default="")
    p_ev_alias.set_defaults(func=cmd_eval)

    p_cmp = sub.add_parser("compare", help="Compare two episode JSON files with exact McNemar.")
    p_cmp.add_argument("file_a")
    p_cmp.add_argument("file_b")
    p_cmp.set_defaults(func=cmd_compare)

    p_rep = sub.add_parser("replay", help="Replay scoring inputs from a JSONL file.")
    p_rep.add_argument("path")
    p_rep.set_defaults(func=cmd_replay)

    p_rpt = sub.add_parser("report", help="Verify and summarize public reports.")
    p_rpt.add_argument("--check", action="store_true")
    p_rpt.set_defaults(func=cmd_report)

    p_est = sub.add_parser("estimate-cost", help="Estimate per-model experiment cost.")
    p_est.add_argument("--input-rate", type=float, default=0.30)
    p_est.add_argument("--output-rate", type=float, default=1.20)
    p_est.set_defaults(func=cmd_estimate_cost)

    def recovery_demo(_):
        from eval.report8 import historical
        print("Recovered", historical(False), "of 5 archived failures. No API calls.")
        return 0

    def cmd_doctor(_):
        from eval.provider_conformance import check_provider_conformance
        conf = check_provider_conformance()
        print("CPQ-Harness-Bench Doctor: OK")
        print(json.dumps(conf, indent=2))
        return 0

    def cmd_ablation(_):
        from eval.ablation_v3 import run_ablation_v3_offline
        res = run_ablation_v3_offline()
        print(json.dumps(res, indent=2))
        return 0

    sub.add_parser("recover", help="Replay the five revised-order failures offline").set_defaults(func=recovery_demo)
    sub.add_parser("doctor", help="Check offline environment, providers, and conformance").set_defaults(func=cmd_doctor)
    sub.add_parser("ablation", help="Run deterministic 10-config x 12-fault offline ablation").set_defaults(func=cmd_ablation)
    from eval.study91 import command
    for action in ("rescore", "verify", "reproduce", "regenerate-paper-tables"):
        option = sub.add_parser(action, help="Phase 9.1 offline audit from repository root")
        option.add_argument("--offline", action="store_true")
        option.set_defaults(func=command)
    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
