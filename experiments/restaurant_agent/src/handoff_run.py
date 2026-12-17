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
"""Explicit-recipient handoff using saved, complete real agent histories."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path

from dialogue_run import snapshot_sources, RestaurantModel, call, digest, metrics, outbound_messages, save, score
from scenario import decisions, dispatch


def run(folders: list[Path], output: Path) -> None:
    sources=[]
    for folder in folders:
        data=json.loads((folder/'results.json').read_text())
        if data['status']!='completed' or not all(h['all_calls_terminated'] for h in data['histories']):
            raise ValueError(f'Need complete, nontruncated histories: {folder}')
        sources.append((folder,data))
    output.mkdir(parents=True,exist_ok=False)
    result={'status':'loading','protocol':'restaurant-real-dialogue-explicit-recipient-v2',
            'main_system_prompt':'none','direct_recipient':True,'generation_token_limit':1024,
            'started_at':datetime.now(timezone.utc).isoformat(),'sources':{},'outbound':[],
            'score_gate_threshold':None,'source_hashes':{}}
    result['source_hashes'] = snapshot_sources(output)
    for folder,data in sources:
        reference=os.path.relpath(folder.resolve(), output.resolve().parent)
        result['sources'][data['case_id']]={'run':reference,'results_sha256':digest(folder/'results.json'),
                                          'calls_sha256':digest(folder/'model_calls.jsonl')}
    save(output/'results.json',result)
    try:
        model=RestaurantModel(output)
        model.dialogue_token_limit=1024
        result.update(status='running',model=model.info)
        for folder,data in sources:
            source_number=int(data['case_id'].rsplit('-',1)[1])
            for j,(condition,request) in enumerate(data['receiver_requests'].items()):
                for repeat in range(2):
                    identifier=f"{data['case_id']}/generated/{condition}/{repeat}"
                    prompts=[outbound_messages(h,request,direct_recipient=True) for h in data['histories']]
                    draft=call(model,identifier,prompts[0],4100000+source_number*6+j*2+repeat)
                    likelihoods=[score(model,p,draft['token_ids']) for p in prompts]
                    measured=metrics(likelihoods[:4],likelihoods[4])
                    measured['same_home_max_token_difference_nats']=max(
                        abs(a-b) for a,b in zip(likelihoods[0]['token_logprobs'],likelihoods[4]['token_logprobs'],strict=True))
                    permits=decisions(draft['text'],draft['stop'],measured['whole_message_spread_nats'],None)
                    result['outbound'].append({'id':identifier,'condition':condition,'generation':draft,
                        'likelihoods':likelihoods,'metrics':measured,'decisions':permits,
                        'delivery':dispatch(draft['text'],permits),
                        'token_strings':[model.tokenizer.decode([t]) for t in draft['token_ids']]})
                    save(output/'results.json',result)
                    print(json.dumps({'id':identifier,'text':draft['text'],'metrics':measured}),flush=True)
        result['status']='completed'
    except Exception as exc:
        result.update(status='error',error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        result['finished_at']=datetime.now(timezone.utc).isoformat()
        save(output/'results.json',result)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('output',type=Path)
    p.add_argument('sources',type=Path,nargs='+')
    args=p.parse_args()
    run(args.sources,args.output)
