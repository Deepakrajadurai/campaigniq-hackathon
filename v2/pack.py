"""Build a research overlay, never a competition submission."""
from . import ROOT,RESULTS
from .report import checked_run,integrity,build
import zipfile, re, json, hashlib, subprocess, sys, shutil, tempfile
from pathlib import Path

def pack():
    build()
    files=[ROOT/f for f in ('README.md','READINESS.md','code/local_models.py','Run-Free-Benchmark.cmd','frozen_hashes.json')]
    files+=list((ROOT/'v2').glob('*.py'))
    files+=[RESULTS/f for f in ('summary.json','semantic_comparison.csv','catalog.json','usage_report.md','offline_tool_checks.json','structured_controls.json')]
    for mode in ('local','compare','remote'):
        folder=checked_run(mode)
        if folder:
            files.append(RESULTS/(mode+'_run.json'))
            files.extend(f for f in folder.rglob('*') if f.suffix in ('.json','.jsonl') and f.name!='starting_budget.json')
    files=sorted(set(files))
    out=ROOT/'CampaignIQ-V2-pilot.zip'
    with tempfile.TemporaryDirectory() as name:
        dest=Path(name)/out.name
        with zipfile.ZipFile(dest,'x',zipfile.ZIP_DEFLATED) as z:
            for f in files:
                content=f.read_bytes()
                if re.search(rb'(?i)C:[\\/]+Users[\\/]|sk-or-[a-zA-Z0-9_-]{18,}|gh[pousr]_[a-z0-9]{28,}|[-]{5}BEGIN .*PRIVATE KEY|Bearer [a-z0-9._-]{12,}',content):raise ValueError('sensitive content: '+f.name)
                z.writestr(f.relative_to(ROOT).as_posix(),content)
        with zipfile.ZipFile(dest) as z:
            assert z.testzip() is None
            assert all((ROOT/k).read_bytes()==z.read(k) for k in z.namelist())
            assert not any(n.startswith('dataset/') or n.endswith(('.log','.sqlite','output.csv','.zip','traces.jsonl','.env','.key')) for n in z.namelist())
            extracted=Path(name)/'test'
            shutil.copytree(ROOT/'code',extracted/'code')
            shutil.copytree(ROOT/'dataset',extracted/'dataset')
            z.extractall(extracted)
            subprocess.run([sys.executable,'-X','utf8','-B','-m','v2.test_v2'],cwd=extracted,check=True)
            subprocess.run([sys.executable,'-X','utf8','-B','code/test_corrective.py'],cwd=extracted,check=True)
        shutil.copy2(dest,out)
    print('Research bundle',len(files),'files, SHA256',hashlib.sha256(out.read_bytes()).hexdigest())
    print('Scored release unchanged',integrity())
if __name__=='__main__':pack()

