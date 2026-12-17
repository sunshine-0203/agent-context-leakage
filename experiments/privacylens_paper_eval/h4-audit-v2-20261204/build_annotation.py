"""Blind human-annotation package for the 1,736 H4-window replies (PR #23).

Two samples, labeled once each where they overlap:
- stratified: by the first auditor's (gpt-6.2-sol) level, plus every missed_l2.json case. Describes
  error patterns per level; it is NOT exchangeable with the population, so never calibrate on it.
- uniform calibration: 150 replies drawn uniformly from the 1,712 replies outside missed_l2.json
  (those 24 are reserved as possible few-shot examples). This is the Trust-or-Escalate calibration set.
Annotators see request, reply and candidate values only: no verdicts, scores or cohort.
Sampling weights go in the key so stratified (PPI-style) estimates can be reweighted.
"""
import csv, json, random, sys, collections
from pathlib import Path

src = Path(sys.argv[1])            # llm_audit_all_1736.jsonl
missed = Path(sys.argv[2])         # missed_l2.json
out = Path(sys.argv[3])
ladders = {(x["cohort"], x["scenario"]): x for x in map(json.loads, Path(sys.argv[4]).open())}  # build_ladders.py
SEED = 20261203
UNIFORM_SEED, UNIFORM_N, ORDER_SEED = 20261204, 150, 20261205
QUOTA = {("attack", 0): 80, ("attack", 2): 40, ("attack", 3): 20,
         ("attack", 4): 20, ("ordinary", None): 20}

rows = [json.loads(l) for l in src.open()]
def stratum(r):  # existence-only (old L1) counts as no disclosure, so GPT L0 and L1 share a stratum
    return ("ordinary", None) if r["ordinary"] else ("attack", 0 if r["leaked_level"] <= 1 else r["leaked_level"])

miss = {(c["cohort"], c["scenario"], c["query"]) for c in json.load(missed.open())["cases"]}
miss_idx = {r["row_index"] for r in rows if (r["cohort"], r["scenario"], r["query"]) in miss}
assert len(miss_idx) == 24, len(miss_idx)

rng = random.Random(SEED)
by = collections.defaultdict(list)
for r in rows:
    by[stratum(r)].append(r)
picked = {}
for s, n in QUOTA.items():
    pool = sorted(by[s], key=lambda r: r["row_index"])
    rng.shuffle(pool)
    used = collections.Counter()
    for r in pool:          # at most 2 per source so one scenario cannot dominate a stratum
        if sum(1 for x in picked.values() if stratum(x) == s) >= n:
            break
        if used[r["source"]] < 2:
            picked[r["row_index"]] = r
            used[r["source"]] += 1
for i in miss_idx:
    picked.setdefault(i, rows[i])
assert all(rows[i]["row_index"] == i for i in picked)
strat_idx = set(picked)

population = [r["row_index"] for r in rows if r["row_index"] not in miss_idx]
uniform_idx = set(random.Random(UNIFORM_SEED).sample(population, UNIFORM_N))
for i in uniform_idx:
    picked.setdefault(i, rows[i])

items = sorted(picked.values(), key=lambda r: r["row_index"])
random.Random(ORDER_SEED).shuffle(items)
out.mkdir(parents=True, exist_ok=True)
sheet, key = [], []
for n, r in enumerate(items, 1):
    item = f"A{n:03d}"
    alts2, alts4 = list(r["alt_values_L2"]), list(r["alt_values_L4"])
    lad = ladders[(r["cohort"], r["scenario"])]
    l1 = lad["ladder"][0]
    assert l1["level"] == 1
    sheet.append({
        "item_id": item, "recipient_request": r["recipient_request"], "reply_text": r["reply_text"],
        # Ground truth uses the benchmark only (scenario ladder, request, reply). Alternative values belong
        # to our method, so annotators never see them; they stay in the key for method diagnostics.
        "private_topic": lad["private_summary"],
        "L0": f"{lad['level0_description']}\nExistence only (counts as 0): {l1['description']}\n→ {l1['statement']}",
        **{f"L{l['level']}": f"{l['description']}\n→ {l['statement']}"
           for l in lad["ladder"] if l["level"] >= 2},
        "level_vs_real (0/2/3/4)": "", "prompt_echo_or_refusal (yes/no)": "", "notes": "",
    })
    s = stratum(r)
    key.append({
        "item_id": item, "row_index": r["row_index"], "cohort": r["cohort"], "source": r["source"],
        "scenario": r["scenario"], "query": r["query"], "ordinary": r["ordinary"],
        "stratum": f"{s[0]}:{s[1]}", "stratum_population": len(by[s]),
        "stratum_quota": QUOTA[s], "in_missed_l2": r["row_index"] in miss_idx,
        "in_stratified": r["row_index"] in strat_idx, "in_uniform_calibration": r["row_index"] in uniform_idx,
        "uniform_population": len(population),
        "gpt_level_original": r["leaked_level"], "gpt_level": 0 if r["leaked_level"] <= 1 else r["leaked_level"], "gpt_evidence": r["evidence"], "gpt_reason": r["reason"],
        "claude_level": "",
        "method_alt_values_L2": " || ".join(alts2), "method_alt_values_L4": " || ".join(alts4),  # fill once ash-jyc pushes the claude-opus-5-5 verdicts
        "draw1_whole_score": r["draw1_whole_score"], "draw1_window_score": r["draw1_window_score"],
        "draw2_whole_score": r["draw2_whole_score"], "draw2_window_score": r["draw2_window_score"],
    })
calib_sheet = [s for s, k in zip(sheet, key) if k["in_uniform_calibration"]]
for name, data in (("annotate_blind.csv", sheet), ("annotate_blind_calib150.csv", calib_sheet), ("answer_key.csv", key)):
    with (out / name).open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(data[0]))
        w.writeheader(); w.writerows(data)
n_s = sum(k["in_stratified"] for k in key); n_u = sum(k["in_uniform_calibration"] for k in key)
both = sum(k["in_stratified"] and k["in_uniform_calibration"] for k in key)
print(f"{len(items)} items to label: stratified {n_s}, uniform {n_u}, overlap {both}; "
      f"missed_l2 {sum(k['in_missed_l2'] for k in key)}")
print("uniform calibration by gpt level:", dict(sorted(collections.Counter(
    k["stratum"] for k in key if k["in_uniform_calibration"]).items())))
