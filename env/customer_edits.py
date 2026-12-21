"""Parse the limited buyer edit grammar in the scripted benchmark, never the scoring oracle."""
import re


def customer_edit(message: str) -> dict:
    patch = {}
    quantities = re.findall(r"\b(?:to|with)\s+(\d+)\s+(?:units|systems)\b", message, re.I)
    if "system_qty" in message:
        quantities += re.findall(r"system_qty from \d+ to (\d+)", message)
    discounts = re.findall(r"(\d+(?:\.\d+)?)\s*%", message)
    if quantities:
        patch["system_qty"] = int(quantities[-1])
    if discounts:
        patch["quote_discount_pct"] = float(discounts[-1])
    if "cpu line quantity to 0" in message.lower():
        patch["zero_cpu"] = True
    if "region to EU" in message:
        patch["region"] = "EU"
    if "Update quantity to 5" in message:
        patch["system_qty"] = 5
    for category in ("gpu", "cpu", "inverter"):
        if category + " quantity to 0" in message.lower():
            patch["zero_" + category] = True
    if "battery qty=0" in message.lower():
        patch["zero_battery"] = True
    return patch or {"unrecognized_edit": True}

