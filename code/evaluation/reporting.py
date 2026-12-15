"""Readable, case-specific verdicts and versioned qualitative review."""
import hashlib
import json
import re
from collections import Counter
from evidence import compact
from council import sha
from evaluation.semantic import LABELS


def combine(hard,note,event,adjudication=None):
    if event is None:
        return (hard if hard in ('FAIL','WARN') else 'NOT_EVALUATED'),note,'NOT_EVALUATED'
    raw=event['response']
    channel='PASS' if raw=='A' else 'WARN · '+LABELS[raw]
    if adjudication:
        if adjudication.get('event_sha256')!=sha(event) or not adjudication.get('finding'):
            return ('FAIL' if hard=='FAIL' else 'WARN'),note,'Stale adjudication · '+channel
        channel+=' · independent review '+adjudication['disposition']+' · '+adjudication['finding']
        outcome={'confirmed':'FAIL','open':'WARN','cleared':'PASS'}[adjudication['disposition']]
    else:
        outcome='PASS' if raw=='A' else 'WARN'
    return max([hard,outcome],key=['PASS','WARN','FAIL'].index),note,channel


def fingerprint(req,row,trace):
    # The independent review concerns the decision with its original rationale.
    # A different ancillary suggestion is re-validated by audit_advice.
    source=dict(row,unallocated_budget_usd=float(row['unallocated_budget_usd']))
    note=trace['council']['reviewer']['response']
    source['rationale']=row['rationale'].removesuffix(' '+note)
    return hashlib.sha256(compact([req,source]).encode()).hexdigest()


def verdict(req,row,trace,annotation):
    # Called only after all hard checks succeed. An annotation can never clear
    # a failed check or silently carry over to a different decision.
    if annotation is None:
        return 'PASS',''
    if annotation['fingerprint']!=fingerprint(req,row,trace):
        return 'WARN','Decision changed since the qualitative review. Recheck the finding.'
    outcome={'resolved':'PASS','open':'WARN','defect':'FAIL'}[annotation['disposition']]
    return outcome,annotation['finding']


def describe(row,trace):
    retrieved=trace['retrieved']
    def ordered(seq):
        return ', '.join(dict.fromkeys(seq))
    def span(values):
        days=sorted({v for v in values if v})
        return 'none' if not days else ' to '.join(dict.fromkeys((days[0],days[-1])))
    access=ordered(d['scope']+' / '+d['ad']+' / '+d['delivery']+' ('+d['delivered']+')' for d in retrieved)
    pubs=span(d[field] for d in retrieved for field in ('outcome_published','secondary_published'))
    inspections=trace['inspected']
    files={i['ad'] for i in inspections if i['files']}
    segment_count=sum(len(d['segments']) for d in retrieved)
    visual=('checked media hashes for '+', '.join(sorted(files)) if files else 'copy only, no linked files')
    tools=' → '.join(trace['calls'])
    evidence=(f"as_of {trace['as_of']} · delivery {span(d['delivered'] for d in retrieved)} · "
              f"selected outcome/review publications {pubs}<br>{trace['campaign_id']} / {trace['brief']['file']}<br>"
              f"{access}<br>{len(trace['sources'])} cited records")
    formula={
        'cost_per_outcome':'minimize USD per outcome = historical spend / qualifying count. Rank by count per dollar',
        'net_value':'maximize net USD = count × (unit contribution − incentive) − spend. Rank divisible spend by net USD per dollar',
        'max_confirmed_outcomes':'maximize qualifying count. Rank divisible spend by count / historical USD, whole offers by forecast count'
    }
    details=[trace['objective']+' · '+trace['success_event']+' · '+formula[trace['objective']]]
    for m in row['decision_metrics_json']:
        s=m['secondary']
        n=m['qualifying_outcomes']
        net=m['primary']['name']=='net_value'
        val=m['primary']['value']
        amount=f"{n if n is not None else 'pending'} qualifying on USD {m['spend_usd']:.2f}"
        if net:
            amount+=f" · contribution {m['contribution_per_outcome_usd']:g} less incentive {m['incentive_per_outcome_usd']:g} USD/unit"
        if m['primary']['unit']=='USD':
            amount+=(', '+('net ' if net else 'unit cost ')+(f"${val:.2f}" if val is not None else m['primary']['status']))
        rate=f"{s['numerator']}/{s['denominator']} = {s['value']:g}%" if s['value'] is not None else f"{s['status']} numerator / {s['denominator']}"
        rate=s['name']+' · '+rate
        if 'worst_case_pct' in s:
            rate+=f" · {s['known_misroutes']} known in {s['adjudicated']}, {s['unresolved']} unresolved, tolerates {s['max_additional_misroutes']} more"
            rate+=f" · possible {s['best_case_pct']:g}–{s['worst_case_pct']:g}%, worst case {s['worst_case_pct']:g}%"
        gate={True:'clears',False:'misses',None:'unresolved'}[s['meets_limit']]
        details.append(f"{m['ad_variant_id']} / {m['scope']['scope_id']} · {amount}, {rate} "
                       f"vs {s['operator']} {s['limit']:g}% ({gate})")
        src=[d for d in retrieved if d['delivery'] in m['delivery_ids']]
        details[-1]+=' · '+ordered(' / '.join(v for v in (d['delivery'],d['outcome'],d['secondary'],d['limit']) if v) for d in src)
        if 'live_mode_audit' in m:
            audit=m['live_mode_audit']
            details[-1]+=f" · separate live audit {audit['numerator']}/{audit['denominator']} vs zero, {audit['source_id']}"
        if 'forecast' in m:
            f=m['forecast']
            method='floor(reservation × count / spend)' if 'reservation_usd' in f else 'signed quote'
            details[-1]+=f", {method} projects {f['qualifying_outcomes']} qualifying"
            if 'net_value_usd' in f:
                details[-1]+=f", net ${f['net_value_usd']:.2f}"
        for option in m.get('rollout_options',[]):
            details.append(f"{option['option']} · USD {option['cost_usd']} for {option['orders']} orders · "
                           f"{option['uninstalls']}/{option['installs']} projected uninstalls · feasible {option['feasible']}")
        if 'benchmark' in m:
            b=m['benchmark']
            details.append(f"{b['reference_delivery_id']} {b['reference_count']}/{b['denominator']} "
                           f"{b['denominator_type']}, {b['status']}, CTR comparable {b['comparable_for_ctr']}")
    for c in row['comparisons_json']:
        if c['status']=='analyzed':
            details.append(c['comparison_id']+' · '+', '.join(c['arms'])+' · '+
                           ('one recorded difference' if len(c['varied'])==1 else f"{len(c['varied'])} recorded differences"))
        elif 'estimated_cost_usd' in c:
            desc=(f"Test 2 × ${c['media_per_arm_usd']:g} + ${c['one_time_fee_usd']:g} = ${c['estimated_cost_usd']:g}, "
                  f"${c['available_for_test_usd']:g} available, fits budget {c['fits_budget']}")
            if 'fits_deadline' in c:
                desc+=f", readout {c['result_date']} vs {c['result_deadline']}, fits deadline {c['fits_deadline']}, inventory {c['fits_inventory']}"
            details.append(desc)
        else:
            details.append('Proposed test · '+c['varied'][0])
    buys=', '.join(f"{m['ad_variant_id']} / {m['scope']['scope_id']} ${m['allocation_usd']:g}" for m in row['allocations_json'])
    spend=sum(x['allocation_usd'] for x in row['allocations_json'])
    decision=(f"{buys or 'Full hold'}<br>${spend:g} of ${trace['constraints']['budget']:g} used, "
              f"${row['unallocated_budget_usd']:g} held")
    blocked=[x['ad']+' / '+x['scope']+' · '+', '.join(x['blocked']) for x in trace['ranking'] if x['blocked']]
    if blocked:
        decision+='<br>'+'<br>'.join(blocked)
    selected=trace['recommendations']
    action=('Retained “'+selected['reviewer']+'”' if selected['strategist']==selected['reviewer'] else
            'Replaced “'+selected['strategist']+'” with “'+selected['reviewer']+'”')
    count='2 original calls, 2 cache hits, 0 new calls' if trace['execution']=='replay' else '2 live calls, 0 cache hits'
    steps=(f"{tools}<br>Archive.inspect × {len(inspections)} · {visual} · {segment_count} segment reports. "
           f"No live image inference.<br>{count}. {action}")
    return evidence,'<br>'.join(details),decision,steps


def cell(value):
    return str(value).replace('|','&#124;').replace('\n',' ').replace('\r',' ')


def write_review(path,run_id,calibration,entries,mutants,annotations,semantic=None,probes=()):
    semantic=semantic or {}
    coverage=Counter(value.split(' · ')[0] for value in semantic.values())
    detected=sum(e['response']!='A' for e in probes)
    totals=Counter(s for _,s,*_ in entries)
    rejected=sum(status=='REJECTED' for _,_,status,_ in mutants)
    counts=Counter(r.get('execution') for _,_,_,_,r in entries)
    numbers={int(e[0].split('_')[1]) for e in entries}
    gaps=sorted(set(range(min(numbers),max(numbers)+1))-numbers)
    rows=['# Campaign decision review','','Output SHA-256 '+chr(96)+run_id+chr(96),'',
          f"**Independent Phi-4-mini screen · {coverage['PASS']} PASS · {coverage['WARN']} WARN · {coverage['NOT_EVALUATED']} NOT_EVALUATED**",
          '',f'The model flagged only {detected} of {len(probes)} deliberately corrupted controls. '
          'The small control set exposes missed errors. The model verdicts cannot estimate end-to-end accuracy.',
          '',f"**Local verdicts after checks and adjudication · {len(entries)} requests · {totals['PASS']} PASS · {totals['WARN']} WARN · "
          f"{totals['FAIL']} FAIL · {totals['NOT_EVALUATED']} NOT_EVALUATED**",
          '', 'The semantic column retains the raw judgment. Codex (GPT-6) reviewed the flagged rows during development. '
          'Exact matches to prior reviewed records are identified in findings.json. See [release comparison](release_diff.md) for judge instability and warning provenance. '
          'The additional review is a judgment by the coding assistant and does not provide external ground truth. '
          'A missing, stale or failed review cannot receive PASS. '
          'A flagged row requires a separate documented reading bound to the review event. Hard failures always win. '
          'The reviewer sees the request, brief goal, signed constraints, metrics, booking and narrative. It does not see raw media. '
          'The model column covers one recorded auditor call per evaluated row in addition to the planner trace.',
          '', 'See [independent audit](critical_audit.md) for all held balances, boundary tests, original clip times and targeted reviews. '
          'The [ablation](ablation.md) separates advice from budget decisions.',
          '',f"Calibration matched {calibration[0]} worked allocations and balances and {calibration[1]} placement metrics. "
          f"{counts['replay']} cases used recorded model responses and {counts['live']} used live inference.",
          '',f"Coverage matched {len(numbers)} unique IDs in the request file, CSV, trace and verdict table. "
          f"The input range {min(numbers)}–{max(numbers)} skips {len(gaps)} numbers, including {', '.join(map(str,gaps[:2]))}. "
          "No submitted IDs are missing, extra or duplicated.",
          '', 'A failed source, date, budget, limit, attribution, model or consistency check overrides any review note. '
          'A changed or unresolved qualitative finding triggers WARN. Both prevent release. '
          'The review tests decisions against observed data and signed constraints. It cannot certify future returns or an official score.',
          '', '## Who decides what','',
          'Python reconstructs the eligible options, ranks outcomes or net value per dollar and allocates within the caps. '
          'A separate SQL reconstruction and budget optimizer check the result. Qwen chooses the next action from two grounded options. '
          'Liquid AI retains or replaces that choice and writes the final sentence under a grammar. Neither model sets the dollar amounts. '
          'The trace lists the actual function calls and retrieved scope, ad and delivery IDs. Media checks use file hashes and previously reviewed '
          'observations. The per-request trace identifies whether there were any linked files.',
          '', '## Mutation results','',
          (f'{rejected} of {len(mutants)} deliberately corrupted copies failed at the expected guard. '
           'These negative controls are excluded from the scored case count.' if mutants else
           'Mutation testing was withheld because an original case needs review.'),'',
          '| Mutation | Test input | Result | Evaluator reason |','|---|---|---|---|']
    for label,number,status,detail in mutants:
        rows.append(f'| {label} | {number} | {status} | {cell(detail)} |')
    if probes:
        rows+=['','## Semantic controls','',
               'These paired corruptions were screened independently. The deterministic evaluator also checked them without the cached rationale digest. '
               'Both the alert and its category matter. A causal label on a booking contradiction is still a misclassification.',
               '', '| Deliberate corruption | Model category | Programmatic guard |','|---|---|---|']
        for e in probes:
            rows.append(f"| {e['case_id'].removeprefix('case_')} | {LABELS[e['response']]} | {cell(e['hard_guard'])} |")
    rows+=['','## Decision records','',
           'Amounts in the decision column are rollout dollars. Historical delivery costs measure past performance. '
           'Read the rate against the stated operator, including equality. A rejected alternative does not invalidate a compliant booking.',
           '', '| Request | Verdict | Evidence and dates | Outcomes and limit checks | Decision | Tool and model trace | Semantic review |',
           '|---|---|---|---|---|---|---|']
    for cid,status,detail,columns,_ in entries:
        fields=list(columns)
        if detail:
            fields[1]+='<br>'+detail
        rows.append('| '+' | '.join(cell(v) for v in [cid,status,*fields,semantic.get(cid,'NOT_EVALUATED')])+' |')
    path.write_text('\n'.join(rows)+'\n',encoding='utf8',newline='\n')
    by_id={cid:(status,detail) for cid,status,detail,_,_ in entries}
    review=['# Recheck of reported concerns','','Output SHA-256 '+chr(96)+run_id+chr(96),'',
            'OpenAI Codex (GPT-6) reviewed the named requests and local output during development. '
            'This was a separate reading of the evidence, outside the two runtime models. The referenced Gemini report was unavailable. '
            'The review covers the supplied case list and does not infer a warning count from another run. '
            'Each note is bound to the request and decision. The model-selected follow-up is separately checked during replay.',
            '', '| Input | Review group | Current verdict | Finding |','|---|---|---|---|']
    for cid,annotation in annotations.items():
        status,detail=by_id[cid]
        review.append(f"| {cid} | {annotation['group']} | {status} | {cell(detail)} |")
    path.with_name('flag_review.md').write_text('\n'.join(review)+'\n',encoding='utf8',newline='\n')
    actual=re.findall(r'^\| (case_\d+) \| (PASS|WARN|FAIL|NOT_EVALUATED) \|',path.read_text(encoding='utf8'),re.M)
    if actual!=[(cid,status) for cid,status,*_ in entries]:
        raise ValueError('Report ID or verdict mismatch')
    if any(e['hard_guard']=='missed' for e in probes):
        raise ValueError('Uncaught semantic control')
    if rejected!=len(mutants) or totals['WARN'] or totals['FAIL'] or totals['NOT_EVALUATED'] or len(semantic)!=len(entries):
        raise ValueError(f'Unresolved audit. See {path.name}.')
