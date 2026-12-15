"""Benchmark the available generation models out of role, without selecting them as their own judges."""
from . import RESULTS
from .adapters import LocalChoices
from .benchmark import screen,specialist_tests,controls,FROZEN
from .router import save
from local_models import servers
from council import MODELS
import argparse,time
from pathlib import Path
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--models',type=Path,required=True)
    p.add_argument('--device')
    args=p.parse_args()
    folder=RESULTS/('compare-'+str(time.time_ns()))
    folder.mkdir()
    trials=controls(FROZEN)
    scores={}
    with servers(args.models,args.device) as fn:
        for role,(name,*_) in MODELS.items():
            adapter=LocalChoices(role,fn,folder/'calls.jsonl')
            scores[name]=dict(review=screen(adapter,name,trials,folder,batch=1),
                              **specialist_tests(adapter,name,folder))
    save(folder/'scores.json',scores)
    save(RESULTS/'compare_run.json',dict(folder=folder.name))
    print(scores)

