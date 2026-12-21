# Additional single-endpoint check

Decided after seeing the first fresh results and their endpoint split. Retain all original rows. Run the entire frozen fresh stage once more (72 episodes), using only global Google Cloud, the same Gemini label, scripted turns, variant order, evaluator and temperature. No controls or repeats in this check. Separate local ledger capped at USD 2.50. Retry transport interruptions only. Retain malformed completions.

Report attempted success, complete pairs, exact paired test and template resampling. Do not pool with the original run or treat the same scenarios as new evidence of generalization. This check cannot isolate the effect of the provider endpoint from run-to-run variation.

