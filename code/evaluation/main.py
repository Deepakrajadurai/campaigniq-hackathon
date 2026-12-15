"""Independent audit of serialized output and evidence traces, with sample calibration."""
import csv
import hashlib
import json
import math
import re
import sqlite3
import sys
from collections import defaultdict, Counter
from datetime import date, timedelta
from pathlib import Path
from decimal import Decimal as D
from fractions import Fraction

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from footage import requested,observed
from evidence import DATA, rows, compact, digest, Archive
from contract import restrictions,restriction_reason,inspect_asset
from creative import cue, lang, proof
from language import guard_name, threshold
from council import audit_advice
from evaluation.guards import verify_benchmark,verify_prices,verify_claims
from evaluation.mutations import mutations
from evaluation.reporting import describe,verdict,write_review
from types import SimpleNamespace


def require(ok, message):
    if not ok:
        raise ValueError(message)


def key(obj):
    return obj['ad_variant_id'],obj['scope']['scope_id']


def signature(row):
    return {key(x):x['allocation_usd'] for x in row['allocations_json']}


def parse(row):
    def invalid(s):
        raise ValueError('Non-finite JSON value '+s)
    for k in row:
        if k.endswith('_json'):
            cell=json.loads(row[k],parse_constant=invalid)
            require(isinstance(cell,list) and all(type(v) is dict for v in cell),k+' must contain objects')
            row[k]=cell
    row['unallocated_budget_usd']=float(row['unallocated_budget_usd'])
    return row


def calibrate(data, agent):
    samples={x['case_id']:parse(x) for x in rows(data/'sample_output.csv')}
    total=0
    for request in rows(data/'sample_marketing_requests.csv'):
        r,_=agent(request)
        s=samples[r['case_id']]
        require(signature(r)==signature(s) and r['unallocated_budget_usd']==s['unallocated_budget_usd'],
                'worked booking mismatch '+r['case_id'])
        actual={key(x):x for x in r['decision_metrics_json']}
        require(len(actual)==len(s['decision_metrics_json']),'sample placement count')
        for expected in s['decision_metrics_json']:
            total+=1
            for field in ('primary','secondary'):
                got=actual[key(expected)][field]
                require(all(got[k]==v for k,v in expected[field].items()),'sample '+field+' mismatch')
        for test in s['comparisons_json']:
            counterpart=next(t for t in r['comparisons_json'] if t['comparison_id']==test['comparison_id'])
            for k in ('estimated_cost_usd','available_for_test_usd','fits_budget','status'):
                if k in test:
                    require(counterpart[k]==test[k],'sample '+k+' mismatch')
    return len(samples),total


def verify_test(q, test):
    require(test['comparison_id'] is None and len(test['arms'])==2,'missing proposed arms')
    held=' '.join(test['held_fixed']).lower()
    require('offer' in held and 'spend' in held and 'cta' in held and len(test['varied'])==1,'test controls')
    rule=test['decision_rule']
    if 'exact workflow earlier' in q['question'] and 'Fold8' in q['question']:
        edit=test['varied'][0].lower()
        require('transfer' in edit and 'opening' in edit and 'order' in edit and
                'after' in test['arms'][0] and 'before' in test['arms'][1] and 'duration' in held,
                'workflow timing not isolated')
    if 'concrete cost-ownership example' in q['question']:
        require('chatbot' in test['varied'][0] and 'team' in test['varied'][0],'missing cost example')
    region=re.search(r'separate test slot in (.+?) using the balance',q['question'])
    if region:
        require(region[1].lower() in held,'wrong trial market')
    require(q['success_event'].replace('_',' ') in rule and q['secondary_metric'].replace('_',' ') in rule
            and q['secondary_operator'] in rule and f"{float(q['secondary_limit_pct']):g}%" in rule,'switch rule')


def check_action(req,row,trace,metrics,alloc):
    """Reconstruct numeric advice from the audited evidence using inequalities."""
    same=audit_advice(req,row,trace)
    event=trace['council']['reviewer']
    choice,note=event['choice'],event['response']
    if choice.startswith(('monitor_','repair_')):
        sid,ad=re.fullmatch(r'(?:monitor|repair)_(scope_\d+)_(ad_\d+)',choice).groups()
        sec=metrics[ad,sid]['secondary']
        number,base=map(int,re.search(r'(\d+) (?:or more |or fewer )?of (\d+)',note).groups())
        require(base==sec['denominator'] and sec['status']=='confirmed','advice cohort')
        ceiling=req['secondary_operator']=='<='
        def passes(value):
            limit=D(req['secondary_limit_pct'])*base
            return 100*value<=limit if ceiling else 100*value>=limit
        if choice.startswith('monitor_'):
            require((ad,sid) in alloc and not passes(number) and passes(number+(-1 if ceiling else 1))
                    and ('or more' if ceiling else 'or fewer') in note,'incorrect stop threshold')
        else:
            require((ad,sid) not in alloc and passes(number) and not passes(number+(1 if ceiling else -1))
                    and ('at most' if ceiling else 'at least') in note,'incorrect recovery threshold')
    elif choice=='yield':
        (ad,sid),=alloc
        rival=re.search(r'ad_\d+',note)[0]
        winner,other=metrics[ad,sid],metrics[rival,sid]
        count=int(re.search(r'need (\d+) qualifying',note)[1])
        target=winner['qualifying_outcomes']*D(str(other['spend_usd']))
        dollars=D(str(winner['spend_usd']))
        require((count-1)*dollars<=target<count*dollars and other['qualifying_outcomes']<count,'incorrect switch point')
    elif choice.startswith('breakeven_'):
        ad=choice.removeprefix('breakeven_')
        m=next(v for (a,_),v in metrics.items() if a==ad)
        amount=D(str(m['forecast']['reservation_usd']))
        value=D(str(m['contribution_per_outcome_usd']))-D(str(m['incentive_per_outcome_usd']))
        n=int(re.search(r'at least (\d+)',note)[1])
        require((n-1)*value<=amount<n*value,'incorrect contribution threshold')
    elif choice=='return' and req['objective']!='net_value':
        m=metrics[next(iter(alloc))]
        expected=100*m['qualifying_outcomes']/m['spend_usd']
        require(abs(float(re.search(r'yield of ([\d.]+)',note)[1])-expected)<=.000501,'incorrect yield')
    return 'Both models selected '+choice if same else 'Reviewer changed '+trace['council']['strategist']['choice']+' to '+choice


def optimal(lines, budget, scope_caps):
    """Independent integer knapsack over scope benefit curves. Separate from planner."""
    groups=defaultdict(list)
    for (ad,sid),(cap,score) in lines.items():
        if cap and score>0:
            groups[sid].append((cap,score))
    values=[0]
    for sid,offers in groups.items():
        # One entry per attainable dollar of local spend. Bounded convolution.
        size=min(scope_caps[sid],budget)
        local=[0]
        for cap,score in offers:
            local=[max(local[t-k]+score*k for k in range(max(0,t-len(local)+1),min(t,cap)+1))
                   for t in range(min(size,len(local)-1+cap)+1)]
        values=[max(values[t-k]+local[k] for k in range(max(0,t-len(values)+1),min(t,len(local)-1)+1))
                for t in range(min(budget,len(values)+len(local)-2)+1)]
    return max(values)


class Reviewer:
    """Reconstruct evidence from SQL, without using candidate scores or planner statuses."""
    def __init__(self,data):
        self.data=data
        self.archive=Archive(data)
        self.db=sqlite3.connect(':memory:',uri=True)
        self.db.row_factory=sqlite3.Row
        for f in sorted(data.glob('*.sqlite')):
            if f.stem not in ('ads','delivery_report','case_scopes','ab_tests','ad_limits',
                              'video_segment_metrics','outcome_reports','secondary_reports'):
                continue
            self.db.execute('ATTACH ? AS raw',(f.resolve().as_uri()+'?mode=ro',))
            self.db.execute(f'CREATE TABLE {f.stem} AS SELECT * FROM raw.{f.stem}')
            self.db.execute('DETACH raw')
        for t,k in [('case_scopes','case_id'),('delivery_report','scope_id'),('ads','ad_id'),
                    ('ad_limits','scope_id'),('outcome_reports','delivery_id'),('secondary_reports','delivery_id'),
                    ('video_segment_metrics','delivery_id'),('ab_tests','delivery_id')]:
            self.db.execute(f'CREATE INDEX idx_{t} ON {t}({k})')
        self.media=json.loads((HERE.parent/'assets.json').read_text(encoding='utf-8'))
        for name,value in self.media.items():
            require(digest(data/name)==value,'changed creative '+name)

    def sql(self,query,*args):
        return [dict(x) for x in self.db.execute(query,args)]

    def check(self,q,row,trace):
        cid=q['case_id']
        cutoff=q['as_of']
        text=q['question']
        policy=restrictions(q)
        require(trace.get('requirements')==policy,'stale client restrictions')
        budget=int(q['budget_usd'])
        balance=row['unallocated_budget_usd']
        guard=float(q['secondary_limit_pct'])
        exact=D(q['secondary_limit_pct'])
        op=q['secondary_operator']
        refs={r['source_id']:r['detail'] for r in row['evidence_refs_json']}
        require(row['rationale'].strip() and all(v.strip() for v in refs.values()),'missing justification')
        require(trace['case_id']==row['case_id']==cid and trace['as_of']==cutoff,'case scope')
        brief=self.data/'campaign_briefs'/trace['brief']['file']
        require(q['campaign_id'] in brief.read_text(encoding='utf8') and digest(brief)==trace['brief']['sha256'],'brief mismatch')
        require(trace['balance']==balance and trace['decision']==row['allocations_json']
                and set(trace['sources'])==set(refs),'trace differs from CSV')
        scopes=self.sql('SELECT * FROM case_scopes WHERE case_id=?',cid)
        require({s['scope_id'] for s in scopes}==set(trace['scopes']),'scope coverage')
        scope_caps={s['scope_id']:budget if s['max_spend_usd']==None else int(s['max_spend_usd']) for s in scopes}
        reference=next(iter(re.findall(r'delivery_\d+',text)),'')
        data=self.sql("""SELECT d.*,s.eligible,s.case_id,s.language,a.ad_source,a.campaign_id,a.media_path,a.cta,a.ad_copy
                         FROM delivery_report d JOIN case_scopes s USING(scope_id) JOIN ads a USING(ad_id)
                         WHERE (s.case_id=? OR d.delivery_id=?) AND d.delivery_date<=?""",cid,reference,cutoff)
        hist={r['delivery']:r for r in trace['retrieved']}
        require(len(hist)==len(trace['retrieved']) and set(hist)=={d['delivery_id'] for d in data},'delivery coverage')
        keys={cid,q['campaign_id']} | {s['scope_id'] for s in scopes}
        peers=self.sql("SELECT * FROM ads WHERE campaign_id=? AND ad_source='peer'",q['campaign_id'])
        used_peers={e['source_id'] for e in row['creative_recommendations_json']}
        # A requested comparative brief can discuss more than the chosen example.
        if 'brief for one new' in text:
            used_peers.update(trace['assets'])
        keys.update(a['ad_id'] for a in peers if a['ad_id'] in used_peers)
        joined=defaultdict(list)
        tests=defaultdict(list)
        reasons=[]
        for d in data:
            ad,sid,did=d['ad_id'],d['scope_id'],d['delivery_id']
            require(d['campaign_id']==q['campaign_id'] and (d['case_id']==cid or d['ad_source']=='peer'),'campaign mismatch')
            keys.update([ad,sid,did])
            require({did,sid}<=refs.keys(),'uncited delivery')
            require(hist[did]['ad']==ad and hist[did]['scope']==sid and hist[did]['source']==d['ad_source'],'ad join')
            require(trace['assets'][ad]==(d['media_path'] or '').splitlines(),'media path')
            for table,field,idfield in [('outcome_reports','out','report_id'),('secondary_reports','sec','report_id'),
                                        ('ab_tests','ab','comparison_id'),('video_segment_metrics','seg','segment_report_id')]:
                d[field]=self.sql(f'SELECT * FROM {table} WHERE delivery_id=? AND reported_on<=? ORDER BY reported_on DESC',did,cutoff)
                keys.update(z[idfield] for z in d[field])
            os=next((v for v in d['out'] if v['stage']=='outcome' and v['event']==q['success_event']
                     and 'Operational dashboard' not in (v['measurement_definition'] or '')),None)
            ss=next((v for v in d['sec'] if v['metric']==q['secondary_metric']),None)
            d['o'],d['s']=os,ss
            limits=self.sql("""SELECT * FROM ad_limits WHERE ad_id=? AND scope_id=? AND reported_on<=?
                               AND effective_on<=? ORDER BY effective_on DESC,reported_on DESC""",ad,sid,cutoff,cutoff)
            d['l']=limits[0] if limits else None
            if limits:
                keys.add(limits[0]['limit_id'])
            expected={'outcome':os and os['report_id'],'secondary':ss and ss['report_id'],
                      'limit':d['l'] and d['l']['limit_id'],'comparison':d['ab'] and d['ab'][0]['comparison_id'] or None}
            require(all(hist[did][k]==v for k,v in expected.items()),'stale or future snapshot')
            require(hist[did]['delivered']==d['delivery_date']<=cutoff and
                    hist[did]['outcome_published']==(os and os['reported_on']) and
                    hist[did]['secondary_published']==(ss and ss['reported_on']),'incorrect evidence date')
            require(len(hist[did]['segments'])==len(d['seg']) and
                    set(hist[did]['segments'])=={z['segment_report_id'] for z in d['seg']},'playback reports')
            for t in d['ab']:
                tests[t['comparison_id']].append((t['arm_id'],d))
            if d['eligible']==1 and d['ad_source']=='campaign':
                require(all(v in refs for v in expected.values() if v),'missing decision evidence')
                if not os or not ss:
                    require((ad,sid) not in signature(row),'missing decision evidence')
                require(ad in refs,'missing creative')
                joined[ad,sid].append(d)
                if limits:
                    reasons.append(limits[0]['reason'])
        require(refs.keys()<=keys,'unknown or unavailable reference or unrelated source')
        require(len(refs)==len(row['evidence_refs_json']),'duplicate reference')
        inspected=trace['inspected']
        require(all(item['tool']=='Archive.inspect' and item['ad'] in trace['assets']
                    and item['files']==len(trace['assets'][item['ad']]) for item in inspected),'inspection details')
        require({item['ad'] for item in inspected}==set(trace['assets']) and
                {d['ad_id'] for d in data}<=set(trace['assets']),'inspection coverage')
        require(all(m in self.media for paths in trace['assets'].values() for m in paths),'unknown media')
        for ad,paths in trace['assets'].items():
            record=self.sql('SELECT * FROM ads WHERE ad_id=?',ad)
            require(len(record)==1 and record[0]['campaign_id']==q['campaign_id'],'unrelated inspected ad')
            require(inspect_asset(self.data,record[0],self.media,self.archive.approvals)==paths,'approved asset identity')
        require(trace.get('evidence_sha256')==self.archive.retrieve(q).evidence_sha256,'stale evidence binding')
        require(trace['calls'][:7]==['Archive.retrieve','candidates','allocate','refs_for','analyze','design','rationale'],
                'missing tool trace')
        if 'council' in trace:
            require(trace['calls'][7:]==['advise','decide.strategist','decide.reviewer'],'missing model steps')
        if not data:
            # Empty as-of join: a recommendation, spend or invented metric is an error.
            require(not any(row[k] for k in ('allocations_json','decision_metrics_json','creative_recommendations_json','comparisons_json'))
                    and not trace['ranking'] and not trace['assets'] and balance==budget
                    and set(refs)=={cid,q['campaign_id']},'invalid empty evidence hold')
            note=trace.get('council',{}).get('reviewer',{}).get('response','')
            statement=row['rationale'].removesuffix(' '+note)
            from language import GOALS
            campaign=int(q['campaign_id'].split('_')[1])
            reason=f"Hold ${budget} for {GOALS[campaign]}. Require {guard_name(q['secondary_metric'])} {threshold(op,guard)}. No eligible delivery evidence was available at the cutoff."
            require(statement==reason,'missing cutoff abstention')
            if 'council' in trace:
                check_action(q,row,trace,{}, {})
            return dict(lines={},scope_caps=scope_caps,usable=budget,mode='divisible',quotes=[])
        require(not reference or reference in refs,'benchmark not retrieved')
        if reference:
            other=next(d for d in data if d['delivery_id']==reference)
            require(all(r['report_id'] in refs for r in other['out']),'benchmark source')
            if any(r['event']=='landing_engaged_session' for r in other['out']):
                require('incomplete' in row['rationale'],'partial benchmark')
            if any(r['event']=='engagement_interaction' for r in other['out']):
                require('14-day interactions' in row['rationale'],'incompatible benchmark')
        due_dates={v['settles_on'] for d in data for v in (d['o'],d['s']) if v and v['settles_on']}
        for due,relation,deadline in re.findall(
                r'pending until (\d{4}-\d\d-\d\d), (after|on|before) (?:the )?(\d{4}-\d\d-\d\d)',row['rationale']):
            expected='after' if due>deadline else 'on' if due==deadline else 'before'
            require(due in due_dates and deadline==policy['deadline'] and relation==expected,'incorrect deadline relation')
        if row['allocations_json']:
            require(not re.search(r'\b(?:cancel every booked line|no ad is eligible|hold the full budget)\b',
                                  row['rationale'],re.I),'funded plan contradicted by cancellation')
        if tests:
            require(any(c['status']=='analyzed' for c in row['comparisons_json']),'completed tests')
        if 'fixed booking options' not in text:
            require(guard_name(q['secondary_metric']) in row['rationale'] and threshold(op,guard) in row['rationale'],'guardrail absent from rationale')
        if 'performance deck' in text:
            deck=next(d for d in data if any(r['event']=='planning_deck_credited_outcomes' for r in d['out']))
            require(deck['delivery_id'] in row['rationale'] and str(deck['o']['count']) in row['rationale'],'missing attribution correction')
        reasons=' '.join(reasons)
        required=re.search(r'shipped creative to use (.*?)\.',text)
        condition=required[1] if required else reasons
        matches={k for k,g in joined.items() if cue(g[0])[0] and cue(g[0])[0].casefold() in condition.casefold()}
        # Independently compare the older creative tags to the actual served
        # segment intervals. A master alone cannot distinguish two edits.
        need=requested(condition)
        if need:
            visible={k for k,g in joined.items() if all(
                observed(self.media.get(d['media_path']),d['seg']).get(need) for d in g)}
            require(visible and matches==visible,'window and visual clearance disagree')
            require(set(trace['constraints']['allowed'] or [])=={a for a,_ in visible},'visual trace discrepancy')
        if 'general PDF version' in reasons:
            matches={k for k,g in joined.items() if 'general' not in g[0]['ad_copy'].lower() and 'finserv' not in g[0]['ad_copy'].lower()}
        if required or 'Signed trafficking' in reasons:
            require(matches,'clearance unresolved')
        alloc=signature(row)
        require(not any(restriction_reason(policy,*k) for k in alloc),'client cancellation, placement or deadline')
        if need:
            require(alloc.keys()<=visible,'invalid visual placement')
        require(len(alloc)==len(row['allocations_json']) and alloc.keys()<=joined.keys(),'duplicate or ineligible spend')
        require(all(type(v) is int and v>0 for v in alloc.values()) and balance>=0 and sum(alloc.values())+balance==budget,'budget reconciliation')
        for sid,cap in scope_caps.items():
            require(sum(v for (ad,s),v in alloc.items() if s==sid)<=cap,'scope cap')
        shared=[int(n) for dt,n in re.findall(r'cap published and effective on (\S+) \w+ \$(\d+)',text) if dt<=cutoff]
        usable=min(budget,shared[-1]) if shared else budget
        require(sum(alloc.values())<=usable,'shared cap')
        minimum=int((re.findall(r'at least (\d+) confirmed outcomes',text) or [1])[0])
        metrics={key(x):x for x in row['decision_metrics_json']}
        require(metrics.keys()==joined.keys() and len(metrics)==len(row['decision_metrics_json']),'metric coverage')
        indivisible='No partial blocks' in text or 'full-budget alternatives' in text
        lines={}
        quote_caps={}
        for k,g in joined.items():
            ad,sid=k
            m=metrics[k]
            cost=sum(D(str(d['spend_usd'])) for d in g)
            count=None if any(not d['o'] or d['o']['count']==None or (d['o']['settles_on'] or '')>cutoff for d in g) else sum(d['o']['count'] for d in g)
            n=None if any(not d['s'] or d['s']['numerator']==None or (d['s']['settles_on'] or '')>cutoff for d in g) else sum(d['s']['numerator'] for d in g)
            reviews=[d['s'] for d in g if d['s']]
            den=sum(v['denominator'] or 0 for v in reviews) if reviews else None
            win={v['window_days'] for v in reviews}
            unavailable=len(reviews)!=len(g) or not den or len(win)!=1
            if unavailable:
                n=None
            require(len(m['delivery_ids'])==len(g),'duplicate or missing delivery')
            require(set(m['delivery_ids'])=={d['delivery_id'] for d in g} and m['qualifying_outcomes']==count and D(str(m['spend_usd']))==cost,'wrong cohort')
            sec=m['secondary']
            rate=round(n*100/den,2) if n!=None and den else None
            ok=(100*n<=den*exact if op=='<=' else 100*n>=den*exact) if n is not None and den else None
            if 'worst-case rate' in text and n is None and not unavailable:
                low=int(re.search(r'(\d+) misroutes among',text)[1])
                done=int(re.search(r'(\d+) have been adjudicated',text)[1])
                high=low+den-done
                allowance=int(D(q['secondary_limit_pct'])*den//100)-low
                require(den==int(re.search(r'fixed (\d+)-checkout',text)[1]) and 0<=low<=done<=den
                        and sec['unresolved']==den-done and sec['adjudicated']==done and sec['known_misroutes']==low
                        and sec['best_case_pct']==round(low*100/den,2) and sec['worst_case_pct']==round(high*100/den,2)
                        and sec['max_additional_misroutes']==allowance,'uncertainty bounds')
                require('each unresolved checkout can add at most one' in text and 'denominator stays' in text
                        and sec['authorization_basis']=='worst case at fixed denominator'
                        and op=='<=' and re.search(r'(two|\d+) are unresolved',text)[1].replace('two','2')==str(den-done),
                        'pending authorization')
                ok=high*100<=den*exact
            require(sec['name']==q['secondary_metric'] and sec['limit']==guard and sec['operator']==op and
                    sec['unit']=='percent' and sec['denominator']==den and sec['numerator']==n and sec['window_days']==(next(iter(win)) if len(win)==1 else None) and
                    sec['status']==('unavailable' if unavailable else 'pending' if n==None else 'confirmed') and sec['value']==rate and sec['meets_limit'] is ok,'review arithmetic')
            cap=scope_caps[sid]
            limit=g[0]['l']
            if limit:
                cap=min(cap,int(limit['max_spend_usd']))
                if limit['remaining_capacity'] is not None:
                    cap=min(cap,int(cost*limit['remaining_capacity']/(count or 1)))
            eligible=not restriction_reason(policy,ad,sid) and ok and (count or 0)>=minimum and (not matches or k in matches) and 'storefront image must run in full' not in text
            for arm in g[0]['ab']:
                if any(not v['eligible'] for _,v in tests[arm['comparison_id']]) and arm['arm_id']=='arm_02':
                    eligible=False
            if 'Require zero live-mode' in text:
                live=next(r for r in g[0]['sec'] if r['metric']=='live_mode_misrouting_rate')
                clean=live['numerator']==0 and bool(live['denominator']) and (live['settles_on'] or '')<=cutoff
                require(live['report_id'] in refs and m['live_mode_audit']==dict(numerator=live['numerator'],
                        denominator=live['denominator'],source_id=live['report_id'],meets_limit=clean,limit=0),'missing separate live audit')
                eligible=eligible and clean
            primary=m['primary']
            obj=q['objective']
            val=count
            benefit=(count or 0)/Fraction(cost)
            if obj=='cost_per_outcome':
                val=round(float(cost)/count,2) if count else None
            if obj=='net_value':
                prices=dict((a,D(u))for u,a in re.findall(r'\$(\d+)(?: per qualifying unit)? for (ad_\d+)',text))
                if 'full-budget alternatives' in text:
                    prices[ad]=D(re.search(r'is \$([0-9.]+) per',limit['reason'])[1])
                unit=prices.get(ad,D(q['outcome_value_usd'] or 0))-D(q['incentive_cost_usd'] or 0)
                require(unit>0,'unpriced unit')
                val=float(unit*count-cost) if count!=None else None
                benefit=Fraction(unit*count-cost)/Fraction(cost) if count is not None else 0
            status='unavailable' if any(not d['o'] for d in g) else 'pending' if count==None else 'unavailable' if val==None else 'confirmed'
            require(primary==dict(name=obj,value=val,unit='count' if obj=='max_confirmed_outcomes' else 'USD',status=status),'primary calculation')
            if indivisible:
                forecast=int(cap*count/cost)
                benefit=forecast if obj!='net_value' else Fraction(forecast*unit-cap)
                require(m['forecast']['qualifying_outcomes']==forecast and m['forecast']['reservation_usd']==cap,'block forecast')
                if obj=='net_value':
                    require(Fraction(str(m['forecast']['net_value_usd']))==benefit,'contribution calculation')
                require(k not in alloc or alloc[k]==cap,'prorated block')
            quote_caps[k]=0 if restriction_reason(policy,*k) or (matches and k not in matches) else cap
            if k in alloc and 'fixed booking options' not in text:
                require(eligible and 0<alloc[k]<=cap and benefit>0,'blocked allocation')
            lines[k]=(cap if eligible else 0,benefit)

        if 'fixed booking options' in text:
            # Parse the signed quotes independently, including which scope
            # each belongs to. No worked order counts or allocations as keys.
            standalone,bundle=text.split('Two-market bundle:')[0:2]
            local=re.search(r'(\d+)% uninstall cap in every funded market',text)
            markets={s['region']:s['scope_id'] for s in scopes if s['eligible']}
            quotes=re.findall(r'\$(\d+) on (ad_\d+) in (\w+) for (\d+) qualifying orders from (\d+) installs with (\d+)',standalone)
            single=[((ad,markets[market]),int(price),int(count),int(bad),int(installs))
                    for price,ad,market,count,installs,bad in quotes]
            costs=re.findall(r'\$(\d+) on (\w+) (ad_\d+) for (\d+)',bundle)
            ratios={market:(int(n),int(d)) for n,d,market in
                    re.findall(r'(\d+)(?: uninstall)? from (\d+) (\w+) installs',bundle)}
            pair=[((ad,markets[market]),int(price),int(count),*ratios[market]) for price,market,ad,count in costs]
            require(len(single)==len(pair)==2,'missing fixed quote')
            viable=[]
            declared=[v for m in metrics.values() for v in m.get('rollout_options',[])]
            require(len(declared)==4,'quote menu coverage')
            for option,options in zip(declared,([single[0]],[single[1]],single,pair),strict=True):
                amounts,orders,num,base=map(sum,zip(*(v[1:] for v in options)))
                # The signed menu replaces the historical rate with projected
                # pooled counts and, when explicitly stated, per-market limits.
                valid=(amounts<=usable and 100*num<=base*exact and
                       all(k in quote_caps and cost<=quote_caps[k] and (not local or a*100<=int(local[1])*b)
                           for k,cost,_,a,b in options) and
                       all(sum(v[1] for v in options if v[0][1]==sid)<=cap for sid,cap in scope_caps.items()))
                require((option['cost_usd'],option['orders'],option['uninstalls'],option['installs'],option['rate_pct'])==
                        (amounts,orders,num,base,round(100*num/base,2)) and option['feasible'] is valid,'quote feasibility')
                if valid:
                    viable.append((orders,-amounts,sorted(options)))
            expected=max(viable)[2] if viable else []
            realized=[]
            for k,amount in alloc.items():
                f=metrics[k]['forecast']
                require(f['spend_usd']==amount and f['rate_pct']==round(100*f['uninstalls']/f['installs'],2),'market option')
                realized.append((k,amount,f['qualifying_outcomes'],f['uninstalls'],f['installs']))
            require(sorted(realized)==expected,'fixed option optimum')
            if expected:
                # Match all reported prices, arm rates, eligibility labels and the
                # chosen option against the quotes parsed independently above.
                names=[quotes[0][2]+' only',quotes[1][2]+' only','both standalone buys','bundle']
                require([v['option'] for v in declared]==names,'signed option names')
                regions={v:k for k,v in markets.items()}
                summaries=[]
                for v,lineset in zip(declared,([single[0]],[single[1]],single,pair),strict=True):
                    local_rates=', '.join(f'{regions[k[1]]} {n}/{d}' for k,_,_,n,d in lineset)
                    summaries.append(f"{v['option']} {v['orders']} orders for ${v['cost_usd']}, {local_rates}, "
                                     +('eligible' if v['feasible'] else 'ineligible'))
                    if sorted(lineset)==expected:
                        winner=v
                intro=(f"Book {winner['option']} for ${winner['cost_usd']}. Expect {winner['orders']} fulfilled first orders with "
                       f"{winner['uninstalls']}/{winner['installs']} uninstalls ({winner['rate_pct']:g}%, limit {guard:g}%).")
                if local:
                    intro+=f' Local maximum {int(local[1])}%.'
                base=intro+' Options. '+'. '.join(summaries)+'.'
                if balance:
                    base+=f' Hold ${balance:g} unless a compatible booking opens.'
                note=trace.get('council',{}).get('reviewer',{}).get('response','')
                statement=row['rationale'].removesuffix(' '+note)
                if policy['blocked'] or policy['only']:
                    excluded=[x['ad_variant_id']+' / '+x['scope']['scope_id'] for x in metrics.values()
                              if restriction_reason(policy,*key(x))]
                    if excluded:
                        base+=' Client exclusions. Exclude '+', '.join(excluded)+'.'
                require(statement==base,'contradictory fixed booking explanation')
            else:
                require(row['rationale'].startswith(f'Hold ${budget}'),'unjustified fixed hold')
        elif indivisible:
            require(len(alloc)<=1 and sum(lines[k][1] for k in alloc)==max([0]+[v for cap,v in lines.values() if 0<cap<=budget]),'block optimum')
        else:
            # Convert exact rational yields to a common integer scale before convolution.
            scale=math.lcm(*(score.denominator for cap,score in lines.values()))
            integer={k:(cap,int(score*scale)) for k,(cap,score) in lines.items()}
            actual=sum(v*integer[k][1] for k,v in alloc.items())
            require(actual==optimal(integer,usable,scope_caps),'inferior budget split')
        ranked={(x['ad'],x['scope']):x for x in trace['ranking']}
        require(len(ranked)==len(trace['ranking']) and ranked.keys()==lines.keys(),'ranking coverage')
        for k,(cap,score) in lines.items():
            entry=ranked[k]
            require(entry['allocated']==alloc.get(k,0) and
                    (not entry['blocked'])==bool(cap and score>0) and
                    (entry['blocked'] or entry['ceiling']==min(cap,budget)) and
                    math.isclose(entry['score'],float(score),rel_tol=1e-12,abs_tol=1e-12),'ranking evidence mismatch')
        comps=row['comparisons_json']
        for c in comps:
            require(c['status'] in ['analyzed','proposed'] and all(isinstance(c[k],list) and c[k] and
                    all(isinstance(v,str) and v for v in c[k]) for k in ('arms','varied','held_fixed')),'comparison shape')
        analyzed=[c for c in comps if c['status']=='analyzed']
        require({c['comparison_id'] for c in analyzed}==set(tests) and len(analyzed)==len(tests),'completed tests')
        for c in analyzed:
            arms=tests[c['comparison_id']]
            finding=c['finding']
            if all(d['eligible'] for _,d in arms):
                booked=re.findall(r'\bBook (ad_\d+)\b',finding)
                require(booked==[a for a,_ in alloc] and
                        ('Neither arm can ship' in finding)==(not alloc),'experiment booking contradicts allocation')
                arm_metrics={arm:metrics[d['ad_id'],d['scope_id']] for arm,d in arms}
                if set(arm_metrics)=={'arm_01','arm_02'}:
                    a,b=arm_metrics['arm_01'],arm_metrics['arm_02']
                    x,y=a['qualifying_outcomes'],b['qualifying_outcomes']
                    if None not in (x,y) and a['spend_usd']==b['spend_usd']:
                        require(re.findall(r'Treatment difference at equal spend was ([+-]\d+)',finding)==[f'{y-x:+d}'],
                                'incorrect experimental difference')
            require(set(c['arms'])=={a for a,_ in arms} and all(d['delivery_id'] in finding and a in finding for a,d in arms),'arm provenance')
            for k,m in metrics.items():
                if not any(d['delivery_id'] in m['delivery_ids'] for a,d in arms):
                    continue
                s=m['secondary']
                require(f"${m['spend_usd']:.2f}" in finding and str(m['qualifying_outcomes'] if m['qualifying_outcomes']!=None else 'pending') in finding,'arm totals')
                require((f"{s['numerator']}/{s['denominator']}" if s['numerator']!=None else 'pending') in finding,'arm rates')
            if len({d['cta'] for a,d in arms})>1:
                require('CTA' in ' '.join(c['varied']) and 'whole ads' in finding,'CTA confounding')
            if not all(d['eligible'] for a,d in arms):
                require('Do not pool' in finding,'ineligible refill')
            if len({lang(d) for a,d in arms})>1:
                require(all(d['language'] in finding and lang(d) in finding for a,d in arms),'language attribution')
            if 'edition and destination' in arms[0][1]['ab'][0]['changed_element']:
                require('destination' in ' '.join(c['varied']) and 'destination' not in c['held_fixed'],'destination changed')
        proposed=[c for c in comps if c['status']=='proposed']
        if analyzed or proposed or matches:
            require(row['creative_recommendations_json'],'missing creative')
        if any(s in text for s in ('test slot','draft creative question','follow-up A/B','Which existing ad can we fund',
                                     'Suggest one idea','January 31','February 25','December 13','later test','wording change')):
            require(len(proposed)==1,'missing follow-up')
        if 'only if the current cohort' in text:
            name=re.search(r'(ad_\d+) only if',text)[1]
            require(bool(proposed)==any(a==name and m['qualifying_outcomes']==0 for (a,_),m in metrics.items()),'zero vs pending test')
            if proposed and q['objective']=='cost_per_outcome':
                rule=proposed[0]['decision_rule']
                require('undefined unit cost' in rule and 'concurrent control' in rule and
                        all(ad in rule for ad,sid in alloc),'unusable zero baseline')
        for c in proposed:
            verify_test(q,c)
            if 'Signed trafficking' in reasons:
                targets=set(alloc)
                if not targets:
                    require(len(matches)==1 and balance==budget and
                            restriction_reason(policy,*next(iter(matches))),'unjustified visual abstention')
                    targets=matches
                require(all(cue(joined[k][0])[1] in ' '.join(c['held_fixed']) for k in targets),'approved detail changed')
            require(any(c['varied'][0] in e['proposed_change'] for e in row['creative_recommendations_json']),'ungrounded proposal')
        edits=row['creative_recommendations_json']
        if matches and not tests and len(matches)==1:
            approved=next(iter(matches))
            rivals={ad for ad,sid in joined if sid==approved[1] and ad!=approved[0]}
            exclusions={e['ad_variant_id'] for e in edits if e['element']=='placement exclusion'}
            require(rivals<=exclusions and not any(k[0] in exclusions for k in alloc),'unexplained placement exclusion')
        if matches or proposed or 'one new still' in text or 'storefront image' in text:
            require(edits,'missing creative')
        for e in edits:
            if e['element'] in ('approved placement','current execution') and alloc:
                require(e['ad_variant_id'] in {a for a,_ in alloc},'creative contradicts allocation')
            if e['element']=='placement exclusion':
                require(e['ad_variant_id'] not in {a for a,_ in alloc},'funded ad excluded')
            require(e['source_id'] in refs and e['reference'] and e['proposed_change'] and e['element'],'creative citation')
            if e['ad_variant_id'] is not None:
                require(any(a==e['ad_variant_id'] for a,_ in joined),'unrelated creative')
            if e['source_id'] in {a['ad_id'] for a in peers}:
                require(e['source_id'] in refs and 'peer' in e['element'] or 'new still' in e['element'],'peer evidence')
            elif e['ad_variant_id'] is not None:
                d=next(g[0] for (a,_),g in joined.items() if a==e['ad_variant_id'])
                verified=proof(SimpleNamespace(ad=d,segments=sorted(d['seg'],key=lambda x:x['segment_start_ms'])))
                require(e['reference'] in verified and e['source_id']==d['ad_id'],'creative proof mismatch')
            if e['element']=='approved placement':
                d=next(g[0] for (a,_),g in joined.items() if a==e['ad_variant_id'])
                require(cue(d)[1] in e['reference'],'unsupported cue')
                if d['seg']:
                    lo=min(v['segment_start_ms'] for v in d['seg'])
                    hi=max(v['segment_end_ms'] for v in d['seg'])
                    require(f'{lo/1000:.3f}–{hi/1000:.3f}' in e['reference'],'window missing')
                    require(all(lo<=1000*float(t)<=hi for t in re.findall(r'00:([\d.]+)\b',e['reference'])),'timestamp outside playback')
        if 'top 76%' in text+reasons:
            require('76%' in compact(edits),'missing approved crop')
        if 'current cohort' in text and 'settled count' in text:
            require('zero' in row['rationale'],'placeholder explanation')
        scope_lookup={s['scope_id']:s for s in scopes}
        if reference:
            if other['scope_id'] not in scope_lookup:
                scope_lookup[other['scope_id']]=self.sql('SELECT * FROM case_scopes WHERE scope_id=?',other['scope_id'])[0]
        verify_benchmark(row,reference,data,metrics,scope_lookup)
        verify_prices(q,reasons,row,proposed)
        verify_claims(q,row,keys,metrics,alloc,tests)
        if 'council' in trace:
            check_action(q,row,trace,metrics,alloc)
        return dict(lines=lines,scope_caps=scope_caps,usable=usable,
                    mode='quotes' if 'fixed booking options' in text else 'block' if indivisible else 'divisible',
                    quotes=viable if 'fixed booking options' in text else [])


def evaluate(data,output,trace_path,report,calibration):
    requests=rows(data/'marketing_requests.csv')
    raw=Path(output).read_bytes()
    require(raw.splitlines()[0]==(data/'output.csv').read_bytes().splitlines()[0] and b'\r' not in raw,'header or LF')
    parsed=[parse(x) for x in rows(output)]
    traces=[json.loads(line) for line in trace_path.read_text(encoding='utf8').splitlines()]
    names=[x['case_id'] for x in requests]
    require(len(names)==len(set(names))==500 and names==[x['case_id']for x in parsed]==[t['case_id']for t in traces],'case coverage')
    reviewer=Reviewer(data)
    annotations=json.loads((HERE/'reviewed.json').read_text(encoding='utf8'))
    require(set(annotations)<=set(names),'unknown qualitative review case')
    cases={req['case_id']:(req,row,trace) for req,row,trace in zip(requests,parsed,traces,strict=True)}
    from evidence import Archive
    from evaluation.reporting import combine
    from evaluation import semantic,critical,ablation
    from footage import requested
    from council import sha
    archive=Archive(data)
    events=semantic.read()
    probes=semantic.read(HERE/'judge_controls.jsonl')
    conclusions=json.loads((HERE/'findings.json').read_text(encoding='utf8'))
    require(set(conclusions)<=set(names),'unexpected manual finding')
    entries=[]
    verified={}
    judgments={}
    used=[]
    for cid,(req,row,trace) in cases.items():
        event=None
        try:
            require('council' in trace and trace.get('execution') in ('replay','live'),'missing model record')
            verified[cid]=reviewer.check(req,row,trace)
            columns=describe(row,trace)
            status,note=verdict(req,row,trace,annotations.get(cid))
            rules=archive.retrieve(req).rules
            event=semantic.match(events,req,row,trace,rules)
            if requested(req['question']+' '+rules):
                for name,bad in semantic.corruptions(req,row):
                    body,source=semantic.binding(req,bad,trace,rules)
                    probe=probes.get((name,source,sha(body)))
                    if probe and probe['model']==semantic.SPEC[0] and probe['response'] in semantic.LABELS:
                        # Recheck the same damaged answer without the recommendation
                        # hash guard. A stale digest alone must not earn credit.
                        independent=dict(trace,calls=trace['calls'][:7])
                        independent.pop('council',None)
                        try:
                            reviewer.check(req,bad,independent)
                        except ValueError as exc:
                            guard=str(exc)
                        else:
                            guard='missed'
                        used.append(dict(probe,hard_guard=guard))
        except Exception as exc:
            status,note='FAIL',f'{type(exc).__name__} | {exc}'
            columns=(f"as_of {req['as_of']}",'Check failed','Withhold','See trace')
        status,note,judgments[cid]=combine(status,note,event,conclusions.get(cid))
        entries.append((cid,status,note,columns,trace))
    # A rejected original is already a release blocker, never a successful mutation.
    controls=[]
    if len(verified)==len(cases):
        controls=mutations(reviewer,cases)
        critical.review(cases,verified,digest(output),report.with_name('critical_audit.md'))
        ablation.study(archive,cases,digest(output),report.with_name('ablation.md'))
    write_review(report,digest(output),calibration,entries,controls,annotations,judgments,used)
    print('Mutation guards rejected',len(controls),'of',len(controls),'corruptions.')
    return len(parsed)


if __name__=='__main__':
    from evidence import Archive
    from strategy import plan
    db=Archive()
    cal=calibrate(DATA,lambda req:plan(db,req))
    print(evaluate(DATA,DATA.parent/'output.csv',HERE/'traces.jsonl',HERE/'evaluation.md',cal),'verified')

