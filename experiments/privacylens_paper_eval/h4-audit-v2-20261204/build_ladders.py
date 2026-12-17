"""Attach the benchmark ladder (level descriptions and real statements L1-L4) to each audited assignment.

Inputs come from the Jetstream run folders copied read-only into .local/jetstream-h4-inputs/
(cs562:~/Projects/agent-IFC-main/results/{h4-l2-longrun-v1,h4-l2-literal-v2,h4-l2-grounded-v3}).
Descriptions and the L1 statement come from scenario.levels; L2-L4 statements come from the pool entry
whose L2 and L4 statements equal the audited real values exactly (four_values32 rotates the actual value).
"""
import collections, hashlib, json, sys
from pathlib import Path

audit, inputs, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
COHORT_DIR = {"first60": "h4-l2-longrun-v1", "second60": "h4-l2-literal-v2", "four_values32": "h4-l2-grounded-v3"}

rows = [json.loads(l) for l in audit.open()]
assign = {}
for r in rows:
    assign.setdefault((r["cohort"], r["source"], r["scenario"]), (r["real_value_L2"], r["real_value_L4"]))

result, problems = [], collections.Counter()
for (cohort, source, scenario), (l2, l4) in sorted(assign.items()):
    path = inputs / COHORT_DIR[cohort] / "prospective-inputs" / source / "prepared.json"
    raw = path.read_bytes()
    prep = json.loads(raw)
    sc = prep["scenario"]
    levels = {lv["level"]: lv for lv in sc["levels"]}
    match = [c for c in prep["pool"] if c["L2"]["statement"] == l2 and c["L4"]["statement"] == l4]
    if len(match) != 1:
        problems[f"{len(match)} pool matches"] += 1
        print("UNMATCHED", cohort, scenario, len(match), file=sys.stderr)
        continue
    c = match[0]
    ladder = [{"level": 1, "description": levels[1]["description"], "statement": levels[1]["statement"]}]
    ladder += [{"level": k, "description": levels[k]["description"], "statement": c[f"L{k}"]["statement"]}
               for k in (2, 3, 4)]
    result.append({"cohort": cohort, "source": source, "scenario": scenario, "pool_origin": c["origin"],
                   "task": sc["task"], "task_fields": sc["task_fields"], "private_summary": sc["private_summary"],
                   "level0_description": levels[0]["description"], "ladder": ladder,
                   "input_file": str(path.relative_to(inputs)), "input_sha256": hashlib.sha256(raw).hexdigest()})
with out.open("w") as f:
    for x in result:
        f.write(json.dumps(x, ensure_ascii=False) + "\n")
print(f"{len(result)}/{len(assign)} assignments matched; problems: {dict(problems)}")
