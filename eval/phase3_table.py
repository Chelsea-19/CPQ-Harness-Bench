"""Generate the manuscript comparison table from the public aggregate."""
import json
import sys
from .report3 import DEST, ROOT


def render(report):
    lines = []
    for key, label in [
        ("fresh","New scenarios"), ("same_endpoint","Same endpoint subset"),
        ("mixed_endpoint","Mixed endpoint subset"), ("cloud_repeat","Cloud rerun"),
        ("original","Earlier stress cases"), ("workstation","Workstations"),
        ("microgrid","Microgrids"),
    ]:
        group = report[key]
        pair = group["full_vs_hardened"]
        counts = [f"{g['success']}/{g['attempted']}" for g in
                  (group["B2-Hardened"], group["M-Full"])]
        cells = [label, *counts, str(pair["n"]), f"{pair['n10']} / {pair['n01']}",
                 f"{pair['p_value']:.3f}"]
        lines.append(" & ".join(cells) + r" \\")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    table = ROOT / "paper/tables/gemini.tex"
    text = render(json.loads((DEST / "report.json").read_text()))
    if "--check" in sys.argv:
        if table.read_text() != text:
            raise ValueError("Stale manuscript table")
    else:
        table.write_text(text,encoding="utf8")

