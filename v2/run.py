"""Run one V2 plan. This command never writes scored outputs."""
import argparse,contextlib,json,time
from pathlib import Path
from . import ROOT,RESULTS
from .agent import decide
from .router import Router,Refused,save,VERSION,digest,now
from .local import measured
from evidence import Archive,DATA
from evaluation.main import Reviewer
from local_models import servers

def selection(router):
    report=json.loads((RESULTS/'remote_run.json').read_text(encoding='utf8'))
    folder=(RESULTS/report['folder']).resolve()
    if folder.parent!=RESULTS.resolve():raise Refused('selection path')
    if (folder/'latest.json').exists():
        updated=(folder/json.loads((folder/'latest.json').read_text(encoding='utf8'))['folder']).resolve()
        if updated.parent!=folder:raise Refused('selection path')
        folder=updated
    selection=json.loads((folder/'selection.json').read_text(encoding='utf8'))
    scores=json.loads((folder/'scores.json').read_text(encoding='utf8'))
    from .benchmark import assign,retain_validated
    allowed=assign(scores)
    if selection['version']!=VERSION or digest(scores)!=selection['scores_sha256'] or allowed!=selection['roles']:
        raise Refused('stale qualification record')
    if (folder/'transfer.json').exists():
        allowed=retain_validated(allowed,json.loads((folder/'transfer.json').read_text(encoding='utf8')))
    if 'review' not in allowed:raise Refused('no qualified independent reviewer')
    for role,model in allowed.items():
        if not router.models[model]['usable'] or router.models[model]!=selection['models'][model]:
            raise Refused('changed model capabilities')
    return allowed

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--request',type=Path,required=True,help='One request JSON. Its scopes must exist in the source.')
    p.add_argument('--data',type=Path,default=DATA)
    p.add_argument('--mode',choices=['deterministic','local','hybrid','specialist'],default='deterministic')
    p.add_argument('--models',type=Path,default=ROOT.parent/'.campaign-llm')
    p.add_argument('--device',default='Vulkan1')
    p.add_argument('--allow-remote',action='store_true')
    p.add_argument('--max-calls',type=int,choices=range(1,6),default=3)
    args=p.parse_args()
    q=json.loads(args.request.read_text(encoding='utf-8-sig'))
    if args.mode in ('specialist','hybrid') and not args.allow_remote:
        p.error('explicit --allow-remote required to send request evidence')
    path=RESULTS/('plan-'+str(time.time_ns()))
    path.mkdir()
    with contextlib.ExitStack() as stack:
        fn=None
        if args.mode in ('local','hybrid'):
            fn=measured(path/'local.jsonl',stack.enter_context(servers(args.models,args.device)),'plan')
        remote,roles,blocked=None,{},None
        if args.mode in ('specialist','hybrid'):
            try:
                remote=Router(run_cap=args.max_calls)
                remote.trace=path/'remote.jsonl'
                roles=selection(remote)
            except (OSError,ValueError,KeyError,Refused) as exc:
                blocked=str(exc) if isinstance(exc,Refused) else type(exc).__name__
        row,t=decide(Archive(args.data),q,Reviewer(args.data),router=remote,roles=roles,
                     local=fn,mode=args.mode,limit=args.max_calls)
        if blocked:t['remote_blocked']=blocked
        save(path/'plan.json',dict(utc=now(),request=q,plan=row,trace=t))
        print(t['status'],path/'plan.json')
if __name__=='__main__':main()

