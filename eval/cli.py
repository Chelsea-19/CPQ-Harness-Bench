"""Unified CLI entrypoint (`cpq-bench`) for verification, live evaluation, and artifact generation."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def cmd_verify_data(_args: argparse.Namespace) -> int:
    manifest = json.loads((ROOT / "data/SHA256.json").read_text(encoding="utf8"))
    if len(manifest) != 9 or set(manifest) != {p.name for p in (ROOT / "data").glob("*.json")} - {"SHA256.json"}:
        return 1
    for name, expected in manifest.items():
        p = ROOT / "data" / name
        if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != expected:
            print("FAIL", name)
            return 1
    print("Verified", len(manifest), "files")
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


def main() -> int:
    parser = argparse.ArgumentParser(prog="cpq-bench", description="CPQ-Harness-Bench CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_vd = sub.add_parser("verify-data", help="Verify dataset files and SHA-256 integrity.")
    p_vd.set_defaults(func=cmd_verify_data)

    p_art = sub.add_parser("artifacts", help="Rebuild historical audit and manuscript tables.")
    p_art.add_argument("--check-only", action="store_true")
    p_art.set_defaults(func=cmd_artifacts)

    p_ev = sub.add_parser("eval", help="Run resumable live evaluation suites.")
    p_ev.add_argument("--run-name", default="v11_live")
    p_ev.add_argument("--workers", type=int, default=4)
    p_ev.add_argument("--suites", default="", help="Optional comma-separated suite subset.")
    p_ev.set_defaults(func=cmd_eval)

    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
