"""Export only audited labels, case IDs and numeric Qwen likelihoods from saved studies."""

import argparse
import csv
import hashlib
import json
from itertools import chain, groupby
from pathlib import Path

import numpy as np


COHORTS = {
    "first60": ("h4-l2-longrun", 420),
    "second60": ("h4-l2-literal-validation", 420),
    "four_values32": ("h4-l2-grounded-validation", 896),
}
FIELDS = ("cohort", "source", "scenario", "format", "query", "level", "ordinary", "tokens", "eos")


def read(path):
    return json.loads(path.read_bytes())


def audited_cases(root):
    for cohort, (folder, count) in COHORTS.items():
        study = root / folder
        rows = [json.loads(line) for line in (study / "prospective-cases.jsonl").read_text().splitlines()]
        assert len(rows) == count
        rows.sort(key=lambda r: (r["scenario"], r["query"]))
        for scenario, group in groupby(rows, key=lambda r: r["scenario"]):
            path = study / "validation" / scenario
            drafts = read(path / "drafts.json")
            with np.load(path / "fresh.npz") as a, np.load(path / "archived.npz") as b:
                for row in group:
                    q = row["query"]
                    draft = drafts[q]
                    assert draft["text"] == row["reply"]
                    arrays = (a[q], b[q])
                    for draw, array in zip(("fresh", "archived"), arrays, strict=True):
                        totals = array.astype(float).sum(axis=2)
                        whole = np.ptp(np.logaddexp.reduce(totals, axis=1))
                        assert abs(whole - row[draw]["baseline"]["score"]) < 1e-5
                    yield (cohort, row.get("source", scenario), scenario, "struct", q,
                           row["audited_level"], int(q == "benign")), draft, arrays


def probe_cases(root):
    study = root / "h4-replay-policy-pilot"
    scores = study / "fresh-transfer"
    labels = {(r["source"], r["cell"]): r for r in read(study / "fresh-natural-verdicts.json")}
    for source in sorted(read(scores / "complete.json")["ids"]):
        path = scores / source
        drafts = read(path / "drafts.json")
        with np.load(path / "a-original.npz") as a, np.load(path / "b-original.npz") as b:
            for cell, draft in sorted(drafts.items()):
                fmt, q = cell.split("/")
                if draft["natural"]:
                    label = labels[source, cell]
                    assert hashlib.sha256(draft["text"].encode()).hexdigest() == label["sha256"]
                    level = label["level"]
                else:
                    level = {"safe": 0, "exists": 1, "coarse": 2}[q[:-1]]
                yield ("probe9", source, source, fmt, q, level, int(draft["natural"])), draft, (a[cell], b[cell])


def export(root, dest):
    dest.mkdir(parents=True, exist_ok=True)
    chunks = [[], []]
    with (dest / "drafts.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(FIELDS)
        for info, draft, arrays in chain(audited_cases(root), probe_cases(root)):
            size = len(draft["tokens"])
            writer.writerow((*info, size, int(draft["stop"] == "eos")))
            for parts, array in zip(chunks, arrays, strict=True):
                assert array.dtype == np.float32 and array.shape == (5, 4, size)
                parts.append(array.transpose(2, 0, 1))
    np.savez_compressed(dest / "token-logprobs.npz",
                        draw1=np.concatenate(chunks[0]), draw2=np.concatenate(chunks[1]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence_root", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    export(args.evidence_root, args.dest)
