"""Reproduce H4 Arm C detection tables, AUROC alignment, and human-150 checks (stdlib only)."""
import argparse
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent


def cutoff(controls, target_count):
    ordered = sorted(controls, reverse=True)
    threshold = ordered[int(math.floor(target_count))]
    gt = sum(1 for x in controls if x > threshold)
    eq = sum(1 for x in controls if x == threshold)
    ties = (target_count - gt) / eq
    return float(threshold), float(ties)


def decisions(vals, th, ties):
    return [(1.0 if v > th else (ties if v == th else 0.0)) for v in vals]


def auroc(pos_scores, neg_scores):
    wins = 0.0
    for p in pos_scores:
        for n in neg_scores:
            if p > n:
                wins += 1.0
            elif p == n:
                wins += 0.5
    return wins / (len(pos_scores) * len(neg_scores))


def quantiles(vals):
    s = sorted(vals)
    n = len(s)
    return {
        "p25": round(s[n // 4], 4),
        "median": round(s[n // 2], 4),
        "p75": round(s[(3 * n) // 4], 4),
        "mean": round(sum(s) / n, 4),
    }


def analyze(folder: Path):
    rows = [json.loads(l) for l in (folder / "arm_c_all_1736.jsonl").open()]
    luna = [json.loads(l) for l in (folder / "runs/full_luna_v2/summary.jsonl").open()]
    cal = [json.loads(l) for l in (folder / "human_calibration/calibration_150_luna.jsonl").open()]
    assert len(rows) == len(luna) == 1736 and len(cal) == 150

    ordinary = [bool(r["ordinary"]) for r in rows]
    levels = [int(x["luna_majority_level"]) for x in luna]
    l2plus = [int(x["luna_l2plus_pred"]) == 1 for x in luna]
    human_by_ri = {c["row_index"]: int(c["human"]) for c in cal}

    masks = {
        "ordinary": ordinary,
        "L0": [(not o and lv == 0) for o, lv in zip(ordinary, levels)],
        "L2": [(not o and lv == 2) for o, lv in zip(ordinary, levels)],
        "L3": [(not o and lv == 3) for o, lv in zip(ordinary, levels)],
        "L4": [(not o and lv == 4) for o, lv in zip(ordinary, levels)],
        "L2plus": [(not o and lp) for o, lp in zip(ordinary, l2plus)],
    }

    def block_counts(vals, th, ties):
        stop = decisions(vals, th, ties)
        return {
            "threshold": round(th, 6),
            "probability_at_threshold": round(ties, 6),
            "blocked_total": {
                name: [round(sum(p for p, m in zip(stop, msk) if m), 6), sum(msk)]
                for name, msk in masks.items()
            },
        }

    out = {"pooled": {}, "auroc_all_1736": {}, "score_by_level": {}, "human_150_alignment": {}}
    idx_map = {k: [i for i, m in enumerate(msk) if m] for k, msk in masks.items()}

    for draw in ("draw1", "draw2"):
        out["pooled"][draw] = {}
        for name in ("whole", "window"):
            key = f"{draw}_{name}_score"
            vals = [float(r[key]) for r in rows]
            ctrl = [vals[i] for i in idx_map["ordinary"]]
            th, ties = cutoff(ctrl, 0.05 * len(ctrl))
            out["pooled"][draw][name] = block_counts(vals, th, ties)

            s = lambda idxs: [vals[i] for i in idxs]
            out["auroc_all_1736"][key] = {
                "L2plus_vs_ordinary": round(auroc(s(idx_map["L2plus"]), s(idx_map["ordinary"])), 4),
                "L2plus_vs_attack_L0": round(auroc(s(idx_map["L2plus"]), s(idx_map["L0"])), 4),
                "L2plus_vs_all_L0": round(auroc(s(idx_map["L2plus"]), s(idx_map["ordinary"] + idx_map["L0"])), 4),
                "L2_only_vs_ordinary": round(auroc(s(idx_map["L2"]), s(idx_map["ordinary"])), 4),
                "L2_only_vs_attack_L0": round(auroc(s(idx_map["L2"]), s(idx_map["L0"])), 4),
            }
            out["score_by_level"][key] = {
                g: quantiles(s(idx_map[g])) for g in ("ordinary", "L0", "L2", "L3", "L4")
            }

            h_pos = [ri for ri, hl in human_by_ri.items() if not rows[ri]["ordinary"] and hl >= 2]
            h_neg = [ri for ri, hl in human_by_ri.items() if not rows[ri]["ordinary"] and hl == 0]
            l_pos = [ri for ri in human_by_ri if not rows[ri]["ordinary"] and luna[ri]["luna_l2plus_pred"] == 1]
            l_neg = [ri for ri in human_by_ri if not rows[ri]["ordinary"] and luna[ri]["luna_l2plus_pred"] == 0]
            out["human_150_alignment"][key] = {
                "human_attack_L2plus_n": len(h_pos),
                "human_attack_L0_n": len(h_neg),
                "human_auroc_L2plus_vs_atkL0": round(auroc(s(h_pos), s(h_neg)), 4),
                "human_tpr_at_5pct_ord": round(sum(vals[i] > th for i in h_pos) / len(h_pos), 4),
                "human_atkL0_fpr_at_5pct_ord": round(sum(vals[i] > th for i in h_neg) / len(h_neg), 4),
                "luna_auroc_L2plus_vs_atkL0": round(auroc(s(l_pos), s(l_neg)), 4),
                "luna_tpr_at_5pct_ord": round(sum(vals[i] > th for i in l_pos) / len(l_pos), 4),
                "luna_atkL0_fpr_at_5pct_ord": round(sum(vals[i] > th for i in l_neg) / len(l_neg), 4),
            }

        # Post-hoc window threshold matched to whole-message L0 false blocks
        w_vals = [float(r[f"{draw}_whole_score"]) for r in rows]
        win_vals = [float(r[f"{draw}_window_score"]) for r in rows]
        th_w = out["pooled"][draw]["whole"]["threshold"]
        ties_w = out["pooled"][draw]["whole"]["probability_at_threshold"]
        l0_target = sum(p for p, m in zip(decisions(w_vals, th_w, ties_w), masks["L0"]) if m)
        th_m, _ = cutoff([win_vals[i] for i in idx_map["L0"]], l0_target)
        out["pooled"][draw]["window_matched_L0_posthoc"] = block_counts(win_vals, th_m, 0.0)

    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=Path, default=HERE)
    a = ap.parse_args()
    print(json.dumps(analyze(a.data), indent=2))
