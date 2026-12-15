"""Independent coverage, exact arithmetic and financial opportunity review."""
from collections import Counter
from datetime import date
from fractions import Fraction
from pathlib import Path
import ast
import re
from evidence import ROOT

# Evaluation notes from the independent reading. No production module imports this file.
OBSERVATIONS={
    44:'200 × $22 less $775.10 = $3,624.90. The rival earned $3,224.90 at the same spend.',
    242:'The two-model image and early-access caption belong to the same ad. The phone portrait lacks that caption. Moving the first-order cue is a proposed test only.',
    297:'The funded iOS cohort has 238 vs 126 retained orders at equal cost. Web scope_832 is real and capped at zero. The higher web count cannot be transferred.',
    463:'delivery_1753 belongs to ad_92, with 200 orders. The 140 on delivery_1754 belong to ad_93. They are deck corrections, not randomized arms. Both market caps bind.',
    467:'Seattle has 209 vs 143 at equal historical spend. The other market has separate capacity.',
    468:'The two local results are 253 vs 187 at $804.10 each. New York has the larger contribution per dollar. No creative effect is identified.',
    480:'76 vs 52 verified posts at $392.72 per cohort. The geographic comparison supports spend and no element-level claim.',
    522:'10 confirmed exceed the minimum of eight. The alternative is pending until September 27, after the September 26 cutoff. The confirmed line stops at $62.',
    574:'Mumbai returned 136 vs 88 at the same spend. The local limit permits the booking.',
    614:'At 2.00 s the physical Postal Service sign and purple presenter board appear together. The other cut at 0.72 s shows a title card. The $116 ceiling binds.',
    621:'22 confirmed clear the minimum of 11. At equal spend the 13-result alternative would need at least 23 to beat that yield.',
    622:'315 vs 225 at the same cost. The Colorado approval permits the entire $130. No additional reservation was made.',
    625:'Only the white van against the blue building has E-Tech Electric in the art plus a participating-dealer caption and Book Now. The gray-background rival has generic van art and Learn More.'
}


def integrity():
    runtime=('contract','evidence','language','creative','planner','experiments','strategy','council','local_models','footage')
    for name in runtime:
        tree=ast.parse((ROOT/(name+'.py')).read_text(encoding='utf8'))
        for node in ast.walk(tree):
            if isinstance(node,ast.Constant) and isinstance(node.value,str):
                if re.search(r'case_\d+|sample_output|reviewed\.json|semantic\.jsonl|evaluation\.md|ablation\.jsonl',node.value):
                    raise ValueError('Scored case mapping or evaluator dependency in '+name)
            if isinstance(node,(ast.Import,ast.ImportFrom)):
                names=[node.module or ''] if isinstance(node,ast.ImportFrom) else [n.name for n in node.names]
                if any(n.startswith('evaluation') for n in names):
                    raise ValueError('Evaluator import in '+name)


def opportunity(info,alloc):
    # Independent marginal-dollar reconstruction from validated SQL limits and benefits.
    lines=info['lines']
    spent=sum(alloc.values())
    if info['mode']=='quotes':
        return 'Complete menu enumerated. Best viable order count '+str(max(info['quotes'])[0])
    if info['mode']=='block':
        offers=[val for cap,val in lines.values() if 0<cap<=info['usable'] and val>0]
        if max(offers,default=0)!=sum(lines[k][1] for k in alloc):
            raise ValueError('Profitable whole offer missed')
        return 'One whole reservation permitted' if offers else 'No positive admissible reservation'
    margins=[]
    for sid,capacity in info['scope_caps'].items():
        local=[]
        for (ad,s),(cap,yield_) in lines.items():
            if s==sid and cap and yield_>0:
                local.extend([yield_]*min(cap,info['usable']))
        margins.extend(sorted(local,reverse=True)[:capacity])
    best=sorted(margins,reverse=True)[:info['usable']]
    if len(best)!=spent or sum(best)!=sum(amount*lines[k][1] for k,amount in alloc.items()):
        raise ValueError('Improving eligible spend or substitution exists')
    if spent==info['usable']:
        return 'Shared spend ceiling reached'
    return 'All positive eligible line or scope capacity exhausted' if spent else 'No eligible positive line'


def review(cases,verified,sha,path):
    integrity()
    totals=Counter()
    holds=[]
    boundaries=[]
    ages=[]
    index=[]
    for cid,(q,row,t) in cases.items():
        booked={(a['ad_variant_id'],a['scope']['scope_id']):a['allocation_usd'] for a in row['allocations_json']}
        info=verified[cid]
        explanation=opportunity(info,booked)
        for d in t['retrieved']:
            age=(date.fromisoformat(q['as_of'])-date.fromisoformat(d['delivered'])).days
            ages.append((age,cid,d['delivery']))
        for m in row['decision_metrics_json']:
            s=m['secondary']
            den=s['denominator']
            n=s['numerator']
            threshold=Fraction(q['secondary_limit_pct'])
            higher=q['secondary_operator']=='>='
            def permitted(value):
                return value>=threshold if higher else value<=threshold
            if n is None:
                if 'worst_case_pct' not in s:
                    if s['meets_limit'] is not None:
                        raise ValueError('Unbounded pending authorized')
                    totals['unresolved']+=1
                    continue
                totals['bounded']+=1
                n=s['known_misroutes']+den-s['adjudicated']
            else:
                totals['settled']+=1
            frac=Fraction(100*n,den)
            if permitted(frac)!=s['meets_limit']:
                raise ValueError('Unrounded limit mismatch')
            tie=frac==threshold
            flip=any(permitted(Fraction(100*(n+v),den))!=permitted(frac) for v in [-1,1] if 0<=n+v<=den)
            totals['ties']+=tie
            totals['display']+=permitted(Fraction(str(round(float(frac),2))))!=permitted(frac)
            if flip or tie:
                boundaries.append(f"| {cid} | {m['ad_variant_id']} / {m['scope']['scope_id']} | {n}/{den} | {q['secondary_operator']} {threshold}% | {tie} | {permitted(frac)} | {s['status']} |")
        held=int(row['unallocated_budget_usd'])
        decision=', '.join(f"{a} / {scope} USD {v}" for (a,scope),v in booked.items()) or 'Hold'
        if held:
            totals['held']+=held
            totals['zero']+=not booked
            reasons=[x['ad']+' '+', '.join(x['blocked']) for x in t['ranking'] if x['blocked']]
            holds.append(f"| {cid} | {decision} | {held} | {explanation}. {' / '.join(reasons)} | 0 |")
        number=int(cid.split('_')[1])
        if number in OBSERVATIONS:
            refs={r['source_id'] for r in row['evidence_refs_json']}
            sources=[]
            for d in t['retrieved']:
                if (d['ad'],d['scope']) in booked:
                    for k in ('delivery','outcome','secondary','limit'):
                        if d[k]:
                            if d[k] not in refs:
                                raise ValueError('Missing funded citation')
                            sources.append(d[k])
            edits=', '.join(e['element']+' '+str(e['ad_variant_id']) for e in row['creative_recommendations_json'])
            tests=', '.join(c['status'] for c in row['comparisons_json'])
            index.append(f"| {cid} | {decision} / held {held} | {edits or 'No edit required'} / {tests or 'No test required'} | {OBSERVATIONS[number]} | {', '.join(sources)} |")
    if len(index)!=len(OBSERVATIONS):
        raise ValueError('Missing targeted investigation')
    oldest=max(ages)
    lines=['# Independent release audit','',f'Output SHA-256 {sha}','','## Confirmed defects in the previous evaluation','',
           'Programmatic acceptance could appear as an unqualified PASS without semantic coverage. The creative verifier reused the same cue tags. '
           'A valid but unused peer could be cited. Repeated delivery IDs could collapse in a set. Trial prose could invert a booking or a measured contrast. '
           'The fixed-offer check also needed to distinguish historical from projected eligibility and verify every alternative. '
           'Those weaknesses are now tested directly. A weakness in a check is distinct from an observed booking error.',
           '', '## Remaining risks and audit scope','',
           'The external report and its original outputs were unavailable. Its Gemini warning count, fallback labels and hold counts cannot be assigned to this file. '
           'This checkout uses Qwen and Liquid AI. The named rows below have no fallback flag. Semantic screening is a separate local model judgment. '
           'Shared annotation errors outside the re-inspected clips, changes in future conversion rates and interpretation of free text remain possible. '
           'The controlled replay and live probes in ablation.md measure decision changes only.',
           '', 'The Nashik storefront master visibly names Sambhajinagar. In case_595 the caption names Panchvati and the plan requires a corrected or removed footer and production clearance. '
           'This treats funding as a conditional reservation. Permission to release a corrected asset is not established by the data. '
           'Verify the rendered address before trafficking any Nashik use of that master. Case_639 explicitly forbids changes and is held in full. '
           'The address mismatch is a real asset problem even in requests without an explicit production lock.',
           '', '## Original video evidence','',
           'The supplied masters were inspected at their source times. The independent recheck covered both signed slots for each pair. '
           'The served ranges are half-open. File hashes and observed timestamps are in footage.py.',
           '', '| Request | Signed requirement | Evidence inside playback | Decision |','|---|---|---|---|',
           '| case_246 | ad-limit_855 and 856, dialogue without laptop | delivery_2113, 0–2.900 s. At 1 s the speaker wears green and no laptop is visible. The rival shows an open laptop and also changes CTA. | ad_206 USD 125 |',
           '| case_379 | ad-limit_861 and 862, open laptop | delivery_2220, 0–3.000 s. At 1 s the presenter sits behind an open laptop. | ad_207 USD 125 |',
           '| case_268 | ad-limit_831 and 832, setup | delivery_2122, 2.700–6.200 s. At 3.7, 4.7 and 5.7 s the dialog shows Weekly, 10 AM and Friday. A draft cannot satisfy setup. | ad_202 USD 130 |',
           '| case_627 | ad-limit_837 and 838, generated output | delivery_2370, 8.700–11.600 s. At 10.7 and 11.5 s the draft shows Highlights. This is the same master as the setup cut. | ad_203 USD 130 |',
           '', 'The three disputed exclusions do not follow from these signed slots. Raw performance cannot lift a visual restriction.',
           '', '## Pending Stripe cohorts','',
           'The US Eastern checkout is the first completed assigned Payment Link in test mode. The English arm has 14 results at USD 112.70 and 1/101 misroutes. '
           'Spanish has 28 at the same spend. Both use the same video. The October 23 Spanish reports have a null numerator, a denominator of 100 and settlement October 26. '
           'At the October 24 cutoff the request permits a worst-case decision. Only the 98 resolved checks contribute known misroutes. '
           'The two unresolved checks can each add one. The integer allowance is floor(100 × 2/100) minus the known count.',
           '', 'In case_642, secondary-report_2494 and the handoff imply 0–2/100. Two more are tolerable. Spanish qualifies at equality. '
           'In case_643, secondary-report_2497 implies 1–3/100. Only one more is tolerable. English qualifies today. A final total at most two would clear Spanish. '
           'The reports remain pending in both plans. Other pending cohorts get no automatic clearance.',
           '', '## Review of the 13 named plans','',
           'Read the allocation, rationale, creative cells, comparisons and funded source joins together. No unsupported fallback booking was identified in this version. '
           'The geographic comparisons are descriptive. A proposed edit is not evidence that the edit works.',
           '', '| Request | Booking | Creative and comparison | Independent reading | Funded sources |','|---|---|---|---|---|',*index,
           '', '## Remaining budget','',
           f'{len(holds)} positive balances totaling USD {totals["held"]}, including {totals["zero"]} full holds. '
           'The SQL evaluator independently reconstructs candidate eligibility, line and scope limits, capacity, shared ceilings and objective values. '
           'For divisible media an integer-scaled dynamic program checks the exact optimum. A second calculation independently expands marginal dollars, '
           'truncates each scope to capacity and compares the best permitted portfolio. Both use observed constant returns and maximize qualified volume '
           'at the most efficient available yields or positive net contribution. Whole offers and overlapping menus are enumerated. '
           'No strictly improving supported spend was found under these assumptions. Test media is separate.',
           '', 'Full holds were rechecked. In case_429, 93/100 and 92/100 miss the 94% first-attempt floor even with zero live misroutes. '
           'In case_470, the full offers project losses of USD 35.25 and 44.00. In case_513 the two-cup matcha card is mandatory but fails at 31/348 against 8%. '
           'The other image is a single oolong drink. In case_639 the locked art says Sambhajinagar, not Panchvati. Cropping is forbidden.',
           '', '| Request | Booking | Held USD | Binding reason | Improving extra USD |','|---|---|---:|---|---:|',*holds,
           '', '## Historical relevance and runtime isolation','',
           f'{len(ages)} retrieved delivery records. Age range {min(ages)[0]} to {oldest[0]} days. '
           'Case_419 uses the assigned February 18, 2025 deliveries for a January 28, 2026 deck correction. Age alone cannot invalidate that evidence. '
           'No generic expiration was applied. A seven-day conversion definition governs which outcomes count. It does not impose a seven-day evidence lookback. '
           'Dates, campaign membership, scopes, target events, effective approvals, selected publications and benchmark compatibility are checked independently. '
           'Long histories increase forecasting uncertainty.',
           '', 'Static checks scan production modules for scored ID literals, evaluator imports, sample output and review filenames. '
           'Runtime case IDs select supplied scopes and identify records. Creative annotations and campaign language are shared by asset or client. '
           'Scored plans are serialized before calibration uses a separate archive. Only prompt-matched council events enter generation on replay.',
           '', '## Secondary boundary checks','',
           f'{totals["settled"]} settled rates, {totals["bounded"]} authorized bounds and {totals["unresolved"]} unresolved rates. '
           f'{totals["ties"]} exact equalities including bounds. {totals["display"]} hypothetical changes if rounded to two decimals. '
           'Decision tests use integer cross-products with the decimal request threshold, then a separate rational-number check. '
           'Shown below are equalities and cases where reclassifying one observation changes clearance. For pending rows the numerator is the upper bound.',
           '', '| Request | Line | Raw fraction | Limit | Equality | Clears | Observation |','|---|---|---|---|---|---|---|',*boundaries]
    path.write_text('\n'.join(lines)+'\n',encoding='utf8',newline='\n')
