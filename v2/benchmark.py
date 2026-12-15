"""Live benchmark runner. No answer traces are used to choose a response."""
from pathlib import Path
from statistics import median
import argparse, time, json, math
from . import RESULTS,ROOT
from .router import Router,Refused,TOOL_MODEL,ALLOW,append,save,now,digest,encode,ledger,VERSION
from .controls import controls,metrics
from .agent import classify,TOOL_SCHEMA,TOOL_POLICY,investigate,decide
from .fixtures import unseen,pairs,verify
from evidence import Archive,DATA,rows
from local_models import servers
from .local import measured
from .qualify import tasks,tool_questions

FROZEN=ROOT.parent/'hackerrank-orchestrate-december26-main'
def measured_vote(router,model,purpose,role,items,choices,record,path):
    try:
        answer,event=classify(router,model,purpose,role,items,choices,binding=digest(items))
        record.update(prediction=answer,actual=event['model'],valid=True,latency_ms=event['latency_ms'],
                      trace=event['request_sha256'],response_mode=event['mode'])
    except Refused as exc:
        record.update(valid=False,error=str(exc),prediction={})
    append(path,record)
    return record

def screen(router,model,trials,folder,batch=4):
    answers={}
    events=[]
    for start in range(0,len(trials),batch):
        group=trials[start:start+batch]
        items={'item'+str(i):x['prompt'] for i,x in enumerate(group)}
        rec=dict(model=model,ids=[x['id'] for x in group],role='review',group=start//batch)
        rec=measured_vote(router,model,'screen/'+str(start//batch),'review',items,None,rec,folder/'screen.jsonl')
        events.append(rec)
        for key,x in zip(items,group):
            if key in rec['prediction']:answers[x['id']]=rec['prediction'][key]
        print('Screen',model,start+1,'valid',rec['valid'],rec.get('error',''),flush=True)
        if getattr(router,'closed',False):break
    score=metrics(trials,answers)
    times=[x['latency_ms'] for x in events if x['valid']]
    score.update(latency_ms=median(times) if times else None,batch=batch,
                 calls_valid=len(times),status='COMPLETE' if len(answers)==len(trials) else 'INCOMPLETE')
    return score

def specialist_tests(router,model,folder):
    summary={}
    for role,tests in tasks().items():
        items={k:case for k,(case,label) in tests.items()}
        labels={k:label for k,(case,label) in tests.items()}
        choices={k:list(item['actions']) for k,item in items.items()} if role=='strategy' else None
        rec=measured_vote(router,model,'probe/'+role,role,items,choices,dict(model=model,role=role),
                          folder/'role_probes.jsonl')
        score=sum(rec['prediction'].get(k)==v for k,v in labels.items())
        summary[role]=dict(hits=score,total=len(labels),schema=rec['valid'],latency_ms=rec.get('latency_ms'))
        print('Probe',model,role,score,'/',len(labels),flush=True)
    return summary

def tool_test(router,folder):
    # The model receives only a task and the tool definitions, never a case ID.
    archive=Archive(DATA)
    source=next(q for q in rows(DATA/'marketing_requests.csv') if q['case_id']=='case_246')
    results=[]
    for i,(prompt,expected) in enumerate(tool_questions()):
        rec=dict(utc=now(),role='investigator',model=TOOL_MODEL,prompt=prompt,expected=expected,valid=False,correct=False)
        try:
            chosen,e=router.call(TOOL_MODEL,'tool/'+str(i),TOOL_POLICY,prompt,tools=TOOL_SCHEMA)
            data=investigate(archive,source,chosen)
            rec.update(valid=True,correct=chosen==expected,actual=e['model'],latency_ms=e['latency_ms'],
                       response=chosen,tool_result=data,trace=e['request_sha256'])
        except Refused as exc:rec['error']=str(exc)
        append(folder/'tool_probes.jsonl',rec)
        results.append(rec)
        print('Tool',i,rec['correct'],rec.get('error',''),flush=True)
    times=[r['latency_ms'] for r in results if r['valid']]
    return dict(hits=sum(r['correct'] for r in results),total=len(results),schema=len(times)/len(results),
                latency_ms=median(times) if times else None)

def retain_validated(roles,transfer):
    """Additional independent items can disqualify an initially eligible specialist."""
    return {role:name for role,name in roles.items() if role not in transfer or (
        transfer[role].get('model')==name and transfer[role].get('valid') and
        transfer[role].get('expected') and transfer[role]['expected']==transfer[role].get('predictions'))}

def assign(scores):
    """Predeclared small-screen gates. An empty roster is a valid result."""
    qualified={}
    for name,s in scores.items():
        review=s.get('review',{})
        if (review.get('status')=='COMPLETE' and review.get('schema')==1 and review.get('accuracy',0)>=.85
              and review.get('original',0)>=.90 and review.get('unseen',0)>=.80 and review.get('false_positive')==0
              and not review.get('abstained')):
            qualified[name]=review
    roles={}
    if qualified:
        roles['review']=min(qualified,key=lambda m:(-qualified[m]['accuracy'],qualified[m]['latency_ms']))
    for role in ('request','strategy','experiment','investigator'):
        eligible=[]
        for name,s in scores.items():
            r=s.get(role)
            if (r and name!=roles.get('review') and r.get('schema')==1 and r['total']>=4 and r['hits']==r['total']):
                eligible.append((r['latency_ms'],name))
        if eligible: roles[role]=min(eligible)[1]
    return roles

def bench(router,folder,frozen):
    trials=controls(frozen)
    save(folder/'hidden_labels.json',[{k:x[k] for k in ('id','group','label')} for x in trials])
    scores={}
    for name in (TOOL_MODEL,*(n for n in ALLOW if n!=TOOL_MODEL)):
        cap=router.models[name]
        if not cap['usable']:continue
        if name==TOOL_MODEL:
            if cap['tools']:scores[name]={'investigator':tool_test(router,folder)}
        else:
            review=screen(router,name,trials,folder)
            scores[name]=dict(review=review)
        save(folder/'scores.json',scores)
        if router.closed:break
    # Cover all available screens before spending quota on secondary probes.
    for name in scores:
        if router.closed or not router.budget.left:break
        if scores[name].get('review',{}).get('calls_valid'):
            scores[name].update(specialist_tests(router,name,folder))
            save(folder/'scores.json',scores)
    save(folder/'scores.json',scores)
    roles=assign(scores)
    save(folder/'selection.json',dict(utc=now(),version=VERSION,models=router.models,
         scores_sha256=digest(scores),roles=roles))
    return roles

def ablate(router,roles,folder,models,device):
    if 'review' not in roles or len(roles)<2:
        print('No independently qualified specialist configuration. No remote agent claim.')
        return
    # Matched new cohorts for both arms. Reserve live slots for complex branches.
    with unseen() as (path,tasks_),servers(models,device) as local:
        for tag,db,review,q,scenario,cancel in pairs(path,tasks_):
            for mode in ('specialist','hybrid'):
                rem=router.budget.left
                fn=measured(folder/'hybrid_local.jsonl',local,tag) if mode=='hybrid' else None
                start=time.perf_counter()
                row,t=decide(db,q,review,mode=mode,router=router,roles=roles,local=fn,limit=min(rem,3))
                verify(q,row,t['base_trace'],scenario,cancel)
                append(folder/'ablation.jsonl',dict(id=tag,mode=mode,output=row,trace=t,
                       latency_ms=round((time.perf_counter()-start)*1000,2)))
    print('Matched ablation recorded. Inspect attempted versus completed decisions.')

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--live',action='store_true',required=True)
    p.add_argument('--max-calls',type=int,default=32)
    p.add_argument('--frozen',type=Path,default=FROZEN)
    p.add_argument('--models',type=Path,default=ROOT.parent/'.campaign-llm')
    p.add_argument('--device',default='Vulkan1')
    args=p.parse_args()
    if not 1<=args.max_calls<=40:p.error('use 1–40 shared attempts')
    folder=RESULTS/('openrouter-'+str(time.time_ns()))
    folder.mkdir()
    try:
        router=Router(run_cap=args.max_calls)
        router.trace=folder/'calls.jsonl'
        roles=bench(router,folder,args.frozen)
        if router.budget.left and not router.closed:ablate(router,roles,folder,args.models,args.device)
        save(RESULTS/'remote_run.json',dict(folder=folder.name))
        print('Measured assignments',roles)
    except (Refused,OSError) as exc:
        error=str(exc) if isinstance(exc,Refused) else type(exc).__name__
        save(folder/'blocked.json',dict(utc=now(),reason=error))
        raise SystemExit(error)
if __name__=='__main__':main()

