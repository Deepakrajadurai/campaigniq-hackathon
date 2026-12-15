"""Run a fresh two-model council or reproduce its recorded decisions offline."""
import argparse
import csv
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter
from evidence import Archive, DATA, ROOT, rows, compact, digest
from strategy import plan
from council import MODELS, advise, audit_advice
from evaluation.main import calibrate, evaluate
from local_models import servers
from stress_test import sensitivity


def usage(path, results, sha):
    n=len(results)
    totals=Counter()
    report=['# CampaignIQ generation and evaluation usage','',
            f'CSV SHA-256 `{sha}`. The generation run covered {n} requests.','',
            '## Recorded model usage for these plans','',
            '| Provider | Model (Q4_K_M) | Calls | Input tokens | Output tokens | Total tokens | Tokens per request | Estimated API cost USD | USD per request |',
            '|---|---|---:|---:|---:|---:|---:|---:|---:|']
    def line(provider,model,s):
        tokens=s['input_tokens']+s['output_tokens']
        return f"| {provider} | {model} | {s['calls']} | {s['input_tokens']} | {s['output_tokens']} | {tokens} | {tokens/n:.3f} | 0.00 | 0.00 |"
    for role,info in MODELS.items():
        events=[t['council'][role] for _,t in results]
        counts=Counter(calls=len(events),input_tokens=sum(e['input_tokens'] for e in events),
                       output_tokens=sum(e['output_tokens'] for e in events))
        report.append(line('Local llama.cpp',info[0],counts))
        totals.update(counts)
    report.append(line('Overall','Generation models',totals))
    agreed=sum(
        t['council']['reviewer']['choice']==t['council']['strategist']['choice'] for _,t in results)
    builds=sorted({e['engine'] for _,t in results for e in t['council'].values()})
    report+=['',f'Both models reviewed all {n} requests. The reviewer kept the first recommendation in {agreed} cases '
             f'and selected a different approved action in {n-agreed}. Agreement measures consistency only.',
             '',f'Engine fingerprints: {", ".join(builds)}. Counts sum the local completion server’s prompt and '
             'completion token counters, including any reused prompt prefix. All averages use the full scored request count.',
             '', '## Actual cost of this execution','']
    replay=sum(t['execution']=='replay' for _,t in results)
    if replay:
        if replay!=n:
            raise ValueError('Mixed live and replay accounting')
        report+=[f'The current run replayed {2*n} prompt-verified responses across {n} requests. '
                 'Each model made 0 new calls and used 0 new input and 0 new output tokens. '
                 'Overall incremental usage was 0 tokens, 0 tokens per request, $0 total API cost and $0 per request. '
                 'The recorded counts above are the original inference costs behind the choices.']
    else:
        report+=['This was a live run. The table above measures this execution.']
    report+=['','## Independent evaluation and controlled experiments','',
             'The following local calls were recorded separately from production. The same responses are rechecked offline. '
             'The final total includes the original generation events once. Per-request figures use all scored requests.',
             '',report[6],report[7]]
    audit_usage=Counter()
    for file,title in [('semantic.jsonl','Semantic judge'),('judge_controls.jsonl','Judge controls'),('ablation.jsonl','Visual ablation')]:
        ledger=ROOT/'evaluation'/file
        if not ledger.exists():
            report+=['Missing '+file]
            continue
        events=[json.loads(line) for line in ledger.read_text(encoding='utf8').splitlines()]
        for model in sorted({e['model'] for e in events}):
            group=[e for e in events if e['model']==model]
            counts=Counter(calls=len(group),input_tokens=sum(e['input_tokens'] for e in group),
                           output_tokens=sum(e['output_tokens'] for e in group))
            report.append(line(title+' · local llama.cpp',model,counts))
            totals.update(counts)
            audit_usage.update(counts)
    report.append(line('Subtotal','Independent audit and experiments',audit_usage))
    report.append(line('Overall','Generation and audit',totals))
    report+=['', 'Counters include all successful calls in the retained audit ledgers. Replaying a ledger consumes zero new tokens. '
            'Live generation is preserved in live_traces.jsonl. The generation job serialized all rows before a sample calibration error. '
            'After correcting the sample-only retrieval gap, we reran calibration and verified every production prompt and response. '
            'Independent screening and visual probes ran separately. The historical ledger and old adjudications represent earlier work and are excluded here.',
            '', '## Additional development calls for this correction','',report[6],report[7]]
    dev=[json.loads(line) for line in (ROOT/'evaluation/development_calls.jsonl').read_text(encoding='utf8').splitlines()]
    for event in dev:
        usage=Counter(calls=1,input_tokens=event['input_tokens'],output_tokens=event['output_tokens'])
        report.append(line(event['experiment'],event['model'],usage))
        totals.update(usage)
    report.append(line('Overall','Correction including development probes',totals))
    report+=['', 'These extra calls verified live prompting and the synthetic counterfactual baseline. '
             'The per-request column amortizes them over the scored requests. The visual notes came from the earlier audit. '
             'No fresh pixel inference was made during this correction. Development tool token counts and billing are unavailable.',
            '', 'SQL validation and programmatic mutations run locally without inference. Codex-assisted development, '
             'media review and the separate qualitative investigation are outside the scored generation run. '
             'No paid model endpoints were used. Electricity and hardware costs are excluded.']
    path.write_text('\n'.join(report)+'\n',encoding='utf8',newline='\n')


def run(data=DATA,out=None,models=None,device=None):
    start=perf_counter()
    data=Path(data).resolve()
    out=Path(out).resolve() if out else ROOT.parent/'output.csv'
    if out.is_relative_to(data):
        raise ValueError('Keep the supplied inputs immutable.')
    archive=Archive(data)
    requests=rows(data/'marketing_requests.csv')
    reports=ROOT/'evaluation'
    trace_file=reports/'traces.jsonl'
    header=(data/'output.csv').read_text(encoding='utf8').strip().split(',')
    prepared=[(req,*plan(archive,req)) for req in requests]
    def finish(bundle,call):
        req,row,trace=bundle
        trace['execution']='live' if models else 'replay'
        advise(req,row,trace,call)
        audit_advice(req,row,trace)
        return row,trace
    if models:
        results=[]
        with servers(models,device) as call, ThreadPoolExecutor(max_workers=6) as pool:
            for res in pool.map(lambda bundle:finish(bundle,call),prepared):
                results.append(res)
                if len(results)%50==0:
                    print('Live reviewed',len(results),'elapsed seconds',round(perf_counter()-start,2),flush=True)
    else:
        print('Reproducing from recorded model responses. No new inference.')
        recorded=[json.loads(line) for line in trace_file.read_text(encoding='utf8').splitlines()]
        results=[]
        for bundle,item in zip(prepared,recorded,strict=True):
            if item['case_id']!=bundle[0]['case_id']:
                raise ValueError('Mismatched cache record')
            choices=item['council']
            result=finish(bundle,lambda role,body:choices[role])
            if choices!=result[1]['council']:
                raise ValueError('Model decisions changed. Start a fresh live run.')
            results.append(result)
    with out.open('w',encoding='utf8',newline='') as f, trace_file.open('w',encoding='utf8',newline='\n') as tr:
        writer=csv.DictWriter(f,fieldnames=header,lineterminator='\n')
        writer.writeheader()
        for row,trace in results:
            writer.writerow({k:compact(v) if k.endswith('_json') else v for k,v in row.items()})
            tr.write(compact(trace)+'\n')
    # Evaluation only. Scored decisions and traces are already serialized.
    samples=Archive(data)
    checks=calibrate(data,lambda req:plan(samples,req))
    print('Sample allocations and balances matched:',checks[0],'placement metrics:',checks[1],flush=True)
    if models:
        from evaluation.semantic import collect
        from evaluation.ablation import record
        collect(models,device,data,out,trace_file)
        record(models,device)
    n=evaluate(data,out,trace_file,reports/'evaluation.md',checks)
    sha=digest(out)
    usage(reports/'usage_report.md',results,sha)
    sensitivity(data,out,reports/'decision_audit.md')
    print('Validated requests:',n,'SHA-256:',sha,'elapsed seconds',round(perf_counter()-start,2))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--data',type=Path,default=DATA)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--models',type=Path,help='Fresh inference with this directory of llama.cpp and GGUF files')
    parser.add_argument('--device',help='Optional llama.cpp device from --list-devices')
    args=parser.parse_args()
    run(args.data,args.output,args.models,args.device)
