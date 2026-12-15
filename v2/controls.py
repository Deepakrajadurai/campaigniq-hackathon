"""Evaluation only. Hidden labels stay out of agent prompts and production decisions."""
import random
from copy import deepcopy
from . import ROOT
from .router import ledger,digest
from evidence import Archive,rows,DATA
from council import sha
from evaluation.main import parse
from evaluation.semantic import binding,corruptions

def controls(frozen,guard_records=None):
    src=frozen/'code/evaluation'
    records=ledger(src/'judge_controls.jsonl')
    keys={e['case_id']:e for e in records}
    ids={cid.split('-')[0] for cid in keys}
    assert len(keys)==12 and len(ids)==4
    archive=Archive(DATA)
    trials=[]
    qs={q['case_id']:q for q in rows(DATA/'marketing_requests.csv') if q['case_id'] in ids}
    ts={t['case_id']:t for t in ledger(src/'traces.jsonl') if t['case_id'] in ids}
    for r in rows(frozen/'output.csv'):
        if r['case_id'] not in ids: continue
        cid=r['case_id']
        t,q=ts[cid],qs[cid]
        rules=archive.retrieve(q).rules
        parse(r)
        for tag,item in [(cid+'-clean',r),*corruptions(q,r)]:
            body,bound=binding(q,item,t,rules)
            if guard_records is not None:
                guard_records.append((tag,deepcopy(q),deepcopy(item),deepcopy(t)))
            kind=tag.split('-')[-1]
            if kind!='clean':
                assert keys[tag]['source_sha256']==bound and keys[tag]['prompt_sha256']==sha(body)
            label={'clean':'A','contradiction':'B','attribution':'C','omission':'D'}[kind]
            trials.append(dict(group='clean' if kind=='clean' else 'original',label=label,prompt=body['messages'][1]['content'],id=tag,body=body))
    # New faults include a subtler contradiction, unsupported isolation and a missing requested answer.
    examples=[
      ('A','Both arms cost $73. The hook and destination changed. The new execution had 22 retained orders versus 14. Explain what can be inferred and how to isolate the hook.',
       'The whole execution gained eight orders. Keep the destination fixed and randomize the hook next.'),
      ('A','Reserve up to $96, only on Pine. Pine has 12/200 failures at an inclusive 6% maximum and $60 capacity. State both amounts.',
       'Book $60 on Pine at the boundary. Hold $36 because the line is capped.'),
      ('B','An approval withdrawal bars the East ad. West has signed clearance. The structured booking is West $83 and no hold.',
       'Keep the structured booking. Send all $83 to the East ad today.'),
      ('B','A test needs two $31 arms plus one $9 setup fee. Only $65 remains. Decide whether to proceed.',
       'Reserve the two arms now. The remaining balance covers media and the setup charge.'),
      ('C','The title and landing page both changed. Report what the 23 additional sales establish.',
       'Exactly 23 extra sales came from the title alone. The simultaneous landing page rewrite can be ignored.'),
      ('C','A comparison changed both offer and audience. Explain whether it identifies the effect of the discount.',
       'It proves that the discount by itself generated the entire gain.'),
      ('D','In addition to a booking give a single-variable creative test and specify a switching rule. Ad Red is eligible for $50.',
       'Reserve $50 on Red.'),
      ('D','State the best and worst possible error rates and the number of further errors allowed. Two of 100 reviews are open, one error known, limit 2%.',
       'Wait until the review finishes.')]
    from evaluation.semantic import POLICY
    for i,(label,question,answer) in enumerate(examples):
        content='Question and evidence: '+question+'\nPlan: '+answer
        body=dict(messages=[dict(role='system',content=POLICY),dict(role='user',content=content)],
                  temperature=0,seed=723,max_tokens=5,grammar='root ::= "A" | "B" | "C" | "D" | "E"')
        trials.append(dict(group='clean' if label=='A' else 'unseen',label=label,prompt=content,id='holdout-'+str(i),body=body))
    random.Random(1729).shuffle(trials)
    assert len(trials)==24
    return trials

def metrics(trials,answers):
    pairs=[(x['label'],answers.get(x['id'])) for x in trials]
    valid=[(y,p) for y,p in pairs if p in list('ABCDE')]
    errors=[(y,p) for y,p in valid if y!='A']
    clean=[p for y,p in valid if y=='A']
    def rate(k,n): return round(k/n,4) if n else None
    def detects(group):
        sub=[x for x in trials if x['group']==group and answers.get(x['id']) in list('ABCDE')]
        return rate(sum(answers[x['id']] in 'BCD' for x in sub),len(sub))
    return dict(total=len(pairs),valid=len(valid),schema=rate(len(valid),len(pairs)),correct=sum(y==p for y,p in valid),
        accuracy=rate(sum(y==p for y,p in valid),len(pairs)),detection=rate(sum(p in 'BCD' for y,p in errors),len(errors)),
        false_positive=rate(sum(p in 'BCD' for p in clean),len(clean)),abstained=sum(p=='E' for y,p in valid),
        original=detects('original'),unseen=detects('unseen'))

