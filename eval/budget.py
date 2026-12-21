"""Offline episode planner. No provider requests."""
from pathlib import Path
import json, argparse

def plan(input_rate, output_rate):
    data = json.loads((Path(__file__).resolve().parents[1]/"results/audit.json").read_text())["historical_v10"]
    stages = [("pilot", "stress_loo_live", 6), ("remaining stress","stress_loo_live",12),
              ("fresh stress proxy","stress_loo_live",36), ("workstations","domain1_progressive",12),
              ("microgrids","domain2_microgrid",12), ("two extra trials","stress_loo_live",20)]
    total = 0
    for label, suite, n in stages:
        variants = data[suite]["variants"]
        price = 0
        for name in ["M-Full","B2-Hardened"]:
            m = variants[name]
            price += n*(m["prompt_tokens"]*input_rate+m["completion_tokens"]*output_rate)/m["n"]/1e6
        total += price
        print(f"{label:22s} {2*n:3d} episodes  USD {price:.3f}  cumulative {total:.3f}")
    print(f"Per model with 50% reserve: USD {1.5*total:.2f}")
    return total


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=float, default=.30)
    parser.add_argument("--output", type=float, default=1.20)
    args = parser.parse_args()
    plan(args.input, args.output)

