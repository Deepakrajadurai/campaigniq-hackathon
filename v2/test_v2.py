"""Offline boundary tests. Test doubles are confined to temporary folders."""
import json,unittest,tempfile,sqlite3
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from pathlib import Path
from .router import Router,Budget,Refused,inspect_models,exact,ALLOW,TOOL_MODEL,ledger,strict_json
from .fixtures import unseen,pairs,verify
from .agent import decide,investigate,TOOL_SCHEMA,TOOLS
from .benchmark import assign
from .adapters import GeminiBridge
from strategy import plan
from evidence import Archive
from evaluation.main import Reviewer

def metadata(name):
    return {'id':name,'pricing':{'prompt':'0','completion':'0'},
        'architecture':{'input_modalities':['text'],'output_modalities':['text']},
        'supported_parameters':['tools','tool_choice','structured_outputs','response_format','max_tokens']}

class Boundary(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.db=self.root/'calls.sqlite'
        self.r=Router.__new__(Router)
        self.r.models=inspect_models([metadata(n) for n in ALLOW])
        self.r.key='test-only-placeholder'
        self.r.closed=False
        self.r.trace=self.root/'calls.jsonl'
        self.r.budget=Budget(self.db,cap=4,run_cap=4,spacing=0)
        self.r.retries=0
        self.r.timeout=1
    def reply(self,content='{"x":"A"}',price=0):
        return 200,{'model':ALLOW[0],'usage':dict(prompt_tokens=5,completion_tokens=7,cost=price),
                    'choices':[dict(finish_reason='stop',message={'content':content})]}
    def call(self,model=ALLOW[0],binding=None):
        return self.r.call(model,'unit','task','test',fields={'x':['A','B']},binding=binding)
    def test_denies_paid_missing_and_unknown(self):
        for price in ({},{'prompt':0},{'prompt':'0','completion':'0','request':'0.01'},
                      {'prompt':'-1','completion':0},{'prompt':'unavailable','completion':0}):
            self.r.models=inspect_models([dict(metadata(ALLOW[0]),pricing=price)])
            for name in (ALLOW[0],ALLOW[1],'unapproved:free',ALLOW[0].removesuffix(':free')):
                with self.assertRaises(Refused):self.call(name)
        self.assertEqual(self.r.budget.left,4)
    def test_shared_across_parallel_runs(self):
        stores=[Budget(self.db,cap=4,run_cap=4,spacing=0) for i in range(3)]
        def attempt(i):
            try:return stores[i%3].reserve(ALLOW[i%len(ALLOW)],'test')
            except Refused:return None
        with ThreadPoolExecutor(max_workers=5) as pool:
            numbers=sorted(x for x in pool.map(attempt,range(24)) if x)
        self.assertEqual(numbers,[1,2,3,4])
    def test_retry_reserves_and_no_fallback(self):
        self.r.retries=1
        with patch('v2.router.fetch',side_effect=[(503,{}),self.reply()]) as fetch:
            self.assertEqual(self.call()[0],{'x':'A'})
        self.assertEqual(self.r.budget.left,2)
        events=ledger(self.r.trace)
        self.assertEqual([e['http'] for e in events],[503,200])
        body=fetch.call_args.args[2]
        self.assertEqual(body['provider']['max_price'],dict(prompt=0,completion=0,request=0))
        self.assertFalse(body['provider']['allow_fallbacks'])
        self.assertTrue(body['response_format']['json_schema']['strict'])
        self.assertNotIn(self.r.key,self.r.trace.read_text())
    def test_timeout_unknown_cost_and_schema(self):
        with patch('v2.router.fetch',side_effect=[TimeoutError(),self.reply('{"x":"C"}'),
              self.reply('{"x":"A","x":"B"}'),self.reply('{"x":"A","allocate":100}')]):
            for i in range(4):
                with self.assertRaises(Refused):self.call()
        self.assertIsNone(ledger(self.r.trace)[0]['cost'])
        self.assertEqual(self.r.budget.left,0)
    def test_rate_limit_stops_other_workers(self):
        with patch('v2.router.fetch',return_value=(429,{})):
            with self.assertRaises(Refused):self.call()
        with self.assertRaisesRegex(Refused,'daily stop'):Budget(self.db).reserve(ALLOW[1],'other')
    def test_cooldown_does_not_restore_spent_quota(self):
        import time
        with patch('v2.router.fetch',return_value=(429,{'rate_headers':{'Retry-After':'600'}})):
            with self.assertRaises(Refused):self.call()
        self.assertFalse(self.r.budget.resume_after_check(30))
        with patch('v2.router.time.time',return_value=time.time()+601):
            self.assertFalse(self.r.budget.resume_after_check(0))
            self.assertTrue(self.r.budget.resume_after_check(30))
            self.assertEqual(self.r.budget.reserve(ALLOW[1],'probe'),2)

    def test_unexpected_cost_stops_attempts(self):
        with patch('v2.router.fetch',return_value=self.reply(price=0.1)):
            with self.assertRaisesRegex(Refused,'billing'):self.call()
        self.assertTrue(self.r.closed)
    def test_keepalive_deadline(self):
        import time,threading
        from .router import fetch
        closed=threading.Event()
        class Pending:
            sock=None
            def connect(self):self.sock=self
            def request(self,*a):pass
            def getresponse(self):
                closed.wait(.4)
                raise OSError()
            def shutdown(self,*a):closed.set()
            def close(self):pass
        with patch('v2.router.http.client.HTTPSConnection',return_value=Pending()):
            with self.assertRaises(TimeoutError):fetch('models',timeout=.04)
        self.assertTrue(closed.is_set())

    def test_dynamic_inspection_and_binding(self):
        with patch('v2.router.fetch',return_value=self.reply()):
            f1=self.call(binding={'until':'2026-07-01'})[1]
            f2=self.call(binding={'until':'2026-07-02'})[1]
        self.assertNotEqual(f1['request_sha256'],f2['request_sha256'])
        self.r.models[TOOL_MODEL]['tools']=False
        with self.assertRaises(Refused):self.r.call(TOOL_MODEL,'probe','task','request',tools=TOOL_SCHEMA)
    def test_tool_injection(self):
        for name,args in [('run_sql','{}'),('brief','{"path":"../private"}'),('outcomes','{"ad":"foreign"}')]:
            reply=self.reply()[1]
            reply['choices'][0]['message']={'tool_calls':[dict(type='function',function=dict(name=name,arguments=args))]}
            with patch('v2.router.fetch',return_value=(200,reply)):
                with self.assertRaises(Refused):self.r.call(TOOL_MODEL,'test','t','u',tools=TOOL_SCHEMA)
    def test_independence_and_missing(self):
        good=dict(status='COMPLETE',schema=1,accuracy=.96,original=1,unseen=1,false_positive=0,abstained=0,latency_ms=1)
        role=dict(schema=1,hits=6,total=6,latency_ms=1)
        self.assertEqual(assign({}),{})
        self.assertEqual(assign({'a':dict(review=good,strategy=role),'b':dict(strategy=role)}),{'review':'a','strategy':'b'})
        for change in (dict(false_positive=.01),dict(schema=.95),dict(original=.8),dict(status='INCOMPLETE')):
            self.assertFalse(assign({'a':dict(review=dict(good,**change))}))
    def test_catalog_scheduler_and_quota(self):
        # Exercise the complete benchmark on a deliberately unavailable test transport.
        # This temporary ledger never enters measured reports.
        from .benchmark import bench,FROZEN
        self.r.models=inspect_models([metadata(TOOL_MODEL),metadata(ALLOW[0])])
        with patch('v2.router.fetch',return_value=(503,{})) as fetch, patch('builtins.print'):
            with patch('v2.benchmark.controls',return_value=[dict(id='offline-check',prompt='test',label='A',group='clean')]):
                roles=bench(self.r,self.root,FROZEN)
        self.assertEqual(fetch.call_count,4)
        self.assertEqual(roles,{})
        self.assertEqual(len(ledger(self.r.trace)),4)

    def test_valid_tool_and_restricted_shape(self):
        reply=self.reply()[1]
        reply['choices'][0].update(finish_reason='tool_calls',message={'tool_calls':[
            dict(type='function',function=dict(name='experiment',arguments='{}'))]})
        with patch('v2.router.fetch',return_value=(200,reply)):
            name,event=self.r.call(TOOL_MODEL,'probe','task','request',tools=TOOL_SCHEMA)
        self.assertEqual(name,'experiment')
        self.assertTrue(event['ok'])

    def test_transfer_failure_removes_initial_candidate(self):
        from .benchmark import retain_validated
        roles={'investigator':'tool','strategy':'text','experiment':'text'}
        failed={'strategy':dict(valid=True,model='text',predictions={'one':'B'},expected={'one':'A'}),
                'experiment':dict(valid=False,model='text')}
        self.assertEqual(retain_validated(roles,failed),{'investigator':'tool'})
        failed['strategy']['predictions']['one']='A'
        self.assertEqual(retain_validated(roles,failed),{'investigator':'tool','strategy':'text'})

    def test_gemini_no_automatic_billing(self):
        with self.assertRaises(Refused):GeminiBridge('gemini-test',lambda:None,self.r.trace)

class Plan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=unseen()
        cls.path,cls.qs=cls.tmp.__enter__()
        cls.db=Archive(cls.path)
        cls.review=Reviewer(cls.path)
    @classmethod
    def tearDownClass(cls):
        cls.tmp.__exit__(None,None,None)
    def test_restricted_tools(self):
        q=self.qs[0]
        for tool in TOOLS:
            data=investigate(self.db,q,tool)
            for record in data.get('records',[]):
                self.assertEqual(record['scope'],'scope_982301')
                self.assertNotIn('2026-12-11',json.dumps(record))
        with self.assertRaises(Refused):investigate(self.db,q,'arbitrary_path')
    def test_simple_no_remote_and_blocked(self):
        class Trap:
            def call(self,*args,**kw):raise AssertionError('simple plan cannot call router')
        _,tr=decide(self.db,self.qs[0],self.review,mode='specialist',router=Trap(),roles={'strategy':ALLOW[0]})
        self.assertEqual(tr['attempts'],0)
        _,tr=decide(self.db,self.qs[7],self.review,mode='specialist')
        self.assertEqual(tr['semantic'],'NOT_EVALUATED')
        self.assertEqual(tr['status'],'REVIEW_REQUIRED')
    def test_no_financial_authority_and_veto(self):
        class Votes:
            def __init__(self,result):self.result=result
            def call(self,model,purpose,*args,**kw):
                answer='B' if 'strategy' in purpose else self.result
                return dict(result=answer),dict(model=model,request_sha256='test')
        q=self.qs[3]
        orig=plan(self.db,q)[0]
        for v in ('A','C'):
            r,t=decide(self.db,q,self.review,mode='specialist',router=Votes(v),
                roles={'review':ALLOW[1],'strategy':ALLOW[0]})
            self.assertEqual(t['changed'],v=='A')
            self.assertTrue(all(orig[k]==r[k] for k in r if k!='rationale'))
            if v=='C':self.assertEqual(t['status'],'REVIEW_REQUIRED')
    def test_five_tools_use_signed_experiment(self):
        from evidence import DATA,rows
        q=next(x for x in rows(DATA/'marketing_requests.csv') if x['case_id']=='case_246')
        db=Archive(DATA)
        for tool in TOOLS:
            d=investigate(db,q,tool)
            if tool=='brief':
                self.assertEqual(d['request'],q)
            else:
                self.assertTrue(d['records'])
                self.assertTrue(all('scope' in r and 'delivery' in r for r in d['records']))
                if tool=='experiment':
                    self.assertTrue(all(r['audience'] and r['arm'] for r in d['records']))

    def test_same_id_counterfactual(self):
        first=None
        for tag,db,review,q,s,cancel in pairs(self.path,self.qs):
            r,t=plan(db,q)
            verify(q,r,t,s,cancel)
            review.check(q,r,t)
            if first is None:first=t
            if tag in ('tail-cancellation','changed-report'):
                self.assertNotEqual(first['decision'],t['decision'])
                self.assertNotEqual(first['evidence_sha256'],t['evidence_sha256'])

if __name__=='__main__':unittest.main()

