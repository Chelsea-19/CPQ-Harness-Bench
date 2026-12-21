"""Build the paper table and interactive case index from sanitized record fields."""
import json
import sys
from eval.report8 import DEST, ROOT, PROVIDERS, group, load, main, cases


def write(name,content):
    path=ROOT/name
    if "--check" in sys.argv:
        if path.read_text(encoding="utf8")!=content:
            raise ValueError("Stale generated file "+name)
    else:
        path.write_text(content,encoding="utf8",newline="\n")


def build():
    report=main()
    tasks={t["task_id"]:dict(id=t["task_id"],group=group(t),initial=t["initial_prompt"],
                            edit=t["mid_turn_revision"]["message"],goal=t["expected_outcome"]) for t in cases()}
    demo=dict(tasks=tasks,runs={},five=[r["task_id"] for r in load(DEST/"five.json")])
    lines=[]
    for provider in PROVIDERS:
        demo["runs"][provider]={}
        for r in load(DEST/(provider+".json")):
            demo["runs"][provider][r["task_id"]+"/"+str(r["trial"])]={k:r[k] for k in
              ("before","after","release","action","recovery","error") if k in r}
        for key,label in zip(("orders","review","regression","transfer"),("Actionable","Review","Legacy edits","Paraphrases")):
            x,y=[report[provider][key+"_"+str(i)] for i in (1,2)]
            cells = ["Gemini" if provider=="gemini" else "DeepSeek",label,str(x["n"]),
                     f"{x['before']} / {x['after']}",str(x["release_success"]),
                     f"{y['before']} / {y['after']}",str(y["release_success"]),
                     f"{x['n']-x['scorable']} / {y['n']-y['scorable']}"]
            lines.append(" & ".join(cells)+r" \\")
    write("site/recovery.js","const STUDY = "+json.dumps(demo,separators=(",",":"))+";\n")
    write("paper/tables/recovery.tex","\n".join(lines)+"\n")


if __name__=="__main__":
    build()
