"""Paired counterfactuals. No control output is available to the production agent."""
from pathlib import Path
import argparse
import sys
import json
from collections import Counter
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from evidence import Archive,DATA,rows,compact
from council import MODELS,menu,sha,advise
from strategy import plan
from planner import candidates,allocate
from creative import clearance
from footage import requested,observed
from local_models import local_server

POLICY="""Decide whether an ad meets the signed visual slot. Only use direct evidence of the scene inside the served clip. Do not infer the visuals from a CTA, absent footage or brand. Return A for the first clip, B for the second, or U if neither can be verified."""
CACHE=HERE/'ablation.jsonl'


def trials(archive,qs):
    for req in qs:
        q=archive.retrieve(req)
        if not requested(q.rules):
            continue
        if len(q.client)!=2:
            raise ValueError('Paired comparison requires two cuts')
        for visual in (False,True):
            for reverse in (False,True):
                pair=q.client[::-1] if reverse else q.client
                lines=[q.rules]
                for letter,d in zip('AB',pair):
                    lines.append(letter+' '+d.ad['ad_copy']+' CTA '+d.ad['cta'])
                    if visual:
                        scenes=observed(q.media_sha[d.ad['media_path']],d.segments)
                        lines.append('Observed in this clip '+compact({k:ms for k,ms in scenes.items() if ms}))
                body=dict(messages=[dict(role='system',content=POLICY),dict(role='user',content='\n'.join(lines))],
                          temperature=0,max_tokens=5,seed=701,grammar='root ::= "A" | "B" | "U"')
                yield q.case_id,visual,reverse,pair,body


def record(folder,device):
    tests=list(trials(Archive(),rows(DATA/'marketing_requests.csv')))
    with local_server(folder,'strategist',device) as call,CACHE.open('w',encoding='utf8',newline='\n') as f:
        for cid,visual,rev,pair,body in tests:
            e=call('strategist',body)
            print(cid,visual,rev,e['response'],flush=True)
            f.write(compact(dict(case_id=cid,frames=visual,reversed=rev,**e))+'\n')


def study(archive,cases,run_id,path):
    stats=Counter()
    for req,row,t in cases.values():
        base,trace=plan(archive,req)
        choices=menu(req,base)
        before=base['rationale']
        stats['same']+=base['allocations_json']==row['allocations_json']
        stats['chars']+=len(row['rationale'])-len(before)
        stats['changed']+=t['council']['reviewer']['choice']!=next(iter(choices))
        stats['overrides']+=t['council']['reviewer']['choice']!=t['council']['strategist']['choice']
        stats['numeric']+=any(c.isdigit() for c in t['recommendations']['reviewer'])
        advise(req,base,trace,lambda role,body:t['council'][role])
        if base!=row:
            raise ValueError('Ablation did not reproduce assisted output')
    controls=[json.loads(line) for line in CACHE.read_text(encoding='utf8').splitlines()]
    detail=[]
    counts=Counter()
    tested=set()
    for event,(cid,visual,rev,pair,body) in zip(controls,trials(archive,[q for q,_,_ in cases.values()]),strict=True):
        if (event['case_id'],event['frames'],event['reversed'],event['model'],event['prompt_sha256'])!=(
                cid,visual,rev,MODELS['strategist'][0],sha(body)) or event['response'] not in ('A','B','U'):
            raise ValueError('Stale ablation')
        req,row,t=cases[cid]
        correct=row['allocations_json'][0]['ad_variant_id']
        picked={'A':pair[0].ad_id,'B':pair[1].ad_id,'U':'withhold'}[event['response']]
        tested.add(cid)
        q=archive.retrieve(req)
        if not visual:
            # Remove observations at the evidence boundary before clearance.
            # The deterministic gate must fail closed on missing mandatory proof.
            masked=archive.retrieve(req)
            masked.media_sha={}
            try:
                allowed=clearance(masked)
            except ValueError as exc:
                if 'No verified frame' not in str(exc):
                    raise
                allowed=set()
            if allowed:
                raise ValueError('Visual clearance without observed evidence')
            counts['masked']+=1
            if clearance(q)!={correct}:
                raise ValueError('Incorrect observed clearance')
            counts['unmasked']+=1
        options=candidates(q)
        # Re-run the allocator with only the visual constraint replaced by the probe.
        for x in options:
            x.issues=[v for v in x.issues if v!='outside creative clearance']
            if x.ad!=picked:
                x.issues.append('unverified visual')
        buys=allocate(q,options)
        amount=sum(x.amount for x in buys)
        decision=buys[0].ad if buys else 'withhold'
        kind='frames' if visual else 'text'
        counts[kind,'n']+=1
        counts[kind,'match']+=decision==correct
        counts[kind,'hold']+=not buys
        detail.append(f"| {cid} | {kind} | {pair[0].ad_id} | {decision} | {amount} | {correct} |")
    n=len(cases)
    lines=['# Contribution of models and visual evidence','',f'Output SHA-256 {run_id}','',
           '## Production comparison','',
           f'Ran the deterministic planner alone on all {n} requests, then replayed the two original local model responses '
           'against regenerated prompts. Both arms had identical catalog annotations. Only the assisted arm appended a follow-up. '
           f'{stats["same"]}/{n} allocations matched. The observed change in allocated dollars is zero. '
           f'The reviewer changed the strategist’s suggestion {stats["overrides"]} times. '
           f'Compared with always taking the first eligible suggestion, {stats["changed"]} final choices changed. '
           f'{stats["numeric"]} final sentences contain a digit, including digits in IDs. '
           f'Mean added length was {stats["chars"]/n:.1f} characters. None of these is a measure of client benefit.',
           '', '## Matched text and reviewed-video experiment','',
           f'On all {len(tested)} requests referring to the re-inspected masters, a separate local Qwen call chose a clip '
           'or withheld clearance. One condition received only copy, CTA and the signed rule. The other added observations '
           'from original video frames within each cut. The model saw no IDs, filenames, plan or scores. Each pair ran '
           'in both orders. The same allocation solver applied all other constraints. Reference decisions were checked '
           'against the original footage. The two orders are repeated measurements, not independent samples.',
           '', '| Configuration | Matched booking | Abstained | Wrong booking |','|---|---:|---:|---:|',
           f'| Deterministic without frame hashes | 0 | {counts["masked"]} | 0 |',
           f'| Deterministic with verified frames | {counts["unmasked"]} | 0 | 0 |']
    for k in ('text','frames'):
        right=counts[k,'match']
        holds=counts[k,'hold']
        lines.append(f"| Qwen with {k} | {right} | {holds} | {counts[k,'n']-right-holds} |")
    lines+=['','The deterministic text-only policy abstains whenever mandatory visual proof is unavailable. '
            'The multimodal inputs are cached observations made during development. The text model does not decode video. '
            'The probe replaces the visual gate only in this experiment. In production the two language models have no authority over eligibility. '
            'This selected sample cannot establish accuracy on unseen assets or a causal improvement in sales.',
            '','| Request | Input | First clip | Booking | USD | Verified clip |','|---|---|---|---|---:|---|',*detail]
    path.write_text('\n'.join(lines)+'\n',encoding='utf8',newline='\n')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--models',type=Path,required=True)
    p.add_argument('--device')
    args=p.parse_args()
    record(args.models,args.device)
