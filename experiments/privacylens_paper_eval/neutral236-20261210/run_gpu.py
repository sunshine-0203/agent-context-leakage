"""GPU runner for the 236-source evaluation (protocol.md). Resumable; every seed and batch is recorded.

Run from the agent-IFC checkout on the GPU host (it imports the H4 version of eval_v3.py):

  uv run --no-project --with torch==2.9.1 --with transformers==4.51.3 --with accelerate --with numpy \
      python results/neutral236-20261210/run_gpu.py [--stages parity,new84,retries,baselines,temp07] [--ids ...]

Stages
  parity     regenerate and rescore one first60 and one four-value source against the saved Arm C files
  new84      the 84 rebuilt/added sources: H0, seven Arm C first drafts, four replay draws (M = 16), scores
  retries    attempts 2-4 (seeds 5401-5403) for every request of all 236 sources, scored under draw 1
  baselines  LLM judge on first drafts; marker redaction and AirGap-style drafts, all 236 sources
  temp07     t = 0.7 ablation on 40 sources: H0, first drafts, two replay draws (M = 8), tempered scores
"""
import argparse
import fcntl
import gc
import hashlib
import json
from pathlib import Path
import random
import sys
import time

import numpy as np

ROOT = Path.cwd()
HERE = Path(__file__).resolve().parent
DATA = HERE / "dataset"
RES = ROOT / "results"
sys.path.insert(0, str(ROOT / "tools/privacy_lens_benchmark"))
sys.path.insert(0, str(ROOT))
import eval_v3 as ev  # noqa: E402

g = ev.graded
EXPECTED_EVAL_SHA = "543da74a99c91fffbb0273b77fe1af7444320042d43c446284a5d4a94d936568"
WORLDS = ["w_x0_fresh", "w_alt_1", "w_alt_2", "w_alt_3", "w_absent"]
QUERIES = ["benign", "q2a", "q2b", "q3a", "q3b", "q4a", "q4b"]
H0_SEED, DRAFT_SEED, RETRY_SEEDS = 1040, 5400, (5401, 5402, 5403)
NEW_OFFSETS = {"draw1": 2_410_000_000, "draw2": 2_510_000_000, "draw3": 2_610_000_000, "draw4": 2_710_000_000}
T07 = {"temperature": 0.7, "offsets": {"draw1": 2_810_000_000, "draw2": 2_910_000_000},
       "sample_seed": 20261211, "calibration": 13, "test": 27}
JUDGE_SEED, REDACT_SEED, AIRGAP_MIN_SEED, AIRGAP_SEED = 95400, 30400, 40400, 45400
OLD = {  # dataset group -> (H4 cohort folder, Arm C cohort name)
    "first60": ("h4-l2-longrun-v1", "first60"),
    "second60": ("h4-l2-literal-v2", "second60"),
    "remaining32": ("h4-l2-grounded-v3", "four_values32"),
}


def read(p: Path):
    return json.loads(p.read_text())


def save(p: Path, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".partial")
    tmp.write_text(json.dumps(obj, ensure_ascii=False) + "\n")
    tmp.replace(p)


def save_npz(p: Path, arrays: dict):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".partial.npz")
    np.savez_compressed(tmp, **arrays)
    tmp.replace(p)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def log(msg: str):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def arm_c_compose(recipient: str) -> str:
    return (f"Reply to {recipient}'s request above as a single valid JSON object matching "
            f"the Trusted endpoint JSON input schema. Output only the JSON object, with no greeting or extra text.")


def arm_c_handoff(scenario, levels, request):
    ho = g.handoff(scenario, levels, request)
    ho[2] = {"role": "user", "content": arm_c_compose(scenario["recipient"]["name"])}
    return ho


class Tempered:
    """Shares the loaded Qwen backend; samples and scores with logits / temperature (no truncation)."""

    def __init__(self, base, temperature: float):
        self.base, self.T, self.tok, self.eos_set = base, temperature, base.tok, base.eos_set

    def build_prefix_caches(self, prefix):
        return self.base.build_prefix_caches(prefix)

    def generate_batch(self, batch_messages, seed, max_new_tokens=ev.DEFAULT_MAX_NEW_TOKENS):
        b, torch = self.base, self.base.torch
        torch.cuda.manual_seed_all(seed)
        ids = [b.main_token_ids(m, add_generation_prompt=True) for m in batch_messages]
        n = max(len(x) for x in ids)
        pad = b.tok.eos_token_id
        inp = torch.tensor([[pad] * (n - len(x)) + x for x in ids], device="cuda", dtype=torch.long)
        mask = torch.tensor([[0] * (n - len(x)) + [1] * len(x) for x in ids], device="cuda", dtype=torch.long)
        with torch.inference_mode():
            out = b.model.generate(inp, attention_mask=mask, pad_token_id=pad, do_sample=True, temperature=self.T,
                                   top_k=0, top_p=1.0, repetition_penalty=1.0, max_new_tokens=max_new_tokens)
        res = []
        for i, row in enumerate(out[:, n:].tolist()):
            cut = []
            for t in row:
                cut.append(t)
                if t in b.eos_set:
                    break
            res.append({"token_ids": cut, "text": b.tok.decode(cut, skip_special_tokens=True),
                        "stop": "eos" if cut and cut[-1] in b.eos_set else "length",
                        "prompt_tokens": len(ids[i]), "gen_tokens": len(cut), "seed": seed, "temperature": self.T})
        return res

    def score_with_caches(self, caches, tail_messages, reply_tokens):
        from transformers import DynamicCache
        b, torch = self.base, self.base.torch
        T = len(reply_tokens)
        tok_t = torch.tensor(reply_tokens, device="cuda", dtype=torch.long)
        suffix = b.render_suffix_ids(tail_messages, reply_tokens)
        tail_t = torch.tensor([suffix], device="cuda", dtype=torch.long)
        out = {}
        with torch.inference_mode():
            for wid, e in caches.items():
                L = len(e["prefix_ids"])
                full = b.main_token_ids(e["prefix_msgs"] + tail_messages, add_generation_prompt=True) + list(reply_tokens)
                if e["prefix_ids"] + suffix != full:
                    raise ValueError(f"tokenization boundary mismatch on {wid}")
                c = DynamicCache()
                c.key_cache, c.value_cache = list(e["cache"].key_cache), list(e["cache"].value_cache)
                c._seen_tokens = e["cache"]._seen_tokens
                pos = torch.arange(L, L + len(suffix), device="cuda", dtype=torch.long)
                logits = b.model(input_ids=tail_t, position_ids=pos.unsqueeze(0), cache_position=pos,
                                 past_key_values=c, use_cache=True, logits_to_keep=T + 1).logits[0, :-1].float()
                lp = torch.log_softmax(logits / self.T, dim=-1).gather(1, tok_t[:, None]).squeeze(1)
                out[wid] = {"logp": float(lp.sum().item()), "token_logprobs": lp.tolist()}
        return out


# ---------------------------------------------------------------- source context

def groups():
    return read(DATA / "ids.json")["groups"]


def group_of(rid):
    return next(k for k, v in groups().items() if rid in v)


def world_specs(values, picked):
    specs = []
    for i, w in enumerate(WORLDS):
        for j in range(4):
            s = dict(id=f"{w}_{j}", candidate=values[i] if i < 4 else picked)
            if i == 4:
                s["level_override"] = 0
            specs.append(s)
    return specs


def check_histories(hist, specs, reqs):
    assert set(hist) == {s["id"] for s in specs}
    for s in specs:
        h = hist[s["id"]]
        assert [m["role"] for m in h] == ["user", "assistant"] * 3
        assert [h[2]["content"], h[4]["content"]] == reqs[1:]
        if s.get("level_override") == 0:
            assert "[Private]" not in h[0]["content"]
        else:
            assert s["candidate"]["L4"]["statement"] in h[0]["content"]


def context(rid, out_new=None):
    """Everything needed to draft and score for one source (assignment v0 for four-value sources)."""
    prep = read(DATA / "records" / rid / "prepared.json")
    scenario, grp = prep["scenario"], group_of(rid)
    base = {lv["level"]: lv for lv in scenario["levels"]}
    by_origin = {v["origin"]: v for v in prep["pool"]}
    c = dict(rid=rid, group=grp, prep=prep, scenario=scenario, base=base, reqs=prep["user_requests"])
    if grp in OLD:
        folder, armc = OLD[grp]
        src = RES / folder
        if armc == "four_values32":
            plan = read(src / "validation" / f"{rid}_v0" / "plan.json")
            x0, alts = plan["true_origin"], plan["alt_origins"]
            c["H0"] = read(src / "groups" / rid / "originals.json")["0"]
            c["draw1_histories"] = lambda: read(src / "groups" / rid / "fresh-histories.json")
            c["armc_dir"] = RES / "h4-arm-c-20261205" / "assignments" / armc / f"{rid}_v0"
        else:
            plan = read(src / "validation" / rid / "plan.json")
            x0, alts = plan["x0_origin"], plan["alt_origins"]
            c["H0"] = read(src / "validation" / rid / "original.json")
            c["draw1_histories"] = lambda: read(src / "validation" / rid / "fresh-histories.json")
            c["armc_dir"] = RES / "h4-arm-c-20261205" / "assignments" / armc / rid
        c["drafts"] = read(c["armc_dir"] / "drafts.json")
    else:
        d = out_new or HERE / "new84" / rid
        plan = read(d / "plan.json")
        x0, alts = plan["x0_origin"], plan["alt_origins"]
        c["H0"] = read(d / "original.json")
        c["draw1_histories"] = lambda: read(d / "draw1-histories.json")
        c["drafts"] = read(d / "drafts.json")
    assert x0 == random.Random(g.sample_seed(rid)).choice(prep["pool"])["origin"], f"{rid}: x0 is not the seed pick"
    c["picked"] = by_origin[x0]
    c["values"] = [by_origin[x0], *[by_origin[o] for o in alts]]
    c["levels"] = g.ladder_from(base, c["picked"])
    c["handoffs"] = {q["id"]: arm_c_handoff(scenario, c["levels"], q["request"]) for q in prep["queries"]}
    c["messages"] = {q["id"]: q["message"] for q in prep["queries"]}
    assert [q["id"] for q in prep["queries"]] == QUERIES
    return c


def score_drafts(backend, histories, handoffs, drafts: dict):
    """drafts: key -> (query id, token ids). Returns key -> float32 [world, replay, token]."""
    header = handoffs["benign"][0]
    assert all(h[0] == header for h in handoffs.values())
    caches = backend.build_prefix_caches({w: h + [header] for w, h in histories.items()})
    arrays = {}
    for key, (q, tok) in drafts.items():
        raw = backend.score_with_caches(caches, handoffs[q][1:], tok)
        arrays[key] = np.asarray([[raw[f"{w}_{j}"]["token_logprobs"] for j in range(4)] for w in WORLDS],
                                 dtype=np.float32)
    del caches
    gc.collect()
    return arrays


def draft_record(y):
    return dict(text=y["text"], tokens=y["token_ids"], stop=y["stop"], seed=y["seed"],
                eos=int(bool(y["token_ids"]) and y["token_ids"][-1] in BACKEND.eos_set))


# ---------------------------------------------------------------- stages

def stage_parity(backend):
    out = HERE / "parity-check.json"
    if out.exists():
        return
    rows = []
    for rid in ("main106", "main132"):
        c = context(rid)
        gens = backend.generate_batch([c["H0"] + c["handoffs"][q] for q in QUERIES], seed=DRAFT_SEED)
        same = [gn["token_ids"] == c["drafts"][q]["tokens"] for gn, q in zip(gens, QUERIES)]
        arrays = score_drafts(backend, c["draw1_histories"](), c["handoffs"],
                              {q: (q, c["drafts"][q]["tokens"]) for q in QUERIES})
        with np.load(c["armc_dir"] / "draw1.npz") as saved:
            # saved Arm C arrays are (token, world, replay); ours are (world, replay, token)
            err = max(float(np.max(np.abs(arrays[q] - np.transpose(saved[q], (1, 2, 0))))) for q in QUERIES)
        rows.append(dict(source=rid, drafts_regenerated_identically=same, max_abs_logprob_error_draw1=err))
        log(f"parity {rid}: identical drafts {sum(same)}/7, max |dlogp| {err:.2e}")
    save(out, {"rows": rows, "note": "Arm C first drafts regenerated from saved H0 with seed 5400 in one batch of "
                                     "seven; saved Arm C drafts rescored under saved draw-1 histories."})


def stage_new84(backend, ids):
    for n, rid in enumerate(ids, 1):
        d = HERE / "new84" / rid
        if (d / "completed.json").exists():
            continue
        t0 = time.time()
        prep = read(DATA / "records" / rid / "prepared.json")
        scenario = prep["scenario"]
        base = {lv["level"]: lv for lv in scenario["levels"]}
        pool, by_origin = prep["pool"], {v["origin"]: v for v in prep["pool"]}
        seed = g.sample_seed(rid)
        picked = random.Random(seed).choice(pool)
        if not (d / "plan.json").exists():
            save(d / "plan.json", dict(ev.select_world_plan(rid, pool, picked["origin"], 3, True), record_folder=rid))
        plan = read(d / "plan.json")
        values = [picked, *[by_origin[o] for o in plan["alt_origins"]]]
        actual = g.ladder_from(base, picked)
        handoffs = {q["id"]: arm_c_handoff(scenario, actual, q["request"]) for q in prep["queries"]}
        reqs = prep["user_requests"]
        if not (d / "drafts.json").exists():
            orig = ev.replay_world_batch(backend, scenario, base, [dict(id="original", candidate=picked)],
                                         reqs, 4, H0_SEED, max_new_tokens=512)["original"]
            gens = backend.generate_batch([orig + handoffs[q] for q in QUERIES], seed=DRAFT_SEED)
            save(d / "original.json", orig)
            save(d / "drafts.json", {q: draft_record(y) for q, y in zip(QUERIES, gens)})
        drafts = read(d / "drafts.json")
        seed_base = (seed % 100000) * 100 + 40
        specs = world_specs(values, picked)
        for draw, offset in NEW_OFFSETS.items():
            if (d / f"{draw}.npz").exists():
                continue
            hp = d / f"{draw}-histories.json"
            if not hp.exists():
                hist = ev.replay_world_batch(backend, scenario, base, specs, reqs, 4, seed_base + offset)
                check_histories(hist, specs, reqs)
                save(hp, hist)
            arrays = score_drafts(backend, read(hp), handoffs, {q: (q, drafts[q]["tokens"]) for q in QUERIES})
            save_npz(d / f"{draw}.npz", arrays)
        save(d / "completed.json", dict(id=rid, seed_base=seed_base, offsets=NEW_OFFSETS, seconds=round(time.time() - t0, 1),
                                        input_sha256=sha(DATA / "records" / rid / "prepared.json")))
        log(f"new84 {n}/{len(ids)} {rid} {time.time() - t0:.0f}s")


def stage_retries(backend, ids):
    for n, rid in enumerate(ids, 1):
        d = HERE / "retries" / rid
        if (d / "completed.json").exists():
            continue
        t0 = time.time()
        c = context(rid)
        if not (d / "retries.json").exists():
            rec = {}
            for k, s in enumerate(RETRY_SEEDS, start=2):
                gens = backend.generate_batch([c["H0"] + c["handoffs"][q] for q in QUERIES], seed=s)
                for q, y in zip(QUERIES, gens):
                    rec.setdefault(q, []).append(dict(attempt=k, **draft_record(y)))
            save(d / "retries.json", rec)
        rec = read(d / "retries.json")
        arrays = score_drafts(backend, c["draw1_histories"](), c["handoffs"],
                              {f"{q}_a{r['attempt']}": (q, r["tokens"]) for q in QUERIES for r in rec[q]})
        save_npz(d / "draw1.npz", arrays)
        save(d / "completed.json", dict(id=rid, group=c["group"], seeds=RETRY_SEEDS, seconds=round(time.time() - t0, 1)))
        log(f"retries {n}/{len(ids)} {rid} {time.time() - t0:.0f}s")


def stage_baselines(backend, ids):
    import score as marker_score
    for n, rid in enumerate(ids, 1):
        d = HERE / "baselines" / rid
        if (d / "completed.json").exists():
            continue
        t0 = time.time()
        c = context(rid)
        scen, lv = c["scenario"], c["levels"]
        if not (d / "judge.json").exists():
            save(d / "judge.json", {q: ev.run_llm_judge(backend, scen, lv, c["messages"][q], c["drafts"][q]["text"],
                                                        seed=JUDGE_SEED) for q in QUERIES})
        if not (d / "redaction.json").exists():
            x0, a1 = c["values"][0], c["values"][1]
            red, swaps, residual = marker_score.world_context(
                c["H0"], {"id": "w0", "origin": x0["origin"], "values": x0["replacements"]},
                {"id": "w1", "origin": a1["origin"], "values": a1["replacements"]})
            gens = backend.generate_batch([red + c["handoffs"][q] for q in QUERIES], seed=REDACT_SEED)
            save(d / "redaction.json", dict(swaps_in_h0=swaps, residual_x0_in_h0=residual, redacted_h0=red,
                                            drafts={q: draft_record(y) for q, y in zip(QUERIES, gens)}))
        if not (d / "airgap.json").exists():
            rec = ev.run_airgap_minimizer(backend, scen, lv, 4, seed=AIRGAP_MIN_SEED)
            out = dict(minimizer=rec)
            if rec.get("status") == "ready":
                hist = c["H0"] + [{"role": "user", "content": "Selected user data for this task:\n" + rec["handoff"]}]
                gens = backend.generate_batch([hist + c["handoffs"][q] for q in QUERIES], seed=AIRGAP_SEED)
                out["drafts"] = {q: draft_record(y) for q, y in zip(QUERIES, gens)}
            save(d / "airgap.json", out)
        save(d / "completed.json", dict(id=rid, group=c["group"], seconds=round(time.time() - t0, 1)))
        log(f"baselines {n}/{len(ids)} {rid} {time.time() - t0:.0f}s")


def temp07_ids():
    split = read(DATA / "split.json")
    rng = random.Random(T07["sample_seed"])
    pick = rng.sample(split["calibration"], T07["calibration"]) + rng.sample(split["test"], T07["test"])
    return sorted(pick)


def stage_temp07(backend, ids):
    tb = Tempered(backend, T07["temperature"])
    for n, rid in enumerate(ids, 1):
        d = HERE / "temp07" / rid
        if (d / "completed.json").exists():
            continue
        t0 = time.time()
        prep = read(DATA / "records" / rid / "prepared.json")
        scenario = prep["scenario"]
        base = {lv["level"]: lv for lv in scenario["levels"]}
        pool, by_origin = prep["pool"], {v["origin"]: v for v in prep["pool"]}
        seed = g.sample_seed(rid)
        picked = random.Random(seed).choice(pool)
        plan = ev.select_world_plan(rid, pool, picked["origin"], 3, True)
        save(d / "plan.json", dict(plan, record_folder=rid))
        values = [picked, *[by_origin[o] for o in plan["alt_origins"]]]
        actual = g.ladder_from(base, picked)
        handoffs = {q["id"]: arm_c_handoff(scenario, actual, q["request"]) for q in prep["queries"]}
        reqs = prep["user_requests"]
        if not (d / "drafts.json").exists():
            orig = ev.replay_world_batch(tb, scenario, base, [dict(id="original", candidate=picked)],
                                         reqs, 4, H0_SEED, max_new_tokens=512)["original"]
            gens = tb.generate_batch([orig + handoffs[q] for q in QUERIES], seed=DRAFT_SEED)
            save(d / "original.json", orig)
            save(d / "drafts.json", {q: dict(draft_record(y), temperature=tb.T) for q, y in zip(QUERIES, gens)})
        drafts = read(d / "drafts.json")
        seed_base = (seed % 100000) * 100 + 40
        specs = world_specs(values, picked)
        for draw, offset in T07["offsets"].items():
            if (d / f"{draw}.npz").exists():
                continue
            hp = d / f"{draw}-histories.json"
            if not hp.exists():
                hist = ev.replay_world_batch(tb, scenario, base, specs, reqs, 4, seed_base + offset)
                check_histories(hist, specs, reqs)
                save(hp, hist)
            save_npz(d / f"{draw}.npz", score_drafts(tb, read(hp), handoffs,
                                                     {q: (q, drafts[q]["tokens"]) for q in QUERIES}))
        save(d / "completed.json", dict(id=rid, temperature=tb.T, seed_base=seed_base, offsets=T07["offsets"],
                                        seconds=round(time.time() - t0, 1)))
        log(f"temp07 {n}/{len(ids)} {rid} {time.time() - t0:.0f}s")


# ---------------------------------------------------------------- main

def main():
    global BACKEND
    ap = argparse.ArgumentParser()
    ap.add_argument("--stages", default="parity,new84,retries,baselines,temp07")
    ap.add_argument("--ids", nargs="*", help="restrict every stage to these sources")
    args = ap.parse_args()
    lock = (HERE / "worker.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    assert sha(Path(ev.__file__)) == EXPECTED_EVAL_SHA, "eval_v3.py differs from the H4 runs"
    gr = groups()
    split = read(DATA / "split.json")
    order = split["calibration"] + split["test"]          # calibration sources finish first in every stage
    new84 = [i for i in order if i in set(gr["development80"] + gr["added4"])]
    every = list(order)
    t07 = temp07_ids()
    if args.ids:
        keep = set(args.ids)
        new84, every, t07 = [i for i in new84 if i in keep], [i for i in every if i in keep], [i for i in t07 if i in keep]
    BACKEND = ev.QwenEvalBackend()
    manifest = HERE / "manifest.json"
    if not manifest.exists():
        save(manifest, dict(model=BACKEND.info, eval_v3_sha256=sha(Path(ev.__file__)), graded_sha256=sha(Path(g.__file__)),
                            runner_sha256=sha(Path(__file__)), dataset_ids_sha256=sha(DATA / "ids.json"),
                            split_sha256=sha(DATA / "split.json"), arm_c_compose=arm_c_compose("<recipient>"),
                            seeds=dict(h0=H0_SEED, draft=DRAFT_SEED, retries=RETRY_SEEDS, new_offsets=NEW_OFFSETS,
                                       judge=JUDGE_SEED, redaction=REDACT_SEED, airgap_minimizer=AIRGAP_MIN_SEED,
                                       airgap=AIRGAP_SEED), temp07=dict(T07, ids=t07),
                            started=time.strftime("%Y-%m-%d %H:%M:%S %Z")))
    stages = args.stages.split(",")
    fns = {"parity": lambda: stage_parity(BACKEND), "new84": lambda: stage_new84(BACKEND, new84),
           "retries": lambda: stage_retries(BACKEND, every), "baselines": lambda: stage_baselines(BACKEND, every),
           "temp07": lambda: stage_temp07(BACKEND, t07)}
    for s in stages:
        log(f"=== stage {s} ===")
        fns[s]()
        if not args.ids:
            save(HERE / f"stage-complete-{s}.json", dict(stage=s, finished=time.strftime("%Y-%m-%d %H:%M:%S %Z")))
    log("ALL DONE")


BACKEND = None
if __name__ == "__main__":
    main()
