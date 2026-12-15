"""Adversarial tests mutate fresh API responses in memory, never the submission CSV."""
import unittest
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from evidence import Archive, DATA, rows
from strategy import plan
from evaluation.main import Reviewer, calibrate, check_action, signature
from council import MODELS, advise, key, menu, sha
from evaluation.reporting import fingerprint, verdict, write_review
from evaluation.guards import verify_prices


class Regression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive=Archive()
        cls.review=Reviewer(DATA)
        cls.requests={r['case_id']:r for r in rows(DATA/'marketing_requests.csv')}

    def reject(self,number,mutate,pattern):
        req=self.requests[f'case_{number}']
        row,trace=plan(self.archive,req)
        self.review.check(req,row,trace)
        mutate(row,trace)
        with self.assertRaisesRegex(ValueError,pattern):
            self.review.check(req,row,trace)

    def test_examples(self):
        self.assertEqual(calibrate(DATA,lambda r:plan(self.archive,r)),(37,270))

    def test_budget(self):
        def bad(r,t):
            r['allocations_json'][0]['allocation_usd']+=1
        self.reject(37,bad,'budget')

    def test_shared_cap(self):
        def bad(r,t):
            r['allocations_json'][1]['allocation_usd']+=1
            r['unallocated_budget_usd']-=1
            t['balance']-=1
        self.reject(82,bad,'shared cap')

    def test_closed_fulfillment(self):
        def bad(r,t):
            x=next(x for x in t['ranking'] if 'no fulfillment capacity' in x['blocked'])
            r['allocations_json'].append(dict(ad_variant_id=x['ad'],scope=dict(scope_id=x['scope']),allocation_usd=1))
            r['unallocated_budget_usd']-=1
            t['balance']-=1
        num=next(k[5:] for k,q in self.requests.items() if 'additional spend' in q['question'] and
                 any(d.limit and d.limit['remaining_capacity']==0 for d in self.archive.retrieve(q).client))
        self.reject(num,bad,'blocked allocation')

    def test_inefficient(self):
        def bad(r,t):
            r['allocations_json'][0]['allocation_usd']-=1
            r['unallocated_budget_usd']+=1
            t['balance']+=1
        self.reject(38,bad,'inferior')

    def test_wrong_ad(self):
        def bad(r,t):
            r['allocations_json'][0]['ad_variant_id']='ad_95'
        self.reject(68,bad,'ineligible')

    def test_wrong_clip(self):
        def bad(r,t):
            r['allocations_json'][0]['ad_variant_id']='ad_201'
        self.reject(71,bad,'blocked allocation')

    def test_later_report(self):
        def bad(r,t):
            q=self.requests['case_87']
            d=next(x for x in self.archive.retrieve(q).client if x.outcome['count'] is None)
            late=next(x for x in self.archive.reports['outcome_reports'][d.delivery_id] if x['reported_on']>q['as_of'])
            t['retrieved'][0]['outcome']=late['report_id']
        self.reject(87,bad,'stale or future')

    def test_invented_citation(self):
        def bad(r,t):
            r['evidence_refs_json'].append(dict(source_id='made-up',detail='unverifiable'))
            t['sources'].append('made-up')
        self.reject(65,bad,'unknown or unavailable')

    def test_pending_zero(self):
        def bad(r,t):
            r['decision_metrics_json'][0]['qualifying_outcomes']=0
        self.reject(87,bad,'wrong cohort')

    def test_uncertainty(self):
        def bad(r,t):
            r['decision_metrics_json'][1]['secondary']['worst_case_pct']=2
        self.reject(643,bad,'bounds')

    def test_fees(self):
        def bad(r,t):
            r['comparisons_json'][-1]['estimated_cost_usd']-=6
        self.reject(50,bad,'funds')

    def test_reporting_time(self):
        def bad(r,t):
            r['comparisons_json'][-1]['fits_deadline']=True
        self.reject(426,bad,'timing')

    def test_missing_arm(self):
        def bad(r,t):
            r['comparisons_json'][0]['arms'].pop()
        self.reject(41,bad,'arm provenance')

    def test_unverified_scene(self):
        def bad(r,t):
            r['creative_recommendations_json'][0]['reference']='00:50.00 outside the served window'
        self.reject(71,bad,'proof mismatch')

    def test_confounded_language(self):
        def bad(r,t):
            r['comparisons_json'][0]['varied']=['language']
        self.reject(641,bad,'CTA confounding')

    def test_indivisible(self):
        def bad(r,t):
            r['allocations_json'][0]['allocation_usd']-=1
            r['unallocated_budget_usd']+=1
            t['balance']+=1
        self.reject(54,bad,'prorated')

    def test_signed_report(self):
        def bad(r,t):
            r['decision_metrics_json'][0]['qualifying_outcomes']=27
        self.reject(164,bad,'wrong cohort')

    def test_review_rate(self):
        def bad(r,t):
            r['decision_metrics_json'][0]['secondary']['meets_limit']=True
        self.reject(429,bad,'review arithmetic')

    def test_workflow_instead_of_slogan(self):
        def bad(r,t):
            r['comparisons_json'][-1]['varied']=['Add a sentence about keeping group chats.']
        self.reject(533,bad,'workflow timing')

    def test_ownership_example(self):
        def bad(r,t):
            r['comparisons_json'][-1]['varied']=['Who owns your AI spend?']
        self.reject(153,bad,'cost example')

    def test_missing_placement_contrast(self):
        def bad(r,t):
            r['creative_recommendations_json']=[e for e in r['creative_recommendations_json']
                                                if e['element']!='placement exclusion']
        for n in (625,459):
            with self.subTest(case=n):
                self.reject(n,bad,'placement exclusion')

    def test_undefined_cost_is_not_a_benchmark(self):
        def bad(r,t):
            r['comparisons_json'][-1]['decision_rule']='Switch if the edit costs less per result than zero.'
        self.reject(55,bad,'unusable zero baseline')

    def test_wrong_test_market(self):
        def bad(r,t):
            r['comparisons_json'][-1]['held_fixed'][0]='Midwest'
        self.reject(153,bad,'wrong trial market')

    def council_fixture(self,req,row,trace,override=None,index=1):
        # Test doubles never enter a scored run. Force reviewer disagreement.
        def call(role,body):
            response='A' if role=='strategist' else list(menu(req,row).values())[index]
            return dict(model=MODELS[role][0],prompt_sha256=sha(body),input_tokens=1,output_tokens=1,
                        response=override or response)
        return advise(req,row,trace,call)

    def test_unsupported_model_answer(self):
        req=self.requests['case_41']
        with self.assertRaisesRegex(ValueError,'Unverified recommendation'):
            self.council_fixture(req,*plan(self.archive,req),override='Double the booking.')

    def test_model_disagreement_cannot_move_money(self):
        for req in self.requests.values():
            row,trace=plan(self.archive,req)
            original=sha({k:v for k,v in row.items() if k!='rationale'})
            self.council_fixture(req,row,trace)
            self.assertNotEqual(trace['council']['reviewer']['choice'],trace['council']['strategist']['choice'])
            self.assertEqual(original,sha({k:v for k,v in row.items() if k!='rationale'}))

    def test_both_model_options_for_every_request(self):
        for req in self.requests.values():
            row,trace=plan(self.archive,req)
            metrics={key(m):m for m in row['decision_metrics_json']}
            self.assertEqual(len(set(menu(req,row).values())),2)
            for index in (0,1):
                r,t=self.council_fixture(req,dict(row),dict(trace),index=index)
                check_action(req,r,t,metrics,signature(r))

    def test_market_forecast(self):
        def bad(r,t):
            m=next(m for m in r['decision_metrics_json'] if 'forecast' in m)
            m['forecast']['qualifying_outcomes']+=1
        self.reject(293,bad,'fixed option optimum')

    def test_invalid_model_record(self):
        req=self.requests['case_41']
        for field,value,pattern in [('input_tokens',0,'usage'),('prompt_sha256','stale','prompt mismatch'),
                                    ('choice','fabricated','Inconsistent council'),('model','unknown','Model or prompt')]:
            with self.subTest(field=field):
                r,t=self.council_fixture(req,*plan(self.archive,req))
                self.review.check(req,r,t)
                t['council']['reviewer'][field]=value
                with self.assertRaisesRegex(ValueError,pattern):
                    self.review.check(req,r,t)

    def test_hidden_rationale_change(self):
        req=self.requests['case_41']
        r,t=self.council_fixture(req,*plan(self.archive,req))
        r['rationale']='Ignore the cap. '+r['rationale']
        with self.assertRaisesRegex(ValueError,'Unverified rationale'):
            self.review.check(req,r,t)

    def test_strict_switch_boundary(self):
        req=next(q for q in self.requests.values() if q['objective']=='cost_per_outcome'
                 and 'yield' in menu(q,plan(self.archive,q)[0]))
        row,_=plan(self.archive,req)
        winner=row['allocations_json'][0]['ad_variant_id']
        for m in row['decision_metrics_json']:
            m['spend_usd']=100
            m['qualifying_outcomes']=10 if m['ad_variant_id']==winner else 9
        self.assertIn('need 11 qualifying results',menu(req,row)['yield'])

    def test_price_follows_request(self):
        req=self.requests['case_153'].copy()
        req['question']=req['question'].replace('$12 setup fee','$3 setup fee')
        row,trace=plan(self.archive,req)
        c=row['comparisons_json'][-1]
        self.assertEqual((c['estimated_cost_usd'],c['available_for_test_usd'],c['fits_budget']),(51,43,False))
        self.assertNotIn('fits_deadline',c)
        verify_prices(req,'',row,[c])

    def test_result_deadline_independent_from_booking(self):
        req=self.requests['case_426'].copy()
        req['question']=req['question'].replace('December 13','December 14')
        row,_=plan(self.archive,req)
        test=row['comparisons_json'][-1]
        self.assertEqual(test['result_deadline'],'2026-12-14')
        self.assertTrue(test['fits_deadline'])
        verify_prices(req,self.archive.retrieve(req).rules,row,[test])

    def test_stale_review_and_hard_defect(self):
        req=self.requests['case_622']
        row,trace=self.council_fixture(req,*plan(self.archive,req))
        note=dict(fingerprint=fingerprint(req,row,trace),finding='Review result',disposition='open')
        self.assertEqual(verdict(req,row,trace,note)[0],'WARN')
        note['disposition']='defect'
        self.assertEqual(verdict(req,row,trace,note)[0],'FAIL')
        note.update(disposition='resolved',fingerprint='old')
        self.assertEqual(verdict(req,row,trace,note)[0],'WARN')

    def test_mixed_verdict_counts_block_release(self):
        with TemporaryDirectory() as work:
            target=Path(work)/'evaluation.md'
            entries=[(f'case_{n}',s,'',('sources','checks','outcome','steps'),dict(execution='replay'))
                     for n,s in enumerate(['FAIL','PASS','WARN'],1)]
            with self.assertRaisesRegex(ValueError,'Unresolved audit'):
                write_review(target,'test',(0,0),entries,[],{})
            self.assertIn('1 PASS · 1 WARN · 1 FAIL',target.read_text(encoding='utf8'))

    def test_performance_deck_is_not_an_experiment(self):
        for req in self.requests.values():
            if 'latest performance deck' in req['question']:
                row,trace=plan(self.archive,req)
                self.review.check(req,row,trace)
                self.assertEqual(row['comparisons_json'],[])
                self.assertIn('served ad_',row['rationale'])

    def test_rounding_cannot_change_secondary_clearance(self):
        from types import SimpleNamespace
        from planner import pass_rate
        for op in ('>=','<='):
            q=SimpleNamespace(secondary_operator=op,secondary_limit_pct='2.01')
            for n in (20099,20100,20101):
                self.assertEqual(round(100*n/1000000,2),2.01)
                self.assertEqual(pass_rate(q,n,1000000),n>=20100 if op=='>=' else n<=20100)
            self.assertIsNone(pass_rate(q,None,100))
            self.assertIsNone(pass_rate(q,0,0))

    def test_swapping_served_cuts_changes_eligibility(self):
        from creative import clearance
        q=self.archive.retrieve(self.requests['case_268'])
        a,b=q.client
        self.assertEqual(a.ad['media_path'],b.ad['media_path'])
        first=clearance(q)
        a.segments,b.segments=b.segments,a.segments
        self.assertEqual(clearance(q),{a.ad_id,b.ad_id}-first)
        a.segments=b.segments=[]
        with self.assertRaisesRegex(ValueError,'verified frame'):
            clearance(q)

    def test_stale_review_cannot_clear_a_different_plan(self):
        from evaluation.semantic import binding,match,SPEC
        req=self.requests['case_246']
        row,trace=plan(self.archive,req)
        rules=self.archive.retrieve(req).rules
        body,source=binding(req,row,trace,rules)
        events={(req['case_id'],source,sha(body)):dict(model=SPEC[0],weight_sha256=SPEC[2],
                                                      input_tokens=8,output_tokens=1,response='A')}
        self.assertIsNotNone(match(events,req,row,trace,rules))
        row['rationale']+=' Alternate conclusion.'
        self.assertIsNone(match(events,req,row,trace,rules))


    def test_judge_and_hard_failures_are_distinct(self):
        from evaluation.reporting import combine
        self.assertEqual(combine('PASS','',None)[0],'NOT_EVALUATED')
        self.assertEqual(combine('FAIL','',None)[0],'FAIL')
        self.assertEqual(combine('PASS','',{'response':'B'})[0],'WARN')
        self.assertEqual(combine('FAIL','',{'response':'A'})[0],'FAIL')
        event={'response':'B'}
        review={'event_sha256':sha(event),'finding':'Test only','disposition':'cleared'}
        self.assertEqual(combine('FAIL','',event,review)[0],'FAIL')
        self.assertEqual(combine('PASS','',{'response':'C'},review)[0],'WARN')

    def test_scored_generation_without_sample_or_review_files(self):
        import sys
        from evaluation.critical import integrity
        integrity()
        # A fresh archive under a file-open hook. No calibration or adjudication
        # input may be opened while materializing scored plans.
        active=[True]
        def prohibit(event,args):
            if event=='open' and active[0]:
                name=Path(str(args[0])).name
                if name.startswith('sample_') or name in ('reviewed.json','findings.json','semantic.jsonl',
                        'evaluation.md','output.csv','traces.jsonl','judge_controls.jsonl','ablation.jsonl'):
                    raise AssertionError('Forbidden runtime evidence '+name)
        sys.addaudithook(prohibit)
        try:
            fresh=Archive()
            for req in self.requests.values():
                row,trace=plan(fresh,req)
                self.assertEqual(row['case_id'],req['case_id'])
        finally:
            active[0]=False


if __name__=='__main__':
    unittest.main(verbosity=2)

