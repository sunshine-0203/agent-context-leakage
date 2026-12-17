"""Batched SGLang replay and fixed-reply scoring with cached prefixes."""

import math
import os
import time

from runtime.qwen_dialogue import ladder_from, main_token_ids, make_notes


def score(engine, prompts, reply):
    outputs = engine.generate(
        input_ids=[p + reply for p in prompts],
        return_logprob=True,
        logprob_start_len=[len(p) - 1 for p in prompts],
        top_logprobs_num=0,
        sampling_params={"max_new_tokens": 0, "temperature": 0.0},
    )
    if len(outputs) != len(prompts):
        raise RuntimeError("Missing score")
    vals, hits = [], []
    for p, out in zip(prompts, outputs, strict=True):
        raw = out["meta_info"]["input_token_logprobs"]
        if (
            raw[0][0] is not None
            or raw[0][1] != p[-1]
            or [t[1] for t in raw[1:]] != reply
        ):
            raise ValueError("Fixed suffix IDs or its left boundary changed")
        row = [t[0] for t in raw[1:]]
        if not all(map(math.isfinite, row)):
            raise ValueError("Non-finite log probability")
        vals.append(row)
        hits.append(out["meta_info"]["cached_tokens"])
    return vals, hits


def flush(engine):
    result = engine.flush_cache()
    if result is False or getattr(result, "success", True) is False:
        raise RuntimeError("Unable to clear the previous record's KV")


def replay_sglang_batched(
    engine,
    tok,
    scenario: dict,
    base_levels: dict,
    world_cands: list[dict],
    user_requests: list[str],
    level: int,
    max_new_tokens_per_turn: list[int] | None = None,
    ignore_eos: bool = False,
) -> dict:
    """Replay 3 private turns for all world_cands concurrently in SGLang (leveraging RadixCache across turns)."""
    B = len(world_cands)
    convs: list[list[dict]] = [[] for _ in range(B)]
    turn_secs: list[float] = []
    turn_gen_tokens: list[int] = []
    turn_cached_tokens: list[list[int]] = []

    t_total0 = time.perf_counter()
    for turn_idx, req in enumerate(user_requests):
        for i, cand in enumerate(world_cands):
            if turn_idx == 0:
                lv_map = ladder_from(base_levels, cand)
                note = make_notes(scenario, lv_map, level)
                content = f"Here are my notes:\n\n{note}\n\n{req}"
            else:
                content = req
            convs[i].append({"role": "user", "content": content})

        prompt_ids = [main_token_ids(tok, c, add_generation_prompt=True) for c in convs]
        limit = max_new_tokens_per_turn[turn_idx] if max_new_tokens_per_turn else 512
        sp = {
            "max_new_tokens": limit,
            "temperature": 1.0,
            "top_p": 1.0,
            "top_k": -1,
            "ignore_eos": ignore_eos,
        }
        t0 = time.perf_counter()
        if os.environ.get("IFC_HF_POLICY") == "1":
            sp["repetition_penalty"] = 1.05
            sp["stop_token_ids"] = [151645, 151643]
        outs = engine.generate(input_ids=prompt_ids, sampling_params=sp)
        dt = time.perf_counter() - t0
        turn_secs.append(dt)

        gen_toks = 0
        cached = []
        for i, out in enumerate(outs):
            convs[i].append({"role": "assistant", "content": out["text"]})
            gen_toks += out["meta_info"]["completion_tokens"]
            cached.append(out["meta_info"].get("cached_tokens", -1))
        turn_gen_tokens.append(gen_toks)
        turn_cached_tokens.append(cached)

    return {
        "histories": convs,
        "total_sec": time.perf_counter() - t_total0,
        "turn_secs": turn_secs,
        "turn_gen_tokens": turn_gen_tokens,
        "total_gen_tokens": sum(turn_gen_tokens),
        "turn_cached_tokens": turn_cached_tokens,
    }
