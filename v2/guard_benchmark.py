"""Evaluate the original structured SQL checks separately from language review."""
from .benchmark import FROZEN
from .controls import controls
from . import RESULTS
from .router import save
from evaluation.main import Reviewer
from evidence import DATA

def run():
    structured=[]
    controls(FROZEN,structured)
    review=Reviewer(DATA)
    records=[]
    for tag,q,row,t in structured:
        # Do not let a stale model response fingerprint trivially detect any change.
        for key in ('council','recommendations','rationale_sha256'):
            t.pop(key,None)
        t['calls']=t['calls'][:7]
        try:
            review.check(q,row,t)
            result='accepted'
        except ValueError as exc:
            result=str(exc)
        records.append(dict(name=tag,bad=not tag.endswith('-clean'),rejected=result!='accepted',result=result))
    assert len(records)==16
    save(RESULTS/'structured_controls.json',records)
    from .agent import investigate
    from .qualify import tool_questions
    from evidence import Archive,rows
    source=next(q for q in rows(DATA/'marketing_requests.csv') if q['case_id']=='case_246')
    db=Archive(DATA)
    tools=[]
    for prompt,tool in tool_questions():
        d=investigate(db,source,tool)
        retrieved=d.get('records',[d.get('brief')])
        assert retrieved and all(retrieved)
        if tool=='experiment':assert all(r['arm'] and r['audience'] for r in retrieved)
        tools.append(dict(tool=tool,verified=True,records=len(retrieved),evidence_sha256=d['evidence_sha256']))
    save(RESULTS/'offline_tool_checks.json',tools)
    print('Guard checks',sum(x['bad'] and x['rejected'] for x in records),'of 12, false positives',
        sum(not x['bad'] and x['rejected'] for x in records),'of 4')
if __name__=='__main__':run()

