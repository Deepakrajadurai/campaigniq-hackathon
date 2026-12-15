"""Fresh local inference for the matched controls and synthetic ablation."""
from . import ROOT,RESULTS
from .router import append,save,now,digest
from .fixtures import unseen,pairs,verify
from .controls import controls,metrics
from strategy import plan
from council import advise,audit_advice
from evaluation.semantic import SPEC
from local_models import servers,local_server
from pathlib import Path
from copy import deepcopy
import argparse,time,sys,contextlib

def measured(sink,fn,tag):
    def call(role,body):
        e=dict(utc=now(),trial=tag,role=role,attempt=1,request_hash=digest(body),ok=False)
        start=time.perf_counter()
        try:
            event=fn(role,body)
            e.update(event,ok=True)
            return event
        except Exception as exc:
            e.update(error=type(exc).__name__)
            raise
        finally:
            e['latency_ms']=round(1000*(time.perf_counter()-start),1)
            append(sink,e)
    return call

def run(folder,device,frozen):
    out=RESULTS/('local-'+str(time.time_ns()))
    out.mkdir()
    sink=out/'calls.jsonl'
    trials=controls(frozen)
    answers={}
    with local_server(folder,'auditor',device,SPEC) as fn:
        for x in trials:
            event=measured(sink,fn,x['id'])('auditor',x['body'])
            answers[x['id']]=event['response']
            append(out/'controls.jsonl',dict(id=x['id'],group=x['group'],expected=x['label'],prediction=event['response'],prompt_sha256=event['prompt_sha256']))
    report=metrics(trials,answers)
    print('Phi controls',report,flush=True)
    # From here, any attempts to read answers, review notes or scored requests fail.
    def deny(event,args):
        if event=='open' and Path(str(args[0])).name in {'output.csv','marketing_requests.csv','traces.jsonl','live_traces.jsonl','sample_output.csv','sample_requests.csv','semantic.jsonl','reviewed.json','findings.json','judge_controls.jsonl','evaluation.md'}:
            raise PermissionError('evaluation data blocked')
    sys.addaudithook(deny)
    base=[]
    with unseen() as (path,tasks),servers(folder,device) as fn:
        for tag,db,review,q,s,cancel in pairs(path,tasks):
            start=time.perf_counter()
            row,t=plan(db,q)
            ms=round((time.perf_counter()-start)*1000,2)
            review.check(q,row,t)
            verify(q,row,t,s,cancel)
            original=deepcopy(row)
            active,trace=advise(q,row,t,measured(sink,fn,tag))
            review.check(q,active,trace)
            verify(q,active,trace,s,cancel)
            assert all(original[k]==active[k] for k in row if k!='rationale')
            same=audit_advice(q,active,trace)
            base.append(dict(id=tag,request=q,baseline=original,deterministic_ms=ms,local=active,trace=trace,changed_by_reviewer=not same))
            append(out/'plans.jsonl',base[-1])
            print(tag,'checked',flush=True)
    assert len(base)==12 and base[0]['request']==base[-1]['request']
    assert base[0]['trace']['evidence_sha256']!=base[-1]['trace']['evidence_sha256']
    assert base[0]['trace']['decision']!=base[-1]['trace']['decision']
    assert len({x['trace']['council'][role]['prompt_sha256'] for x in base for role in ('reviewer','strategist')})==24
    save(out/'summary.json',dict(controls=report,trials=len(base),reviewer_changes=sum(x['changed_by_reviewer'] for x in base)))
    save(RESULTS/'local_run.json',dict(folder=out.name))
    print('Fresh local run',out.name)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--models',type=Path,required=True)
    p.add_argument('--frozen',type=Path,required=True)
    p.add_argument('--device')
    args=p.parse_args()
    run(args.models,args.device,args.frozen)

