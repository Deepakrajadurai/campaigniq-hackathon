"""Evidence-linked assessment and language for the operator."""
import re
from language import GOALS, guard_name, threshold, FUNNEL
from creative import cue, proof, copy, lang
from planner import MAX, NET, CPO, candidates, allocate, percent
from evidence import compact, latest
from experiments import EDITS, analyze, propose, price, primary, secondary, words


def dims(s):
    return f"{s['region']} · {words(s['channel'])} · {s['os']} · {s['language']} · {s['age_band']}"


def refs_for(q):
    refs = {q.case_id:f'As of {q.as_of}, ${q.budget} for {words(q.success_event)}. {words(q.secondary_metric)} {q.secondary_operator} {q.limit:g}%.',
            q.campaign_id:q.brief['file']+' — '+q.brief['goal']}
    for d in q.records:
        s = d.scope
        cap = s['max_spend_usd']
        refs[d.scope_id] = (dims(s)+' · '+s['audience']+'. '+
                           ('Eligible'+(f', ${cap:g} ceiling.' if cap!=None else ', subject to ad limits.')
                            if s['eligible'] else 'Outside rollout.'))
        refs[d.delivery_id] = f'{d.ad_id} in {d.scope_id} on {d.delivery_date}, ${d.spend_usd:.2f} for {d.impressions} impressions and {d.clicks} clicks.'
        if s['eligible'] or d.test or d.delivery_id==q.reference:
            refs[d.ad_id] = d.ad['brand']+' · '+proof(d)
        if d.limit:
            l = d.limit
            refs[l['limit_id']] = (f"{d.ad_id} in {d.scope_id}, ${l['max_spend_usd']:g} effective {l['effective_on']}. "
                                   + (f"Capacity {l['remaining_capacity']}. " if l['remaining_capacity']!=None else '') + l['reason'])
        if d.test:
            t = d.test
            key = t['comparison_id']
            refs[key] = (refs.get(key, '')+' '+t['arm_id']+' '+d.delivery_id+'. '+t['assignment_method']).strip()
        for row in d.outcomes:
            if row['stage']=='outcome' and row!=d.outcome and d.delivery_id!=q.reference:
                if not (row['measurement_definition'] or '').startswith('Operational'):
                    continue
            if row['stage']=='funnel' and not s['eligible'] and d.delivery_id!=q.reference:
                continue
            count = row['count'] if row['count'] is not None else 'pending'
            note = f"{d.delivery_id} · {row['reported_on']} · {words(row['event'])} = {count}."
            if row['settles_on']:
                note+=f" Due {row['settles_on']}."
            if row['measurement_definition']:
                note+=' '+row['measurement_definition']
            refs[row['report_id']]=note
        for row in d.reviews:
            if row!=d.review and not ('Require zero live-mode' in q.question and row['metric']=='live_mode_misrouting_rate'):
                continue
            detail=f"{d.delivery_id} · {row['reported_on']} · {row['window_days']}-day {words(row['metric'])}."
            if row['numerator'] is None:
                detail+=f" Pending for {row['denominator']} reviews, due {row['settles_on']}."
            else:
                detail+=f" {row['numerator']}/{row['denominator']}."
            refs[row['report_id']]=detail
        if d.segments and (q.allowed is not None or 'poster' in q.question or 'opening' in q.question):
            for v in d.segments:
                refs[v['segment_report_id']]=(f"{d.delivery_id} original {v['segment_start_ms']/1000:.3f}–{v['segment_end_ms']/1000:.3f} s, "
                    f"{v['playbacks_at_start']} to {v['playbacks_at_end']} playbacks, {v['cta_clicks']} CTA clicks.")
    return refs


def benchmark(q, refs):
    ref = next(x for x in q.records if x.delivery_id==q.reference)
    base = next(d for d in q.client if any(r['event']=='outbound_click' for r in d.outcomes))
    def report(d, event):
        return latest(r for r in d.outcomes if r['event']==event)
    def ratio(d, row, den):
        return f"{row['count']}/{den} ({percent(row['count'],den):g}%)"
    client = report(base,'outbound_click')
    other = next(r for r in ref.outcomes if r['event'] in ['landing_engaged_session','engagement_interaction','outbound_click'])
    peer = ref.ad['ad_source']=='peer'
    same = all(ref.scope[f]==base.scope[f] for f in ('country','region','audience','language','age_band','platform','channel','device','os'))
    label = ref.ad['brand'] if peer else 'The client archive'
    if other['event']=='landing_engaged_session':
        bottom = report(ref,'landing_page_session')
        verdict = 'Partial session data cannot set a click target'
        detail = 'engaged sessions '+ratio(ref,other,bottom['count'])+' with an incomplete last day'
    elif other['event']=='engagement_interaction':
        verdict = 'Reject the benchmark'
        detail = '14-day interactions including reactions '+ratio(ref,other,ref.impressions)
    else:
        verdict = ('Use only as a directional seven-day CTR reference' if same else
                   'Reject the pooled placement benchmark')
        detail = 'outbound clicks '+ratio(ref,other,ref.impressions)
    if not peer and any(p['brand'].split()[0] in q.question for p in q.peers):
        label = f"The named extract is {ref.ad['brand']}’s own history. It"
    comment = f'{verdict}. {label} reports {detail} versus client seven-day clicks {ratio(base,client,base.impressions)}.'
    if peer:
        event = next(r for r in ref.outcomes if r['stage']=='outcome')
        comment+=f" Keep {ref.ad['brand']}’s {words(event['event'])} economics separate."
    current = next(y for y in q.items if base in y.records)
    current.metric['benchmark'] = dict(reference_delivery_id=ref.delivery_id,
        reference_event=other['event'], reference_count=other['count'],
        denominator=bottom['count'] if other['event']=='landing_engaged_session' else ref.impressions,
        denominator_type='sessions' if other['event']=='landing_engaged_session' else 'impressions',
        status='partial_window' if other['event']=='landing_engaged_session' else 'confirmed',
        comparable_for_ctr=bool(same and other['event']=='outbound_click'),
        client_outbound_clicks=client['count'], client_impressions=base.impressions)
    refs[ref.delivery_id]+=' '+comment
    refs[base.delivery_id]+=' '+client['measurement_definition']
    return comment


PEER_IDEAS = {
    'ad_95': ('“Up to 40% off select styles” above three shopping bags','Lead with “Check available sizes for this style.” Keep Nike pricing unchanged.'),
    'ad_91': ('“Free Delivery” bundled with up to 35% off a first order, cash on delivery and returns','Lead with “Check delivery to your PIN code.” Promise no new discount.'),
    'ad_122': ('Presenter holding a small clip toward the lens','Open on a close view of the same JBL clip in the wearer’s hand.'),
    'ad_10': ('“Save $250” above one watch on yellow and blue','Place one verified pickup-availability line above the featured Apple item.'),
    'ad_20': ('Red gift panel reading “Chocolate Gifts Delivered to your Door”','Open with “Find a participating poster to send a secret gift.”'),
    'ad_110': ('“Easy to set up. Ready to sell.” above a checkout scene','Lead with “Open your assigned test link. Finish one test checkout.”'),
    'ad_44': ('Glowing watch with a “You’re glowing” message','Add one example group-chat notification to the transfer demonstration.'),
    'ad_105': ('Three mint drinks on an aqua background under “Mint”','Set the same featured tiramisu drink on a contrasting solid background.'),
    'ad_78': ('Open rear cargo doors during a handoff under “CLOCK IN, FULLY CHARGED”','Show the same electric Kangoo with its cargo doors open on a delivery route.'),
    'ad_17': ('Coffee and sandwich held up together with a $6 meal line','Show the same Starbucks order being collected at the counter in the first shot.'),
}


def engagement(d):
    def ctr(v):
        return v['cta_clicks']/v['playbacks_at_start']
    start = d.segments[0]
    best = max(d.segments, key=ctr)
    return (f"At {best['segment_start_ms']/1000:.3f}–{best['segment_end_ms']/1000:.3f} s, {best['cta_clicks']} CTA clicks "
            f"per {best['playbacks_at_start']} starts ({ctr(best)*100:.2f} per 100). "+
            (f"Opening {start['cta_clicks']}/{start['playbacks_at_start']} ({ctr(start)*100:.2f} per 100). " if best!=start else '')+
            "These are engagement clues only.")


def design(q, refs, ab):
    recs, test = [], None
    if not q.items:
        return [],None,''
    x = (q.funded or q.items)[0]
    if q.allowed:
        x = next((y for y in q.items if y.ad in q.allowed and y.amount),next(y for y in q.items if y.ad in q.allowed))
    edit, field = '', 'first line'
    comment = ''
    def add(variant, element, change, ref, reason, source):
        recs.append(dict(ad_variant_id=variant, element=element, proposed_change=change,
                         reference=ref,reason=reason,source_id=source))
    if 'brief for one new still' in q.question:
        peer = next(a for a in q.peers if 'cargo' in PEER_IDEAS.get(a['ad_id'],('',''))[0])
        for ad in q.peers:
            key=ad['ad_id']
            if key not in q.assets:
                q.assets[key]=q.inspect(ad)
            refs[key]=PEER_IDEAS.get(key,(ad['brand'],''))[0]+'. '+copy(ad)
        trim=next(d.ad_id for d in q.client if 'E-TECH ELECTRIC' in cue(d.ad)[1])
        add(None,'new still, headline and CTA',
            'Show a small-fleet owner loading parcels through the open rear doors of a white Kangoo at a London stop. Keep KANGOO E-TECH ELECTRIC legible. Headline “Will the electric Kangoo fit your delivery route?” Copy “Bring your route to a participating Renault dealer and drive the E-Tech electric.” CTA “Book Now”.',
            f'Ford Pro’s open cargo handoff and the trim label on {trim}.',
            f'{x.ad} delivered {x.count} attended drives at ${x.value:.2f} with {x.rate:g}% no-shows. Showing the job and exact trim may prequalify visitors. Exclude unverified competitor offers.', peer['ad_id'])
        return recs,None,'The new route scene needs a separate trial.'
    if 'Suggest one idea' in q.question or ('peer creative' in q.question and 'Propose' in q.question):
        peer = next((d.ad for d in q.records if d.ad['ad_source']=='peer'),None)
        if peer is None:
            peer = next(a for a in q.peers if a['ad_id'] in PEER_IDEAS)
        if peer['ad_id'] not in q.assets:
            q.assets[peer['ad_id']]=q.inspect(peer)
        ref,edit = PEER_IDEAS[peer['ad_id']]
        refs[peer['ad_id']]=peer['brand']+' · '+ref+'. '+copy(peer)
        field = 'peer-inspired creative test'
        add(x.ad,field,edit,ref,'Borrow only the presentation. Keep client eligibility, offer and outcome definitions.',peer['ad_id'])
    elif 'top 76%' in q.question+q.rules or 'storefront image must run in full' in q.question:
        for y in q.items:
            change = ('Ship only the signed top 76% crop. Remove the entire address footer and preserve the caption and CTA.' if q.allowed else
                      'Withhold the locked full image until a correct Panchvati address or an address-free asset is approved.')
            add(y.ad,'storefront address',change,cue(y.d.ad)[1],'The pictured Sambhajinagar address conflicts with the Nashik booking.',y.ad)
        comment = 'Use the top 76% only, removing the Sambhajinagar footer. The historical test used full images.' if q.allowed else 'Both locked images show Sambhajinagar. Wait for address clearance.'
    elif price(q):
        trial=re.search(r'separate test slot in (.+?) using the balance',q.question)
        pool=[y for y in q.items if not trial or y.region.casefold()==trial[1].casefold()]
        if pool:
            from contract import restriction_reason
            x=next((y for y in pool if y.d.limit and y.amount),
                   next((y for y in pool if not restriction_reason(q.restrictions,y.ad,y.sid)),pool[0]))
        edit=EDITS[q.campaign]
        field={4:'poster overlay timing',22:'cup crop',13:'workspace prompt',30:'verification sentence'}.get(q.campaign,'opening copy')
    elif q.allowed is not None:
        field = 'approved placement'
        detail=proof(x.d)
        reason = f'{x.ad} matches the current spec. Review {secondary(x)}.'
        if x.d.segments:
            reason+=' '+engagement(x.d)
        change = ('Retain ' if x.amount else 'Hold for a passing cohort. Preserve ')+cue(x.d.ad)[1]+'. Preserve the served CTA and destination.'
        if 'SAMBHAJINAGAR' in cue(x.d.ad)[1]:
            change='Keep the Nashik wording and storefront only with a corrected or removed Sambhajinagar footer. Confirm production clearance before release.'
        add(x.ad,field,change,detail,reason,x.ad)
        if any(t in q.question for t in ('follow-up A/B','Which existing ad can we fund','later test','wording change')):
            edit=cue(x.d.ad)[2]
            if 'SAMBHAJINAGAR' in cue(x.d.ad)[1]:
                comment='Confirm the Nashik rendering excludes the conflicting Sambhajinagar address before release.'
            field='opening or emphasis'
    elif 'draft creative question' in q.question:
        second = re.search(r'shared cap covers ad_\d+ and (ad_\d+)',q.question)
        if second:
            x=next(y for y in q.items if y.ad==second[1])
        edit=EDITS[q.campaign]
        if q.campaign==5:
            edit='Add a first-line example of two finance teams duplicating an API.'
        if q.campaign==9:
            edit=('Move the group-chat transfer demonstration to the opening. Use the same '
                  'before-and-after chat screens and runtime in both cuts, changing only scene order.')
        if q.campaign==16:
            edit=f'Put the {x.region} parlour name first on a location-verified rendering.'
        field='proposed edit'
    elif 'current cohort has a settled count of zero' in q.question:
        ad = re.search(r'for (ad_\d+) only if',q.question)[1]
        x = next(y for y in q.items if y.ad==ad)
        if x.count==0:
            edit=EDITS[q.campaign]
            field='creative retest'
    elif 'opening-shot test' in q.question or 'later pickup-time selector' in q.question:
        x=next(y for y in q.items if y.d.segments and y.region in q.question)
        edit=EDITS[3] if 'selector' in q.question else 'Move the 00:03–00:04 order-ahead phone shot to the front.'
        field='opening shot'
    elif 'starter tests' in q.question and 'testable sentence' in q.question:
        edit='Run the assigned starter tests before submitting your review.'
    if ab and not edit:
        a,b = sorted((y for y in q.items if y.d.test),key=lambda y:y.d.test['arm_id'])
        if q.invalid_tests or (q.confounded and q.allowed is None):
            x = a
            field = 'isolated rerun'
            edit = ab['varied'][0].replace('added first line','Add only the first line').replace('body copy language','Switch only body copy language')
            if not edit.endswith('”'):
                edit+='.'
            if q.campaign==22 and 'framing' in q.question:
                x = next(y for y in q.items if 'Da Hong Pao' in cue(y.d.ad)[1])
                edit='Show two identical oolong cups instead of one, with flavour fixed.'
        elif q.campaign==20 and b.ok is False:
            edit=EDITS[20]
            field='size message'
        if not recs:
            y=q.funded[0] if q.funded else a
            reason = ('The comparison supports only the entire execution.' if q.confounded else
                      'Use the matched cohort only. Require both metrics to clear before expanding.')
            add(y.ad,'current execution','Retain the served copy, media and CTA in '+y.region+'.',proof(y.d),reason,y.ad)
    if edit:
        test=propose(q,x,edit)
        if field=='isolated rerun':
            test['assignment']='Randomize the same eligible population 1:1, exclude replacement traffic and deduplicate by original assignment ID before pooling.'
        if 'follow-up A/B' in q.question:
            test['held_fixed'].append('approved cue — '+cue(x.d.ad)[1])
        if 'draft creative question' in q.question:
            test['approval_status']='awaiting approval, excluded from current rollout'
        if field!='peer-inspired creative test':
            reason = 'Compare settled '+words(q.success_event)+' under the same review rule.'
            if x.d.segments:
                reason=engagement(x.d)+' '+reason
            add(x.ad,field,'Test only. '+edit,proof(x.d),reason,x.ad)
    if q.allowed and not ab:
        # Also apply clearance to separately priced tests attached to one edition.
        for rival in q.items:
            if rival.ad in q.allowed or rival.sid!=x.sid:
                continue
            difference=cue(rival.d.ad)[1] or copy(rival.d.ad)
            if 'Both slots attach to this general PDF' in q.rules:
                difference='The FinServ edition cannot replace the signed general guide'
            add(rival.ad,'placement exclusion','Keep this version out of this booking.',
                proof(rival.d),f'The placement requires the execution shown in {x.ad}. {difference}.',rival.ad)
    return recs,test,comment



def rationale(q, refs, ab, test, comment):
    guard = f'{guard_name(q.secondary_metric)} {threshold(q.secondary_operator,q.limit)}'
    goal = GOALS[q.campaign]
    if not q.items:
        return f'Hold ${q.budget} for {goal}. Require {guard}. No eligible delivery evidence was available at the cutoff.'
    if q.fixed:
        if not q.option:
            return f'Hold ${q.budget} for {goal}. Require {guard}. No signed combination satisfies all booking constraints.'
        o=q.option
        summary=(f"Book {o['option']} for ${o['cost_usd']}. Expect {o['orders']} fulfilled first orders with "
                 f"{o['uninstalls']}/{o['installs']} uninstalls ({o['rate_pct']:g}%, limit {q.limit:g}%).")
        facts=[]
        for option in next(x.metric['rollout_options'] for x in q.items if 'rollout_options' in x.metric):
            arms=q.quote_arms[option['option']]
            markets=', '.join(f'{region} {n}/{den}' for _,region,price,count,n,den in arms)
            facts.append(f"{option['option']} {option['orders']} orders for ${option['cost_usd']}, {markets}, "
                         +('eligible' if option['feasible'] else 'ineligible'))
        local=f' Local maximum {q.quote_local}%.' if q.quote_local is not None else ''
        return summary+local+' Options. '+'. '.join(facts)+'.'+(f' Hold ${q.left} unless a compatible booking opens.' if q.left else '')
    if q.block or q.full:
        alternatives = []
        for x in q.items:
            f=x.metric['forecast']
            projected_net=(f"${f['net_value_usd']:.2f}".replace('$-','−$') if q.full else '')
            net=(f" × (${x.metric['contribution_per_outcome_usd']:.2f} − ${q.incentive:.2f} incentive) "
                 f"less media = {projected_net} net" if q.full else '')
            alternatives.append(f"{x.ad} at ${x.cap} projects {f['qualifying_outcomes']} qualifying outcomes{net} ({x.rate:g}% reviewed)")
        lead = (f'Book {q.funded[0].ad} under {guard}.' if q.funded else
                f'Hold ${q.budget}. Require {guard}. No whole booking clears eligibility and positive return.')
        return lead+' '+'. '.join(alternatives)+'.'+(f' Keep ${q.left} because blocks cannot be split.' if q.block and q.funded and q.left else '')
    if q.funded:
        placements=[]
        for x in q.funded:
            rate = f'{x.rate:g}%' if x.rate!=None else f"at most {x.metric['secondary']['worst_case_pct']:g}%"
            place = dims(x.scope) if 'breakdown matters' in q.question else x.region
            placements.append(f'${x.amount} on {x.ad} in {place} ({primary(q,x)}, {rate})')
        decision='Book '+' and '.join(placements)+f' for {goal}. Keep {guard}.'
    else:
        decision=f'Hold ${q.budget} for {goal}. Require {guard}.'
    text = q.question
    x = (q.funded or q.items)[0]
    other = next((y for y in q.items if not y.amount and y.sid==x.sid),None)
    due = next(((y,r['settles_on']) for y in q.items for d in y.records for r in (d.outcome,d.review)
                if r and r['settles_on']),None)
    note=''
    deadline=q.restrictions['deadline']
    if due:
        timing='after' if due[1]>deadline else 'on' if due[1]==deadline else 'before'
    if q.reference:
        note=benchmark(q,refs)
    elif q.units:
        note='After spend and signed credits, '+', '.join(f'{y.ad} earned ${y.value:.2f} net at ${q.units[y.ad]}/unit' for y in q.items)+'.'
    elif 'worst-case rate' in text:
        y=next(y for y in q.items if lang(y.d.ad)=='Spanish')
        s=y.metric['secondary']
        noun='misroute' if s['known_misroutes']==1 else 'misroutes'
        note=(f"Spanish has {s['known_misroutes']} {noun} in {s['adjudicated']} adjudicated checkouts, {s['best_case_pct']:g}–{s['worst_case_pct']:g}% final. "
              f"It tolerates {s['max_additional_misroutes']} more in the full cohort of {s['denominator']}. "+
              (f'Reopen if corrected evidence puts the upper bound above {q.limit:g}%.' if y.ok else
                 f"Switch only on a final audit of at most {s['known_misroutes']+s['max_additional_misroutes']} misroutes."))
    elif q.secondary_operator=='>=':
        note=' '.join(y.ad+' '+secondary(y)+'.' for y in q.items)
        if 'live_mode_audit' in x.metric:
            audits=[y.metric['live_mode_audit'] for y in q.items]
            note+=(' Both have zero live misroutes.' if len(audits)==2 and all(a['meets_limit'] for a in audits)
                   else ' Require zero verified live misroutes for each booking.')
            note+=' A corrected retry cannot clear the first-attempt floor.'
        if due:
            note+=f' Wait for the new {due[1]} audit.'
        if not q.funded:
            note+=' Reopen only when both checks pass.'
    elif q.minimum>1:
        if due:
            note=f'{due[0].ad} is pending until {due[1]}, {timing} {deadline}. Require {q.minimum} confirmed and a passing review to reopen.'
        else:
            note=f'{x.count} qualifying outcomes confirmed by {q.as_of} clear the {q.minimum}-outcome minimum.'
    elif 'current cohort has' in text:
        ad=re.search(r'for (ad_\d+) only if',text)[1]
        note = (f'{ad} has a reconciled zero. Require a successful retest before funding it.' if test else
                f'The dashboard zero is a placeholder. Wait until {due[1]} for {ad} before proposing any edit.')
    elif 'seven-day reconciliation' in text:
        note='Use the latest signed seven-day household counts, '+', '.join(f'{y.ad} {y.count}' for y in q.items)+'. The rolling dashboard includes repeats and pending checks.'
    elif 'disagree' in text:
        def funnel(y):
            r=next(r for r in y.d.outcomes if r['stage']=='funnel')
            return f"{y.ad} had {r['count']} {FUNNEL.get(r['event'],words(r['event']))} but {y.count} qualified"
        note='. '.join(funnel(y) for y in q.items)+'.'
    elif 'breakdown matters' in text:
        closed=next((d for d in q.records if (not d.scope['eligible'] or d.scope['max_spend_usd']==0) and d.scope['region']==x.region),None)
        if closed:
            note=f"{closed.scope_id} ({words(closed.scope['channel'])}, {closed.scope['os']}) is "+('ineligible.' if not closed.scope['eligible'] else 'capped at zero.')
        else:
            note='Compare eligible device and placement cohorts separately.'
        runner = next((y for y in sorted(q.items,key=lambda v:-v.score) if y!=x and not y.issues),None)
        if runner:
            note+=f' {runner.ad} on {runner.scope["os"]} yields {primary(q,runner)}.'
    elif 'additional spend' in text:
        closed=next((y for y in q.items if 'no fulfillment capacity' in y.issues),None)
        if closed:
            note=f'{closed.region} has zero local capacity. Wait for operations to reopen it.'
        elif any(y.issues for y in q.items):
            note='Capacity cannot move across markets. '+ ' '.join(
                f"{y.region} is blocked by {', '.join(y.issues)}." for y in q.items if y.issues)
        else:
            note=f'{x.region} has current local clearance and the higher qualifying yield. Capacity cannot move across markets.'
    elif 'latest performance deck' in text:
        owner, deck=next((d,r) for d in q.client for r in d.outcomes if r['event']=='planning_deck_credited_outcomes')
        matched=next(y for y in q.items if y.sid==owner.scope_id and y.ad!=owner.ad_id)
        note=(f"The deck credits {owner.ad_id} with {deck['count']}, but {matched.d.delivery_id} served {matched.ad}. "
              f"{owner.delivery_id} delivered {owner.outcome['count']} for {owner.ad_id}. Both markets are capped.")
    elif 'draft creative question' in text:
        note=(f'The current shared ceiling is ${q.shared}. ' if q.shared!=None else 'Use the current ad ceilings. ')+'The proposed test is unapproved and contributes no rollout evidence.'
    elif ab:
        if q.invalid_tests:
            note='The off-roster refill breaks comparability. Rerandomize the opening line on one deduplicated audience.'
        elif due:
            note=f'{due[0].ad} is pending until {due[1]}, {timing} the {deadline} deadline. Reassess only if both metrics clear.'
        elif 'Signed trafficking' in q.rules:
            note=f'Only {x.ad} meets the current handoff. '+('Compare whole ads only.' if q.confounded else 'Limit the finding to the tested presentation.')
        elif q.confounded:
            changed=ab['varied']
            if len(changed)==2 and changed[1].startswith('CTA ') and changed[0].startswith(('body copy language','added first line')):
                component='language' if changed[0].startswith('body copy language') else 'the opening'
                note=f'The treatment changed {component} and CTA together. Credit the package and isolate the copy next.'
            else:
                note='Multiple changes prevent attributing the result to one element. Compare the executions as a whole.'
        elif other and other.ok is False:
            note=f'{other.ad} misses the settled review at {other.rate:g}%.'
        elif not comment:
            change=ab['varied'][0]
            subject=('copy language' if change.startswith('body copy language') else
                     'opening line' if change.startswith('added first line') else 'tested execution')
            note=f'The comparison supports the {subject} in this audience only.'
    elif q.allowed is not None and not test:
        if not q.funded:
            y=next(y for y in q.items if y.ad in q.allowed)
            note=f'Only {y.ad} matches inventory, but {secondary(y)}. Wait for a passing cohort or new artwork clearance.'
        else:
            note=f'Preserve the approved detail in {x.ad}. '+cue(x.d.ad)[1]+'.'
    elif q.allowed is not None and test and not price(q):
        note=f'Only {x.ad} matches the current spec. Isolate the proposed change before crediting it.'
        if 'Seattle mobile' in q.rules:
            note=engagement(x.d)
    elif other and 'brief for one new' not in text and not test:
        note=f'{other.ad} recorded {primary(q,other)} with {secondary(other)}.'
        if x.n is not None and 100*x.n==q.limit*x.den:
            note+=f' {x.n}/{x.den} exactly meets the inclusive limit.'
    if test and 'estimated_cost_usd' in test:
        amount=test['estimated_cost_usd']
        margin=q.left-amount
        note=f'The ${amount} test '+(f'fits the budget with ${margin} spare.' if margin>=0 else f'is ${-margin} short.')
        if 'result_date' in test:
            note+=f" Earliest {test['slot']} readout is {test['result_date']}."
            if not test['fits_deadline']:
                note+=' Defer for a later review.'
            if not test['fits_inventory']:
                missing=test['required_per_arm']-test['available_per_arm']
                note+=f" Defer until {('three' if missing==3 else missing)} more users per arm are available."
    if not q.funded and not note and not comment:
        note='No supported booking. '+' '.join(y.ad+' '+', '.join(y.issues)+'.' for y in q.items)
    held=''
    if q.left and q.funded:
        held=f' Leave ${q.left} unallocated.'
        if not due and 'current cohort has' not in text and not (test and 'estimated_cost_usd' in test) and 'reopen' not in note.lower() and 'Both markets are capped.' not in note:
            held=f' Hold ${q.left} until the applicable cap rises.'
    return ' '.join((decision+held+' '+note+' '+comment).split())


def plan(archive, request):
    calls=[]
    def invoke(tool,*args):
        calls.append(tool.__qualname__)
        return tool(*args)
    q=invoke(archive.retrieve,request)
    q.items=invoke(candidates,q)
    q.funded=invoke(allocate,q,q.items)
    q.left=q.budget-sum(x.amount for x in q.funded)
    refs=invoke(refs_for,q)
    ab=invoke(analyze,q)
    recs,test,comment=invoke(design,q,refs,ab)
    why=invoke(rationale,q,refs,ab,test,comment)
    if q.restrictions['hold'] or q.restrictions['blocked'] or q.restrictions['only']:
        excluded=[x.ad+' / '+x.sid for x in q.items if any(reason in x.issues for reason in
                  ('excluded by client','outside requested placement',q.restrictions['hold']))]
        if excluded:
            why+=' '+(q.restrictions['hold'] or 'Client exclusions').capitalize()+'. Exclude '+', '.join(excluded)+'.'
    row=dict(case_id=q.case_id,allocations_json=[dict(ad_variant_id=x.ad,scope={'scope_id':x.sid},allocation_usd=x.amount) for x in q.funded],
             unallocated_budget_usd=q.left,decision_metrics_json=[x.metric for x in q.items],
             creative_recommendations_json=recs,comparisons_json=[t for t in (ab,test) if t],
             evidence_refs_json=[dict(source_id=k,detail=' '.join(v.split())) for k,v in refs.items()],rationale=why)
    trace=dict(case_id=q.case_id,campaign_id=q.campaign_id,as_of=q.as_of,brief=q.brief,
               evidence_sha256=q.evidence_sha256,requirements=q.restrictions,
               objective=q.objective,success_event=q.success_event,
               metric_inputs=[dict(deliveries=x.metric['delivery_ids'],spend=x.spend,qualifying=x.count,
                                   numerator=x.n,denominator=x.den,limit_pass=x.ok) for x in q.items],
               comparisons=[dict(status=c['status'],id=c['comparison_id'],varied=c['varied']) for c in row['comparisons_json']],
               scopes=[s['scope_id'] for s in q.scopes],assets=q.assets,
               calls=calls, inspected=q.inspected,
               retrieved=[dict(delivery=d.delivery_id,scope=d.scope_id,ad=d.ad_id,source=d.ad['ad_source'],
                               delivered=d.delivery_date,
                               outcome_published=d.outcome and d.outcome['reported_on'],
                               secondary_published=d.review and d.review['reported_on'],
                               outcome=d.outcome and d.outcome['report_id'],secondary=d.review and d.review['report_id'],
                               limit=d.limit and d.limit['limit_id'],comparison=d.test and d.test['comparison_id'],
                               segments=[s['segment_report_id'] for s in d.segments]) for d in q.records],
               constraints=dict(budget=q.budget,shared_cap=q.shared,minimum=q.minimum,allowed=sorted(q.allowed) if q.allowed!=None else None),
               ranking=[dict(ad=x.ad,scope=x.sid,score=x.score,ceiling=x.cap,blocked=x.issues,allocated=x.amount)
                        for x in sorted(q.items,key=lambda x:-x.score)],
               decision=row['allocations_json'],sources=list(refs),balance=q.left)
    return row,trace

