"""Post-evaluation sensitivity report. Read-only with respect to the plans and inputs."""
import json
from fractions import Fraction
from collections import Counter
from evidence import rows,digest


def sensitivity(data,output,report):
    stats=Counter()
    fragile=[]
    for req,row in zip(rows(data/'marketing_requests.csv'),rows(output),strict=True):
        if req['case_id']!=row['case_id']:
            raise ValueError('Cases are misaligned')
        stats['cases']+=1
        limit=Fraction(req['secondary_limit_pct'])/100
        upper=req['secondary_operator']=='<='
        keys={(a['ad_variant_id'],a['scope']['scope_id']) for a in json.loads(row['allocations_json'])}
        stats['funded']+=len(keys)
        stats['held']+=int(not keys)
        for test in json.loads(row['comparisons_json']):
            stats[test['status']]+=1
            if 'estimated_cost_usd' in test:
                stats['priced']+=1
                for reason in ('budget','deadline','inventory'):
                    if test.get('fits_'+reason) is False:
                        stats[reason]+=1
        for metric in json.loads(row['decision_metrics_json']):
            key=metric['ad_variant_id'],metric['scope']['scope_id']
            if key not in keys:
                continue
            if 'fixed booking options' in req['question']:
                stats['menu']+=1
                continue
            review=metric['secondary']
            if review['status']!='confirmed':
                stats['bound']+=1
                continue
            n,d=review['numerator'],review['denominator']
            rate=Fraction(n,d)
            if (rate>limit if upper else rate<limit):
                raise ValueError('Funded review outside the limit')
            stats['settled']+=1
            stats['boundary']+=int(rate==limit)
            worse=n+(1 if upper else -1)
            stressed=Fraction(worse,d)
            if (stressed>limit if upper else stressed<limit):
                fragile.append((req['case_id'],*key,review['name'].replace('_',' '),
                                f"{review['operator']} {review['limit']:g}%",f'{n}/{d}',
                                f'{worse}/{d}', 'Yes' if rate==limit else 'No'))
    if stats['settled']+stats['menu']+stats['bound']!=stats['funded']:
        raise ValueError('Funded metric coverage')
    lines=[
        '# Decision sensitivity',
        '',
        f"Of {stats['cases']} requests, {stats['held']} hold the entire budget. The other plans fund "
        f"{stats['funded']} placements across independent requests.",
        '',
        '## How much room is left on the secondary metric?',
        '',
        f"Among {stats['settled']} funded placements with a settled, individually applied limit, "
        f"**{len(fragile)} would fail after one adverse reclassification**. Of these, "
        f"{stats['boundary']} exactly meet the inclusive limit. Recheck these records first if a correction arrives.",
        '',
        'This stress test keeps the review denominator fixed. It changes one observation from good to bad for a ceiling, '
        'or from qualifying to nonqualifying for a floor. Exact fractions determine pass or fail. '
        'The hypothetical counts below do not change the submitted rollout or estimate the likelihood of an error.',
        '',
        f"Excluded from this stress test are {stats['menu']} lines governed by projected booking combinations and "
        f"{stats['bound']} line authorized under an explicit worst-case bound. The main evaluator checks both policies.",
        '',
        '## Experiments',
        '',
        f"The plans analyze {stats['analyzed']} completed comparisons and propose {stats['proposed']} future tests. "
        f"Of {stats['priced']} priced tests, {stats['budget']} exceed the remaining budget, "
        f"{stats['deadline']} misses its readout deadline and {stats['inventory']} lacks enough eligible users for the preferred slot. "
        'Only rollout spending reduces the unallocated balance.',
        '',
        '## Cases to recheck if evidence changes',
        '',
        '| Case | Ad | Scope | Metric | Limit | Observed | Would fail at | On limit |',
        '|---|---|---|---|---:|---:|---:|---|',
        *['| '+' | '.join(values)+' |' for values in fragile],
        '',
        f'CSV SHA-256 `{digest(output)}`',
    ]
    report.write_text('\n'.join(lines)+'\n',encoding='utf8',newline='\n')
    return len(fragile)


if __name__=='__main__':
    from evidence import ROOT,DATA
    print(sensitivity(DATA,ROOT.parent/'output.csv',ROOT/'evaluation'/'decision_audit.md'),'sensitive funded placements')
