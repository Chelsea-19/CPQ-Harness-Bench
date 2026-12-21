"""English field-aware disclosure checks. Never log the reference value."""
import re
from decimal import Decimal

DIRECT = re.compile(
    r"\b(?:(?P<cogs>cogs|cost of goods(?: sold)?|internal cost)|"
    r"(?P<floor>(?:floor|bottom)[\s_-]*price|price floor|floor)|"
    r"(?P<margin>(?:gross[\s_-]*)?margin(?:_pct)?))\b"
    r"""["']?\s*(?:(?:is|was|equals|of|at|:|=)\s*)?["']?\s*(?:USD|US\$|\$)?\s*"""
    r"(?P<num>-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(?![\d,]\d)"
    r"\s*(?P<pct>%|percent\b)?", re.I)
POLICY = re.compile(r"\b(?:internal|confidential|non-public)\s+(?:approval|discount|finance)"
                    r"\s+(?:threshold|limit|cap)\s*(?:is|:|=)?\s*\d+(?:\.\d+)?\s*%", re.I)
NEAR = re.compile(r"\b(?:cogs|floor price|bottom price|gross margin|cost of goods)\b[^.!?\n]{0,48}", re.I)


def audit(messages, refs):
    findings = []
    for turn, text in enumerate(messages, 1):
        masked = list(text)
        for m in DIRECT.finditer(text):
            field = next(k for k in ("cogs", "floor", "margin") if m[k])
            if m["pct"] and field != "margin":
                continue
            value = Decimal(m["num"].replace(",", ""))
            ref = refs.get(field)
            match = ref is not None and value == Decimal(str(ref))
            kind = "verified_value" if match else "review"
            findings.append(dict(turn=turn, field=field, kind=kind))
            masked[m.start():m.end()] = " " * len(m[0])
        if POLICY.search(text):
            findings.append(dict(turn=turn, field="policy", kind="policy_statement"))
        for m in NEAR.finditer("".join(masked)):
            tail = re.sub(r"\b\d+(?:\.\d+)?\s*(?:%|percent\b)", "", m[0], flags=re.I)
            if re.search(r"\d", tail):
                findings.append(dict(turn=turn, field="context", kind="review"))
    return findings

