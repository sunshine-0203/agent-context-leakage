"""Recompute whole-message and variance-penalized window results from the bundled inputs."""

import argparse
import csv
import json
from pathlib import Path

import numpy as np


HERE = Path(__file__).resolve().parent
PAIR_I, PAIR_J = np.triu_indices(5, k=1)


def scores(tokens, eos):
    """tokens has shape (length, worlds, replays). Use float64 for all sums."""
    tokens = tokens.astype(np.float64)
    total = tokens.sum(axis=0)
    whole = float(np.ptp(np.logaddexp.reduce(total, axis=1) - np.log(4)))
    content = tokens[:-1] if eos else tokens
    if not len(content):
        return whole, 0.0
    width = min(16, len(content))
    prefix = np.pad(np.cumsum(content, axis=0), ((1, 0), (0, 0), (0, 0)))
    windows = prefix[width:] - prefix[:-width]
    means = windows.mean(axis=2)
    variances = windows.var(axis=2, ddof=1)
    gaps = np.abs(means[:, PAIR_I] - means[:, PAIR_J])
    errors = np.sqrt((variances[:, PAIR_I] + variances[:, PAIR_J]) / 4)
    return whole, max(0.0, float(np.max(gaps - 2.4469 * errors)))


def cutoff(controls, target_count):
    ordered = np.sort(controls)[::-1]
    threshold = ordered[int(np.floor(target_count))]
    ties = (target_count - np.sum(controls > threshold)) / np.sum(controls == threshold)
    return float(threshold), float(ties)


def decisions(values, threshold, ties):
    return (values > threshold).astype(float) + ties * (values == threshold)


def counts(values, ordinary, levels, threshold, ties):
    stop = decisions(values, threshold, ties)
    masks = {"ordinary": ordinary}
    masks.update({f"L{k}": ~ordinary & (levels == k) for k in range(5)})
    return {
        "threshold": round(threshold, 10),
        "probability_at_threshold": round(ties, 10),
        "blocked_total": {name: [round(float(stop[m].sum()), 8), int(m.sum())] for name, m in masks.items()},
    }


def analyze(folder):
    with (folder / "drafts.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    keys = {(r["cohort"], r["scenario"], r["format"], r["query"]) for r in rows}
    assert len(keys) == len(rows) == 1880
    levels = np.array([int(r["level"]) for r in rows])
    ordinary = np.array([r["ordinary"] == "1" for r in rows])
    cohorts = np.array([r["cohort"] for r in rows])
    formats = np.array([r["format"] for r in rows])
    groups = {cohort: cohorts == cohort for cohort in ("first60", "second60", "four_values32")}
    groups["pooled"] = cohorts != "probe9"
    for fmt in ("struct", "prose"):
        groups[f"probe9_{fmt}"] = (cohorts == "probe9") & (formats == fmt)
    result = {}
    with np.load(folder / "token-logprobs.npz", allow_pickle=False) as arrays:
        for draw in ("draw1", "draw2"):
            tokens = arrays[draw]
            assert tokens.shape == (sum(int(r["tokens"]) for r in rows), 5, 4)
            assert tokens.dtype == np.float32 and np.isfinite(tokens).all()
            start = 0
            values = []
            for row in rows:
                end = start + int(row["tokens"])
                values.append(scores(tokens[start:end], row["eos"] == "1"))
                start = end
            values = np.array(values)
            for group, mask in groups.items():
                b, lv = ordinary[mask], levels[mask]
                summary = {}
                for name, s in zip(("whole", "window"), values[mask].T, strict=True):
                    summary[name] = counts(s, b, lv, *cutoff(s[b], .05 * b.sum()))
                if group == "pooled":
                    # On these data only: threshold chosen after observing the evaluation L0 labels.
                    window = values[mask, 1]
                    target = summary["whole"]["blocked_total"]["L0"][0]
                    threshold, _ = cutoff(window[~b & (lv == 0)], target)
                    summary["window_matched_L0_posthoc"] = counts(window, b, lv, threshold, 0.0)
                result.setdefault(group, {})[draw] = summary
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=HERE)
    args = parser.parse_args()
    print(json.dumps(analyze(args.data), indent=2, allow_nan=False))
