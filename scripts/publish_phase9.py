"""Publish sanitized Phase 9 public results for GitHub Pages Demo v3 (zero hidden tasks, zero secrets)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE_DATA = ROOT / "site" / "data" / "phase9.json"


def main(check_only: bool = False) -> int:
    rep_path = ROOT / "results" / "phase9" / "report.json"
    pub_path = ROOT / "results" / "phase9" / "public_40.json"
    if not rep_path.exists() or not pub_path.exists():
        print("Phase 9 results not yet exported; skipping site/data/phase9.json.")
        return 0
    report = json.loads(rep_path.read_text(encoding="utf-8"))
    pub_rows = json.loads(pub_path.read_text(encoding="utf-8"))
    payload = {
        "version": "3.0.0",
        "source": "CPQ-Harness-Bench Phase 9 (Public 40-task blind split + aggregate summaries)",
        "report": report,
        "public_40_episodes": pub_rows,
        "external_submissions": [],
    }
    rendered = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if check_only:
        if not SITE_DATA.exists() or SITE_DATA.read_text(encoding="utf-8") != rendered:
            print("Stale site/data/phase9.json")
            return 1
        print("site/data/phase9.json verified.")
        return 0
    SITE_DATA.parent.mkdir(parents=True, exist_ok=True)
    SITE_DATA.write_text(rendered, encoding="utf-8", newline="\n")
    print("Published sanitized site/data/phase9.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main("--check" in sys.argv))
