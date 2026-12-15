"""Quota-bounded recovery and paired pilot. Preserve the first pass, including failures."""
from .benchmark import *
from .router import inspect_models,DAILY
from .report import checked_run,read
from .agent import TASKS
import shutil,sqlite3
from contextlib import closing

def remaining():
    with closing(sqlite3.connect(RESULTS/'.quota.sqlite')) as db:
        return DAILY-db.execute('SELECT count(*) FROM calls WHERE day=?',(now()[:10],)).fetchone()[0]

def probe(client,model,path):
    batch,fields,truth={}, {}, {}
    for role,tests in tasks().items():
        for k,(data,label) in tests.items():
            tag=role+'_'+k
            batch[tag]=data
            truth[tag]=label
            fields[tag]=list(TASKS[role][1] or data['actions'])
    system='Answer each independent item according to its key prefix. Return exactly one JSON object with all input keys, each mapped to an allowed letter. No prose. '+encode({r:TASKS[r][0] for r in tasks()})
    result={}
    record=dict(model=model,valid=False)
    try:
        prediction,event=client.call(model,'combined-role-probe',system,encode(batch),fields=fields)
        record.update(valid=True,prediction=prediction,trace=event['request_sha256'],actual=event['model'])
        for role in tasks():
            hits=sum(prediction[k]==v for k,v in truth.items() if k.startswith(role+'_'))
            result[role]=dict(hits=hits,total=len(tasks()[role]),schema=True,latency_ms=event['latency_ms'])
    except Refused as exc:
        record.update(error=str(exc))
    append(path/'combined.jsonl',record)
    print('Combined role check',model,record['valid'],flush=True)
    return result

def records(base):
    dirs=[base]+sorted(p for p in base.iterdir() if p.is_dir() and (p.name.startswith('extended-') or p.name.startswith('resume-')))
    return sorted([ev for p in dirs for ev in ledger(p/'calls.jsonl')],key=lambda e:e['sequence'])

def later(base):
    return [p for p in sorted(base.iterdir()) if p.is_dir() and (p.name.startswith('extended-') or p.name.startswith('resume-'))]

def paired(client,roles,scores,folder,models,device):
    # Matched scope-cap and no-eligible-line diagnostics only. No scored routing.
    if min(client.budget.left,remaining())<4 or client.closed:return
    eligible=[n for n,s in scores.items() if s.get('review',{}).get('valid')==24 and 'strategy' in s]
    if not eligible:return
    reviewer=roles.get('review') or max(eligible,key=lambda m:scores[m]['review']['accuracy'])
    other=[m for m in eligible if m!=reviewer]
    if other:
        strategist=max(other,key=lambda m:scores[m]['strategy']['hits'])
        pair=dict(strategy=strategist,review=reviewer)
    elif roles.get('investigator'):
        pair=dict(investigator=roles['investigator'],review=reviewer)
    else:return
    exploratory=not all(roles.get(k)==m for k,m in pair.items())
    print('Paired diagnostic',pair,'exploratory',exploratory,flush=True)
    with unseen() as (path,tasks_),servers(models,device) as local:
        for tag,db,review,q,scenario,cancel in pairs(path,tasks_):
            if tag not in ('new-4','new-8'):continue
            if min(client.budget.left,remaining())<4:return
            for mode in ('specialist','hybrid'):
                if client.closed:return
                fn=measured(folder/'hybrid_local.jsonl',local,tag) if mode=='hybrid' else None
                start=time.perf_counter()
                row,t=decide(db,q,review,mode=mode,router=client,roles=pair,local=fn,limit=2)
                verify(q,row,t['base_trace'],scenario,cancel)
                append(folder/'ablation.jsonl',dict(id=tag,mode=mode,output=row,trace=t,exploratory=exploratory,
                        latency_ms=round((time.perf_counter()-start)*1000,1)))
            if client.closed:return

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--live',action='store_true',required=True)
    p.add_argument('--models',type=Path,default=ROOT.parent/'.campaign-llm')
    p.add_argument('--device',default='Vulkan1')
    args=p.parse_args()
    base=checked_run('remote')
    if not base or remaining()<=0:raise SystemExit('No prior run or remaining quota')
    initial=read(base/'selection.json')
    if not (base/'starting_budget.json').exists():shutil.copyfile(RESULTS/'remote_budget.json',base/'starting_budget.json')
    client=Router(run_cap=remaining(),timeout=90,output_limit=4096)
    folder=base/('resume-'+str(time.time_ns()))
    folder.mkdir()
    client.trace=folder/'calls.jsonl'
    shutil.copyfile(RESULTS/'remote_budget.json',folder/'starting_budget.json')
    if not client.budget.left:raise SystemExit('No free quota confirmed')
    active=[n for n in ALLOW if n!=TOOL_MODEL and client.models[n]['usable'] and client.models[n]==initial['models'][n]]
    tests=controls(FROZEN)
    scores=read(base/'scores.json')
    done={}
    times={}
    for d in [base]+later(base):
        for rec in ledger(d/'screen.jsonl'):
            if rec['valid']:
                done[rec['model'],rec['group']]=rec
                times.setdefault(rec['model'],[]).append(rec['latency_ms'])
    # Complete the missing groups only. No replacement of any successful outcome.
    prior=records(base)
    # Retire a repeatedly throttled route for this run. Other free routes
    # remain subject to the same cooldown, account check and attempt ledger.
    retired={m for m in active if sum(e['requested']==m and e.get('http')==429 for e in prior)>=2}
    order=sorted(set(active)-retired,key=lambda m:((client.reasoning.get(m) or {}).get('mandatory',True),m))
    for model in order:
        for group in range(6):
            if (model,group) in done:continue
            if client.closed or not client.budget.left:break
            old=[e for e in prior if e['requested']==model and e['purpose']=='screen/'+str(group)]
            if any(e.get('max_tokens')==4096 and e.get('http')!=429 and
                   (e.get('reasoning_enabled') is False or e.get('reasoning_effort') is None) for e in old):continue
            items=tests[4*group:4*group+4]
            batch={'item'+str(i):x['prompt'] for i,x in enumerate(items)}
            rec=dict(model=model,ids=[x['id'] for x in items],role='review',group=group,prior_attempts=len(old))
            rec=measured_vote(client,model,'screen/'+str(group),'review',batch,None,rec,folder/'screen.jsonl')
            if rec['valid']:
                done[model,group]=rec
                times.setdefault(model,[]).append(rec['latency_ms'])
            print(model,group,rec['valid'],rec.get('error',''),flush=True)
            if rec.get('error') in ('shared daily stop','shared quota exhausted'):
                client.closed=True
                break
            if rec.get('error') in ('incomplete completion','TimeoutError','HTTP 400') and not times.get(model):break
    for name in active:
        predictions={}
        for (m,g),r in done.items():
            if name==m:predictions.update({x:r['prediction']['item'+str(i)] for i,x in enumerate(r['ids'])})
        result=metrics(tests,predictions)
        result.update(status='COMPLETE' if result['valid']==24 else 'INCOMPLETE',batch=4,
                      calls_valid=len(times.get(name,[])),latency_ms=median(times[name]) if name in times else None)
        scores[name]['review']=result
        print('Coverage',name,result['valid'],result['correct'],flush=True)
    for d in later(base):
        if (d/'scores.json').exists() and d.name.startswith('resume-'):
            for m,s in read(d/'scores.json').items():
                if m in scores:scores[m].update({k:v for k,v in s.items() if k not in ('review','investigator')})
    for name in sorted(order,key=lambda n:-scores[n]['review']['valid']):
        if client.closed or not client.budget.left:break
        if scores[name]['review']['calls_valid'] and 'strategy' not in scores[name]:
            scores[name].update(probe(client,name,folder))
    roles=assign(scores)
    save(folder/'scores.json',scores)
    save(folder/'selection.json',dict(utc=now(),version=VERSION,models=client.models,scores_sha256=digest(scores),roles=roles))
    save(base/'latest.json',dict(folder=folder.name))
    print('Qualified',roles,'remaining',remaining(),flush=True)
    if not any((d/'ablation.jsonl').exists() for d in [base]+later(base)):
        paired(client,roles,scores,folder,args.models,args.device)

if __name__=='__main__':main()

