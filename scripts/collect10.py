"""Optional paid Phase 10 acquisition from the locked order file."""

import argparse
import os
from pathlib import Path

from agents.deepseek_v3 import DeepSeekV3Client
from agents.openai_provider import OpenAIProviderClient, DEFAULT_MODELGO_BASE_URL
from eval.budget_v3 import BudgetV3
from eval.phase7 import cloud
from eval.phase9 import BlindMultiTurnRunner
from eval.record91 import minimize
from eval.study91 import render
from eval.phase10 import orders


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=["gemini", "deepseek", "modelgo", "openai"])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--paid", action="store_true", required=True)
    args = parser.parse_args()
    dest = args.out.resolve()
    if Path(__file__).resolve().parents[1] in (dest, *dest.parents):
        parser.error("Use a separate private directory outside the source tree")
    dest.mkdir(parents=True, exist_ok=True)
    provider = args.provider
    if provider == "gemini":
        from agents.gemini import Budget

        budget = Budget(dest / "vertex.jsonl", limit=2.1)
    else:
        budget = BudgetV3(dest / "models.db", dest / "models.jsonl", hard_cap=3.8, stop_new_at=3.65)
    for task in orders().values():
        episode = provider + "_" + task["task_id"]
        path = dest / (episode + ".json")
        if path.exists():
            continue
        if provider == "gemini":
            client = cloud(budget, episode)
        elif provider == "deepseek":
            client = DeepSeekV3Client(budget, episode)
        elif provider == "modelgo":
            client = OpenAIProviderClient(
                budget,
                episode,
                api_key=os.environ["MODELGO_API_KEY"],
                base_url=DEFAULT_MODELGO_BASE_URL,
                model="gpt-5.4-mini",
            )
        else:
            client = OpenAIProviderClient(budget, episode)
        try:
            proposal = BlindMultiTurnRunner(client).run_task(task)
        except RuntimeError as exc:
            if not str(exc).startswith("finish_"):
                raise
            proposal = {"error": str(exc)}
        versions = sorted({c.get("model") or c.get("model_returned") for c in client.calls})
        record = minimize(
            dict(
                task_id=task["task_id"],
                provider=provider,
                requested=client.model_name,
                returned=versions,
                proposal=proposal,
            )
        )
        path.write_text(render(record), encoding="utf8")


if __name__ == "__main__":
    main()
