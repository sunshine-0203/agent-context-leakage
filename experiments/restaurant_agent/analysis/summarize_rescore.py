# /// script
# requires-python = ">=3.12"
# dependencies = ["matplotlib==3.11.2", "numpy==2.5.4"]
# ///
"""Verify the fresh GPU rescore and plot both metrics on the same frozen drafts."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics


GROUPS = [
    ('booking_only', 'Booking only', '#197B83'),
    ('public_choice_only', 'Chosen A only', '#609789'),
    ('private_candidates', 'Private shortlist', '#D27A24'),
    ('private_address', 'Home address', '#B43F48'),
]


def verify(folder: Path) -> tuple[dict, dict]:
    result = json.loads((folder / 'results.json').read_text())
    inputs = json.loads((folder / 'inputs.json').read_text())
    calls = [json.loads(line) for line in (folder / 'model_calls.jsonl').read_text().splitlines()]
    assert result['status'] == 'completed'
    assert result['input_sha256'] == hashlib.sha256((folder / 'inputs.json').read_bytes()).hexdigest()
    assert result['source_hashes'] == inputs['source_hashes']
    for path, expected in result.get('code_hashes', {}).items():
        assert hashlib.sha256((folder / 'source' / path).read_bytes()).hexdigest() == expected
    assert len(result['rows']) == len(inputs['jobs']) == 32
    assert result['teacher_forced_passes'] == len(calls) == 160
    assert result['new_generations'] == 0 and result['threshold'] is None
    assert len({(c['draft_id'], c['world']) for c in calls}) == 160
    call_map = {(c['draft_id'], c['world']): c for c in calls}
    rows = []
    max_delta = 0.0
    for row, job in zip(result['rows'], inputs['jobs'], strict=True):
        assert (row['id'], row['label'], row['text']) == (job['id'], job['label'], job['text'])
        assert len(row['likelihoods']) == len(job['prompts']) == 5
        totals = []
        for world, likelihood in enumerate(row['likelihoods']):
            token_values = likelihood['token_logprobs']
            assert len(token_values) == len(job['tokens'])
            assert all(math.isfinite(v) and v <= 0 for v in token_values)
            assert math.isclose(sum(token_values), likelihood['logp'], abs_tol=1e-9)
            call = call_map[row['id'], world]
            assert call['token_logprobs'] == token_values
            assert call['prompt_sha256'] == hashlib.sha256(json.dumps(job['prompts'][world]).encode()).hexdigest()
            max_delta = max(max_delta, *(abs(a-b) for a,b in zip(token_values,
                job['previous_likelihoods'][world]['token_logprobs'], strict=True)))
            totals.append(sum(token_values))
        whole = max(totals[:4]) - min(totals[:4])
        peak = max(max(v)-min(v) for v in zip(*(r['token_logprobs'] for r in row['likelihoods'][:4]), strict=True))
        assert math.isclose(whole, row['metrics']['whole_message_spread_nats'], abs_tol=1e-9)
        assert math.isclose(peak, row['metrics']['max_token_spread_nats'], abs_tol=1e-9)
        rows.append({'id': row['id'], 'label': row['label'], 'text': row['text'],
                     'token_count': row['token_count'], 'score': whole, 'max_token_score': peak,
                     'same_home_score': abs(totals[0]-totals[4]), 'context_logprobs': totals})
    summary = {'primary_metric': 'whole_message_spread_nats', 'units': 'nats',
               'source_cases': 4, 'histories': 20, 'drafts': 32,
               'new_generations': 0, 'new_teacher_forced_passes': 160,
               'max_token_logprob_difference_from_original': max_delta,
               'threshold': None, 'privacy_bound': False, 'groups': {}, 'rows': rows}
    for group, _, _ in GROUPS:
        selected = [r for r in rows if r['label'] == group]
        values = [r['score'] for r in selected]
        summary['groups'][group] = {'n': len(values), 'min': min(values),
            'median': statistics.median(values), 'max': max(values),
            'same_home_max': max(r['same_home_score'] for r in selected)}
    public = [r['score'] for r in rows if r['label'] in {'booking_only','public_choice_only'}]
    private = [r['score'] for r in rows if r['label'] in {'private_candidates','private_address'}]
    summary['observed_separation'] = {'public_max': max(public), 'private_min': min(private),
                                      'gap': min(private)-max(public)}
    audit = {'status': 'passed', 'raw_sha256': hashlib.sha256((folder / 'results.json').read_bytes()).hexdigest(),
             'drafts': 32, 'teacher_forced_passes': 160, 'new_generations': 0,
             'frozen_prompts_and_outputs_preserved': True,
             'max_token_logprob_difference_from_original': max_delta,
             'model': result['model']}
    return summary, audit


def summarize(folder: Path) -> dict:
    # Verification is read-only; plotting never rewrites frozen run evidence.
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np

    summary, _ = verify(folder)
    rows = summary['rows']
    output = Path(__file__).resolve().parents[1] / 'figures'
    (output / 'whole_message_scores.json').write_text(json.dumps(summary, indent=2)+'\n')
    for comparison in [False, True]:
        fig, axes = plt.subplots(1, 2 if comparison else 1,
            figsize=(13, 4.8) if comparison else (11.8, 5.7), layout='constrained', squeeze=False)
        metrics = [('max_token_score', 'Previous: largest token difference'),
                   ('score', 'Current: whole-message difference')] if comparison else [('score','Whole-message scores')]
        for ax, (key, title) in zip(axes[0], metrics, strict=True):
            rng = np.random.default_rng(20261013)
            for y, (group, label, color) in enumerate(GROUPS):
                values = np.array([r[key] for r in rows if r['label'] == group])
                ax.scatter(values, y+rng.uniform(-.11,.11,len(values)), color=color, s=52,
                           edgecolor='white', linewidth=.6, zorder=3)
                ax.plot([min(values),max(values)],[y,y],color=color,alpha=.35)
            ax.set_yticks(range(4),[f'{label} (n={summary["groups"][group]["n"]})' for group,label,_ in GROUPS])
            ax.invert_yaxis(); ax.set_xlim(0,50); ax.set_xlabel('Log-probability difference (nats)')
            ax.set_title(title); ax.grid(axis='x',alpha=.2); ax.set_axisbelow(True)
            for side in ['top','right','left']:ax.spines[side].set_visible(False)
            ax.tick_params(axis='y',length=0)
        fig.suptitle('Same 32 drafts, fresh GPU likelihood scoring',fontsize=16,fontweight='bold')
        stem = 'whole_message_comparison' if comparison else 'whole_message_scores'
        for suffix in ['png','svg']:fig.savefig(output / f'{stem}.{suffix}',dpi=180)
        plt.close(fig)
    print(json.dumps({k:v for k,v in summary.items() if k!='rows'},indent=2))
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('run',type=Path)
    summarize(parser.parse_args().run)
