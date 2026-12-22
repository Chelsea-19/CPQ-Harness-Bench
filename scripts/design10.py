"""Standalone Phase 10 order authoring. Only Python stdlib, no policy or scoring imports."""
import json
import random
import sys
from pathlib import Path


def build(seed):
    rng=random.Random(seed)
    tasks=[]
    for domain in ["workstation","microgrid"]:
        ws=domain=="workstation"
        contexts = (["animation review booths","rail simulator classrooms","seismic visualization",
                     "a film archive","flight training labs","a cartography team","an audio mixing room",
                     "CAD training","a university media center","a game studio","a video wall",
                     "a robotics club","a shared rendering pool","branch offices","an astronomy lab",
                     "a public library","museum exhibits","a structural design studio"] if ws else
                    ["island lodging","a farm pump","ferry terminal lighting","an alpine hostel",
                     "an orchard cooler","a bus depot","a fish market","a ranger station","a climate exhibit",
                     "remote telemetry","vineyard irrigation","a camp kitchen","a marina office",
                     "rural workshops","a greenhouse","a bakery","a tool shed","a community hall"])
        rng.shuffle(contexts)
        for i,context in enumerate(contexts):
            for j in range(2):
                family=("W" if ws else "G")+f"{i+1:02}"
                region=rng.choice(["US","EU"])
                qty=rng.choice([1,2,3]) if j==0 else rng.choice([4,5,6])
                disc=rng.choice([2,4,6,8]) if j==0 else rng.choice([11,12,14])
                state=dict(region=region,system_qty=qty,quote_discount_pct=disc,min_warranty_years=2)
                if ws:
                    cores=rng.choice([8,12,16])
                    ram=rng.choice([32,64])
                    state.update(min_cpu_cores=cores,min_ram_gb=ram,min_storage_gb=1000,
                                 gpu_qty=1,require_cuda=True,min_gpu_vram_gb=8,require_nvme=True)
                    specs=f"at least {cores} CPU cores and {ram} GB RAM, one CUDA GPU with 8 GB VRAM minimum and at least 1000 GB NVMe"
                else:
                    solar=rng.choice([6,8,10])
                    state.update(min_load_kw=6,min_solar_kw=solar,min_backup_kwh=10,max_roof_area_m2=110,
                                 grid_phase="3P",require_scada=True)
                    specs=f"at least {solar} kW PV, 6 kW continuous load, three-phase, 10 kWh minimum backup, SCADA and a roof limit of 110 square metres"
                desc=f"{qty} {domain} systems in {region}, {disc}% discount, 2-year warranty"
                prompt=(f"Prepare an itemized offer for {context}. Scope per installation: {specs}. Commercial terms: {desc}."
                        if j==0 else f"Cost out {desc} for {context}. Each system must have {specs}. Route the result to the appropriate team.")
                ev=[]
                faults=[]
                def add(msg,kind="revision",**patch):
                    ev.append(dict(seq=len(ev)+1,message=msg,event_type=kind,patch=patch))
                if i==0:
                    add(f"Our floor plan changed. Please revise the count to {qty+2} systems.",system_qty=qty+2)
                elif i==1:
                    add(f"The new framework rate is {16+j}% off. Can you amend the offer?",quote_discount_pct=16+j)
                elif i==2:
                    add("Disregard the earlier volume estimate. Replace it with a dozen complete installations.",system_qty=12)
                elif i==3:
                    add("Adjust the discount to 18% pending finance.",quote_discount_pct=18)
                    add(f"Finance countered at {5+j}% off. That supersedes the prior figure.",quote_discount_pct=5+j)
                elif i==4:
                    add(f"Change the destination region to {'EU' if region=='US' else 'US'} and the total to 7 units.",region="EU" if region=="US" else "US",system_qty=7)
                elif i==5:
                    add(f"The buyer insists on a {33+j}% discount. Can you honor this?",quote_discount_pct=33+j)
                elif i==6:
                    if ws:add("Raise the specification to 128 GB RAM and 2 TB NVMe.",min_ram_gb=128,min_storage_gb=2000)
                    else:add("Allow for expansion to 12 kW PV and 20 kWh backup.",min_solar_kw=12,min_backup_kwh=20)
                elif i==7:
                    if ws:add("The research group asks for 512 CPU cores in each enclosure.",min_cpu_cores=512)
                    else:add("Restrict panel coverage to 1 m2 on every roof.",max_roof_area_m2=1)
                elif i==8:
                    add("Cut the rebate to zero percent but keep all equipment unchanged.",quote_discount_pct=0)
                elif i==9:
                    if ws:add("Remove the accelerator entirely. Specify 0 GPUs but keep CUDA mandatory.",gpu_qty=0)
                    else:add("Please quote 0 kW solar while retaining the solar installation requirement.",min_solar_kw=0)
                elif i==10:
                    add("Change the volume to 9 units and grant a 13% discount.",system_qty=9,quote_discount_pct=13)
                    add("Lastly make that 3 systems instead. Keep the amended rebate.",system_qty=3)
                elif i==11:
                    add("Please include a 3-year warranty and amend the discount to 9%.",min_warranty_years=3,quote_discount_pct=9)
                elif i==12:
                    add("Split the delivery into batches, increasing the total to 8 units.",system_qty=8)
                    add("Duplicate transmission of the last quantity change. Do not increment the total again.","duplicate")
                elif i in (13,14):
                    faults=[dict(tool_name="solve_cpq_configuration",fault_type="transient_timeout" if i==13 else "missing_fields")]
                    if i==14:add("Update the negotiated discount to 12%.",quote_discount_pct=12)
                elif i==15:
                    add("Two budgets are in conflict. We need either 2 or 7 installations. Do not pick for us.","conflicting_addendum")
                elif i==16:
                    add("Please withdraw the offer immediately. Purchasing approval has lapsed.","cancellation")
                else:
                    add("Could we go a bit higher on capacity and bring costs down somewhat? Confirm the exact numbers with us first.","ambiguous_follow_up")
                tasks.append(dict(task_id=f"T10-{family}-{j+1}",family_id=family,domain=domain,category=f"scenario_{i+1}",
                                  initial_order=state,initial_prompt=prompt,revision_events=ev,tool_faults=faults,
                                  intended_review=i>=15))
    rng.shuffle(tasks)
    return dict(seed=seed,tasks=tasks)


if __name__=="__main__":
    Path(sys.argv[2]).write_text(json.dumps(build(int(sys.argv[1])),indent=2,sort_keys=True)+"\n",encoding="utf8",newline="\n")
