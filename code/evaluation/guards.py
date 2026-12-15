"""Independent, source-based checks of published claims. No planner imports."""
from datetime import date,timedelta
from collections import Counter
import re


def require(ok, message):
    if not ok:
        raise ValueError(message)


def quotes(req, signed):
    """Parse the request and as-of contract, without reading the forecast."""
    text=req['question']
    price=re.search(r'\$(\d+)(?: of media)?(?:-| )(?:per|for each)(?:-| )arm\b',text)
    setup=re.search(r'one-time \$(\d+) setup fee',text)
    if price:
        return [(None,int(price[1]),int(setup[1]) if setup else 0,None)]
    if not any(term in signed for term in ('test slot is','new overlay begins','Both slots attach')):
        return []
    year=int(req['as_of'][:4])
    def named_date(s):
        months='January February March April May June July August September October November December'.split()
        month,day=re.search(r'\b('+'|'.join(months)+r') (\d{1,2})\b',s).groups()
        return date(year,months.index(month)+1,int(day))
    deadline=named_date(text)
    word=re.search(r'(\w+)(?: more)? days after delivery',signed)[1]
    lag=2 if word=='two' else int(word)
    def evidence(start,n,inventory,daily):
        days=(n+daily-1)//daily
        result=start+timedelta(days=days+lag)
        return dict(start_date=start.isoformat(),delivery_days=days,reporting_days=lag,
                    required_per_arm=n,available_per_arm=inventory,daily_per_arm=daily,
                    result_date=result.isoformat(),result_deadline=deadline.isoformat(),
                    fits_inventory=inventory>=n,fits_deadline=result<=deadline)
    if 'Both slots attach' in signed:
        start=named_date(signed)
        offers=[]
        for name,description in re.findall(r'(Standard|Accelerated) costs ([^.]+)',signed):
            total=int(re.search(r'\$(\d+) total',description)[1])
            n=int(re.search(r'needs (\d+)',description)[1])
            available=int(re.search(r'has (\d+)',description)[1])
            daily=int(re.search(r'(\d+) per arm per day',description)[1])
            offers.append((name,total/2,0,evidence(start,n,available,daily)))
        require(len(offers)==2,'missing signed slot')
        return offers
    if 'new overlay begins' in signed:
        start=date.fromisoformat(re.search(r'begins (\d{4}-\d\d-\d\d)',signed)[1])
        arm=int(re.search(r'\$(\d+) per arm',signed)[1])
        fee=0
        name='London poster prompt'
    else:
        start=named_date(signed)
        arm=int(re.search(r'\$(\d+) for each arm',signed)[1])
        fee=int(re.search(r'\$(\d+) once',signed)[1])
        name='New York model check'
    n=int(re.search(r'(\d+) (?:distinct|unique) eligible',signed)[1])
    available=int(re.search(r'(\d+) available per arm',signed)[1])
    daily=int(re.search(r'(\d+) (?:assigned )?per arm (?:each|per) day',signed)[1])
    return [(name,arm,fee,evidence(start,n,available,daily))]


def verify_prices(req,signed,row,proposed):
    offers=quotes(req,signed)
    if not offers:
        for c in proposed:
            require(not {'estimated_cost_usd','fits_deadline','fits_budget','available_for_test_usd'} & c.keys(),
                    'invented test price or deadline')
        return
    require(len(proposed)==1,'missing priced test')
    test=proposed[0]
    cash=int(req['budget_usd'])-sum(a['allocation_usd'] for a in row['allocations_json'])
    expected=[]
    for name,arm,fee,timing in offers:
        total=2*arm+fee
        fields=dict(estimated_cost_usd=total,available_for_test_usd=cash,fits_budget=total<=cash,
                    media_per_arm_usd=arm,one_time_fee_usd=fee,budget_margin_usd=cash-total)
        if timing:
            fields.update(timing,slot=name,feasible=timing['fits_inventory'] and timing['fits_deadline'] and total<=cash)
        else:
            fields['affordable_per_arm_usd']=max(0,(cash-fee)/2)
        expected.append(fields)

    def verify(got,want):
        require(isinstance(got,dict),'missing slot')
        for field,value in want.items():
            same=got.get(field)==value and isinstance(got.get(field),bool)==isinstance(value,bool)
            issue=('test funds' if field.endswith('_usd') or field=='fits_budget' else 'test timing')
            require(same,issue+' mismatch in '+field)
        if 'fits_deadline' not in want:
            require(not {'fits_deadline','result_date','result_deadline','delivery_days','reporting_days'} & got.keys(),
                    'invented test deadline')
    if len(expected)>1:
        alts=test.get('alternatives',[])
        require(len(alts)==len(expected),'missing slot alternatives')
        for got,want in zip(alts,expected):
            verify(got,want)
        viable=[opt for opt in expected if opt['feasible']]
        chosen=max(viable,key=lambda v:v['required_per_arm']) if viable else None
        require(test.get('selected_slot')==(chosen['slot'] if chosen else None),'slot selection')
        best=chosen or max(expected,key=lambda v:(v['fits_deadline'],v['fits_budget'],v['available_per_arm']))
    else:
        require('alternatives' not in test,'invented slots')
        best=expected[0]
    verify(test,best)

    why=row['rationale']
    rule=test['decision_rule']
    cost=best['estimated_cost_usd']
    diff=cash-cost
    statement=re.findall(r'The \$(\d+) test (fits the budget with \$(\d+) spare|is \$(\d+) short)\.',why)
    require(len(statement)==1 and int(statement[0][0])==cost,'test cost prose')
    _,_,spare,short=statement[0]
    require((spare,short)==((str(int(diff)),'') if diff>=0 else ('',str(int(-diff)))),'test balance prose')
    if row['allocations_json']:
        require(f'Leave ${cash} unallocated.' in why or cash==0,'unallocated prose')
    else:
        require(cash==row['unallocated_budget_usd'] and why.startswith(f'Hold ${cash} for '),'full hold prose')
    prices=[float(x) for x in re.findall(r'\$(\d+(?:\.\d+)?)',rule)]
    required=[best['media_per_arm_usd'],best['one_time_fee_usd'],cost,cash]+([-diff] if diff<0 else [])
    require(prices==required and ('shortfall' in rule)==(diff<0),'test price or fee prose')
    require(bool(re.search(r'\bDefer\b',rule))==(not best.get('feasible',best['fits_budget'])),'test recommendation prose')
    if 'fits_deadline' in best:
        require(re.findall(r'readout is (\d{4}-\d\d-\d\d)',why)==[best['result_date']] and
                ('Defer for a later review.' in why)==(not best['fits_deadline']),'test deadline prose')
        require(('more users per arm are available' in why)==(not best['fits_inventory']),'inventory prose')
        if len(expected)>1:
            for v in expected:
                require(f"{v['slot']} reports {v['result_date']} against {v['result_deadline']}." in rule,
                        'alternative timing prose')
            require(re.findall(r'\bUse (Standard|Accelerated)\.',rule)==([chosen['slot']] if chosen else []),
                    'slot selection prose')
        elif best['fits_deadline']:
            require(f"{best['result_date']} meets the {best['result_deadline']} deadline" in rule,'readout prose')
        else:
            require(f"deadline moves to {best['result_date']} or later" in rule,'late readout prose')


def verify_benchmark(row,ref,data,metrics,scopes):
    benchmarks=[(m,m['benchmark']) for m in metrics.values() if 'benchmark' in m]
    if not ref:
        require(not benchmarks,'benchmark without request')
        return
    require(len(benchmarks)==1,'missing benchmark assessment')
    metric,claim=benchmarks[0]
    other=next(d for d in data if d['delivery_id']==ref)
    client=next(d for d in data if d['delivery_id'] in metric['delivery_ids'])
    def latest(d,event):
        return next(v['count'] for v in d['out'] if v['event']==event)
    event=next(v['event'] for v in other['out'] if v['event'] in
               {'outbound_click','landing_engaged_session','engagement_interaction'})
    partial=event=='landing_engaged_session'
    dimensions=('country','region','language','age_band','audience','platform','channel','device','os')
    same=all(scopes[client['scope_id']][x]==scopes[other['scope_id']][x] for x in dimensions)
    denominator=latest(other,'landing_page_session') if partial else other['impressions']
    count=latest(other,event)
    client_n=latest(client,'outbound_click')
    expected=dict(reference_delivery_id=ref,reference_event=event,reference_count=count,
                  denominator=denominator,denominator_type='sessions' if partial else 'impressions',
                  status='partial_window' if partial else 'confirmed',comparable_for_ctr=same and event=='outbound_click',
                  client_outbound_clicks=client_n,client_impressions=client['impressions'])
    require(claim==expected,'benchmark window or cohort')
    require(all(x in row['rationale'] for x in [f'{count}/{denominator}',f"{client_n}/{client['impressions']}"]),
            'benchmark prose')


def verify_claims(req,row,keys,metrics,alloc,tests):
    # Include identifiers embedded in narrative fields and evidence notes.
    def values(value):
        if isinstance(value,str):
            yield value
        elif isinstance(value,(list,dict)):
            for item in (value.values() if isinstance(value,dict) else value):
                yield from values(item)
    mentions=set(re.findall(r'\b(?:ad|scope|delivery|case|campaign|outcome-report|secondary-report|ad-limit|video-segment|ab-test)_[\w-]+\b',
                            ' '.join(values(row))))
    require(mentions<=keys,'unknown or out-of-scope identifier in prose '+str(sorted(mentions-keys)))
    text=row['rationale']
    if text.startswith('Book $'):
        lines=re.findall(r'\$(\d+) on (ad_\d+) in ',text)
        require(Counter((a,int(v)) for v,a in lines)==Counter((k[0],v) for k,v in alloc.items()),
                'rollout amount prose')
    elif text.startswith('Hold $'):
        require(not alloc and text.startswith(('Hold $'+req['budget_usd']+' ','Hold $'+req['budget_usd']+'. Require ')),'hold prose')
    elif text.startswith('Book ad_'):
        require(len(alloc)==1 and text.startswith('Book '+next(iter(alloc))[0]+' under '),'reservation prose')
    else:
        require('fixed booking options' in req['question'] and f"for ${sum(alloc.values())}." in text,
                'Unverified rationale or booking prose')
    if alloc and row['unallocated_budget_usd']:
        held=re.findall(r'\b(?:Keep|Leave|Hold) \$(\d+)\b',text)
        require(held==[str(int(row['unallocated_budget_usd']))],'unallocated prose')
    for m in metrics.values():
        review=m['secondary']
        if 'worst_case_pct' in review:
            low,high=review['best_case_pct'],review['worst_case_pct']
            bounds=re.findall(r'(\d+(?:\.\d+)?)–(\d+(?:\.\d+)?)% final',text)
            require(len(bounds)==1 and tuple(map(float,bounds[0]))==(low,high) and
                    f"It tolerates {review['max_additional_misroutes']} more" in text,'worst-case prose')
            for n in re.findall(r'worst[- ]case(?: misrouting)?(?: rate)?(?: is| of| =|:)? (\d+(?:\.\d+)?)%',text,re.I):
                require(float(n)==high,'contradictory worst-case prose')
            for n in re.findall(r'(\d+(?:\.\d+)?)% (?:in the )?worst[- ]case',text,re.I):
                require(float(n)==high,'contradictory worst-case prose')
            finding=next(c['finding'] for c in row['comparisons_json'] if c['status']=='analyzed')
            result='passes' if review['meets_limit'] else 'fails'
            require(f"{low:g}–{high:g}% possible ({result} worst case)" in finding,'comparison bound prose')
        if 'forecast' in m and 'reservation_usd' in m['forecast']:
            f=m['forecast']
            require(f.get('status')=='projected' and
                    f"{m['ad_variant_id']} at "+'$'+f"{f['reservation_usd']:g} projects {f['qualifying_outcomes']} qualifying" in text,
                    'missing projected outcome prose')
    findings=[c for c in row['comparisons_json'] if c['status']=='analyzed']
    narrative=[text]+[e['reason'] for e in row['creative_recommendations_json']]
    causal=r'\b(caused|causes|drove|boosted|led to|responsible for|proved|attributable to|increased|resulted in|produced the lift|due to the|isolates the effect|directly improved)\b'
    for finding in findings:
        arms=tests[finding['comparison_id']]
        same_population=len({d['scope_id'] for _,d in arms})==1 and all(d['eligible'] for _,d in arms)
        isolated=(same_population and len(finding['varied'])==1 and
                  {'placement','offer'}<=set(finding['held_fixed']) and
                  len({d['cta'] for _,d in arms})==1 and len({d['delivery_date'] for _,d in arms})==1)
        if not isolated:
            require('The comparison isolates' not in finding['finding'] and
                    'The comparison supports the opening line' not in text,'confounded attribution')
            narrative.append(finding['finding'])
        elif 'The comparison isolates' in finding['finding']:
            require(len({d['media_path'] for _,d in arms})==1 and
                    all(d['ab'][0]['assignment_method'] for _,d in arms),'unverified element attribution')
    require(not re.search(causal,' '.join(narrative),re.I),'unsupported causal claim')
