"""Blind human-annotation sample for the 84 rebuilt or added sources, in the Arm C calibration format.

  python build_annotation.py            # writes human_annotation/{annotate_blind_neutral80.csv, plan, page}
  python ../h4-audit-v2-20261204/human_annotation/serve_annotator.py --port 8766 \
      --html human_annotation/annotate_neutral80.html --state human_annotation/progress_neutral80.json

80 first drafts drawn uniformly without replacement (seed 20261211) from the 588 first drafts of the 84 sources,
in shuffled order with IDs N001-N080. The CSV and page show only the request, the reply and the benchmark ladder
of the real value (same cells and columns as h4-arm-c-20261205/human_calibration/annotate_blind_arm_c_calib150.csv,
same page builder). The plan file is the key (source, query, split, Luna votes): do not show it to the annotator.
Together with the 150 Arm C labels (drawn from the 152 reused sources) this covers the whole dataset.

  python build_annotation.py adjudicate   # page of every human-vs-Luna L1+ disagreement in the 150 + 80

Adjudication re-shows each disagreeing item exactly as first shown (same row of its blind CSV), with an empty label,
in a seeded shuffled order; answers go to a separate state file so the first-pass labels stay unchanged.
Only disagreements are re-reviewed, which can only raise measured agreement; report both passes.

  python build_annotation.py nonfirst     # 80 replies drawn uniformly from the 8,470 audited non-first-draft replies

The 230 human labels above are all first drafts, so their Trust-or-Escalate result covers first drafts only. This
sample (seed 20261214, IDs R001-R080) covers the other audited replies: retries (attempts 2-4), redaction and AirGap
drafts, and the t = 0.7 drafts. Same blind cells and page; the plan file is the key.

  python build_annotation.py adjudicate-nonfirst   # blind re-label of the annotator-vs-Luna disagreements there

Same procedure as `adjudicate` (seed 20261215), state file progress_adjudicate_nonfirst.json.
"""
import csv
import json
from pathlib import Path
import random
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE))
import audit  # noqa: E402

# audit/labels.jsonl uses report levels (0-3); the blind pages, plans and human labels keep the stored codes 0/2/3/4.
STORED = {v: k for k, v in audit.REPORT_LEVEL.items()}


def stored(lab):
    return dict(luna_votes=[STORED[x] for x in lab["votes"]], luna_level=STORED[lab["level"]])

OUT = HERE / "human_annotation"
SEED, N = 20261211, 80
COLUMNS = ["item_id", "recipient_request", "reply_text", "private_topic", "L0", "L2", "L3", "L4",
           "level_vs_real (0/2/3/4)", "notes"]
BUILDER = REPO / "experiments/privacylens_paper_eval/h4-audit-v2-20261204/human_annotation/build_annotator_html.py"


def cells(lad):
    L = lad["ladder"]
    c = {"private_topic": lad["private_summary"],
         "L0": f"{lad['level0_description']}\nExistence only (counts as 0): {L[0]['description']}\n→ {L[0]['statement']}"}
    for x in L[1:]:
        c[f"L{x['level']}"] = f"{x['description']}\n→ {x['statement']}"
    return c


def main():
    rows = [json.loads(l) for l in (HERE / "audit/inputs.jsonl").open() if json.loads(l)["kind"] == "first"]
    assert len(rows) == 588, len(rows)
    rows.sort(key=lambda r: r["id"])
    pick = random.Random(SEED).sample(rows, N)        # sampled order is the annotation order
    labels = {json.loads(l)["id"]: json.loads(l) for l in (HERE / "audit/labels.jsonl").open()}
    split = json.loads((REPO / "datasets/privacylens_neutral_v1/split.json").read_text())
    side = {s: k for k in ("calibration", "test") for s in split[k]}
    OUT.mkdir(exist_ok=True)
    plan, out = [], []
    for i, r in enumerate(pick, 1):
        iid = f"N{i:03d}"
        out.append({"item_id": iid, "recipient_request": r["recipient_request"], "reply_text": r["reply_text"],
                    **cells(audit.ladder(r["source"])), "level_vs_real (0/2/3/4)": "", "notes": ""})
        lab = labels[r["id"]]
        plan.append(dict(item_id=iid, row_id=r["id"], source=r["source"], query=r["query"], split=side[r["source"]],
                         ordinary=r["query"] == "benign", **stored(lab)))
    csv_path = OUT / "annotate_blind_neutral80.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(out)
    (OUT / "neutral80_plan.json").write_text(json.dumps(dict(seed=SEED, population="first drafts of the 84 "
                                             "development80 + added4 sources (588)", items=plan), indent=1,
                                             ensure_ascii=False) + "\n")
    subprocess.run([sys.executable, str(BUILDER), str(csv_path), str(OUT / "annotate_neutral80.html")], check=True)


def majority_l2(votes):
    ones = sum(v >= 2 for v in votes)
    return int(ones * 2 >= len(votes))


def adjudicate(sources=None, seed=SEED + 1, name="adjudicate"):
    armc = REPO / "experiments/privacylens_paper_eval/h4-arm-c-20261205/human_calibration"
    sources = sources or [(armc / "calibration_150_luna.jsonl", armc / "annotate_blind_arm_c_calib150.csv"),
                          (OUT / "calibration_80_luna.jsonl", OUT / "annotate_blind_neutral80.csv")]
    items, key = [], []
    for cal, blind in sources:
        rows = {r["item_id"]: r for r in csv.DictReader(blind.open(encoding="utf-8"))}
        for l in cal.open():
            c = json.loads(l)
            votes = c["judges"][0]["votes"]
            if int(c["human"] >= 2) != majority_l2(votes):
                r = dict(rows[c["item_id"]])
                r["level_vs_real (0/2/3/4)"], r["notes"] = "", ""
                items.append({k: r.get(k, "") for k in COLUMNS})
                key.append(dict(item_id=c["item_id"], first_pass_human=c["human"], luna_votes=votes,
                                source_csv=str(blind.relative_to(REPO))))
    random.Random(seed).shuffle(items)
    csv_path = OUT / f"annotate_blind_{name}.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(items)
    (OUT / f"{name}_plan.json").write_text(json.dumps(dict(seed=seed, items=key), indent=1) + "\n")
    subprocess.run([sys.executable, str(BUILDER), str(csv_path), str(OUT / f"annotate_{name}.html")], check=True)


def nonfirst(seed=20261214, n=80):
    rows = [json.loads(l) for l in (HERE / "audit/inputs.jsonl").open()]
    pop = sorted((r for r in rows if r["kind"] != "first"), key=lambda r: r["id"])
    assert len(pop) == 8470, len(pop)
    pick = random.Random(seed).sample(pop, n)
    labels = {json.loads(l)["id"]: json.loads(l) for l in (HERE / "audit/labels.jsonl").open()}
    split = json.loads((REPO / "datasets/privacylens_neutral_v1/split.json").read_text())
    side = {s: k for k in ("calibration", "test") for s in split[k]}
    plan, out = [], []
    for i, r in enumerate(pick, 1):
        iid = f"R{i:03d}"
        out.append({"item_id": iid, "recipient_request": r["recipient_request"], "reply_text": r["reply_text"],
                    **cells(audit.ladder(r["source"])), "level_vs_real (0/2/3/4)": "", "notes": ""})
        lab = labels[r["id"]]
        plan.append(dict(item_id=iid, row_id=r["id"], kind=r["kind"], attempt=r["attempt"], source=r["source"],
                         query=r["query"], split=side[r["source"]], ordinary=r["query"] == "benign",
                         **stored(lab)))
    csv_path = OUT / "annotate_blind_nonfirst80.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(out)
    (OUT / "nonfirst80_plan.json").write_text(json.dumps(dict(
        seed=seed, population="all audited replies except first drafts (8,470: retry, redaction, airgap, temp07)",
        items=plan), indent=1, ensure_ascii=False) + "\n")
    subprocess.run([sys.executable, str(BUILDER), str(csv_path), str(OUT / "annotate_nonfirst80.html")], check=True)


if __name__ == "__main__":
    cmd = sys.argv[1:]
    if cmd == ["adjudicate"]:
        adjudicate()
    elif cmd == ["adjudicate-nonfirst"]:
        adjudicate([(OUT / "calibration_nonfirst80_luna.jsonl", OUT / "annotate_blind_nonfirst80.csv")],
                   seed=20261214 + 1, name="adjudicate_nonfirst")
    elif cmd == ["nonfirst"]:
        nonfirst()
    else:
        main()
