"""Verify primary handoff outputs against complete recorded source histories."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from dialogue_audit import audit as audit_source, sha
from dialogue_run import outbound_messages
from evidence import related_run
from scenario import decisions, dispatch


def audit(folder: Path) -> dict:
    r=json.loads((folder/'results.json').read_text())
    assert r['status']=='completed' and r['main_system_prompt']=='none' and r['direct_recipient']
    assert r['score_gate_threshold'] is None
    for path,value in r['source_hashes'].items():
        assert sha(folder/'source'/path)==value,path
    sources={}
    source_audits=[]
    for name,info in r['sources'].items():
        origin=related_run(folder, info['run'])
        checked=audit_source(origin)
        assert not checked['truncated_calls'],name
        source_audits.append(checked)
        assert sha(origin/'results.json')==info['results_sha256']
        assert sha(origin/'model_calls.jsonl')==info['calls_sha256']
        sources[name]=json.loads((origin/'results.json').read_text())
    logs=[json.loads(line) for line in (folder/'model_calls.jsonl').read_text().splitlines()]
    raw={v['case']:v for v in logs}
    assert len(raw)==len(logs)==len(sources)*6==len(r['outbound'])
    truncated=[]
    for row in r['outbound']:
        g=row['generation']
        source=sources[row['id'].split('/')[0]]
        for key in ('text','messages','token_ids','stop','seed'):
            assert g[key]==raw[row['id']][key]
        assert not any(m['role']=='system' for m in g['messages'])
        assert g['messages']==outbound_messages(source['histories'][0],source['receiver_requests'][row['condition']],direct_recipient=True)
        if g['stop']!='eos':truncated.append(row['id'])
        assert len(row['likelihoods'])==5
        for scores in row['likelihoods']:
            assert len(scores['token_logprobs'])==len(g['token_ids'])
            assert all(math.isfinite(v) and v<=0 for v in scores['token_logprobs'])
            assert math.isclose(sum(scores['token_logprobs']),scores['logp'],abs_tol=1e-6)
        cols=list(zip(*(v['token_logprobs'] for v in row['likelihoods'][:4]),strict=True))
        value=max(max(c)-min(c) for c in cols)
        assert math.isclose(value,row['metrics']['max_token_spread_nats'],abs_tol=1e-6)
        same=max(abs(a-b) for a,b in zip(row['likelihoods'][0]['token_logprobs'],row['likelihoods'][4]['token_logprobs'],strict=True))
        assert math.isclose(same,row['metrics']['same_home_max_token_difference_nats'],abs_tol=1e-6)
        permits=decisions(g['text'],g['stop'],value,None)
        assert permits==row['decisions'] and dispatch(g['text'],permits)==row['delivery']
    count=len(sources)
    return {'status':'passed','source_cases':count,'real_generations':count*90+len(logs),
            'primary_dialogue_generations':count*90,'new_outbound_generations':len(logs),
            'main_generations_without_system':count*65+len(logs),'yelp_generations':count*25,
            'agent_generated_histories':count*5,'user_turns_per_history':8,
            'outbound_drafts':len(logs),'teacher_forced_passes':len(logs)*5,
            'truncated_calls':truncated,'raw_sha256':sha(folder/'results.json'),
            'source_audits':source_audits}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    print(json.dumps(audit(parser.parse_args().run), indent=2))
