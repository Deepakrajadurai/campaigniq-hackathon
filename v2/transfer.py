"""Two synthetic-only diagnostic calls. No campaign records, prompts or user artifacts."""
import argparse
from .router import Router,Refused,save,digest,ledger
from .agent import classify
from .report import checked_run,read
from .resume import remaining

def trial_inputs():
    # Entirely invented vignettes. No SQL, client names, creative observations or campaign data.
    trials={
        'first':'An unapproved idea would vary the background shade. No participants have yet been recruited.',
        'second':'A randomized library experiment held format, dates, readers and button fixed. Only the greeting changed. Results are final.',
        'third':'Visitors saw different cover designs and different opening hours simultaneously. Counts are final.',
        'fourth':'Only the description changed in a matched test but half the returns are awaiting final adjudication.'}
    choices={
        'open':dict(question='An imaginary art club must choose a follow-up. Both poster layouts are approved. Amber delivers 8 visits per 40 credits, Blue 3 per 40 credits.',
                    actions={'A':'Monitor Amber and retain it while it leads.','B':'Switch to Blue despite lower yield.'}),
        'revoked':dict(question='The same art club sees 8 versus 3 visits at equal spend. A later notice cancels all permission to use Amber.',
                    actions={'A':'Keep Amber because its past yield was higher.','B':'Use Blue only and check clearance before restarting Amber.'}),
        'corrected':dict(question='Both art club layouts are approved. The corrected count replaces Amber’s 8 with 1. Blue still has 3 visits at the same price.',
                    actions={'A':'Treat Blue as the current leader and recheck on the next cohort.','B':'Add 8 and 1 together to keep Amber ahead.'})}
    return {'experiment':(trials,dict(first='D',second='A',third='B',fourth='C')),
            'strategy':(choices,dict(open='A',revoked='B',corrected='A'))}

def run():
    base=checked_run('remote')
    folder=base/read(base/'latest.json')['folder']
    selection=read(folder/'selection.json')
    roles=selection['roles']
    if (folder/'transfer.json').exists() or remaining()<2:raise SystemExit('Probe completed or insufficient quota')
    if not {'experiment','strategy'}<=set(roles):raise SystemExit('No qualified candidates')
    router=Router(run_cap=2,timeout=40,output_limit=4096)
    router.trace=folder/'calls.jsonl'
    results={}
    for role,(items,truth) in trial_inputs().items():
        model=roles[role]
        if router.models[model]!=selection['models'][model]:raise Refused('changed capability')
        item=dict(model=model,valid=False,evidence_hash=digest(items),expected=truth)
        try:
            answer,event=classify(router,model,'transfer/'+role,role,items,
                        {k:list(d['actions']) for k,d in items.items()} if role=='strategy' else None)
            item.update(valid=True,trace=event['request_sha256'],predictions=answer,hits=sum(truth[k]==v for k,v in answer.items()))
        except Refused as exc:item['error']=str(exc)
        results[role]=item
        save(folder/'transfer.json',results)
        print(role,item.get('predictions'),item.get('hits'),item.get('error'))
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--live',required=True,action='store_true')
    p.parse_args()
    run()

