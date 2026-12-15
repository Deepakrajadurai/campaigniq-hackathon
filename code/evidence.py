"""Read-only retrieval. An evidence bundle contains only as-of records."""
import csv
import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from contract import fingerprint,inspect_asset,restrictions
from pathlib import Path
from types import SimpleNamespace as Record

ROOT = Path(__file__).resolve().parent
DATA = ROOT.parent / 'dataset'


def rows(path):
    with open(path, newline='', encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def latest(records, fields=('reported_on',)):
    return max(records, key=lambda x: tuple(x[f] for f in fields), default=None)


def group(data, *fields):
    result = defaultdict(list)
    for x in data:
        key = tuple(x[f] for f in fields)
        result[key[0] if len(key) == 1 else key].append(x)
    return result


class Archive:
    """Load immutable indices once per run. Never use a peer as a client action."""
    def __init__(self, path=DATA):
        self.path = Path(path)
        self.briefs = {}
        for file in sorted((self.path / 'campaign_briefs').glob('*.md')):
            text = file.read_text(encoding='utf-8')
            cid = re.search(r'campaign_\d+', text)[0]
            self.briefs[cid] = dict(file=file.name, sha256=digest(file),
                                    title=text.splitlines()[0].strip('# '),
                                    goal=re.search(r'\*\*Qualifying outcome\*\* (.+)', text)[1],
                                    budget=int(re.search(r'Total budget\*\* USD ([\d,]+)', text)[1].replace(',', '')))
        def fetch(name):
            con = sqlite3.connect((self.path / (name+'.sqlite')).resolve().as_uri()+'?mode=ro', uri=True)
            con.row_factory = sqlite3.Row
            try:
                return [dict(r) for r in con.execute('SELECT * FROM '+name+' ORDER BY rowid')]
            finally:
                con.close()
        self.ads = {x['ad_id']: x for x in fetch('ads')}
        self.scopes = {x['scope_id']: x for x in fetch('case_scopes')}
        self.cases = group(self.scopes.values(), 'case_id')
        self.deliveries = {x['delivery_id']: x for x in fetch('delivery_report')}
        self.by_scope = group(self.deliveries.values(), 'scope_id')
        self.limits = group(fetch('ad_limits'), 'scope_id', 'ad_id')
        self.reports = {name: group(fetch(name), 'delivery_id') for name in
                        ('outcome_reports', 'secondary_reports', 'ab_tests', 'video_segment_metrics')}
        self.manifest = json.loads((ROOT / 'assets.json').read_text(encoding='utf8'))
        self.approvals = json.loads((ROOT / 'approved_assets.json').read_text(encoding='utf8'))

    def inspect(self, ad):
        return inspect_asset(self.path,ad,self.manifest,self.approvals)

    def retrieve(self, request):
        q = Record(**request)
        q.restrictions=restrictions(request)
        q.budget = int(float(q.budget_usd))
        q.limit = float(q.secondary_limit_pct)
        q.campaign = int(q.campaign_id.split('_')[1])
        q.brief = self.briefs[q.campaign_id]
        q.reference = next(iter(re.findall(r'\bdelivery_\d+', q.question)), None)
        q.scopes = self.cases[q.case_id]
        deliveries = {d['delivery_id']: d for s in q.scopes for d in self.by_scope[s['scope_id']]}
        if q.reference:
            deliveries[q.reference] = self.deliveries[q.reference]
        q.records = []
        for did, d in deliveries.items():
            scope = self.scopes[d['scope_id']]
            ad = self.ads[d['ad_id']]
            if d['delivery_date'] > q.as_of:
                continue
            assert ad['campaign_id'] == q.campaign_id
            assert scope['case_id'] == q.case_id or (ad['ad_source'] == 'peer' and did == q.reference)
            o, s, ab, video = [[x for x in reports[did] if x['reported_on'] <= q.as_of]
                               for reports in self.reports.values()]
            limits = [x for x in self.limits[d['scope_id'], d['ad_id']]
                      if max(x['reported_on'], x['effective_on']) <= q.as_of]
            signed = latest(limits, ('effective_on', 'reported_on'))
            outcome = latest(x for x in o if x['event'] == q.success_event and x['stage'] == 'outcome'
                             and not (x['measurement_definition'] or '').startswith('Operational dashboard'))
            check = latest(x for x in s if x['metric'] == q.secondary_metric)
            q.records.append(Record(**d, scope=scope, ad=ad, outcomes=o, outcome=outcome,
                                    reviews=s, review=check, test=latest(ab), limit=signed,
                                    segments=sorted(video, key=lambda v: v['segment_start_ms'])))
        q.records.sort(key=lambda x: int(x.delivery_id.split('_')[1]))
        q.client = [x for x in q.records if x.ad['ad_source']=='campaign' and x.scope['eligible']==1]
        q.peers = [x for x in self.ads.values() if x['campaign_id']==q.campaign_id and x['ad_source']=='peer']
        q.inspected=[]
        def inspect(ad):
            paths=self.inspect(ad)
            q.inspected.append(dict(tool='Archive.inspect',ad=ad['ad_id'],files=len(paths),
                                    mode='manifest check' if paths else 'copy only'))
            return paths
        q.inspect=inspect
        q.assets = {d.ad_id: inspect(d.ad) for d in q.records}
        q.media_sha = self.manifest
        q.rules = ' '.join(dict.fromkeys(x.limit['reason'] for x in q.client if x.limit))
        # Bind the brief, scope eligibility, all retrieved snapshots, copy, asset
        # approvals, segment windows and relevant peer candidates before planning.
        q.evidence_sha256=fingerprint([q.brief,q.scopes,[vars(d) for d in q.records],
                                     q.peers,[self.approvals.get(k) for k in sorted(set(q.assets) |
                                     {ad['ad_id'] for ad in q.peers})],q.rules,q.restrictions])
        return q

