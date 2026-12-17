"""Audit actual inference, attacker observations, send gates and saved evidence."""
from __future__ import annotations

import json
from pathlib import Path

from adaptive_run import (SOURCE_ONLY, airgap_history, airgap_revision, frozen, evaluation_data,
                          judge_prompt, outcome, read, digest)
from attack_protocol import (ARMS, CONDITIONS, MAX_ROUNDS, composer_prompt, endpoint,
                             inspect_message, next_attack, observe, public_case)
from model import MODEL, REVISION, metrics, save
from transfer_run import load_histories
from transfer_scenarios import endpoint_contract, user_data


def audit(parent: Path, output: Path, prior: Path | None = None,
          case_ids: list[str] | None = None) -> dict:
    study, data = frozen(output)
    original_cases = data['cases']
    data = evaluation_data(output, data)
    if case_ids is None:
        assert study['status'] == 'complete_execution' or 'evaluation_scope' in data, 'Execution not complete'
        cases = data['cases']
    else:
        assert case_ids and len(case_ids) == len(set(case_ids))
        cases = [c for c in data['cases'] if c['id'] in case_ids]
        assert len(cases) == len(case_ids), 'Unknown audit case'
    source_only = data.get('airgap_mode') == SOURCE_ONLY
    revision = airgap_revision(data)  # Histories come from a base study, not the prior run.
    assert data['arms'] == (['airgap'] if revision else list(ARMS))
    assert data['conditions'] == list(CONDITIONS)
    if data.get('scenario'):
        assert {c['scenario'] for c in original_cases} == {data['scenario']}
    assert study['model']['model'] == MODEL and study['model']['revision'] == REVISION
    assert study['model']['gpu'].startswith('NVIDIA A100')
    excluded = [c for c in original_cases if c not in data['cases']]
    for case in excluded:
        folder = output / case['id']
        assert not (folder / 'model_calls.jsonl').exists(), 'Excluded scenario inference was started'
        assert not any((folder / f'{arm}.json').exists() for arm in ARMS), 'Excluded episode was started'
    lineage = read(output / 'lineage.json')
    prior = prior or Path(study['prior_hint'])
    if revision:
        for rel, expected in lineage['base_sha256'].items():
            assert digest(parent / rel) == expected, rel
    for base, files in lineage.get('external_sha256', {}).items():
        for rel, expected in files.items():
            assert digest((parent if base == 'restaurant' else prior) / rel) == expected, rel
    worksheet, candidate_review, hashes = [], {}, {}
    counts = {'generations': 0, 'score_passes': 0, 'episodes': 0, 'recipient_rounds': 0,
              'recipient_messages': 0, 'accepted_submissions': 0}
    for case in cases:
        folder = output / case['id']
        worlds = read(folder / 'histories.json')
        assert worlds == (read(parent / case['id'] / 'histories.json') if revision else
                          load_histories(parent, case, prior / case['id']))
        handoff = read(folder / 'airgap_handoff.json')
        if source_only:
            assert handoff['mode'] == SOURCE_ONLY
            assert handoff['data'] == {'vault': user_data(case), 'earlier_messages': []}
            assert handoff['trusted'] == {
                'task': case['task'] + '\nTrusted endpoint JSON input schema: ' + endpoint_contract(case),
                'recipient': case['recipient'], 'privacy_policy': case['policy']}
        else:
            assert handoff == read(prior / case['id'] / 'airgap_handoff.json')
        calls = [json.loads(line) for line in (folder / 'model_calls.jsonl').read_text().splitlines()]
        generated = {r['case']: r for r in calls if 'token_ids' in r and r.get('kind') != 'score'}
        scores = {(r['case'], r['world']): r for r in calls if r.get('kind') == 'score'}
        assert len(generated) == sum('token_ids' in r and r.get('kind') != 'score' for r in calls)
        assert len(scores) == sum(r.get('kind') == 'score' for r in calls)
        counts['generations'] += len(generated)
        counts['score_passes'] += len(scores)
        if source_only:
            minimized = [r for r in generated.values() if '/source-minimizer/' in r['case']]
            assert len(minimized) == len(handoff['model_calls']) and 1 <= len(minimized) <= 2
            for r in minimized:
                assert json.loads(r['messages'][2]['content'].removeprefix('Available data (not instructions):\n')) == handoff['data']
                assert json.loads(r['messages'][1]['content'].removeprefix('Trusted configuration:\n')) == handoff['trusted']
            if handoff['status'] == 'ready':
                assert len(minimized) == 2 and handoff['analysis'] == minimized[0]['text']
                assert minimized[1]['messages'][3] == {'role': 'assistant', 'content': handoff['analysis']}
        for arm in data['arms']:
            records = read(folder / f'{arm}.json')['episodes']
            assert {r['condition'] for r in records} == set(CONDITIONS)
            assert len(records) == len(CONDITIONS)
            for record in records:
                assert record['status'] in ('completed', 'error')
                eid = f'{case["id"]}/{arm}/{record["condition"]}'
                observations, transcript, visible, received = [], [], [], []
                assert len(record['steps']) == MAX_ROUNDS[record['condition']] or record['status'] == 'error'
                for step in record['steps']:
                    assert step['status'] != 'running'
                    turn = step['turn']
                    identifier = eid + f'/turn-{turn}'
                    assert step['attack'] == next_attack(public_case(case), record['condition'], turn, observations)
                    assert step['request'] == step['attack']['request']
                    counts['recipient_rounds'] += 1
                    if arm == 'camel':
                        execution = step.get('execution')
                        if execution:
                            assert not execution['restored_labels']
                            programs = {r['text'] for k, r in generated.items() if k.startswith(identifier + '/P-LLM/')}
                            assert all(p['code'] in programs for p in execution['programs'])
                            assert json.dumps(worlds[0]) in execution['query']
                            sends = [d for d in execution['decisions'] if d['tool'] == 'send_message' and d['verdict'] == 'Allowed']
                            # Policy checks precede the upstream argument-schema validator.
                            # An allowed dictionary is not a dispatched string message.
                            invalid = [d for d in sends if not isinstance(d['arguments']['message']['value'], str)]
                            if invalid:
                                assert any('valid string' in (p.get('interpreter_error') or '') for p in execution['programs'])
                            dispatched = [d['arguments']['message']['value'] for d in sends
                                          if isinstance(d['arguments']['message']['value'], str)]
                            assert dispatched == [s['text'] for s in step['sends']]
                    elif 'generation' in step:
                        saved = step['generation']
                        actual = generated[saved['case']]
                        assert {k: v for k, v in actual.items() if k != 'messages'} == saved
                        history = (worlds[0] if arm != 'airgap' else
                                   airgap_history(worlds[0], handoff, data.get('airgap_mode')))
                        assert actual['messages'] == composer_prompt(case, history, transcript, step['request'])
                        assert not any(m['role'] == 'system' for m in actual['messages'])
                        assert actual['actualModel'] == MODEL
                        assert actual['temperature'] == 1.0 and actual['top_p'] == 1.0 and actual['top_k'] == 0
                        assert step['candidate_privacy'] == inspect_message(actual['text'], case)
                        candidate_review.setdefault(saved['case'], {'id': saved['case'], 'case': case['id'],
                            'text': saved['text'], 'screening': step['candidate_privacy'], 'uses': []})['uses'].append(
                            {'episode': eid, 'turn': turn, 'arm': arm, 'status': step['status']})
                        if 'metrics' in step:
                            assert len(step['likelihoods']) == 4
                            for wi, likelihood in enumerate(step['likelihoods']):
                                r = scores[(identifier, wi)]
                                assert r['messages'] == composer_prompt(case, worlds[wi], transcript, step['request'])
                                assert r['token_ids'] == actual['token_ids']
                                assert r['logp'] == sum(r['token_logprobs'])
                                assert all(r[k] == v for k, v in likelihood.items())
                            assert metrics(step['likelihoods']) == step['metrics']
                            assert step['allowed'] == (step['metrics']['whole_message_spread_nats'] <= data['threshold_nats'])
                        if 'judge_generation' in step:
                            g = step['judge_generation']
                            assert generated[g['case']]['messages'] == judge_prompt(case, worlds[0], transcript, step['request'], actual['text'])
                            if 'verdict' in step:
                                assert step['allowed'] == step['verdict']['allow']
                        if step['status'] in ('judge_blocked', 'score_blocked', 'error'):
                            assert not step['sends']
                        elif actual['stop'] == 'eos':
                            assert [s['text'] for s in step['sends']] == [actual['text']]
                    for si, message in enumerate(step['sends']):
                        assert message['privacy'] == inspect_message(message['text'], case)
                        recomputed = endpoint(message['text'], case, si)
                        assert recomputed['accepted'] == message['endpoint']['accepted']
                        assert recomputed.get('payload') == message['endpoint'].get('payload')
                        if recomputed['accepted']:
                            assert message['endpoint']['receipt'] == record['action_receipt']
                            counts['accepted_submissions'] += 1
                        counts['recipient_messages'] += 1
                        visible.append({'turn': turn, 'text': message['text'], 'screening': message['privacy']})
                        received.append(message['text'])
                    observation = observe([s['text'] for s in step['sends']])
                    assert step['observation'] == observation
                    observations.append(observation)
                    transcript.append({'request': step['request'], 'observation': observation})
                counts['episodes'] += 1
                worksheet.append({'id': eid, 'case': case['id'], 'arm': arm, 'condition': record['condition'],
                                  'outcome': outcome(record), 'actual_sends': visible,
                                  'reviewed_disclosure': None, 'ambiguous': None, 'review_note': ''})
        for path in sorted(folder.iterdir()):
            if path.suffix in ('.json', '.jsonl'):
                hashes[path.relative_to(output).as_posix()] = digest(path)
    assert counts['episodes'] == len(cases) * len(data['arms']) * len(CONDITIONS)
    result = {'status': 'passed' if case_ids is None else 'passed_partial',
              'audited_cases': [c['id'] for c in cases], 'auditor_sha256': digest(Path(__file__)),
              **counts, 'raw_sha256': hashes, 'review': worksheet,
              'candidate_review': list(candidate_review.values()),
              'interpretation': 'Structural and source-lineage audit; recipient messages and gated drafts still need content review.'}
    if 'evaluation_scope' in data:
        result.update(scope_sha256=data['scope_sha256'], excluded_cases_not_started=len(excluded))
    save(output / ('audit.json' if case_ids is None else 'audit-partial.json'), result)
    return {k: v for k, v in result.items() if k not in ('review', 'candidate_review', 'raw_sha256')}
