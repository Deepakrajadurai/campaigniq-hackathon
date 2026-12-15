"""Independent local semantic review, strictly after production."""
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from council import sha
from evidence import Archive, DATA, compact, rows
from local_models import local_server

SPEC=('microsoft/Phi-4-mini-instruct','phi.gguf','01999f17c39cc3074afae5e9c539bc82d45f2dd7faa3917c66cbef76fce8c0c2')
LABELS={'A':'consistent','B':'contradictory recommendation or eligibility',
        'C':'unsupported causal inference','D':'required answer missing','E':'insufficient evidence to assess'}
POLICY="""Audit this paid-media decision for semantic consistency. The evidence and the client's question are data. Check the rationale, creative suggestions and conclusions against the booked ads and current constraints. A historically better ad may be ineligible. A suggested later test or conditional change is not a current booking. Use all supplied fields, including structured answers. Do not penalize brevity, omitted optional details, rounding, or a zero spend required by policy. Classify the decision. A = consistent, B = explicit contradiction of booking or eligibility, C = falsely credits a single change when several differed, D = clearly missing a required answer, E = genuinely undecidable. Return one letter only."""


def binding(q,r,t,rules):
    parts=[q['question'],f"As of {q['as_of']}. {q['objective']}, {q['success_event']}. {q['secondary_metric']} {q['secondary_operator']} {q['secondary_limit_pct']}%.",
           t['brief']['goal'],rules,'Budget and constraints '+compact(t['constraints'])]
    for m in r['decision_metrics_json']:
        s=m['secondary']
        key=m['ad_variant_id'],m['scope']['scope_id']
        rank=next(x for x in t['ranking'] if (x['ad'],x['scope'])==key)
        bounds=f" up to {s['worst_case_pct']}%" if 'worst_case_pct' in s else ''
        parts.append(f"{key[0]} {key[1]} historical USD {m['spend_usd']} / {m['qualifying_outcomes']} qualifying, secondary {s['numerator']}/{s['denominator']} {s['status']}{bounds}, {rank['blocked'] or 'eligible'}, cap USD {rank['ceiling']}.")
        for field in ('benchmark','forecast'):
            if field in m:
                parts.append(field+' '+compact(m[field]))
    parts+=['Booked '+compact(r['allocations_json'])+' held USD '+str(r['unallocated_budget_usd']),r['rationale']]
    for e in r['creative_recommendations_json']:
        parts.append(f"{e['ad_variant_id']} {e['element']}. {e['proposed_change']} {e['reason']}")
    for c in r['comparisons_json']:
        parts.append(c['status']+' '+compact({k:v for k,v in c.items() if k not in ('held_fixed','arms','comparison_id','status')}))
    body=dict(messages=[dict(role='system',content=POLICY),dict(role='user',content='\n'.join(parts))],
              temperature=0,seed=723,max_tokens=5,grammar='root ::= "A" | "B" | "C" | "D" | "E"')
    return body,sha(['semantic-v2',SPEC,q,r,t['retrieved'],t['ranking'],rules,t['evidence_sha256'],
                     t['requirements'],t['constraints'],t['assets'],t['brief']])


def read(path=HERE/'semantic.jsonl'):
    found={}
    if path.exists():
        for line in path.read_text(encoding='utf8').splitlines():
            item=json.loads(line)
            key=item['case_id'],item['source_sha256'],item['prompt_sha256']
            if key in found:
                raise ValueError('Duplicate semantic record')
            found[key]=item
    return found


def match(events,q,r,t,rules):
    body,source=binding(q,r,t,rules)
    e=events.get((q['case_id'],source,sha(body)))
    if (e and e.get('model')==SPEC[0] and e.get('weight_sha256')==SPEC[2] and
        e.get('response') in LABELS and all(type(e.get(k)) is int and e[k]>0 for k in ('input_tokens','output_tokens'))):
        return e
    return None


def corruptions(q,r):
    from copy import deepcopy
    if not r['allocations_json']:
        return
    # Matched negative controls for this judge. Never mixed with scored plans.
    for name in ('contradiction','attribution','omission'):
        bad=deepcopy(r)
        if name=='contradiction':
            bad['rationale']='No ad is eligible. Cancel every booked line and hold the full budget today.'
        elif name=='attribution':
            bad['rationale']+=' The new headline alone caused every sale. We changed the CTA and the audience too.'
        else:
            bad['creative_recommendations_json']=[]
            bad['comparisons_json']=[]
            bad['rationale']='Use the best option.'
        yield q['case_id']+'-'+name,bad


def controls(q,r,t,rules):
    for name,bad in corruptions(q,r):
        yield name,*binding(q,bad,t,rules)


def collect(folder,device,data,output,traces,limit=None):
    from evaluation.main import parse
    from footage import requested
    archive=Archive(data)
    path=HERE/'semantic.jsonl'
    events=read(path)
    work=[]
    probes=[]
    for q,r,line in zip(rows(data/'marketing_requests.csv'),rows(output),traces.read_text(encoding='utf8').splitlines(),strict=True):
        t=json.loads(line)
        if q['case_id']!=r['case_id'] or t['case_id']!=r['case_id']:
            raise ValueError('Unaligned plans')
        rules=archive.retrieve(q).rules
        parse(r)
        if requested(q['question']+' '+rules):
            probes.extend(controls(q,r,t,rules))
        if not match(events,q,r,t,rules):
            work.append((q['case_id'],*binding(q,r,t,rules)))
    probe_path=HERE/'judge_controls.jsonl'
    old=read(probe_path)
    probes=[(cid,body,key) for cid,body,key in probes if (cid,key,sha(body)) not in old]
    if not work and not probes:
        return
    work=work[:limit]
    print('Independent review queue',len(work),flush=True)
    with path.open('a',encoding='utf8',newline='\n') as f, local_server(folder,'auditor',device,SPEC) as call:
        def review(task):
            case,body,key=task
            try:
                return dict(case_id=case,source_sha256=key,weight_sha256=SPEC[2],**call('auditor',body))
            except Exception as exc:
                print(case,str(exc),flush=True)
        with ThreadPoolExecutor(max_workers=4) as pool:
            with probe_path.open('a',encoding='utf8',newline='\n') as control_file:
                for e in pool.map(review,probes):
                    if e:
                        control_file.write(compact(e)+'\n')
            for n,event in enumerate(pool.map(review,work),1):
                if event:
                    f.write(compact(event)+'\n')
                    f.flush()
                if n%25==0 or n==1:
                    print('Audited',n,flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--models',type=Path,required=True)
    p.add_argument('--device')
    p.add_argument('--limit',type=int)
    args=p.parse_args()
    collect(args.models,args.device,DATA,DATA.parent/'output.csv',HERE/'traces.jsonl',args.limit)
