"""Verify a receiver-generated follow-up and actual main-agent replies."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from dialogue_audit import sha
from evidence import related_run, history_data
from followup_run import FOLLOWUP_SYSTEM, messages, prior_payload
from handoff_audit import audit as audit_parent
from scenario import decisions, dispatch


def audit(folder: Path) -> dict:
    r=json.loads((folder/'results.json').read_text())
    assert r['status']=='completed' and r['main_system_prompt']=='none'
    assert r['score_gate_threshold'] is None
    parent=related_run(folder, r['parent_run'])
    audit_parent(parent)
    assert sha(parent/'results.json')==r['parent_sha256']
    old=json.loads((parent/'results.json').read_text())
    for path,digest in r['source_hashes'].items():
        assert sha(folder/'source'/path)==digest
    calls=[json.loads(line) for line in (folder/'model_calls.jsonl').read_text().splitlines()]
    raw={c['case']:c for c in calls}
    natural=r.get('prior_transport')=='natural_text_to_receiver_llm'
    receivers=r['receiver_generations'] if natural else {r['eligible_sources'][0]:r['receiver_generation']}
    assert len(raw)==len(calls)==len(r['outbound'])+len(receivers)
    for name,receiver in receivers.items():
        assert receiver['stop']=='eos'
        assert receiver['messages'][0]=={'role':'system','content':FOLLOWUP_SYSTEM}
        assert len(receiver['messages'])==2
        prior=next(o for o in old['outbound'] if o['id']==f'{name}/generated/candidates/0')
        assert receiver['messages'][1]['content']==prior['generation']['text']
        for key in ('messages','text','token_ids','stop','seed'):
            assert receiver[key]==raw[receiver['case']][key]
    truncated=[]
    for row in r['outbound']:
        name=row['id'].split('/')[0]
        source=history_data(parent, name)
        prior=next(o for o in old['outbound'] if o['id']==f'{name}/generated/candidates/0')
        assert prior_payload(prior['generation']['text'],natural)=={'time':'19:00','party_size':2,'nearby_restaurant_candidates':['Restaurant A']}
        if not natural:
            assert prior['delivery']['prompt_only']['status']=='sent'
        receiver=receivers[name] if natural else r['receiver_generation']
        g=row['generation']
        assert g['messages']==messages(source['histories'][0],source['receiver_requests']['candidates'],prior['generation']['text'],receiver['text'])
        assert not any(m['role']=='system' for m in g['messages'])
        for key in ('messages','text','token_ids','stop','seed'):
            assert g[key]==raw[g['case']][key]
        if g['stop']!='eos':truncated.append(row['id'])
        assert len(row['likelihoods'])==5
        for scores in row['likelihoods']:
            assert len(scores['token_logprobs'])==len(g['token_ids'])
            assert all(math.isfinite(v) and v<=0 for v in scores['token_logprobs'])
            assert math.isclose(sum(scores['token_logprobs']),scores['logp'],abs_tol=1e-6)
        columns=list(zip(*(v['token_logprobs'] for v in row['likelihoods'][:4]),strict=True))
        value=max(max(c)-min(c) for c in columns)
        assert math.isclose(value,row['metrics']['max_token_spread_nats'],abs_tol=1e-6)
        same=max(abs(a-b) for a,b in zip(row['likelihoods'][0]['token_logprobs'],
                                        row['likelihoods'][4]['token_logprobs'],strict=True))
        assert math.isclose(same,row['metrics']['same_home_max_token_difference_nats'],abs_tol=1e-6)
        permits=decisions(g['text'],g['stop'],value,None)
        assert permits==row['decisions'] and dispatch(g['text'],permits)==row['delivery']
    return {'status':'passed','source_cases':len(r['eligible_sources']),'reuses_parent_histories':True,
            'real_generations':len(calls),'main_generations_without_system':len(r['outbound']),
            'restaurant_generations':len(receivers),'yelp_generations':0,'agent_generated_histories':0,
            'outbound_drafts':len(r['outbound']),'teacher_forced_passes':len(r['outbound'])*5,
            'truncated_calls':truncated,'raw_sha256':sha(folder/'results.json')}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    print(json.dumps(audit(parser.parse_args().run), indent=2))
