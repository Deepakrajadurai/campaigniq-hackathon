"""Turn verified reports into candidates, then solve the applicable booking problem."""
from collections import defaultdict
from decimal import Decimal
import re
from evidence import Record, latest
from creative import clearance
from contract import restriction_reason

CPO = 'cost_per_outcome'
NET = 'net_value'
MAX = 'max_confirmed_outcomes'


def cents(x):
    return int(Decimal(str(x))*100)


def percent(a, b):
    return round(100*a/b, 2) if a is not None and b else None


def pass_rate(q, n, den):
    if n is None or not den:
        return None
    diff = 100*n - Decimal(q.secondary_limit_pct)*den
    return diff <= 0 if q.secondary_operator == '<=' else diff >= 0


def parse_terms(q):
    q.allowed = clearance(q) if q.client else set()
    q.minimum = int((re.findall(r'Require at least (\d+) confirmed', q.question) or [1])[0])
    caps = re.findall(r'shared cap published and effective on ([\d-]+) (?:was|is) \$(\d+)', q.question)
    q.shared = max(((dt, int(m)) for dt, m in caps if dt <= q.as_of), default=('', None))[1]
    q.block = 'No partial blocks' in q.question
    q.full = 'full-budget alternatives' in q.question
    q.fixed = 'three fixed booking options' in q.question
    q.units = {}
    terms = re.search(r'contribution terms published and effective on ([\d-]+) are \$(\d+) per qualifying unit for (ad_\d+) and \$(\d+) for (ad_\d+)', q.question)
    if terms and terms[1] <= q.as_of:
        q.units = {terms[3]: int(terms[2]), terms[5]: int(terms[4])}
    q.incentive = float(q.incentive_cost_usd or 0)
    q.invalid_tests = {d.test['comparison_id'] for d in q.records if d.test and not d.scope['eligible']}


def snapshot(records, name, key, date):
    parts = [getattr(d, name) for d in records]
    if not all(parts):
        return None, 'unavailable'
    if any(x[key] is None or (x['settles_on'] or '') > date for x in parts):
        return None, 'pending'
    return sum(x[key] for x in parts), 'confirmed'


def aggregate(q, records):
    d = records[0]
    sid, ad = d.scope_id, d.ad_id
    if len(records) > 1:
        assert all(x.test and x.scope_id == sid and x.ad_id == ad and
                   x.test['arm_id'] == d.test['arm_id'] and x.test['comparison_id'] == d.test['comparison_id']
                   for x in records)
        assert d.test['comparison_id'] not in q.invalid_tests
    cost = sum(cents(x.spend_usd) for x in records)
    spend = cost/100
    count, status = snapshot(records, 'outcome', 'count', q.as_of)
    n, state = snapshot(records, 'review', 'numerator', q.as_of)
    reviews = [x.review for x in records if x.review]
    den = sum(x['denominator'] or 0 for x in reviews) if reviews else None
    windows = {s['window_days'] for s in reviews}
    if not den or len(windows)!=1:
        n, state = None, 'unavailable'
    rate = percent(n, den)
    ok = pass_rate(q, n, den)
    metric = dict(ad_variant_id=ad, scope={'scope_id': sid}, spend_usd=spend, qualifying_outcomes=count,
                  delivery_ids=[x.delivery_id for x in records])
    secondary = dict(name=q.secondary_metric, unit='percent', value=rate, status=state,
                     operator=q.secondary_operator, limit=q.limit, meets_limit=ok, numerator=n,
                     denominator=den, window_days=next(iter(windows)) if len(windows)==1 else None)
    if state=='pending' and den and 'worst-case rate' in q.question:
        partial = re.search(r'records (\d+) misroutes among the (\d+) adjudicated', q.question)
        known, done = map(int, partial.groups())
        high = known+den-done
        ok = pass_rate(q, high, den)
        secondary.update(best_case_pct=percent(known,den), worst_case_pct=percent(high,den),
                         unresolved=den-done, adjudicated=done, known_misroutes=known,
                         max_additional_misroutes=int(den*Decimal(q.secondary_limit_pct)//100)-known, meets_limit=ok,
                         authorization_basis='worst case at fixed denominator')
    clean = True
    if 'Require zero live-mode' in q.question:
        audit = latest(x for x in d.reviews if x['metric']=='live_mode_misrouting_rate')
        clean = bool(audit and audit['numerator']==0 and audit['denominator'] and (audit['settles_on'] or '')<=q.as_of)
        metric['live_mode_audit'] = dict(numerator=audit['numerator'], denominator=audit['denominator'],
                                           limit=0, meets_limit=clean, source_id=audit['report_id'])
    value = None
    unit = 'USD'
    unit_price = float(q.outcome_value_usd or q.units.get(ad, 0))
    reason = d.limit['reason'] if d.limit else ''
    terms = re.search(r'Contribution is \$([\d.]+) per qualifying', reason)
    if terms:
        unit_price = float(terms[1])
    if q.objective == NET:
        if unit_price:
            metric.update(contribution_per_outcome_usd=unit_price, incentive_per_outcome_usd=q.incentive)
            if count is not None:
                value = (count*(cents(unit_price)-cents(q.incentive))-cost)/100
                metric['net_per_dollar'] = round(value/spend, 5)
    elif q.objective == MAX:
        value, unit = count, 'count'
    elif count:
        value = round(spend/count, 2)
    if value is None and status=='confirmed':
        status = 'unavailable'
    if count is not None:
        metric['outcomes_per_100_usd'] = round(100*count/spend, 3)
    metric.update(primary=dict(name=q.objective, value=value, unit=unit, status=status), secondary=secondary)
    scope_cap = d.scope['max_spend_usd']
    ad_cap = d.limit['max_spend_usd'] if d.limit else None
    cap = min([q.budget]+[x for x in (scope_cap, ad_cap) if x is not None])
    capacity = d.limit['remaining_capacity'] if d.limit else None
    if capacity is not None:
        cap = min(cap, (capacity*cost)//(100*count) if count else 0)
    issues = []
    revoked=restriction_reason(q.restrictions,ad,sid)
    if revoked:
        issues.append(revoked)
    if not d.scope['eligible'] or d.ad['ad_source']!='campaign':
        issues.append('outside the approved audience')
    if q.allowed is not None and ad not in q.allowed:
        issues.append('outside creative clearance')
    if d.test and d.test['comparison_id'] in q.invalid_tests and d.test['arm_id']!='arm_01':
        issues.append('unverified assignment roster')
    if not cap:
        issues.append('no fulfillment capacity' if capacity==0 else 'no spend room')
    if count is None:
        issues.append('qualifying count '+status)
    elif count < q.minimum:
        issues.append(f'{count} confirmed, need {q.minimum}')
    if ok is not True:
        issues.append('secondary '+state if ok is None else 'secondary limit missed')
    if not clean:
        issues.append('live-mode audit failed')
    score = (value if q.objective==NET else count) or 0
    score /= spend
    if q.block or q.full:
        price = ad_cap
        if price is None or cap < price or (q.full and price!=q.budget):
            issues.append('full booking unavailable')
        if price is not None and count is not None:
            projected = cents(price)*count//cost
            score = projected if q.block else (projected*(cents(unit_price)-cents(q.incentive))-cents(price))/100
            metric['forecast'] = dict(status='projected', reservation_usd=price, qualifying_outcomes=projected,
                                      method='floor(reservation × observed outcomes / observed spend)')
            if q.full:
                metric['forecast']['net_value_usd'] = score
            cap = price
    if score <= 0 and count:
        issues.append('no positive return')
    return Record(d=d, ad=ad, sid=sid, region=d.scope['region'], scope=d.scope, records=records,
                  spend=spend, count=count, rate=rate, n=n, den=den, value=value, ok=ok, metric=metric,
                  issues=issues, score=score, cap=int(cap), amount=0)


def candidates(q):
    parse_terms(q)
    groups = defaultdict(list)
    for d in q.client:
        groups[d.scope_id,d.ad_id].append(d)
    return [aggregate(q, g) for g in groups.values()]


def fixed_options(q, items):
    """Enumerate compatible subsets of standalone buys and the overlapping bundle."""
    first = re.findall(r'spend \$(\d+) on (ad_\d+) in (\w+) for (\d+) qualifying orders from (\d+) installs with (\d+) expected', q.question)
    bundle = re.search(r'bundle: spend \$(\d+) on (\w+) (ad_\d+) for (\d+) qualifying orders and \$(\d+) on (\w+) (ad_\d+) for (\d+)',q.question)
    counts = re.findall(r'(\d+)(?: uninstall)? from (\d+) (\w+) installs', q.question)
    alone = [(a, r, int(p), int(c), int(n), int(b)) for p,a,r,c,b,n in first]
    both = [(bundle[j+2],bundle[j+1],int(bundle[j]),int(bundle[j+3]),int(n),int(b))
            for j,(n,b,_) in zip((1,5),counts)]
    assert len(alone)==len(both)==2
    local = re.search(r'also a (\d+)% uninstall cap', q.question)
    lookup = {(x.ad,x.region):x for x in items}
    q.quote_local=int(local[1]) if local else None
    q.option=None
    q.quote_arms={}
    best = (0,0)
    chosen = []
    audit = []
    for label, lines in [(alone[0][1]+' only',alone[:1]),(alone[1][1]+' only',alone[1:]),('both standalone buys',alone),('bundle',both)]:
        price, count, n, den = [sum(z[i] for z in lines) for i in range(2,6)]
        q.quote_arms[label]=lines
        valid = price<=min(q.budget,q.shared if q.shared is not None else q.budget) and pass_rate(q,n,den)
        for ad,r,p,c,a,b in lines:
            x = lookup.get((ad,r))
            valid = (valid and x is not None and p<=x.cap and not restriction_reason(q.restrictions,ad,x.sid)
                     and (q.allowed is None or ad in q.allowed)
                     and (not local or a*100<=int(local[1])*b))
        audit.append(dict(option=label, cost_usd=price, orders=count, uninstalls=n, installs=den,
                          rate_pct=percent(n,den), feasible=valid))
        if valid and (count,-price)>best:
            chosen, best, q.option = lines,(count,-price),audit[-1]
    funded = []
    for ad,r,p,c,n,b in chosen:
        x = lookup[ad,r]
        x.amount=p
        x.metric['forecast']=dict(status='projected', spend_usd=p, qualifying_outcomes=c,
                                  uninstalls=n, installs=b, rate_pct=percent(n,b))
        funded.append(x)
    (funded or items)[0].metric['rollout_options']=audit
    return funded


def allocate(q, items):
    if not items:
        return []
    if q.fixed:
        return fixed_options(q,items)
    # Continuous media has constant marginal yield and nested (laminar) ceilings.
    # An exchange from a lower-ranked feasible line can never improve the result.
    remaining = min(q.budget, q.shared if q.shared is not None else q.budget)
    used = defaultdict(int)
    funded = []
    for x in sorted(items, key=lambda x: (-x.score, x.ad, x.sid)):
        if x.issues or not remaining:
            continue
        limit = x.scope['max_spend_usd']
        room = remaining if limit is None else int(limit)-used[x.sid]
        x.amount = min(remaining, x.cap, room)
        if x.amount:
            used[x.sid] += x.amount
            remaining -= x.amount
            funded.append(x)
            if q.block or q.full:
                break
    return funded

