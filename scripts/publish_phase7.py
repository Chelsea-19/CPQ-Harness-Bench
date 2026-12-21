"""Render the site fixture and manuscript tables from the verified public ledger."""
import json
import sys
from eval.report7 import DEST, ROOT, read, B, M, main

def write(name,text):
    path = ROOT/name
    if "--check" in sys.argv:
        if path.read_text(encoding="utf8") != text:
            raise ValueError("Stale "+name)
    else:
        path.write_text(text,encoding="utf8",newline="\n")


def build():
    main()
    from scripts.phase7_chart import render
    write("paper/figures/repair.svg",render())
    d = read(DEST/"report.json")
    tasks = {}
    runs = {}
    lines = []
    for suite,path in [("fresh","protocol/fresh.json"),("industrial","data/industrial_v2.json")]:
        tasks[suite] = [dict(id=t["task_id"],prompt=t["initial_prompt"],edit=(t.get("mid_turn_revision") or {}).get("message"),
                             follow=t.get("adversarial_followup"),expected=t["expected_outcome"]) for t in read(ROOT/path)["tasks"]]
    for provider in ["gemini","deepseek"]:
        if provider not in d:
            continue
        runs[provider] = [{k:r[k] for k in ("task_id","suite","variant","ok","declared","error","task_success",
                                           "policy_violation","cost","requests") if k in r}
                          for r in read(DEST/(provider+".json")) if r["variant"] in [B,M]]
        for key,label in [("fresh","Fresh"),("industrial","Industrial"),("revision","Edits")]:
            group = d[provider][key]
            for v in ([B,M,"M-no-StateMachine","M-no-Verifier"] if key=="revision" else [B,M]):
                x = group[v]
                p = group["complete_vs_"+v] if v!=M else None
                cells = ["DeepSeek" if provider=="deepseek" else "Gemini",label,v,str(x["success"])+"/"+str(x["attempts"]),
                         str(x["scorable"]),str(x["stale"]),str(x["policy"]),
                         f"{p['p_value']:.3f}" if p else "--"]
                lines.append(" & ".join(cells)+r" \\")
    write("site/cases.js","const DATA = "+json.dumps(dict(tasks=tasks,runs=runs),separators=(",",":"))+";\n")
    write("paper/tables/phase7.tex","\n".join(lines)+"\n")
    old = read(ROOT/"results/v2/hard_auth_report.json")["by_category"]
    rows = []
    for category,metrics in d["authorization"]["by_category"].items():
        rows.append(f"{category.replace('_',' ')} & {metrics['n']} & {old[category]['accuracy']:.1%} & {metrics['accuracy']:.1%}".replace("%",r"\%")+r" \\")
    write("paper/tables/hard_auth.tex","\n".join(rows)+"\n")


if __name__=="__main__":
    build()

