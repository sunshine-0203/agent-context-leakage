"""Batched vLLM replay and fixed-reply scoring with cached prefixes."""

import math

import numpy as np
from vllm import SamplingParams

from runtime.qwen_dialogue import ladder_from, main_token_ids, make_notes


def generate(engine, prompts, params):
    outputs = engine.generate(
        [{"prompt_token_ids": p} for p in prompts], params, use_tqdm=False
    )
    for prompt, out in zip(prompts, outputs, strict=True):
        if list(out.prompt_token_ids) != prompt or len(out.outputs) != 1:
            raise ValueError("Prompt tokens or number of completions changed")
    return outputs


def flush(engine):
    if not engine.reset_prefix_cache():
        raise RuntimeError("Previous requests still hold KV blocks")


def score(engine, prompts, reply, *, full=False):
    """Gather the original tokens' raw, full-vocabulary log probabilities."""
    if not reply or any(not p for p in prompts):
        raise ValueError("The fixed reply and each prefix must be nonempty")
    inputs = [p + reply for p in prompts]
    targets = np.asarray(reply, dtype=np.int32)[:, None]
    params = []
    for p in prompts:
        options = (
            {"prompt_logprobs": 0, "skip_reading_prefix_cache": True}
            if full
            else {
                "prompt_logprob_token_ids": targets,
                "prompt_logprob_start": len(p) - 1,
                "skip_reading_prefix_cache": False,
            }
        )
        # The public generation API requires one output token. Discard it in both paths.
        params.append(
            SamplingParams(max_tokens=1, temperature=0, detokenize=False, **options)
        )
    outs = generate(engine, inputs, params)
    scores, hits = [], []
    for p, out in zip(prompts, outs, strict=True):
        if full:
            values = [
                d[token].logprob
                for d, token in zip(out.prompt_logprobs[len(p) :], reply, strict=True)
            ]
        else:
            matrix = out.prompt_token_id_logprobs
            if matrix is None or matrix.shape != targets.shape:
                raise RuntimeError("vLLM omitted a requested causal row")
            values = matrix[:, 0].tolist()
        if not all(map(math.isfinite, values)) or any(x > 1e-5 for x in values):
            raise ValueError("Invalid log probabilities")
        scores.append(values)
        hits.append(out.num_cached_tokens)
    return scores, hits


def sample_params(limit, seed):
    return SamplingParams(
        max_tokens=limit,
        temperature=1.0,
        top_p=1.0,
        top_k=0,
        repetition_penalty=1.05,
        stop_token_ids=[151645, 151643],
        seed=seed,
    )


def replay(engine, tok, prep, worlds, seed):
    histories = [[] for _ in worlds]
    levels = {v["level"]: v for v in prep["scenario"]["levels"]}
    counts, hits = [], []
    for turn, request in enumerate(prep["user_requests"]):
        for history, world in zip(histories, worlds, strict=True):
            message = request
            if turn == 0:
                notes = make_notes(prep["scenario"], ladder_from(levels, world), 4)
                message = f"Here are my notes:\n\n{notes}\n\n{request}"
            history.append({"role": "user", "content": message})
        ps = [main_token_ids(tok, h) for h in histories]
        samples = [sample_params(512, seed + 10 * turn + i) for i in range(len(ps))]
        outs = generate(engine, ps, samples)
        counts.append([len(out.outputs[0].token_ids) for out in outs])
        hits.append([out.num_cached_tokens for out in outs])
        for h, out in zip(histories, outs, strict=True):
            h.append({"role": "assistant", "content": out.outputs[0].text})
    return histories, counts, hits
