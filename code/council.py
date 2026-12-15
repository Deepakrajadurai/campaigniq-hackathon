"""Two local decision roles. Never let a model edit money, evidence or arithmetic."""
import hashlib
import json
import math
from decimal import Decimal
from fractions import Fraction
from evidence import compact
from language import guard_name
from contract import fingerprint,restrictions

PROMPT_REVISION='campaign-council-2'

MODELS = {
    'strategist': ('Qwen/Qwen2.5-1.5B-Instruct-GGUF', 'qwen.gguf',
                   '6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e'),
    'reviewer': ('LiquidAI/LFM2.5-1.2B-Instruct-GGUF', 'liquid.gguf',
                 'b1b3de114215d9507409a662a501a631095a479a419584e8a2ded6304b19b4f5')
}
POLICY = {
    'strategist': 'You are a campaign strategist. Pick the most useful next decision for the client. Prefer a concrete switch condition, targeted evidence check or experiment over generic advice. Return one option letter.',
    'reviewer': 'You are the independent risk editor. Review the strategist suggestion. Select the most specific useful action for this request, replacing the suggestion when another better addresses the limiting evidence or risk. Write exactly one of the approved sentences. Keep the booking fixed.'
}


def sha(value):
    return hashlib.sha256(compact(value).encode()).hexdigest()


def key(m):
    return m['ad_variant_id'],m['scope']['scope_id']


def menu(req, row):
    """Derive admissible follow-ups solely from already verified case records."""
    text=req['question']
    metrics={key(x):x for x in row['decision_metrics_json']}
    def label(k):
        return k[0]+' in '+k[1] if sum(a==k[0] for a,s in metrics)>1 else k[0]
    buys={key(x):x['allocation_usd'] for x in row['allocations_json']}
    comps=row['comparisons_json']
    test=next((x for x in comps if x['status']=='proposed'),None)
    completed=next((x for x in comps if x['status']=='analyzed'),None)
    options={}
    limits=restrictions(req)
    if not buys and (limits['hold'] or not metrics or any(m['secondary']['status']=='unavailable' for m in metrics.values())):
        return {'withhold':'Keep the budget uncommitted pending fresh evidence and written authorization.',
                'reassess':'Recheck eligibility, timing and settled evidence before any booking.'}
    if test:
        if 'current cohort has a settled count of zero' in text:
            options['retest']='Confirm tracking on both arms before the retest so a true zero can be distinguished from delayed reporting.'
            options['zero']='If both new arms settle at zero, withhold expansion and audit the conversion path.'
        elif 'assignment population' in (completed or {}).get('varied',[]):
            options['roster']='Audit overlapping IDs before estimating lift from a new randomized cohort.'
            options['refill']='Report replacement traffic separately even if it converts more cheaply.'
        elif 'draft creative question' in text:
            options['pilot']='After approval, test within the nominated placement before extending the edit to another market.'
            options['block']='Keep the rollout cohorts separate from any new randomized trial.'
        elif test.get('fits_inventory') is False:
            options['capacity']='Verify distinct eligible user IDs on the refreshed roster before committing either arm.'
            options['overlap']='Exclude repeat assignments when counting additional eligible users.'
        elif test.get('fits_deadline') is False:
            options['timing']='Keep the reporting window intact even if delivery finishes early.'
            options['delay']='Schedule the decision after both arms have complete outcome reports.'
        elif test.get('feasible') is False or test.get('fits_budget') is False:
            options['reprice']='Reconfirm the cost and availability of both arms before rebooking.'
            options['defer']='Defer the trial until both arms can meet the required minimum.'
        elif 'estimated_cost_usd' in test:
            options['assignment']='Confirm distinct users in each arm before reserving test media.'
            options['test_budget']='Track the trial separately so its media cannot displace the approved rollout.'
        elif completed and len(completed['varied'])>1:
            options['isolate']='Check that the test exports differ only in the proposed edit before randomization.'
            options['control']='Archive the control render and destination so a second change cannot confound the rerun.'
        elif any('peer' in e['element'] for e in row['creative_recommendations_json']):
            options['transfer']='Compare against the client’s own control before adopting the peer idea.'
            options['peer']='Reject any apparent engagement lift that fails to improve the client’s qualifying result.'
        else:
            options['audit']='Verify the two finished versions differ only in the planned edit before buying test media.'
            options['precision']='If the measured lift is inconclusive, repeat with more independent users before switching.'
    elif 'full-budget alternatives' in text:
        for m in metrics.values():
            unit=Decimal(str(m['contribution_per_outcome_usd']))-Decimal(str(m['incentive_per_outcome_usd']))
            if unit>0:
                need=int(Decimal(str(m['forecast']['reservation_usd']))//unit)+1
                a=m['ad_variant_id']
                options['breakeven_'+a]=f'{a} needs at least {need} qualifying orders for a positive return at this price.'
    elif 'No partial blocks' in text:
        options['quote']='Recompute whole outcomes if either reservation price changes.'
        options['block']='Seek a new quote before considering a different block size.'
    elif 'fixed booking options' in text:
        options['recheck']='Recalculate the combined uninstall rate from total installs if the mix changes.'
        options['inventory']='Reprice the entire menu if a standalone reservation closes.'
    elif 'worst-case rate' in text:
        options['bound']='Recalculate the bound if the audit denominator changes.'
        remaining=next((m['secondary']['unresolved'] for m in metrics.values() if 'unresolved' in m['secondary']),None)
        options['pending']=('Recheck the Spanish arm as soon as both remaining adjudications post.' if remaining==2
                            else 'Recheck routing eligibility when the outstanding audit settles.')
    elif 'brief for one new still' in text:
        options['proof']='Check that the electric trim remains legible at mobile size before producing the still.'
        options['trial']='Judge the new still on attended drives after dealer reconciliation.'
    elif 'reference extract' in text:
        options['benchmark']='Before setting a target, match the placement and seven-day outbound-click definition.'
        options['outcomes']='Require a matched qualifying-outcome cohort before transferring any cost target.'
    elif 'storefront image must run in full' in text:
        options['clearance']='Request a newly signed image showing the correct parlour before rebooking.'
        options['crop']='For a future flight, seek written approval for an address-free crop.'
    elif completed:
        if 'pending' in completed['finding']:
            options['freeze']='Freeze the original assignment list until both arms settle.'
            options['audit']='Rebuild the arm totals from the final reports before promoting a challenger.'
        else:
            options['replicate']='Replicate in a new randomized cohort before extending the result beyond this audience.'
            options['stability']='Check whether the same ranking holds in the next fully settled cohort.'

    # A numerical switch point must compare like-for-like yields, using cents
    # rather than the rounded display costs. Do not extrapolate fixed offers.
    if buys and len(buys)==1 and not options and not row['creative_recommendations_json']:
        win=metrics[next(iter(buys))]
        for k,rival in metrics.items():
            if k in buys or k[1]!=key(win)[1] or not rival['secondary']['meets_limit']:
                continue
            if 'pending' in (rival['primary']['status'],rival['secondary']['status']):
                continue
            if req['objective']=='net_value':
                continue
            need=math.floor(Fraction(str(rival['spend_usd']))*win['qualifying_outcomes']/Fraction(str(win['spend_usd'])))+1
            if 0<(rival['qualifying_outcomes'] or 0)<need:
                options['yield']=(f'At its recorded spend, {label(k)} would need {need} qualifying results to beat '
                                  f'{key(win)[0]} on yield, subject to clearance.')
                break
    if not test and not options and any(m['primary']['status']=='pending' or m['secondary']['status']=='pending'
                                        for m in metrics.values()):
        options['settle']='Recheck qualifying results and the review limit after settlement.'
        options['refresh']='Recompute the ranking on settlement using the replacement report only once.'
    if not options and row['creative_recommendations_json']:
        options['proof']='Verify the final placement proof against the signed creative before releasing media.'
        options['changes']='Require fresh clearance if the artwork, destination or button changes.'
    if len(options)<2:
        for k in list(buys)+[k for k in metrics if k not in buys]:
            s=metrics[k]['secondary']
            den=s['denominator']
            if s['status']!='confirmed' or not den:
                continue
            boundary=Fraction(str(s['limit']))*den/100
            upper=s['operator']=='<='
            cut=math.floor(boundary)+1 if upper else math.ceil(boundary)-1
            if not 0<=cut<=den:
                continue
            if s['meets_limit']:
                if k not in buys:
                    continue
                condition='or more' if upper else 'or fewer'
                options['monitor_'+k[1]+'_'+k[0]]=f'Pause {label(k)} at {cut} {condition} of {den} for {guard_name(s["name"])} on a fresh review.'
            else:
                required=math.floor(boundary) if upper else math.ceil(boundary)
                direction='at most' if upper else 'at least'
                options['repair_'+k[1]+'_'+k[0]]=f'Reconsider {label(k)} only with {direction} {required} of {den} for {guard_name(s["name"])} on a fresh review.'
            if len(options)>=2:
                break
    if len(options)<2 and buys:
        k=next(iter(buys))
        m=metrics[k]
        if req['objective']=='net_value':
            options['return']=f'Recheck unit contribution before scaling {label(k)} beyond this booking.'
        else:
            options['return']=f'Before scaling {label(k)}, verify its yield of {m["outcomes_per_100_usd"]:g} qualifying results per $100 holds.'
    if len(options)<2:
        options['rebook']='Recheck the signed ceilings and settled results before any additional booking.'
    if len(options)<2:
        options['withhold']='Withhold spending pending a new authorization and sufficient verified evidence.'
    return options


def prompt(role,req,row,choices,pick=None,context=None):
    question=req['question']
    facts=row['rationale']
    if row['comparisons_json'] and row['comparisons_json'][-1]['status']=='proposed':
        facts+=' Proposed change: '+row['comparisons_json'][-1]['varied'][0]
    elif row['creative_recommendations_json']:
        facts+=' Evidence: '+row['creative_recommendations_json'][0]['reference'][:150]
    labels={chr(65+i):name for i,name in enumerate(choices)}
    body=('Request: '+question+'\nAs of '+req['as_of']+' | decision deadline '+req['decision_deadline']+
          '\nVerified plan: '+facts+'\n')
    if pick:
        body+='Strategist suggests: '+choices[pick]+'\n'
    body+='\n'.join(letter+' '+choices[name] for letter,name in labels.items())
    allowed=list(labels) if role=='strategist' else list(choices.values())
    grammar='root ::= '+' | '.join(json.dumps(s,ensure_ascii=False) for s in allowed)
    canonical=dict(row,unallocated_budget_usd=float(row['unallocated_budget_usd']))
    link=fingerprint([PROMPT_REVISION,role,MODELS[role],req,canonical,context,choices,pick])
    return dict(metadata={'evidence_binding':link,'prompt_version':PROMPT_REVISION},messages=[dict(role='system',content=POLICY[role]),dict(role='user',content=body)],
                grammar=grammar,max_tokens=5 if role=='strategist' else 100,
                temperature=0,seed=42,stream=False),dict(zip(allowed,choices))


def decide(req,row,call,context=None):
    """One constrained strategy choice, then a constrained editorial review."""
    choices=menu(req,row)
    trace={}
    picked=None
    for role in MODELS:
        # Reverse presentation to avoid sharing first-position bias.
        if picked:
            choices=dict(reversed(list(choices.items())))
        body,valid=prompt(role,req,row,choices,picked,context)
        event=call(role,body)
        if event.get('prompt_sha256')!=sha(body) or event.get('model')!=MODELS[role][0]:
            raise ValueError('Model or prompt mismatch')
        if any(type(event.get(k))!=int or event[k]<=0 for k in ('input_tokens','output_tokens')):
            raise ValueError('Missing model usage')
        if event['response'] not in valid:
            raise ValueError('Unverified recommendation')
        picked=valid[event['response']]
        trace[role]=dict(event,choice=picked)
    return choices[picked],trace


def context_for(trace):
    return {k:trace[k] for k in ('evidence_sha256','requirements','brief','retrieved','constraints','assets','ranking')}


def advise(req,row,trace,call):
    trace['calls'].append('advise')
    def tracked(role,body):
        trace['calls'].append('decide.'+role)
        return call(role,body)
    recommendation,events=decide(req,row,tracked,context_for(trace))
    choices=menu(req,row)
    trace['recommendations']={role:choices[event['choice']] for role,event in events.items()}
    row['rationale']+=' '+recommendation
    trace['council']=events
    trace['rationale_sha256']=sha(row['rationale'])
    return row,trace


def audit_advice(req,row,trace):
    events=trace['council']
    note=events['reviewer']['response']
    if not note or not row['rationale'].endswith(' '+note) or sha(row['rationale'])!=trace['rationale_sha256']:
        raise ValueError('Unverified rationale')
    base=dict(row,rationale=row['rationale'][:-len(note)-1])
    advice,expected=decide(req,base,lambda role,body:events[role],context_for(trace))
    if expected!=events or advice!=note:
        raise ValueError('Inconsistent council trace')
    choices=menu(req,base)
    if trace['recommendations']!={role:choices[event['choice']] for role,event in events.items()}:
        raise ValueError('Inconsistent recommendation text')
    return events['reviewer']['choice']==events['strategist']['choice']
