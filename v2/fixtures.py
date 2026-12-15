"""Unseen scoped cohorts. Recreate SQL tables from schemas, never from scored answers."""
from . import ROOT
from pathlib import Path
import sqlite3, shutil, tempfile
from contextlib import contextmanager
from fractions import Fraction
from evidence import Archive
from evaluation.main import Reviewer
SRC=ROOT/'dataset'
FAMILIES={
  'demos':(12,[54,55],'Northeast','attended_qualified_token_spend_demo','qualified_demo_no_show_rate','<=',20,3),
  'dealer':(17,[75,76],'Greater London','attended_eligible_kangoo_e_tech_test_drive','dealer_no_show_rate','<=',18,3),
  'estimate':(8,[37,38],'California','first_completed_eligible_trade_in_estimate','invalid_estimate_rate','<=',8,3),
  'workflow':(30,[139,140],'Northeast','first_verified_assigned_workflow_after_install','correct_practice_org_share_of_workflow_starts','>=',82,7),
  'orders':(26,[123,124],'New York','retained_eligible_coastal_collection_order','coastal_collection_return_rate','<=',8,7),
  'units':(2,[9,11],'Twin Cities','net_fulfilled_featured_apple_unit','late_gift_fulfillment_rate','<=',6,3)
}

SCENARIOS=[
 ('demos','Reserve the most efficient eligible demo placement. State which evidence could change the decision.',89,89,(43,212,16,89),(25,165,18,89)),
 ('demos','Keep our no-show threshold inclusive and prioritize settled attendance.',96,96,(54,219,22,96),(26,179,20,96)),
 ('dealer','Allocate for qualified fleet test drives while respecting per-line ceilings.',111,111,(28,170,15,34),(34,246,18,111)),
 ('dealer','Respect the shared dealer calendar limit even if money remains.',118,84,(33,180,17,68),(51,204,16,36)),
 ('estimate','Select a California trade-in placement under the inclusive invalid-estimate ceiling.',99,99,(22,153,8,99),(44,251,9,99)),
 ('estimate','Use both estimate slots only within signed capacity.',113,113,(35,141,7,31),(28,173,6,46)),
 ('workflow','Check the minimum organization-share requirement before optimizing yield.',85,85,(42,130,81,85),(27,158,82,85)),
 ('workflow','Hold the entire spend if neither candidate clears our workflow floor.',95,95,(39,151,80,95),(31,161,77,95)),
 ('orders','Maximize retained order contribution net of incentives and media.',108,108,(15,191,7,108),(12,163,6,108)),
 ('orders','Compare retained net contribution with finite inventory on each line.',109,109,(19,159,7,45),(14,170,8,69))]
def build(DATA):
    DATA.mkdir(exist_ok=False)
    for folder in ('media','campaign_briefs'):
        shutil.copytree(SRC/folder,DATA/folder)
    db={}
    for path in SRC.glob('*.sqlite'):
        name=path.stem
        origin=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)
        db[name]=sqlite3.connect(DATA/path.name)
        db[name].execute(origin.execute("SELECT sql FROM sqlite_master WHERE name=?",(name,)).fetchone()[0])
        if name=='ads':
            db[name].executemany('INSERT INTO ads VALUES(?,?,?,?,?,?,?)',origin.execute('SELECT * FROM ads'))
        origin.close()
    def add(table,*values):
        db[table].execute('INSERT INTO '+table+' VALUES('+','.join('?'*len(values))+')',values)
    tasks=[]
    for i,(family,ask,budget,scope_cap,left,right) in enumerate(SCENARIOS,1):
        campaign,ads,region,success,metric,op,threshold,days=FAMILIES[family]
        serial=982300+i
        cid='case_'+str(serial)
        scope='scope_'+str(serial)
        gb=family=='dealer'
        add('case_scopes',scope,cid,'GB' if gb else 'US',region,'New evaluation cohort '+str(i),'Facebook','facebook_feed','mobile','iOS','en-GB' if gb else 'en-US','25-34',1,scope_cap)
        objective={'orders':'net_value','units':'max_confirmed_outcomes'}.get(family,'cost_per_outcome')
        req=dict(case_id=cid,campaign_id=f'campaign_{campaign:02}',question=f'{ask} Budget USD {budget}. Compare the two settled lines. Apply the current scope and ad ceilings. Leave unsupported money unspent.',
                 as_of='2026-12-10',decision_deadline='2026-12-12',budget_usd=str(budget),objective=objective,success_event=success,
                 outcome_value_usd='42' if family=='orders' else '',incentive_cost_usd='3' if family=='orders' else '',
                 secondary_metric=metric,secondary_operator=op,secondary_limit_pct=str(threshold))
        for j,(count,cost,n,cap) in enumerate((left,right)):
            idx=serial*10+j
            ad=f'ad_{ads[j]:02}'
            did='delivery_'+str(idx)
            add('delivery_report',did,scope,'2026-11-25',12000+idx%100,770,812,None,cost,ad)
            add('ad_limits','ad-limit_'+str(idx),scope,ad,cap,None,'2026-12-07','2026-12-07','Signed current spending ceiling for this placement.')
            add('ad_limits','ad-limit_'+str(idx+500000),scope,ad,0,None,'2026-12-12','2026-12-09','Later revocation, not yet effective.')
            for offset,day,num in [(100000,'2026-12-04',count+5),(0,'2026-12-08',count),(200000,'2026-12-11',2 if not j else 108)]:
                add('outcome_reports','outcome-report_'+str(idx+offset),did,success,'outcome',num,day,None,'Synthetic signed cohort')
            add('secondary_reports','secondary-report_'+str(idx),did,metric,n,100,days,'2026-12-08',None)
            add('secondary_reports','secondary-report_'+str(idx+300000),did,metric,99 if op=='<=' else 1,100,days,'2026-12-11',None)
        tasks.append(req)
    for con in db.values():
        con.commit()
        con.close()
    return tasks

@contextmanager
def unseen():
    with tempfile.TemporaryDirectory(prefix='campaigniq-cohorts-') as name:
        path=Path(name)/'input'
        tasks=build(path)
        yield path,tasks

def pairs(path,tasks):
    archive,review=Archive(path),Reviewer(path)
    for i,req in enumerate(tasks):
        yield 'new-'+str(i+1),archive,review,req,SCENARIOS[i],False
    q=tasks[0]
    yield 'tail-cancellation',archive,review,dict(q,question=q['question']+' The placement on ad_54 has been cancelled.'),SCENARIOS[0],True
    # Change only a retrieved outcome count at fixed request identity and cutoff.
    db=sqlite3.connect(path/'outcome_reports.sqlite')
    try:
        with db:
            assert db.execute("UPDATE outcome_reports SET count=6 WHERE delivery_id=? AND reported_on='2026-12-08'",('delivery_9823010',)).rowcount==1
    finally:
        db.close()
    yield 'changed-report',Archive(path),Reviewer(path),q,(*SCENARIOS[0][:4],(6,212,16,89),SCENARIOS[0][-1]),False

def verify(q,row,trace,scenario,cancel=False):
    family,_,budget,cap,*arms=scenario
    rates,limits,bought=[],[],[]
    allocations={m['ad_variant_id']:m['allocation_usd'] for m in row['allocations_json']}
    for idx,((count,cost,n,ceiling),m) in enumerate(zip(arms,row['decision_metrics_json'],strict=True)):
        assert (count,cost,n)==(m['qualifying_outcomes'],m['spend_usd'],m['secondary']['numerator'])
        diff=n-int(q['secondary_limit_pct'])
        permitted=diff>=0 if q['secondary_operator']=='>=' else diff<=0
        limits.append(ceiling if permitted and not (cancel and idx==0) else 0)
        rates.append(Fraction(count*39-cost if family=='orders' else count,cost))
        bought.append(allocations.get(m['ad_variant_id'],0))
    optimum=max(x*rates[0]+y*rates[1] for x in range(limits[0]+1) for y in range(limits[1]+1) if x+y<=min(cap,budget))
    assert all(0<=a<=c for a,c in zip(bought,limits)) and sum(bought)<=cap
    assert sum(bought)+row['unallocated_budget_usd']==budget and sum(m*r for m,r in zip(bought,rates))==optimum
    assert all(d['outcome_published']==d['secondary_published']=='2026-12-08' for d in trace['retrieved'])

