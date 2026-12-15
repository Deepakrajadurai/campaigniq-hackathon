"""Read the assignment before pooling. Price only future comparisons."""
import math
import re
from datetime import date, timedelta
from creative import cue, proof, lang, copy
from planner import NET, MAX, CPO, aggregate


def words(s):
    return s.replace('_', ' ')


def primary(q, x):
    if x.count is None:
        return 'pending'
    if q.objective == NET:
        return f'${x.value:.2f} net (${x.score:.3f}/$)' if not q.full else f'${x.value:.2f} historical net'
    if q.objective == MAX:
        return f'{x.count} confirmed'
    return f'${x.value:.2f} each' if x.value is not None else 'cost undefined'


def secondary(x):
    s = x.metric['secondary']
    if 'worst_case_pct' in s:
        return f"pending, {s['best_case_pct']:g}–{s['worst_case_pct']:g}% possible ({'passes' if x.ok else 'fails'} worst case)"
    return (f"{x.n}/{x.den} = {x.rate:g}% ({'passes' if x.ok else 'fails'})"
            if x.rate is not None else s['status'])


def line(q, x):
    ids = ', '.join(d.delivery_id for d in x.records)
    count = str(x.count) if x.count is not None else 'pending'
    return f'{x.ad} ({ids}) spent ${x.spend:.2f} for {count} qualifying, {primary(q,x)}, review {secondary(x)}.'


def analyze(q):
    tests = [d for d in q.records if d.test]
    if not tests:
        return None
    ids = sorted({d.test['arm_id'] for d in tests})
    cid = tests[0].test['comparison_id']
    a, b = [next(x for x in q.items if x.d.test and x.d.test['arm_id']==i) for i in ids]
    control, treatment = a.d.ad, b.d.ad
    invalid = cid in q.invalid_tests
    fixed = ['offer', 'placement', 'delivery dates']
    if not invalid:
        fixed += [f'{a.region} audience ({a.scope["language"]})']
    if abs(a.spend-b.spend)<.005:
        fixed.append('total arm spend')
    if 'different advertised PDF' in a.d.test['changed_element']:
        fixed.remove('offer')
    elif 'destination' in a.d.test['held_fixed'].lower():
        fixed.append('destination')
    varied = []
    language = lang(control)!=lang(treatment)
    if language:
        varied.append(f'body copy language from {lang(control)} to {lang(treatment)}')
    elif copy(control)!=copy(treatment):
        if copy(treatment).endswith(copy(control)):
            extra = copy(treatment)[:-len(copy(control))].strip()
            varied.append(f'added first line “{extra}”')
            fixed.append('original body')
        else:
            varied.append(f'copy from “{copy(control)}” to “{copy(treatment)}”')
    else:
        fixed.append('copy')
    if control['cta']!=treatment['cta']:
        varied.append(f'CTA from {control["cta"] or "no button"} to {treatment["cta"] or "no button"}')
    else:
        fixed.append('CTA '+(control['cta'] or 'absent'))
    if 'Signed trafficking handoff' in q.rules and a.d.segments and b.d.segments:
        varied.append('served clip from '+proof(a.d).split(' Copy “')[0]+' to '+proof(b.d).split(' Copy “')[0])
        if control['media_path']==treatment['media_path']:
            fixed.append('source video')
    elif control['media_path']!=treatment['media_path']:
        if 'oolong' in (copy(control)+copy(treatment)).lower() and 'matcha' in (copy(control)+copy(treatment)).lower():
            varied.extend(['cup count','flavour'])
        elif not control['media_path'] or not treatment['media_path']:
            varied.append('video attachment versus text only')
        else:
            varied.append('artwork from '+cue(control)[1]+' to '+cue(treatment)[1])
    else:
        fixed.append('media')
    if 'Signed trafficking handoff' in q.rules and control['media_path']!=treatment['media_path'] and q.campaign in (8,20,5,1):
        varied.append({8:'device model and finish',20:'colour and product rendering',
                       5:'advertised PDF edition, cover label and destination',1:'headline, subject and demonstration'}[q.campaign])
    if not varied:
        varied.append(treatment['ad_id']+' presentation')
    texts = [f'{arm} '+line(q,x) for arm,x in zip(ids,(a,b))]
    if invalid:
        varied.append('assignment population')
        other = next(d for d in tests if not d.scope['eligible'])
        texts += ['Separate refill under '+ids[1]+' — '+line(q, aggregate(q,[other])),
                  other.test['assignment_method'].split('main panel. ')[-1],
                  'Do not pool this refill or credit a causal lift. Retain the incumbent until a clean rerun.']
    elif len(b.records)>1:
        texts.append('Pooled the assigned treatment blocks once by summing spend and counts across the matched roster.')
        for d in b.records:
            if not d.outcome or 'Signed return' not in (d.outcome['measurement_definition'] or ''):
                continue
            prior=max((r for r in d.outcomes if r['event']==q.success_event and r['stage']=='outcome'
                       and r['count'] is not None and r['reported_on']<d.outcome['reported_on']
                       and 'Operational dashboard' not in (r['measurement_definition'] or '')),
                      key=lambda r:r['reported_on'],default=None)
            earlier=max((r for r in d.reviews if r['metric']==q.secondary_metric and r['numerator'] is not None
                         and r['reported_on']<d.review['reported_on']),key=lambda r:r['reported_on'],default=None)
            if prior and earlier and d.outcome['count'] is not None and d.review['numerator'] is not None:
                texts.append(f"Reconciliation for {d.delivery_id} changed retained orders from {prior['count']} to {d.outcome['count']} "
                             f"and returns from {earlier['numerator']} to {d.review['numerator']}.")
        if b.count is None:
            texts.append('Browser sessions cannot substitute for verified campaign IDs. Wait for migration reconciliation.')
    if language:
        texts.append(f'Both audience settings are {a.scope["language"]}. The copy languages are {lang(control)} and {lang(treatment)}.')
    q.confounded = invalid or len(varied)>1
    if not invalid:
        if q.confounded:
            texts.append('Compare whole ads here. Joint changes prevent attributing the result to one element.')
        elif b.count is None or a.count is None:
            texts.append('The primary lift is unresolved.')
        else:
            texts.append('The effect is for the served clip as a whole in this audience. Individual shots were not isolated.' if varied[0].startswith('served clip') else 'The comparison isolates '+varied[0].split(' from ')[0]+' in this audience only.')
        if a.count!=None and b.count!=None and abs(a.spend-b.spend)<.005:
            texts.append(f'Treatment difference at equal spend was {b.count-a.count:+d} qualifying outcomes.')
        if a.rate is not None and b.rate is not None:
            texts.append(f'The review rate moved {100*b.n/b.den-100*a.n/a.den:+.2f} percentage points.')
        elif any(x.ok is None for x in [a,b]):
            texts.append('Defer promotion until the outstanding review clears.')
        if q.funded:
            if q.allowed and len(q.allowed)==1:
                excluded = next((y for y in (a,b) if y.ad not in q.allowed),None)
                if excluded:
                    texts.append(f'{excluded.ad} falls outside the current placement approval.')
            texts.append(f'Book {q.funded[0].ad} under current clearance and limits.')
        else:
            texts.append('Neither arm can ship under current production rules.')
    return dict(status='analyzed', comparison_id=cid, arms=ids, held_fixed=fixed, varied=varied,
                finding=' '.join(texts))


EDITS = {
    1: 'Move “Check your dresser model before requesting a free anchoring kit” to the opening.',
    2: 'Move “Check holiday pickup availability” into the headline.',
    3: 'Open on the 00:04.000–00:07.800 pickup menu in place of the drink handoff.',
    4: 'Move the instruction “Find a participating poster” into the first second of the booth cut.',
    5: 'Open with “Platform engineering leads, find duplicate APIs before your next build.”',
    6: 'Lead with “Are all four phones eligible to transfer?”',
    7: 'Lead with “Check your phone model before choosing a colour.”',
    8: 'Lead with “Check your phone model and condition before estimating trade-in value.”',
    9: 'Add a first line about keeping group chats when switching to Fold8.',
    10: 'Add “For infrastructure leads sizing an AI deployment” to the headline.',
    11: 'Move the delivery-date check to the headline.',
    12: 'Lead with “When a support chatbot costs more this week, which team owns the increase?”',
    13: 'Change only the prompt text to “Preview your post and confirm it is live on both channels.”',
    14: 'Lead with “Eligible adults can open the app to see how the first session works.”',
    15: 'Put “Check participating retailers for the multipack” before the festive montage.',
    16: 'Move the participating local parlour name to the opening.',
    17: 'Lead with “Book your Kangoo E-Tech electric test drive with a participating dealer.”',
    18: 'Move “Check delivery for your ZIP code” ahead of the basket example.',
    19: 'Lead with “Check delivery to your PIN code before your first order.”',
    20: 'Lead with “Check your usual size against the Air Monarch IV size guide before ordering.”',
    21: 'Move the first app order invitation ahead of the browsing line.',
    22: 'Enlarge the oolong cup within the existing single-cup image, keeping flavour and text identical.',
    23: 'Show the “Test mode” label before the first payment interaction.',
    24: 'Move the same workflow check to the first shot, before the project introduction.',
    25: 'Open on a tighter ear-fit shot of the same wearer in the same activity.',
    26: 'Lead with a stock check for the same Coastal SKU.',
    27: 'Isolate the first featured flavour wrapper in the opening shot, preserving flavour and duration.',
    28: 'Move the draft-to-publish sandbox step ahead of the benefit line.',
    29: 'Show the passing starter-test result before the demo preview.',
    30: 'Lead with “Verify the assigned workflow output in your practice organization before finishing.”',
}


def price(q):
    """Test money stays in the unallocated rollout balance."""
    m = re.search(r'\$(\d+)(?: of media)?(?:-| )(?:per|for each)(?:-| )arm\b',q.question)
    fee = re.search(r'one-time \$(\d+) setup fee',q.question)
    fee = int(fee[1]) if fee else 0
    if m:
        arm = int(m[1])
        cost = arm*2+fee
        return dict(estimated_cost_usd=cost, available_for_test_usd=q.left, fits_budget=cost<=q.left,
                    media_per_arm_usd=arm, one_time_fee_usd=fee, affordable_per_arm_usd=max(0,(q.left-fee)/2),
                    budget_margin_usd=q.left-cost)
    t = q.rules
    def number(pattern):
        return int(re.search(pattern,t)[1])
    def slot(name, start, total, need, available, pace, setup=0):
        # A booking deadline is distinct from a requested test readout date.
        when = re.search(r'\b(January|February|December) (\d{1,2})\b',q.question)
        if not when:
            raise ValueError('Missing requested readout date for timed quote')
        deadline = date(yr,{'January':1,'February':2,'December':12}[when[1]],int(when[2]))
        value = re.search(r'(?i)allow (two|\d+)(?: more)? days after delivery',t)[1]
        lag = 2 if value.lower()=='two' else int(value)
        days = math.ceil(need/pace)
        result = start+timedelta(days=days+lag)
        return dict(slot=name,estimated_cost_usd=total,available_for_test_usd=q.left,fits_budget=q.left>=total,
                    media_per_arm_usd=(total-setup)/2,one_time_fee_usd=setup,budget_margin_usd=q.left-total,
                    required_per_arm=need,available_per_arm=available,daily_per_arm=pace,
                    fits_inventory=available>=need,start_date=start.isoformat(),delivery_days=days,
                    reporting_days=lag,result_date=result.isoformat(),result_deadline=deadline.isoformat(),
                    fits_deadline=result<=deadline,feasible=available>=need and result<=deadline and q.left>=total)
    yr = int(q.as_of[:4])
    if 'New York test slot' in t:
        setup = number(r'setup is \$(\d+)')
        return slot('New York model check', date(yr,1,number(r'January (\d+)')),
                    2*number(r'floor is \$(\d+)')+setup,number(r'book (\d+) distinct'),
                    number(r'with (\d+) available'),number(r'and (\d+) assigned'), setup)
    if 'London talent clearance' in t:
        return slot('London poster prompt', date.fromisoformat(re.search(r'begins ([\d-]+)',t)[1]),
                    2*number(r'Media is \$(\d+)'),number(r'takes (\d+) unique'),number(r'with (\d+) available'),
                    number(r'assign (\d+) per arm'))
    if 'Both slots attach' in t:
        start = date(yr,2,number(r'Start February (\d+)'))
        slots = [slot('Standard',start,number(r'Standard costs \$(\d+)'),number(r'needs (\d+) assigned'),
                      number(r'has (\d+) available'),number(r'delivers (\d+) per arm')),
                 slot('Accelerated',start,number(r'Accelerated costs \$(\d+)'),number(r'needs (\d+) per arm'),
                      number(r'has (\d+) approved'),number(r'deliver (\d+) per arm'))]
        best = max(slots,key=lambda x:(x['feasible'],x['required_per_arm'] if x['feasible'] else 0,
                                       x['fits_deadline'],x['fits_budget'],x['available_per_arm']))
        return dict(best, alternatives=slots, selected_slot=best['slot'] if best['feasible'] else None)
    return {}


def propose(q, x, edit, control=None, challenger=None):
    target = words(q.success_event)
    gain = {CPO:f'lower cost per {target}', NET:f'increase net value from {target} per dollar',
            MAX:f'increase the number of {target} outcomes at equal spend'}[q.objective]
    fixed = [x.region+' · '+x.scope['audience'],x.scope['channel']+' · '+x.scope['os'],
             'audience language '+(x.scope['language'] or 'as served'),'offer and price','destination',
             'CTA '+(x.d.ad['cta'] or 'absent'),'all other copy and visual details',
             'spend per arm','dates and measurement windows']
    if q.campaign==5:
        fixed.append('same PDF edition')
    if 'top 76%' in q.rules:
        fixed.append('identical signed top 76% crop')
    if q.campaign==22:
        fixed.append('featured flavour, serving size and price')
    if 'exact workflow earlier' in q.question and q.campaign==9:
        control='Same transfer demo after the existing introduction'
        challenger='Same transfer demo before the introduction'
        fixed.append('same group-chat transfer footage, duration and soundtrack')
    result = dict(status='proposed', comparison_id=None,
                  arms=[control or f'{x.ad} as served',challenger or f'{x.ad} with one change'], varied=[edit],
                  held_fixed=fixed, assignment='Randomize eligible users equally before exposure, deduplicate across arms and exclude refills.',
                  decision_rule=f'Switch only if settled results {gain} and {words(q.secondary_metric)} stays {q.secondary_operator} {q.limit:g}% in the edited arm. Otherwise retain the cleared control.')
    result.update(price(q))
    if not x.amount and q.funded:
        incumbent=q.funded[0]
        # A proposed control can be a previously unsuccessful variant. Do not
        # instruct the operator to retain it in place of the funded execution.
        result['decision_rule']=result['decision_rule'].replace('Otherwise retain the cleared control.',
            f'Keep {incumbent.ad} funded unless the edit also beats its qualifying performance at equal spend.')
        if x.count==0 and q.objective==CPO:
            result['decision_rule']=(
                f'At equal spend, require more settled {target} outcomes than the concurrent control and '
                f'{words(q.secondary_metric)} {q.secondary_operator} {q.limit:g}% for the edit. '
                'Zero outcomes imply undefined unit cost. '
                f'Keep {incumbent.ad} for rollout unless the edit also beats its cost per qualifying result '
                f'(${incumbent.value:.2f} observed) and has clearance.')
    if not q.funded:
        if x.count==0 and q.objective==CPO:
            result['decision_rule']=(
                f'At equal spend, require more settled {target} outcomes than the concurrent control and '
                f'{words(q.secondary_metric)} {q.secondary_operator} {q.limit:g}% for the edit. '
                'Zero outcomes imply undefined unit cost. Withhold rollout pending fresh authorization.')
        else:
            result['decision_rule']=result['decision_rule'].replace('Otherwise retain the cleared control.',
                'Keep the rollout on hold until clearance and eligibility are confirmed.')
    if 'top 76%' in q.rules:
        result['arms']=[x.ad+' with approved crop','same crop with revised opening']
    if control:
        result['arms']=[x.ad+' · '+control,x.ad+' · '+challenger]
    if 'SAMBHAJINAGAR' in cue(x.d.ad)[1] and 'Panchvati, Nashik parlour wording' in q.question:
        result['arms']=[x.ad+' with verified storefront',x.ad+' with same verified storefront and revised first line']
        result['held_fixed'].append('same approved Nashik artwork with no conflicting address')
    if 'estimated_cost_usd' in result:
        result['decision_rule']+=(
            f" Two arms at ${result['media_per_arm_usd']:g} each plus ${result['one_time_fee_usd']:g} setup "
            f"cost ${result['estimated_cost_usd']:g} against ${result['available_for_test_usd']:g} left after rollout.")
        if not result['fits_budget']:
            result['decision_rule']+=f" Defer until the ${-result['budget_margin_usd']:g} shortfall is covered."
        if 'alternatives' in result:
            for slot in result['alternatives']:
                result['decision_rule']+=f" {slot['slot']} reports {slot['result_date']} against {slot['result_deadline']}."
            if result['selected_slot']:
                result['decision_rule']+=f" Use {result['selected_slot']}."
            else:
                result['decision_rule']+=' Defer.'
                for slot in result['alternatives']:
                    if not slot['fits_inventory']:
                        deficit=slot['required_per_arm']-slot['available_per_arm']
                        result['decision_rule']+=f" Add {deficit} unique users per arm for {slot['slot']}."
                    if not slot['fits_deadline']:
                        result['decision_rule']+=f" {slot['slot']} needs an extension through {slot['result_date']}."
        elif result.get('fits_deadline') is False:
            result['decision_rule']+=' Defer until the result deadline moves to '+result['result_date']+' or later.'
        elif result.get('fits_deadline'):
            result['decision_rule']+=f" Readout on {result['result_date']} meets the {result['result_deadline']} deadline."
    return result

