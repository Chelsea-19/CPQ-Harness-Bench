"""A small data-driven SVG for repository readers. No web requests or custom fonts."""
import json
from eval.report7 import DEST, B, M, ROOT


def render():
    report = json.loads((DEST/"report.json").read_text())
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 386" role="img" aria-labelledby="title">',
           '<title id="title">Recorded task success by provider and system, all attempts</title>',
           '<rect width="920" height="386" fill="#f6f8fa" rx="16"/>',
           '<g font-family="Arial, sans-serif" fill="#152c37">']

    def label(x,y,text,size=16,weight=400,color="#152c37"):
        svg.append(f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" font-weight="{weight}">{text}</text>')

    label(32,39,"Success on the same buyer requests",24,700)
    label(32,66,"Repair study   /   all attempts   /   60 paired tasks per provider",15,400,"#526876")
    colors = ["#436483","#047468"]
    for x,name,c in zip([585,760],[B,M],colors):
        svg.append(f'<rect x="{x}" y="32" width="16" height="16" rx="3" fill="{c}"/>')
        label(x+24,46,name,16,600)
    for x,(suite,title) in zip([32,482],[("fresh","Fresh stress"),("industrial","Industrial")]):
        label(x,112,title,18,700)
        for j,provider in enumerate(["gemini","deepseek"]):
            y = 148 + j*104
            label(x,y,["Gemini 3.5 Flash-Lite","DeepSeek Flash"][j],15,600)
            for i,v in enumerate((B,M)):
                row = report[provider][suite][v]
                k,n = row["success"],row["attempts"]
                top = y+10+i*26
                for width,color in [(315,"#dfe6e9"),(315*k/n,colors[i])]:
                    svg.append(f'<rect x="{x}" y="{top}" width="{width:.1f}" height="17" fill="{color}" rx="3"/>')
                label(x+328,top+14,f"{k} / {n}",16,600)
    label(32,360,"Cases share templates. See the paper for paired tests, sensitivity analyses and limitations.",15,400,"#526876")
    return "\n".join(svg+["</g></svg>"])+"\n"


if __name__ == "__main__":
    (ROOT/"paper/figures/repair.svg").write_text(render(),encoding="utf8")

