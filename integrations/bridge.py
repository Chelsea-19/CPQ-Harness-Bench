"""Keep OpenAI's agents package isolated from this repository's agents package."""

import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def check_order(task_id: str, proposal: dict | None = None, route: str = "deepseek") -> dict:
    """Run offline in a separate CPQ interpreter. No shell and no API credential forwarding."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {"HOME", "PATH", "SYSTEMROOT", "USERPROFILE", "TEMP", "TMP", "TMPDIR", "WINDIR", "LANG"}
    }
    env["PYTHONUTF8"] = "1"
    cmd = [
        os.environ["CPQ_PYTHON"],
        "-m",
        "eval.phase10",
        "score" if proposal is not None else "replay",
        "--task",
        task_id,
        "--route",
        route,
    ]
    record = subprocess.run(
        cmd,
        cwd=ROOT,
        env=env,
        input=json.dumps(proposal),
        encoding="utf8",
        capture_output=True,
        timeout=60,
        check=True,
    )
    return json.loads(record.stdout)
