"""Trust-or-Escalate calibration (Jung, Brahman & Choi, ICLR 2025, arXiv 2407.18370) for audit labels.

Stdlib only. Input JSONL, one row per calibration item (uniform sample only):
  {"item_id": "A001", "human": 2, "judges": [{"name": "claude", "votes": [2, 2, 1, 2, 2]}, ...]}
`human` is the adjudicated human level. `votes` are one judge stage's sampled levels (several samples,
few-shot sets or model families pooled into one stage). Judges are listed in cascade order. Both use the
stored dataset ladder codes 0-4; the report's levels L0, L1, L2, L3 are stored as 0, 2, 3, 4.

The single binary task is l1plus: any disclosure, report level L1+ (stored code >= 2; old stored level-1
labels map to 0). `l2plus` is the earlier name of the same task and is still accepted. For this task each
stage predicts the majority vote (ties go to the disclosing label) with confidence = share of votes
agreeing with it.
Fixed-sequence testing per stage: scan thresholds from high to low; at threshold lam, among items
reaching this stage with confidence >= lam, k disagreements out of n; p = P[Binom(n, alpha) <= k].
Accept lam while p <= delta / n_stages; stop at the first failure. Items below the accepted
threshold go to the next stage, then to a human.
Guarantee (marginal, assuming calibration and test items are exchangeable): with probability
>= 1 - delta, every stage's covered items agree with humans at rate >= 1 - alpha, so the
judge-labeled items as a whole do as well. Agreement with humans, not with ground truth.
"""
import argparse, json, math, random, sys


def binom_cdf(k, n, p):
    if n == 0:
        return 1.0
    lp, lq = math.log(p), math.log1p(-p)
    terms = [math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * lp + (n - i) * lq
             for i in range(k + 1)]
    m = max(terms)
    return min(1.0, math.exp(m) * sum(math.exp(t - m) for t in terms))


def binarize(level, task):
    return int(level >= 2)


def vote(votes, task):
    b = [binarize(v, task) for v in votes]
    ones = sum(b)
    pred = int(ones * 2 >= len(b))
    return pred, (ones if pred else len(b) - ones) / len(b)


def calibrate_stage(items, alpha, delta):
    """items: list of (pred, conf, human). Returns (threshold or None, trace)."""
    trace, accepted = [], None
    for lam in sorted({c for _, c, _ in items}, reverse=True):
        cov = [(p, h) for p, c, h in items if c >= lam]
        n, k = len(cov), sum(p != h for p, h in cov)
        pval = binom_cdf(k, n, alpha)
        trace.append({"threshold": lam, "n": n, "disagree": k, "p": pval})
        if pval > delta:
            break
        accepted = lam
    return accepted, trace


def run(rows, task, alpha, delta):
    names = [j["name"] for j in rows[0]["judges"]]
    d_stage = delta / len(names)
    pending = [(r, binarize(r["human"], task)) for r in rows]
    stages = []
    for s, name in enumerate(names):
        preds = [vote(r["judges"][s]["votes"], task) + (h,) for r, h in pending]
        lam, trace = calibrate_stage(preds, alpha, d_stage)
        covered = [x for x in preds if lam is not None and x[1] >= lam]
        stages.append({"judge": name, "threshold": lam, "reached": len(pending), "covered": len(covered),
                       "agree": sum(p == h for p, _, h in covered), "trace": trace})
        pending = [(r, h) for (r, h), x in zip(pending, preds) if lam is None or x[1] < lam]
    covered = sum(st["covered"] for st in stages)
    agree = sum(st["agree"] for st in stages)
    return {"task": task, "alpha": alpha, "delta": delta, "delta_per_stage": d_stage, "items": len(rows),
            "judge_coverage": covered / len(rows), "to_human": len(pending),
            "calibration_agreement_on_covered": agree / covered if covered else None, "stages": stages}


def apply(result, rows):
    """Route new items with calibrated thresholds: returns item_id -> (label or None for human, stage)."""
    out = {}
    for r in rows:
        out[r["item_id"]] = (None, "human")
        for s, st in enumerate(result["stages"]):
            pred, conf = vote(r["judges"][s]["votes"], result["task"])
            if st["threshold"] is not None and conf >= st["threshold"]:
                out[r["item_id"]] = (pred, st["judge"])
                break
    return out


def synthetic(n, rng, k_votes=5):
    """Two-stage judges. Each item has a hardness h; a vote crosses the L2 boundary with
    probability err * h * 2, so easy items get unanimous votes and hard ones split."""
    rows = []
    for i in range(n):
        human = rng.choice([0, 0, 1, 1, 2, 3, 4])
        h = rng.random() ** 2
        judges = []
        for name, err in (("cheap", 0.30), ("strong", 0.15)):
            q = min(0.95, err * h * 2)
            other = [0, 1] if human >= 2 else [2, 3, 4]
            votes = [rng.choice(other) if rng.random() < q else human for _ in range(k_votes)]
            judges.append({"name": name, "votes": votes})
        rows.append({"item_id": f"S{i}", "human": human, "judges": judges})
    return rows


def selftest():
    assert abs(binom_cdf(0, 10, 0.1) - 0.9 ** 10) < 1e-12
    assert abs(binom_cdf(10, 10, 0.3) - 1.0) < 1e-12
    assert vote([2, 2, 1, 1], "l2plus") == (1, 0.5) and vote([0, 0, 1, 1, 2], "l2plus") == (0, 0.8)
    rng, alpha, delta, trials, fails, covs, rates = random.Random(7), 0.05, 0.1, 300, 0, [], []
    for _ in range(trials):
        cal, test = synthetic(150, rng), synthetic(2000, rng)
        res = run(cal, "l2plus", alpha, delta)
        routed = apply(res, test)
        judged = [(lab, binarize(r["human"], "l2plus")) for r in test
                  for lab, _ in [routed[r["item_id"]]] if lab is not None]
        covs.append(len(judged) / len(test))
        rate = sum(a != b for a, b in judged) / len(judged) if judged else 0.0
        rates.append(rate)
        fails += rate > alpha
    naive = []
    for _ in range(50):  # no escalation: majority vote of the strong judge on everything
        test = synthetic(2000, rng)
        naive.append(sum(vote(r["judges"][1]["votes"], "l2plus")[0] != binarize(r["human"], "l2plus")
                         for r in test) / len(test))
    print(f"selftest: test-set disagreement > alpha in {fails}/{trials} trials (allowed delta={delta}); "
          f"mean judge coverage {sum(covs) / trials:.2f}; mean disagreement on judged items "
          f"{sum(rates) / trials:.3f} vs {sum(naive) / len(naive):.3f} for the strong judge alone")
    assert fails / trials <= delta + 0.03


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("labels", nargs="?", help="calibration JSONL (uniform sample only)")
    ap.add_argument("--task", choices=["l1plus", "l2plus"], default="l1plus")  # same task; l2plus is the old name
    ap.add_argument("--alpha", type=float, default=0.05)
    ap.add_argument("--delta", type=float, default=0.1)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest or not a.labels:
        selftest(); sys.exit()
    rows = [json.loads(l) for l in open(a.labels)]
    print(json.dumps(run(rows, a.task, a.alpha, a.delta), indent=2))
