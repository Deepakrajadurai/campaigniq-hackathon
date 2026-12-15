"""Create the V2 readiness and usage reports from actual measurement ledgers."""
from .router import digest,ledger,save,ALLOW,TOOL_MODEL,DAILY
from . import RESULTS,ROOT
from .benchmark import FROZEN,retain_validated
from council import menu
from collections import Counter,defaultdict
from statistics import median
import csv,math,json,hashlib
from pathlib import Path
from .controls import controls,metrics

def read(p):
    return json.loads(p.read_text(encoding='utf8'))
def pct(v):return '—' if v is None else f'{100*v:.1f}%'
def latency(times):
    return f'{median(times):.0f} / {sorted(times)[math.ceil(len(times)*.95)-1]:.0f}' if times else '—'
def checked_run(name):
    marker=RESULTS/(name+'_run.json')
    if not marker.exists():return None
    d=(RESULTS/read(marker)['folder']).resolve()
    if d.parent!=RESULTS.resolve():raise ValueError('run path')
    return d

def integrity():
    expected=read(ROOT/'frozen_hashes.json')
    for f,known in expected.items():
        assert hashlib.sha256((FROZEN/f).read_bytes()).hexdigest()==known,f
    return expected['output.csv']

def build():
    sha=integrity()
    local=checked_run('local')
    comp=checked_run('compare')
    remote=checked_run('remote')
    catalog=read(RESULTS/'catalog.json')
    local_calls=ledger(local/'calls.jsonl')
    plan_calls=[e for e in local_calls if e['role']!='auditor']
    comparisons=ledger(comp/'calls.jsonl')
    plans=ledger(local/'plans.jsonl')
    assert len(plans)==12 and len(plan_calls)==24 and all(e['ok'] for e in plan_calls)
    assert all(p['local']['allocations_json']==p['baseline']['allocations_json'] for p in plans)
    assert plans[0]['request']==plans[-1]['request'] and plans[0]['trace']['evidence_sha256']!=plans[-1]['trace']['evidence_sha256']
    assert plans[0]['trace']['decision']!=plans[-1]['trace']['decision']
    assert len({e['prompt_sha256'] for e in plan_calls})==24
    current_controls=controls(FROZEN)
    scores={}
    phi=[e for e in local_calls if e['role']=='auditor']
    assert len(phi)==24
    scores[phi[0]['model']]=dict(review=metrics(current_controls,{e['trial']:e['response'] for e in phi}),local=True)
    scores.update(read(comp/'scores.json'))
    rows=ledger(comp/'screen.jsonl')
    selected={}
    transfer={}
    remote_calls=[]
    remote_agents=[]
    hybrid_calls=[]
    if remote:
        current=remote
        if (remote/'latest.json').exists():
            current=remote/read(remote/'latest.json')['folder']
            if current.resolve().parent!=remote:raise ValueError('bad run')
        scores.update(read(current/'scores.json'))
        selected=read(current/'selection.json')['roles']
        locations=[remote]+[p for p in sorted(remote.iterdir()) if p.is_dir() and p.name.startswith(('extended-','resume-'))]
        for folder in locations:
            if folder==remote or current!=remote:
                rows+=[rec for rec in ledger(folder/'screen.jsonl') if rec['valid']]
            remote_calls+=ledger(folder/'calls.jsonl')
            remote_agents+=ledger(folder/'ablation.jsonl')
            hybrid_calls+=ledger(folder/'hybrid_local.jsonl')
            if (folder/'transfer.json').exists():transfer.update(read(folder/'transfer.json'))
        remote_calls.sort(key=lambda e:e['sequence'])
        assert len(set(e['sequence'] for e in remote_calls))==len(remote_calls)
        assert len(remote_calls)<=DAILY
        for role,record in transfer.items():
            if record.get('valid'):
                e=next(e for e in remote_calls if e['request_sha256']==record['trace'])
                assert json.loads(e['response'])==record['predictions']
                assert record['hits']==sum(record['predictions'][k]==y for k,y in record['expected'].items())
        initial_roles=selected.copy()
        selected=retain_validated(selected,transfer)
    by_model={phi[0]['model']:{e['trial']:e['response'] for e in phi}}
    for name in list(scores)[1:]:
        data=scores[name]
        if 'review' not in data:continue
        answers={}
        for rec in rows:
            if rec['model']==name:
                answers.update({x:rec['prediction'].get('item'+str(i)) for i,x in enumerate(rec['ids'])})
        by_model[name]=answers
        actual=metrics(current_controls,answers)
        assert all(data['review'][k]==v for k,v in actual.items())
    with (RESULTS/'semantic_comparison.csv').open('w',encoding='utf8',newline='') as f:
        writer=csv.writer(f,lineterminator='\n')
        writer.writerow(['control','group','expected',*by_model])
        for item in current_controls:
            writer.writerow([item['id'],item['group'],item['label'],*[a.get(item['id']) or 'NOT_EVALUATED' for a in by_model.values()]])
    guards=read(RESULTS/'structured_controls.json')
    catches=sum(x['bad'] and x['rejected'] for x in guards)
    fps=sum(not x['bad'] and x['rejected'] for x in guards)
    options=sum(next(iter(menu(p['request'],p['baseline']).values()))!=p['trace']['council']['reviewer']['response'] for p in plans)
    overrides=sum(p['changed_by_reviewer'] for p in plans)
    architecture=[]
    base_ms=median(p['deterministic_ms'] for p in plans)
    local_ms=median(p['deterministic_ms']+sum(e['latency_ms'] for e in plan_calls if e['trial']==p['id']) for p in plans)
    architecture.extend([['Deterministic',12,12,0,'No model actions',f'{base_ms:.1f}'],
                         ['Existing local',12,12,len(plan_calls),f'{options} follow-ups differ from first option',f'{local_ms:.1f}']])
    for name in ('specialist','hybrid'):
        results=[a for a in remote_agents if a['mode']==name]
        if not results:
            architecture.append([name,'NOT_EVALUATED','—','—','No qualified live comparison','—'])
            continue
        served=sum(bool(a['trace']['model_calls']) for a in results)
        reviewed=sum(a['trace']['semantic']=='A' for a in results)
        changes=sum(a['trace']['changed'] for a in results)
        calls=sum(e.get('purpose','').startswith('agent/'+name+'/') for e in remote_calls)
        if name=='hybrid':calls+=len(hybrid_calls)
        architecture.append([name,len(results),len(results),calls,f'{served} reached a remote model, {reviewed} independent accepts, {changes} advice changes','See traces'])
    lines=['# CampaignIQ V2 readiness','',
        '**Keep the verified local release. No promotion or upload.** The deterministic policy is the lowest-cost choice for allocation alone. The local agents can add a follow-up. A small diagnostic cannot establish business lift or leaderboard accuracy.',
        '',f'Frozen prediction SHA-256 \`{sha}\`. The archived release and source hashes were rechecked. This experiment generated no replacement scored CSV.',
        '', '## Live model availability','',
        f"Catalog snapshot {catalog['utc']} from the [OpenRouter model API](https://openrouter.ai/api/v1/models). Advertised modalities and parameters are listed separately from completed inference. No image, audio or video capabilities were tested or assigned.",
        '', '| Requested model | Free and listed | Inputs | Tools advertised | Strict schema advertised | Live completion attempts |',
        '|---|---|---|---|---|---:|']
    for name in ALLOW:
        cap=catalog['models'][name]
        present=cap['listed']
        lines.append('| '+' | '.join([name,('yes' if cap['usable'] else 'ineligible') if present else 'absent',
           ', '.join(cap['inputs']) or '—',str(cap['tools']) if present else '—',str(cap['schema']) if present else '—',
           str(sum(e['requested']==name for e in remote_calls))])+' |')
    if remote:
        lines+=['','## Remote execution history','',
            'First-pass requests used 768 output tokens when supported. Incomplete responses and any rate limits remain in the attempt counts below. The extended diagnostic allows up to 4,096 tokens. On the final recovery pass the client disables optional reasoning where supported, uses low effort where explicitly available, and leaves mandatory reasoning alone otherwise. Only missing groups were eligible for recovery. All valid first answers were retained. The table below counts all attempts. The semantic table uses the first valid answer for each item.',
            '', '| Requested route | Resolved identifiers | Valid calls / attempts | Outcome counts |',
            '|---|---|---:|---|']
        for n in ALLOW:
            calls=[e for e in remote_calls if e['requested']==n]
            if calls:
                states=Counter('valid' if e['ok'] else e.get('error','unknown') for e in calls)
                resolved=', '.join(sorted({e['model'] for e in calls if e.get('model')}))
                lines.append('| '+n+' | '+resolved+' | '+str(states['valid'])+' / '+str(len(calls))+' | '+', '.join(k+' '+str(v) for k,v in states.items())+' |')
        lines+=['','Live response modes — '+', '.join(k+' ('+str(n)+')' for k,n in Counter(e['mode'] for e in remote_calls).items())+
                 '. Each attempt was reserved before dispatch. Invalid responses remained in the usage totals.']
        if any(e.get('http')==429 for e in remote_calls):
            lines+=['','HTTP 429 stopped new dispatch across workers. Any later calls required a shared cooldown and a new positive account quota check. The first client did not retain the 429 headers. Its exact source is unknown.']
        lines+=['','Only completed controls are classified. Missing answers reduce coverage. A dash means insufficient data. A partial batch score cannot qualify a reviewer. Tool-only routes are evaluated separately.']
    if not remote:
        lines+=['','**OpenRouter inference is NOT_EVALUATED.** No completed live benchmark ledger is available. The catalog query is public. An authorized local key and a successful live benchmark are required before routing production decisions. No capability or accuracy is inferred from a model name.']
    lines+=['', '## Semantic controls','',
        'Each screen uses the same 12 original corruptions verified against their original prompt digests, four matched clean rows, two new clean examples and six new corruptions. The new faults cover a contradiction, feasibility, unsupported causation and omissions. They are authored stress tests. Labels stay outside the model input.',
        '', '| Reviewer | Valid / 24 | Detected / 18 | False positives / 6 | Correct class / 24 | Original detection | New detection | Schema | Median / p95 ms per call |',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for model,d in scores.items():
        if 'review' not in d:continue
        m=d['review']
        times=[e['latency_ms'] for e in phi+comparisons+remote_calls if e.get('requested',e['model'])==model and
               (e.get('role')=='auditor' or e.get('purpose','').startswith('screen/'))]
        full=m['valid']==24
        lines.append('| '+' | '.join(map(str,[model,m['valid'],round(18*m['detection']) if full else 'incomplete',
             round(6*m['false_positive']) if full else 'incomplete',str(m['correct'])+' ('+pct(m['accuracy'])+')' if full else str(m['correct'])+' of '+str(m['valid'])+' valid',
             pct(m['original']) if full else '—',pct(m['unseen']) if full else '—',pct(m['schema']),latency(times)]))+' |')
    lines+=['',f'The existing SQL evaluator rejected {catches}/12 original corruptions and flagged {fps}/4 matched clean rows after removing model digests. The extra eight short vignettes lack the relational inputs needed by this checker. Its narrower result is excluded from the model ranking.',
        '', '[Item-level results](results/semantic_comparison.csv) use A for a clean plan, B for a contradiction, C for unsupported attribution, D for an omission and E for uncertainty. A positive is B, C or D. E is abstention. Detection gives credit for an alert of the wrong type. Exact classification requires the correct category. The local Phi screen uses the original one-letter prompt and the two local decision models use constrained single-record JSON. The remote screen groups four independent records per completion to conserve calls. Compare timing per call with that distinction in mind. The schema column shows eventual valid item coverage after recovery. The remote execution table counts failed and retried calls separately. Successful JSON parsing alone says little about meaning.',
        '', '## Specialist qualification','',
        '| Model | Request / 6 | Experiment / 6 | Strategy / 6 | Tool selection / 5 |',
        '|---|---:|---:|---:|---:|']
    for name,s in scores.items():
        lines.append('| '+name+' | '+' | '.join(str(s[r]['hits']) if r in s else '—' for r in ('request','experiment','strategy','investigator'))+' |')
    tools=read(RESULTS/'offline_tool_checks.json')
    lines+=['',f"Offline execution on a case with actual experiment records verified {sum(x['verified'] for x in tools)} of {len(tools)} restricted retrieval functions. This checks execution and scope. Autonomous selection requires a separate ScaleDown call on each of five prompts.",
            '', 'Remote assignments require complete probes with every item correct. The independent reviewer additionally needs at least 85% exact classification, 90% original and 80% unseen detection, zero false positives, no abstentions and complete schemas. The best qualified reviewer is reserved for review. Remaining eligible specialists are ranked by latency. The three local six-item role probes ran separately. Remote recovery combines the 18 items into one call per responsive candidate. Such a small rubric is weak evidence of generalization.',
        '', 'First-stage candidates — '+(', '.join(k+' = '+v for k,v in initial_roles.items()) if remote and initial_roles else 'none')+'.']
    if transfer:
        lines+=['','### Additional synthetic checks','',
                'The original transfer probe was blocked before dispatch by automatic approval review because it included specific local challenge records. Only entirely invented art-club and library vignettes were sent for this follow-up. The three original campaign examples were checked locally.']
        for role,item in transfer.items():
            if item.get('valid'):
                failed=[k+' (expected '+v+', received '+item['predictions'][k]+')' for k,v in item['expected'].items() if item['predictions'][k]!=v]
                lines+=['',f"**{role}** — {item['hits']}/{len(item['expected'])} correct. Misses — "+(', '.join(failed) or 'none')+'.']
            else:lines+=['',role+' — incomplete.']
        if transfer.get('experiment',{}).get('predictions',{}).get('first')=='C':
            lines+=['','A draft with no participants was treated as an unresolved measured comparison. The correction scenario required replacing the original attendance count. The strategy choice incorrectly kept the old result in the total. The initial six-item probes overstated reliability.']
    lines+=['','**After follow-up checks** — '+(', '.join(k+' = '+v for k,v in selected.items()) or 'no candidate')+'. '+('No independent reviewer qualified. Specialist and hybrid use is disabled for ordinary requests.' if 'review' not in selected else 'Pilot eligibility alone is insufficient for promotion.'),
        '', '## Matched ablation','',
        '| Arm | Plans | Verified optima | Calls | Decision contribution | Median planning + inference ms |',
        '|---|---:|---:|---:|---|---:|']
    lines+=['| '+' | '.join(map(str,r))+' |' for r in architecture]
    if remote_agents:
        for record in remote_agents:
            local_trial=next(p for p in plans if p['id']==record['id'])
            assert all(record['output'][field]==local_trial['baseline'][field] for field in ('allocations_json','decision_metrics_json','unallocated_budget_usd'))
            assert record['trace']['base_trace']['evidence_sha256']==local_trial['trace']['evidence_sha256']
        lines+=['','Remote comparisons use a limited quota. The latency column excludes those arms because their timers include validation. Compare only matched rows, and do not infer general improvement from a selected example.','',
                '| Trial | Arm | Research only | Semantic | Status | Advice changed | Wall ms incl. validation |','|---|---|---|---|---|---|---:|']
        for a in remote_agents:
            t=a['trace']
            lines.append('| '+' | '.join(map(str,[a['id'],a['mode'],a.get('exploratory',False),t['semantic'],t['status'],t['changed'],a['latency_ms']]))+' |')
        lines+=['','For each paired trial, all four arms had identical source fingerprints, metrics, allocations and held amounts. An exploratory arm can expose weaknesses even when a model failed the qualification screen. It is never promoted by the comparison.']
        for a in remote_agents:
            t=a['trace']
            route=', '.join(e['role']+' via '+e['actual']+' ('+str(e['response'].get('result') if isinstance(e['response'],dict) else e['response'])+')' for e in t['model_calls'])
            issues=', '.join(t['issues']) or 'none'
            lines+=['',f"**{a['id']} / {a['mode']}** — {route or 'no successful remote responses'}. Open issues — {issues}."]
        if all(a['trace']['semantic']=='B' for a in remote_agents):
            lines+=['','Every paired model review raised a contradiction. Both manual checks and exact source reconstruction support the plans. In new-4 the two bookings are $36 and $48 under the shared $84 limit, with $34 held. In new-8 neither 80% nor 77% clears the 82% floor, so all $95 is held. The model added review work without improving either booking.']
    lines+=['',f'The local reviewer changed {overrides} of 12 strategist selections. Allocations changed in zero cases by design. Only the deterministic optimizer can set dollars. Timing excludes server startup, fixture preparation and audit overhead. Synthetic optima were checked by enumerating every permitted whole-dollar split using exact fractions.',
        '', 'Ten newly constructed SQL cohorts cover upper and lower bounds, binding caps, full holds and net value. Two further runs keep the first ID. One appends a cancellation and one changes only its outcome count from 43 to 6 at the same cutoff. Both change the selected placement. A file-open check blocked scored answers and review caches during fresh generation.',
        '', '| Trial | Booked | Held | Final action |','|---|---|---:|---|']
    for v in plans:
        booked=', '.join(m['ad_variant_id']+' $'+str(m['allocation_usd']) for m in v['baseline']['allocations_json']) or 'None'
        lines.append(f"| {v['id']} | {booked} | {v['baseline']['unallocated_budget_usd']} | {v['trace']['council']['reviewer']['choice']} |")
    lines+=['', '## Scope and next decision','',
        'The role gates and 40-attempt ceiling are engineering choices for this pilot. One SQLite ledger counts attempted completions across roles and models in this workspace. The account-level free allowance can be lower. A quota error halts further attempts for the UTC day. See the [provider limits](https://openrouter.ai/docs/api/reference/limits) and [routing controls](https://openrouter.ai/docs/guides/routing/provider-selection).', '',
        'The role probes are diagnostics, not validation on unseen customer campaigns. The strategy questions have rubric-defined choices. The existing marketing templates and asset approvals remain catalog-specific. New assets require review. The previous 121 and 97 semantic warnings and their dispositions remain in the frozen release. The existing local model code implements Qwen, Liquid AI and Phi. A Gemini transport adapter is optional and untested. No Gemini credential or paid transport was used.',
        '', 'Promotion requires a separately approved scored run, complete coverage and repeatable net benefit. Partial remote coverage, abstentions, tool failures and unavailable models do not count as successful specialist decisions. The default recommendation remains conservative.',
        '', '[Measured usage](results/usage_report.md) · [Capability snapshot](results/catalog.json) · [Structured checks](results/structured_controls.json) · [Run instructions](README.md)']
    (ROOT/'READINESS.md').write_text('\n'.join(lines)+'\n',encoding='utf8',newline='\n')
    usage=['# V2 development inference','', 'These are experimental calls only. No scored generation was run. Timings are wall-clock request durations excluding local weight loading and shared-budget waits.',
           '', '| Source | Model | Attempts | Valid | Input | Output | Median / p95 ms | API USD |','|---|---|---:|---:|---:|---:|---:|---:|']
    all_events=[]
    for group,events in [('Local controls and ablation',local_calls),('Local role comparison',comparisons),('OpenRouter',remote_calls),('Hybrid local',hybrid_calls)]:
        all_events+=events
        for model in sorted({e.get('requested') or e['model'] for e in events}):
            subset=[e for e in events if (e.get('requested') or e['model'])==model]
            def count(k):return sum(e[k] for e in subset) if all(e.get(k)!=None for e in subset) else 'incomplete'
            usage.append('| '+' | '.join(map(str,[group,model,len(subset),sum(e['ok'] for e in subset),
                count('input_tokens'),count('output_tokens'),latency([e['latency_ms'] for e in subset]),count('cost') if group=='OpenRouter' else 0]))+' |')
    totals={k:sum(e.get(k) or 0 for e in all_events) for k in ('input_tokens','output_tokens')}
    if remote_calls:
        usage+=['',f"OpenRouter consumed {len(remote_calls)} of {DAILY} pilot attempts across all models. {sum(e['ok'] for e in remote_calls)} valid responses, {sum(e.get('http')==429 for e in remote_calls)} HTTP 429 responses and {sum(e.get('finish')=='length' for e in remote_calls)} output-length stops. Known remote input {sum(e.get('input_tokens') or 0 for e in remote_calls):,}, output {sum(e.get('output_tokens') or 0 for e in remote_calls):,}.",
                '', 'Per-read timeouts allowed a Flint request to run for 209 seconds before its output limit was reached. A separate wall-clock timer now bounds new calls. The final fictional transfer probes used the revised client.']
    repeat=sum(n-1 for n in Counter((e['requested'],e['purpose']) for e in remote_calls if e['purpose'].startswith('screen/')).values())
    usage+=['',f"Total attempts {len(all_events)}. Known input tokens {totals['input_tokens']:,}. Known output tokens {totals['output_tokens']:,}. Known total {sum(totals.values()):,}. Failed or invalid {sum(not e['ok'] for e in all_events)}. Transport retries {sum(e.get('attempt',1)>1 for e in all_events)}. Repeated screening attempts including changed output limits {repeat}.",
            '',f"Reported OpenRouter cost USD {sum(float(e.get('cost') or 0) for e in remote_calls):.6f}. Missing remote cost records {sum(e.get('cost') is None for e in remote_calls)}. Local inference cost USD 0 in API fees. Electricity, hardware, assistant billing and public catalog lookups are outside these completion counts.",
            '', 'Measured run directories — '+', '.join(path.name for path in (local,comp,remote) if path)+'. The original release has its own separate usage report.']
    (RESULTS/'usage_report.md').write_text('\n'.join(usage)+'\n',encoding='utf8',newline='\n')
    save(RESULTS/'summary.json',dict(frozen=sha,completed_runs=[x.name for x in (local,comp,remote) if x],
         scores=scores,remote_assignments=selected,arms=architecture,attempts=len(all_events),known_tokens=totals,promote=False))
    print('Readiness generated',len(all_events),'measured calls',totals,'remote roles',selected)
if __name__=='__main__':build()

