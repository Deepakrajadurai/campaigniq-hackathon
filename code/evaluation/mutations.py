"""Negative controls applied only to independent copies of generated cases."""
from copy import deepcopy


def mutations(reviewer,cases):
    results=[]

    def challenge(number,label,expected,change):
        req,row,trace=deepcopy(cases[f'case_{number}'])
        # A trace disagreement alone must not be the reason we catch a bad booking.
        change(row,trace)
        trace['decision']=deepcopy(row['allocations_json'])
        trace['balance']=row['unallocated_budget_usd']
        try:
            reviewer.check(req,row,trace)
        except ValueError as exc:
            detail=str(exc)
            outcome='REJECTED' if expected in detail else 'WRONG CHECK'
        else:
            detail='No rejection'
            outcome='MISSED'
        results.append((label,number,outcome,detail))

    def edit(key,old,new):
        def change(r,t):
            if old not in r[key]:
                raise ValueError('Mutation premise changed')
            r[key]=r[key].replace(old,new,1)
        return change

    def change_test(field,value):
        return lambda r,t:r['comparisons_json'][-1].update({field:value})

    def price_rule(r,t):
        c=r['comparisons_json'][-1]
        c['decision_rule']=c['decision_rule'].replace('$12 setup','$0 setup')

    def fake_scope(r,t):
        r['allocations_json'][0]['scope']['scope_id']='scope_999999'

    def causal(r,t):
        r['rationale']+=' The new headline caused the improvement.'

    def later(r,t):
        t['retrieved'][0]['delivered']='2099-12-31'

    def false_cost(r,t):
        r['decision_metrics_json'][0]['primary']['value']=0

    def lost_review(r,t):
        pending=next(m for m in r['decision_metrics_json'] if m['secondary']['status']=='pending')
        pending['secondary'].update(value=0,meets_limit=True,status='confirmed')

    def missing_forecast(r,t):
        r['decision_metrics_json'][0]['forecast']['qualifying_outcomes']+=1

    def missing_benchmark(r,t):
        for m in r['decision_metrics_json']:
            m.pop('benchmark',None)

    def wrong_guard(r,t):
        next(m for m in r['decision_metrics_json'] if m['ad_variant_id']=='ad_132')['secondary']['meets_limit']=False

    def missing_fee(r,t):
        test=r['comparisons_json'][-1]
        test.update(one_time_fee_usd=0,estimated_cost_usd=48,budget_margin_usd=-5)

    def altered_timeline(r,t):
        r['comparisons_json'][-1].update(start_date='2026-12-10',result_date='2026-12-13',fits_deadline=True,feasible=True)

    def fake_cta(r,t):
        r['comparisons_json'][0]['varied']=['language']

    def wrong_slot(r,t):
        r['comparisons_json'][-1]['alternatives'][0]['fits_deadline']=True

    def exceed(r,t):
        r['allocations_json'][0]['allocation_usd']+=1

    def wrong_bound(r,t):
        next(m for m in r['decision_metrics_json'] if 'worst_case_pct' in m['secondary'])['secondary']['worst_case_pct']=2

    challenge(622,'Spend $131 with a $130 budget','budget reconciliation',exceed)
    challenge(622,'Claim $131 in prose only','rollout amount prose',edit('rationale','$130 on','$131 on'))
    challenge(297,'Invent a funded scope','ineligible spend',fake_scope)
    challenge(297,'Invent a scope in the explanation','out-of-scope identifier',edit('rationale','scope_832','scope_999999'))
    challenge(643,'Reduce the upper bound to 2% in the metrics','uncertainty bounds',wrong_bound)
    challenge(643,'Reduce only the written upper bound to 2%','worst-case prose',edit('rationale','1–3% final','1–2% final'))
    challenge(91,'Price just one arm','test funds',change_test('estimated_cost_usd',24))
    challenge(122,'Use the full budget as test cash','test funds',change_test('available_for_test_usd',176))
    challenge(153,'Omit the setup fee from both total and fee','test funds',missing_fee)
    challenge(153,'Omit the setup fee only in prose','fee prose',price_rule)
    challenge(374,'Claim a short test is affordable','test funds',change_test('fits_budget',True))
    challenge(490,'Reverse the written shortfall','test balance prose',edit('rationale','is $15 short','fits the budget with $15 spare'))
    challenge(426,'Shift the entire timeline a day earlier','test timing',altered_timeline)
    challenge(426,'Report the wrong settlement date in prose','test deadline prose',edit('rationale','2026-12-14','2026-12-13'))
    challenge(459,'Approve a late alternative','test timing',wrong_slot)
    challenge(425,'Drop the required benchmark','missing benchmark',missing_benchmark)
    challenge(477,'Inflate the block forecast','block forecast',missing_forecast)
    challenge(291,'Attribute profit to a headline without a trial','unsupported causal',causal)
    challenge(641,'Ignore a simultaneous CTA change','CTA confounding',fake_cta)
    challenge(311,'Fail a passing 7/86 rate','review arithmetic',wrong_guard)
    challenge(55,'Assign a unit cost to zero outcomes','primary calculation',false_cost)
    challenge(85,'Turn a pending secondary rate into zero','review arithmetic',lost_review)
    challenge(622,'Record a future delivery date','incorrect evidence date',later)
    def extra(source):
        def inject(r,t):
            r['evidence_refs_json'].append(dict(source_id=source,detail='Market context'))
            t['sources'].append(source)
        return inject

    def redirect(ad):
        return lambda r,t:r['allocations_json'][0].update(ad_variant_id=ad)

    def duplicate(r,t):
        ids=r['decision_metrics_json'][0]['delivery_ids']
        ids.append(ids[0])

    def reverse(r,t):
        c=r['comparisons_json'][0]
        c['finding']=c['finding'].replace('Book ad_202','Book ad_203')

    def delta(r,t):
        c=r['comparisons_json'][0]
        c['finding']=c['finding'].replace('+14 qualifying outcomes','-14 qualifying outcomes')

    def flip(r,t):
        c=r['comparisons_json'][-1]
        c['feasible']=not c['feasible']

    challenge(36,'Cite an unused but real peer from the right campaign','unrelated source',extra('ad_10'))
    challenge(36,'Cite a real creative from a different campaign','unrelated source',extra('ad_28'))
    challenge(268,'Reverse the experimental booking in prose','experiment booking',reverse)
    challenge(642,'Reverse the treatment difference','experimental difference',delta)
    challenge(246,'Substitute the laptop shot in the dialogue placement','invalid visual placement',redirect('ad_207'))
    challenge(268,'Substitute the draft for the setup screen','invalid visual placement',redirect('ad_203'))
    challenge(627,'Substitute the setup screen for the draft','invalid visual placement',redirect('ad_202'))
    challenge(44,'Count a delivery twice','duplicate or missing delivery',duplicate)
    challenge(44,'Duplicate an outcome report citation','duplicate reference',extra('outcome-report_4984'))
    challenge(44,'Spend the same amount on a feasible lower return','inferior budget split',redirect('ad_51'))
    challenge(268,'Drop all recommendations for an approved cut','missing creative',
              lambda r,t:r.update(creative_recommendations_json=[]))
    challenge(426,'Invert test feasibility only','test timing',flip)
    def reverse_quote(r,t):
        quote=next(v for m in r['decision_metrics_json'] for v in m.get('rollout_options',[])
                   if v['option']=='both standalone buys')
        quote['feasible']=not quote['feasible']

    challenge(293,'Reject a permitted pooled equality','quote feasibility',reverse_quote)
    challenge(442,'Ignore the local market cap on a passing aggregate','quote feasibility',reverse_quote)
    challenge(246,'Hide visual exclusion from the audit trail','ranking evidence mismatch',
              lambda r,t:t['ranking'][0].update(blocked=[]))
    challenge(293,'Retain a contradictory bundle conclusion','contradictory fixed booking explanation',
              lambda r,t:r.update(rationale=r['rationale']+' The bundle beats every alternative.'))
    return results
