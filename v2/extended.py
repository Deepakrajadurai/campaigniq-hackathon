"""Separate, prespecified rescreen for an entire set of output-length failures."""
from .benchmark import screen,controls,FROZEN
from .router import Router,ALLOW,ledger,save
from . import RESULTS
import argparse,shutil

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--live',action='store_true',required=True)
    p.add_argument('--folder',required=True)
    p.add_argument('--model-index',type=int,required=True,choices=range(len(ALLOW)))
    args=p.parse_args()
    base=(RESULTS/args.folder).resolve()
    if base.parent!=RESULTS.resolve() or not base.name.startswith('openrouter-'):raise ValueError('bad run')
    name=ALLOW[args.model_index]
    initial=[e for e in ledger(base/'calls.jsonl') if e['requested']==name and e['purpose'].startswith('screen/')]
    assert len(initial)==6 and all(not e['ok'] for e in initial) and any(e.get('finish')=='length' for e in initial)
    sub=base/('extended-'+str(args.model_index))
    if sub.exists():raise ValueError('A single rescreen is allowed.')
    sub.mkdir()
    if not (base/'starting_budget.json').exists():
        shutil.copyfile(RESULTS/'remote_budget.json',base/'starting_budget.json')
    client=Router(run_cap=6,timeout=75,output_limit=4096)
    client.trace=sub/'calls.jsonl'
    shutil.copyfile(RESULTS/'remote_budget.json',sub/'starting_budget.json')
    score=screen(client,name,controls(FROZEN),sub)
    save(sub/'scores.json',{name:dict(review=score)})
    print('Extended screen',name,score)
if __name__=='__main__':main()

