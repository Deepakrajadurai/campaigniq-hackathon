"""Independent regressions on throwaway requests, rows, and media."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
from copy import deepcopy

from contract import inspect_asset
from council import menu, context_for, decide, prompt, sha
from evidence import Archive, rows, DATA, ROOT
from evaluation.main import Reviewer
from evaluation.semantic import binding
from strategy import plan
import json


class Corrective(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db=Archive(DATA)
        cls.review=Reviewer(DATA)
        cls.requests={q['case_id']:q for q in rows(DATA/'marketing_requests.csv')}
        cls.q=cls.requests['case_44']

    def checked(self,q):
        r,t=plan(self.db,q)
        self.review.check(q,r,t)
        return r,t

    def test_tail_and_placement(self):
        for end in ('The placement on ad_50 has been cancelled.', 'Exclude ad_50.', 'Only book ad_51.'):
            q=dict(self.q,question=self.q['question']+' Count one verified attendance. '+end)
            r,t=self.checked(q)
            self.assertEqual([x['ad_variant_id'] for x in r['allocations_json']],['ad_51'])
            body,_=prompt('strategist',q,r,menu(q,r),context=context_for(t))
            self.assertIn(q['question'],body['messages'][-1]['content'])
            with self.assertRaisesRegex(ValueError,'stale client restrictions'):
                self.review.check(q,*plan(self.db,self.q))

    def test_justified_holds(self):
        for tail in ('Cancel the rollout.', 'Exclude scope_1380.', 'Exclude ad_50 and ad_51.',
                     'Placement deadline 2026-12-09.', 'Placement starts on 2026-12-23.'):
            q=dict(self.q,question=self.q['question']+' '+tail)
            r,t=self.checked(q)
            self.assertFalse(r['allocations_json'])
            self.assertEqual(float(q['budget_usd']),r['unallocated_budget_usd'])
            self.assertTrue(r['rationale'].startswith('Hold'))
            self.assertGreaterEqual(len(menu(q,r)),2)

    def test_missing_evidence(self):
        q=dict(self.q,as_of='2020-01-01')
        r,t=self.checked(q)
        self.assertFalse(r['allocations_json'])
        self.assertEqual(set(menu(q,r)),{'withhold','reassess'})
        self.assertEqual(r['unallocated_budget_usd'],float(q['budget_usd']))

    def test_expired_or_cancelled_special_offers(self):
        for number in (91,246,268,275,293,442,470,513,622,642,643):
            req=self.requests['case_'+str(number)]
            for q in (dict(req,as_of='2020-01-01'),dict(req,decision_deadline='2020-01-01'),
                      dict(req,question=req['question']+' Cancel the rollout.')):
                with self.subTest(case=number,cutoff=q['as_of'],end=q['decision_deadline']):
                    r,t=self.checked(q)
                    self.assertFalse(r['allocations_json'])
                    self.assertEqual(r['unallocated_budget_usd'],float(q['budget_usd']))
                    self.assertGreaterEqual(len(menu(q,r)),2)
                    if not t['retrieved']:
                        with self.assertRaisesRegex(ValueError,'cutoff abstention'):
                            self.review.check(q,dict(r,rationale='Proceed anyway.'),t)

    def test_extended_and_equal_deadlines(self):
        for number in (128,129):
            req=self.requests['case_'+str(number)]
            for deadline,term in [('2027-01-01','before'),('2026-12-23' if number==128 else '2026-02-22','on')]:
                q=dict(req,decision_deadline=deadline)
                r,t=self.checked(q)
                self.assertIn(', '+term+' ',r['rationale'])
                with self.assertRaisesRegex(ValueError,'incorrect deadline relation'):
                    self.review.check(q,dict(r,rationale=r['rationale'].replace(', '+term+' ',', after ')),t)

    def test_cancelled_incumbent(self):
        for number in (55,91,622):
            req=self.requests['case_'+str(number)]
            base,_=self.checked(req)
            ad=base['allocations_json'][0]['ad_variant_id']
            q=dict(req,question=req['question']+f' The placement on {ad} has been cancelled.')
            r,t=self.checked(q)
            self.assertNotIn(ad,[x['ad_variant_id'] for x in r['allocations_json']])
            if number==55:
                self.assertIn('undefined unit cost',r['comparisons_json'][0]['decision_rule'])
            if number==91:
                self.assertIn('US Eastern',r['comparisons_json'][0]['held_fixed'][0])
            if number==622:
                self.assertNotIn('zero local capacity',r['rationale'])

    def test_binding_changes(self):
        q=self.q
        r,t=self.checked(q)
        rules=self.db.retrieve(q).rules
        def hashes(req,row,trace):
            body,_=prompt('strategist',req,row,menu(req,row),context=context_for(trace))
            return sha(body),sha(binding(req,row,trace,rules))
        original=hashes(q,r,t)
        for key,val in [('decision_deadline','2026-12-18'),('budget_usd','101'),
                        ('question',q['question']+' Do not fund ad_50.'),('as_of','2026-12-15'),
                        ('secondary_limit_pct','8.001')]:
            self.assertTrue(all(a!=b for a,b in zip(original,hashes(dict(q,**{key:val}),r,t))))
        for key in ('retrieved','constraints','assets','evidence_sha256','requirements','ranking'):
            changed=deepcopy(t)
            if key=='ranking':
                changed[key][0]['ceiling']+=1
            else:
                changed[key]='changed'
            self.assertTrue(all(a!=b for a,b in zip(original,hashes(q,r,changed))))
        with patch('council.PROMPT_REVISION','temporary'):
            self.assertNotEqual(original[0],hashes(q,r,t)[0])
        with patch.dict('council.MODELS',strategist=('other','file','digest')):
            self.assertNotEqual(original[0],hashes(q,r,t)[0])

    def test_actual_cached_responses(self):
        records=(ROOT/'evaluation/live_traces.jsonl').read_text(encoding='utf8').splitlines()
        events=next(e['council'] for e in map(json.loads,records) if e['case_id']==self.q['case_id'])
        r,t=self.checked(self.q)
        def run(q):
            return decide(q,r,lambda role,body:events[role],context_for(t))
        run(self.q)
        with self.assertRaisesRegex(ValueError,'prompt mismatch'):
            run(dict(self.q,decision_deadline='2026-12-18'))

    def test_warm_file_and_cross_link(self):
        ad=self.db.ads['ad_54']
        other=self.db.ads['ad_55']
        with TemporaryDirectory() as name:
            root=Path(name)
            path=root/ad['media_path']
            path.parent.mkdir(parents=True)
            path.write_bytes((DATA/ad['media_path']).read_bytes())
            def check(a):
                inspect_asset(root,a,self.db.manifest,self.db.approvals)
            check(ad)
            path.write_bytes((DATA/other['media_path']).read_bytes())
            with self.assertRaisesRegex(ValueError,'Creative changed'):
                check(ad)
            for k,v in [('ad_id',other['ad_id']),('campaign_id','unknown'),('media_path',other['media_path']),('cta','other')]:
                with self.assertRaisesRegex(ValueError,'Unapproved'):
                    check(dict(ad,**{k:v}))

    def test_bundle_reprice_and_stale_conclusion(self):
        q=self.requests['case_293']
        modified=dict(q,question=q['question'].replace('for 10 qualifying orders and','for 18 qualifying orders and'))
        self.assertNotEqual(q,modified)
        r,t=self.checked(modified)
        self.assertIn('Expect 25 ',r['rationale'])
        self.assertNotIn('17 orders',r['rationale'])
        r['rationale']+=' The standalone buys beat the bundle’s 17 orders.'
        with self.assertRaisesRegex(ValueError,'contradictory fixed booking explanation'):
            self.review.check(modified,r,t)


if __name__=='__main__':
    unittest.main()

