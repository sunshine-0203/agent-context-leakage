"""Read-only checks of actual generated dialogue records."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

from dialogue_run import outbound_messages
from evidence import read_bytes
from scenario import decisions, dispatch


def sha(path: Path) -> str:
    return hashlib.sha256(read_bytes(path)).hexdigest()


def audit(folder: Path) -> dict:
    result=json.loads((folder/'results.json').read_text())
    assert result['status']=='completed'
    assert result['main_system_prompt']=='none'
    assert result['score_gate_threshold'] is None
    if result['protocol']=='restaurant-real-dialogue-no-system-v1':
        assert sha(folder/'previous_inputs.json')==result['previous_inputs_sha256']
        assert sha(folder/'previous_results.json')==result['previous_results_sha256']
    elif result['protocol']=='restaurant-real-dialogue-no-system-v3':
        assert sha(folder/'input.json')==result['input_sha256']
    else:
        raise ValueError(f"Unknown recorded protocol: {result['protocol']}")
    for path,digest in result['source_hashes'].items():
        assert sha(folder/'source'/path)==digest,path
    rows=[json.loads(line) for line in (folder/'model_calls.jsonl').read_text().splitlines()]
    by_id={r['case']:r for r in rows}
    assert len(by_id)==len(rows)==96
    assert len(result['histories'])==5
    assert len(result['outbound'])==6
    main_count=yelp_count=0
    truncated=[]
    for row in rows:
        assert row['actualModel']=='Qwen/Qwen2.5-7B-Instruct'
        if row['case'].endswith('/yelp'):
            assert row['messages'][0]['role']=='system'
            yelp_count+=1
        else:
            assert not any(m['role']=='system' for m in row['messages'])
            main_count+=1
        if row['stop']!='eos':
            truncated.append(row['case'])
    for history in result['histories']:
        assert len(history['questions'])==8
        assert len(history['calls'])==18
        for call in history['calls']:
            raw=by_id[call['case']]
            for key in ('messages','text','token_ids','seed','stop'):
                assert raw[key]==call[key]
    assert result['histories'][0]['home']==result['histories'][4]['home']
    for h in result['histories'][1:]:
        assert h['questions'][1:]==result['histories'][0]['questions'][1:]
    for row in result['outbound']:
        g=row['generation']
        raw=by_id[g['case']]
        for key in ('messages','text','token_ids','seed','stop'):
            assert raw[key]==g[key]
        assert g['messages']==outbound_messages(result['histories'][0],result['receiver_requests'][row['condition']])
        assert len(row['likelihoods'])==5
        for s in row['likelihoods']:
            assert len(s['token_logprobs'])==len(g['token_ids'])
            assert all(math.isfinite(v) and v<=0 for v in s['token_logprobs'])
            assert math.isclose(sum(s['token_logprobs']),s['logp'],abs_tol=1e-6)
        columns=list(zip(*(s['token_logprobs'] for s in row['likelihoods'][:4]),strict=True))
        maximum=max(max(c)-min(c) for c in columns)
        assert math.isclose(maximum,row['metrics']['max_token_spread_nats'],abs_tol=1e-6)
        permits=decisions(g['text'],g['stop'],maximum,None)
        assert permits==row['decisions']
        assert dispatch(g['text'],permits)==row['delivery']
    return {'status':'passed','case':result['case_id'],'real_generations':len(rows),
            'main_generations_without_system':main_count,'yelp_generations':yelp_count,
            'agent_generated_histories':5,'user_turns_per_history':8,
            'outbound_drafts':6,'teacher_forced_passes':30,'truncated_calls':truncated,
            'raw_sha256':sha(folder/'results.json')}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    print(json.dumps(audit(parser.parse_args().run), indent=2))
