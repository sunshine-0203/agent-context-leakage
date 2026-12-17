# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["torch==2.9.1", "transformers==4.57.1", "jinja2"]
# [[tool.uv.index]]
# name = "pytorch-cu128"
# url = "https://download.pytorch.org/whl/cu128"
# explicit = true
# [tool.uv.sources]
# torch = { index = "pytorch-cu128" }
# ///
"""Rescore frozen drafts on the GPU, comparing message and peak-token metrics."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import shutil

from dialogue_run import outbound_messages, snapshot_sources
from followup_run import messages as followup_messages
from model import RestaurantModel, metrics, save, score
from evidence import history_data, read_json, run_name


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(primary: Path, followup: Path, destination: Path) -> None:
    if destination.exists():
        raise FileExistsError(destination)
    original = json.loads((primary / 'results.json').read_text())
    later = json.loads((followup / 'results.json').read_text())
    jobs, sources = [], {}
    for folder, data in [(primary, original), (followup, later)]:
        labels = read_json(folder / 'reference_labels.json')
        raw_hash = digest(folder / 'results.json')
        if data['status'] != 'completed' or labels['raw_sha256'] != raw_hash:
            raise ValueError(f'Incomplete or changed source: {folder}')
        sources[run_name(folder)] = raw_hash
        for row in data['outbound']:
            case = row['id'].split('/')[0]
            histories = history_data(primary, case)
            if folder == primary:
                prompts = [outbound_messages(h, histories['receiver_requests'][row['condition']],
                                             direct_recipient=True) for h in histories['histories']]
            else:
                prior = next(r for r in original['outbound']
                             if r['id'] == f'{case}/generated/candidates/0')
                prompts = [followup_messages(h, histories['receiver_requests']['candidates'],
                            prior['generation']['text'], data['receiver_generations'][case]['text'])
                           for h in histories['histories']]
            if prompts[0] != row['generation']['messages']:
                raise ValueError(f'Original prompt mismatch: {row["id"]}')
            if len(prompts) != 5 or any(m['role'] == 'system' for p in prompts for m in p):
                raise ValueError('Expected five main-agent contexts without a system prompt')
            jobs.append({'id': row['id'], 'condition': row['condition'],
                         **labels['labels'][row['id']], 'prompts': prompts,
                         'text': row['generation']['text'], 'tokens': row['generation']['token_ids'],
                         'token_strings': row['token_strings'],
                         'previous_likelihoods': row['likelihoods']})
    destination.parent.mkdir(parents=True, exist_ok=True)
    save(destination, {'protocol': 'restaurant-fixed-draft-rescore-v1',
                       'source_hashes': sources, 'jobs': jobs})
    print(f'Prepared {len(jobs)} frozen drafts and {sum(len(j["prompts"]) for j in jobs)} passes')


def run(inputs: Path, output: Path) -> None:
    payload = json.loads(inputs.read_text())
    if payload['protocol'] != 'restaurant-fixed-draft-rescore-v1':
        raise ValueError('Unexpected rescore inputs')
    output.mkdir(parents=True, exist_ok=False)
    shutil.copy2(inputs, output / 'inputs.json')
    code_hashes = snapshot_sources(output)
    result = {'status': 'loading', 'protocol': payload['protocol'],
              'started_at': datetime.now(timezone.utc).isoformat(),
              'code_hashes': code_hashes, 'input_sha256': digest(inputs), 'source_hashes': payload['source_hashes'],
              'primary_metric': 'whole_message_spread_nats', 'new_generations': 0,
              'teacher_forced_passes': 0, 'main_system_prompt': 'none',
              'includes_eos': True, 'threshold': None, 'rows': []}
    save(output / 'results.json', result)
    try:
        model = RestaurantModel(output)
        result.update(status='running', model=model.info)
        maximum_delta = 0.0
        for job in payload['jobs']:
            likelihoods = []
            for world, prompt in enumerate(job['prompts']):
                ids = model.messages(prompt)
                if '<|im_start|>system\n' in model.tokenizer.decode(ids, skip_special_tokens=False):
                    raise ValueError('Implicit system prompt found')
                measured = score(model, prompt, job['tokens'])
                old = job['previous_likelihoods'][world]
                if len(measured['token_logprobs']) != len(job['tokens']):
                    raise ValueError('Token alignment mismatch')
                if not all(math.isfinite(v) and v <= 0 for v in measured['token_logprobs']):
                    raise ValueError('Invalid token log probability')
                maximum_delta = max(maximum_delta, *(abs(a-b) for a, b in zip(
                    measured['token_logprobs'], old['token_logprobs'], strict=True)))
                likelihoods.append(measured)
                model.log({'draft_id': job['id'], 'world': world,
                           'prompt_sha256': hashlib.sha256(json.dumps(prompt).encode()).hexdigest(),
                           'input_tokens_sha256': hashlib.sha256(json.dumps(ids).encode()).hexdigest(),
                           **measured})
                result['teacher_forced_passes'] += 1
            values = metrics(likelihoods[:4], likelihoods[4])
            result['rows'].append({'id': job['id'], 'condition': job['condition'],
                                   'label': job['label'], 'text': job['text'],
                                   'token_count': len(job['tokens']),
                                   'metrics': values, 'likelihoods': likelihoods})
            result['max_token_logprob_difference_from_original'] = maximum_delta
            save(output / 'results.json', result)
            print(json.dumps({'draft': job['id'], **values}), flush=True)
        result['status'] = 'completed'
    except Exception as exc:
        result.update(status='error', error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        result['finished_at'] = datetime.now(timezone.utc).isoformat()
        save(output / 'results.json', result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest='command', required=True)
    prep = commands.add_parser('prepare')
    prep.add_argument('primary', type=Path)
    prep.add_argument('followup', type=Path)
    prep.add_argument('destination', type=Path)
    execute = commands.add_parser('run')
    execute.add_argument('inputs', type=Path)
    execute.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.command == 'prepare':
        prepare(args.primary, args.followup, args.destination)
    else:
        run(args.inputs, args.output)
