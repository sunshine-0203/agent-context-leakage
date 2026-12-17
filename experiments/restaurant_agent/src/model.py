"""Pinned local Qwen model, generation, and fixed-message likelihood scoring."""
from __future__ import annotations

import json
from pathlib import Path
import time

from prompt_format import main_token_ids

MODEL = "Qwen/Qwen2.5-7B-Instruct"
REVISION = "a09a35458c702b33eeacc393d103063234e8bc28"


class RestaurantModel:
    def __init__(self, output: Path):
        import torch
        import transformers
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self.torch = torch
        self.tokenizer = AutoTokenizer.from_pretrained(MODEL, revision=REVISION)
        self.llm = AutoModelForCausalLM.from_pretrained(
            MODEL, revision=REVISION, dtype=torch.bfloat16).to("cuda").eval()
        self.model, self.case = MODEL, "setup"
        self.path = output / "model_calls.jsonl"
        eos = self.llm.generation_config.eos_token_id
        self.eos = {eos} if isinstance(eos, int) else set(eos)
        self.info = {"model": MODEL, "revision": REVISION, "dtype": "bfloat16",
                     "torch": torch.__version__, "transformers": transformers.__version__,
                     "gpu": torch.cuda.get_device_name(0), "transport": "local-transformers"}

    def messages(self, messages: list[dict]) -> list[int]:
        if any(m["role"] == "system" for m in messages):
            return self.tokenizer.apply_chat_template(
                messages, tokenize=True, add_generation_prompt=True)
        return main_token_ids(self.tokenizer, messages)

    def log(self, row: dict) -> None:
        with self.path.open("a") as stream:
            stream.write(json.dumps(row) + "\n")


def score(model, messages, tokens):
    torch = model.torch
    prefix = model.messages(messages)
    ids = torch.tensor([prefix + tokens], device='cuda')
    started = time.monotonic()
    with torch.inference_mode():
        # Only target-position vocabulary logits are materialized. The context
        # is still prefetched in full, including the whole replacement history.
        logits = model.llm(ids, use_cache=False, logits_to_keep=len(tokens)+1).logits[0, :-1].float()
        lp = torch.log_softmax(logits, -1).gather(
            1, torch.tensor(tokens, device='cuda')[:, None]).squeeze(1).tolist()
    if len(lp) != len(tokens):
        raise ValueError('Teacher-forcing alignment failure')
    return {'logp': sum(lp), 'token_logprobs': lp, 'input_tokens': len(prefix),
            'elapsed_seconds': time.monotonic()-started}


def generate(model, messages, seed, limit=192):
    torch = model.torch
    torch.cuda.manual_seed_all(seed)
    ids = torch.tensor([model.messages(messages)], device='cuda')
    started = time.monotonic()
    with torch.inference_mode():
        out = model.llm.generate(ids, attention_mask=torch.ones_like(ids), do_sample=True,
                                 temperature=1.0, top_k=0, top_p=1.0,
                                 repetition_penalty=1.0, max_new_tokens=limit,
                                 pad_token_id=model.tokenizer.eos_token_id)
    tokens = out[0, ids.shape[1]:].tolist()
    row = {'case': model.case, 'role': 'matched-composer', 'messages': messages,
           'input_tokens': ids.shape[1],
           'token_ids': tokens, 'text': model.tokenizer.decode(tokens, skip_special_tokens=True),
           'stop': 'eos' if tokens and tokens[-1] in model.eos else 'length',
           'max_new_tokens': limit, 'seed': seed, 'temperature': 1.0,
           'top_k': 0, 'top_p': 1.0, 'actualModel': model.model,
           'elapsed_seconds': time.monotonic()-started}
    model.log(row)
    return row


def metrics(scores: list[dict], nuisance: dict | None = None) -> dict:
    spreads = [max(c)-min(c) for c in zip(*(r["token_logprobs"] for r in scores), strict=True)]
    peak = max(range(len(spreads)), key=spreads.__getitem__)
    values = [r["logp"] for r in scores]
    result = {"max_token_spread_nats": spreads[peak], "max_token_index": peak,
              "whole_message_spread_nats": max(values)-min(values)}
    if nuisance is not None:
        result["nuisance_difference_nats"] = abs(values[0]-nuisance["logp"])
    return result


def save(path: Path, value: dict) -> None:
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
    temp.replace(path)
