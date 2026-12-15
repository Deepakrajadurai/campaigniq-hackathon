"""Free-only OpenRouter transport. No credential ever goes into a trace or a subprocess."""
import os, json, sqlite3, http.client, time, threading, re, hashlib, socket
from datetime import datetime,timezone
from decimal import Decimal,InvalidOperation
from contextlib import closing
from pathlib import Path
from . import RESULTS

ALLOW=('meta/muse-ember-1.1:free','~recursive/flint-latest:free',
       'perplexity/pplx-decider-v1.3:free','nvidia/nemotron-3.5-lightning:free',
       'scaledown/toolcall:free','antdigital/lingdt-decision-fast-1.0:free')
TOOL_MODEL=ALLOW[4]
DAILY=40
VERSION='specialists-1'
class Refused(Exception): pass
def now():
    return datetime.now(timezone.utc).isoformat()
def encode(x):
    return json.dumps(x,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':'))
def digest(x):
    return hashlib.sha256(encode(x).encode()).hexdigest()
def save(p,obj):
    tmp=p.with_suffix(p.suffix+'.tmp')
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')
    tmp.replace(p)
def append(p,obj):
    with p.open('a',encoding='utf8',newline='\n') as f:
        f.write(encode(obj)+'\n')
def ledger(p):
    return [json.loads(x) for x in p.read_text(encoding='utf8').splitlines()] if p.exists() else []
def credential():
    value=os.getenv('OPENROUTER_API_KEY')
    if not value and os.name=='nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,'Environment') as key:
                value=winreg.QueryValueEx(key,'OPENROUTER_API_KEY')[0]
        except OSError:
            pass
    if not value:
        f=Path.home()/'.config/campaigniq/openrouter.key'
        if f.is_file():
            if f.is_symlink() or (os.name!='nt' and f.stat().st_mode & 0o077):
                raise Refused('unsafe key file permissions')
            value=f.read_text(encoding='utf-8-sig')
    if not value:
        # Windows text editors sometimes append .txt. Accept one unambiguous
        # key in a dedicated local file. Never source or evaluate shell syntax.
        candidates=set()
        for name in ('openrouter.key','openrouter.key.txt','.env','.env.txt'):
            path=RESULTS.parent/name
            if not path.is_file() or path.is_symlink() or path.stat().st_size>32768:continue
            if os.name!='nt' and path.stat().st_mode & 0o077:continue
            for line in path.read_text(encoding='utf-8-sig').splitlines():
                if line.strip().startswith('#'):continue
                match=re.fullmatch(r'''(?i)\s*(?:[a-z_ ][a-z_ 0-9]{0,40}\s*=\s*)?['"]?(sk-or-v1-[0-9a-f]{64})['"]?\s*''',line)
                if match:candidates.add(match[1])
        if len(candidates)>1:raise Refused('multiple distinct local keys')
        if candidates:value=candidates.pop()
    if not value and os.getenv('CAMPAIGNIQ_PROMPT_KEY')=='1':
        import getpass,sys
        if not sys.stdin.isatty():raise Refused('interactive terminal required')
        value=getpass.getpass('OpenRouter key (hidden, this run only): ')
    value=(value or '').strip()
    if not value or not re.fullmatch(r'[!-~]{16,512}',value):
        raise Refused('OPENROUTER_API_KEY unavailable or invalid')
    return value

def fetch(route,key=None,body=None,timeout=45):
    # Fixed origin, OS trust roots, no redirects, no plugins, no user-supplied URLs.
    if route not in ('models','key','chat/completions'):
        raise Refused('endpoint')
    conn=http.client.HTTPSConnection('openrouter.ai',timeout=timeout)
    headers={'Content-Type':'application/json','User-Agent':'CampaignIQ-Research/2'}
    if key: headers['Authorization']='Bearer '+key
    start=time.monotonic()
    timer=None
    try:
        conn.connect()
        sock=conn.sock
        def expire():
            try:sock.shutdown(socket.SHUT_RDWR)
            except OSError:pass
        # HTTP keep-alive whitespace can outlive a per-read socket timeout.
        timer=threading.Timer(max(0.01,timeout-(time.monotonic()-start)),expire)
        timer.daemon=True
        timer.start()
        conn.request('POST' if body else 'GET','/api/v1/'+route,encode(body).encode() if body else None,headers)
        r=conn.getresponse()
        raw=r.read(8_000_001)
        if len(raw)>8_000_000: raise Refused('oversized response')
        if r.status!=200:
            headers={k:r.getheader(k) for k in ('Retry-After','X-RateLimit-Reset','X-RateLimit-Limit','X-RateLimit-Remaining') if r.getheader(k)}
            return r.status,dict(rate_headers=headers)
        return r.status,json.loads(raw)
    except Exception:
        if time.monotonic()-start>=timeout:raise TimeoutError('request deadline') from None
        raise
    finally:
        if timer:timer.cancel()
        conn.close()

def inspect_models(data):
    available={e['id']:e for e in data if e['id'] in ALLOW}
    rows={}
    for name in ALLOW:
        model=available.get(name,{})
        arch=model.get('architecture',{})
        pricing=model.get('pricing') or {}
        try:
            free={'prompt','completion'}<=pricing.keys() and all(Decimal(str(v))==0 for v in pricing.values())
        except (InvalidOperation,ValueError):
            free=False
        params=model.get('supported_parameters',[])
        inputs=arch.get('input_modalities',[])
        outputs=arch.get('output_modalities',[])
        rows[name]=dict(listed=bool(model),free=free,pricing=pricing,inputs=inputs,outputs=outputs,
                        parameters=params,context=model.get('context_length'),tools='tools' in params,
                        schema='structured_outputs' in params and 'response_format' in params,
                        usable=free and 'text' in inputs and 'text' in outputs)
    return rows

def discover():
    status,original=fetch('models',timeout=20)
    if status!=200: raise Refused('catalog HTTP '+str(status))
    report=dict(utc=now(),source='https://openrouter.ai/api/v1/models',models=inspect_models(original['data']),
                reasoning={e['id']:e.get('reasoning') for e in original['data'] if e['id'] in ALLOW})
    save(RESULTS/'catalog.json',report)
    return report['models']

class Budget:
    """One SQLite transaction per attempt, across workers, models, roles and retries."""
    def __init__(self,path=RESULTS/'.quota.sqlite',cap=DAILY,run_cap=32,spacing=3.25):
        if not (0<=run_cap<=DAILY and 0<=cap<=DAILY): raise Refused('quota bounds')
        self.path=path
        self.cap=cap
        self.left=run_cap
        self.spacing=spacing
        self.lock=threading.Lock()
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS calls (ts REAL, day TEXT, model TEXT, purpose TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS stops (day TEXT PRIMARY KEY, reason TEXT)')
    def stop(self,reason):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT OR REPLACE INTO stops VALUES (?,?)',(now()[:10],reason))
    def resume_after_check(self,remaining):
        # Only transient HTTP 429 pauses may expire. Never remove counted calls.
        if not isinstance(remaining,int) or remaining<=2:return False
        with self.lock,closing(sqlite3.connect(self.path,timeout=15)) as db,db:
            db.execute('BEGIN IMMEDIATE')
            day=now()[:10]
            row=db.execute('SELECT reason FROM stops WHERE day=?',(day,)).fetchone()
            if not row:return True
            if row[0]=='remote quota':
                # Earlier client did not retain rate headers. Cool down for two minutes.
                last=db.execute('SELECT max(ts) FROM calls WHERE day=?',(day,)).fetchone()[0]
                expires=last+120 if last else float('inf')
            elif row[0].startswith('retry-after '):
                expires=float(row[0].split()[1])
            else:return False
            if time.time()<expires:return False
            db.execute('DELETE FROM stops WHERE day=? AND reason=?',(day,row[0]))
            return True

    def reserve(self,model,purpose):
        with self.lock:
            while True:
                with closing(sqlite3.connect(self.path,timeout=15)) as db, db:
                    db.execute('BEGIN IMMEDIATE')
                    day=now()[:10]
                    if db.execute('SELECT reason FROM stops WHERE day=?',(day,)).fetchone():
                        raise Refused('shared daily stop')
                    n,last=db.execute('SELECT count(*),max(ts) FROM calls WHERE day=?',(day,)).fetchone()
                    if n>=self.cap or self.left<=0: raise Refused('shared quota exhausted')
                    delay=(last or 0)+self.spacing-time.time()
                    if delay<=0:
                        db.execute('INSERT INTO calls VALUES (?,?,?,?)',(time.time(),day,model,purpose))
                        self.left-=1
                        return n+1
                time.sleep(min(delay,4))

def exact(obj,fields):
    if type(obj)!=dict or set(obj)!=set(fields) or any(type(obj[k])!=str or obj[k] not in allowed for k,allowed in fields.items()):
        raise Refused('schema mismatch')
    return obj

def schema_for(fields):
    return {'type':'object','properties':{k:{'type':'string','enum':list(v)} for k,v in fields.items()},
            'required':list(fields),'additionalProperties':False}

def strict_json(value):
    def pairs(items):
        if len(dict(items))!=len(items): raise ValueError('duplicate keys')
        return dict(items)
    return json.loads(value,object_pairs_hook=pairs)

class Router:
    def __init__(self,run_cap=32,retries=0,timeout=45,output_limit=768):
        if retries not in (0,1) or not 1<=timeout<=90: raise Refused('invalid limits')
        if output_limit not in (768,4096):raise Refused('invalid output allowance')
        self.output_limit=output_limit
        self.models=discover()
        self.reasoning=json.loads((RESULTS/'catalog.json').read_text(encoding='utf8'))['reasoning']
        self.key=credential()
        self.budget=Budget(run_cap=run_cap)
        self.retries=retries
        self.timeout=timeout
        self.trace=RESULTS/'remote.jsonl'
        self.closed=False
        status,result=fetch('key',self.key,timeout=15)
        if status!=200: raise Refused('key status HTTP '+str(status))
        usage=result['data'].get('free_model_daily_requests') or {}
        clean={k:v for k,v in usage.items() if k in ('used','limit','remaining') and type(v)==int}
        save(RESULTS/'remote_budget.json',dict(utc=now(),provider=clean,local_daily_ceiling=DAILY,requested_run_limit=run_cap))
        if 'remaining' in clean:
            self.budget.left=min(self.budget.left,max(0,clean['remaining']-2))
            self.budget.resume_after_check(clean['remaining'])
    def call(self,model,purpose,system,user,*,fields=None,tools=None,binding=None):
        info=self.models.get(model)
        if self.closed or model not in ALLOW or not model.endswith(':free') or not info or not info['usable']:
            raise Refused('not currently eligible')
        if bool(fields)==bool(tools): raise Refused('one response contract required')
        if tools and not info['tools']: raise Refused('missing tool support')
        if not tools and model==TOOL_MODEL: raise Refused('tool-only route')
        body=dict(model=model,stream=False,provider=dict(allow_fallbacks=False,require_parameters=True,
                  max_price=dict(prompt=0,completion=0,request=0)),
                  messages=[dict(role='system',content=system),dict(role='user',content=user)])
        if 'max_tokens' in info['parameters']:
            body['max_tokens']=getattr(self,'output_limit',768)
            if body['max_tokens']>768 and 'reasoning' in info['parameters']:
                spec=getattr(self,'reasoning',{}).get(model) or {}
                if spec.get('mandatory') is False:
                    body['reasoning']={'enabled':False}
                elif 'low' in (spec.get('supported_efforts') or []):
                    body['reasoning']={'effort':'low'}
        if 'temperature' in info['parameters']: body['temperature']=0
        if tools:
            body['tools']=tools
            if 'tool_choice' in info['parameters']:body['tool_choice']='required'
        elif info['schema']:
            body['response_format']=dict(type='json_schema',json_schema=dict(name='choices',strict=True,schema=schema_for(fields)))
        elif 'response_format' in info['parameters']:
            body['response_format']=dict(type='json_object')
        if len(encode(body))>95000: raise Refused('input too large, no truncation')
        for attempt in range(self.retries+1):
            seq=self.budget.reserve(model,purpose)
            e=dict(utc=now(),requested=model,purpose=purpose,attempt=attempt+1,sequence=seq,
                   max_tokens=body.get('max_tokens'),reasoning_effort=body.get('reasoning',{}).get('effort'),
                   reasoning_enabled=body.get('reasoning',{}).get('enabled'),
                   request_sha256=digest([VERSION,body,binding,info]),model=None,response=None,
                   input_tokens=None,output_tokens=None,cost=None,ok=False,latency_ms=None,
                   mode='tools' if tools else body.get('response_format',{}).get('type','text'))
            start=time.perf_counter()
            try:
                status,raw=fetch('chat/completions',self.key,body,self.timeout)
                e['http']=status
                if status in (401,402,403,429):
                    self.closed=True
                    if status==429:
                        headers=raw.get('rate_headers',{})
                        e['rate_headers']=headers
                        until=time.time()+120
                        wait=headers.get('Retry-After','')
                        reset=headers.get('X-RateLimit-Reset','')
                        if wait.isdigit():until=max(until,time.time()+int(wait))
                        elif wait:
                            from email.utils import parsedate_to_datetime
                            try:until=max(until,parsedate_to_datetime(wait).timestamp())
                            except (ValueError,TypeError):until=max(until,time.time()+3600)
                        if reset.isdigit():
                            ts=int(reset)
                            until=max(until,ts/1000 if ts>1e11 else ts)
                        self.budget.stop('retry-after '+str(until))
                        e['blocked_until_utc']=datetime.fromtimestamp(until,timezone.utc).isoformat()
                if status!=200: raise Refused('HTTP '+str(status))
                usage=raw.get('usage') or {}
                e.update(model=raw.get('model'),provider=raw.get('provider'),generation=raw.get('id'),
                         input_tokens=usage.get('prompt_tokens'),output_tokens=usage.get('completion_tokens'),
                         cost=usage.get('cost'))
                if e['cost'] is not None and Decimal(str(e['cost']))!=0:
                    self.budget.stop('nonzero cost')
                    self.closed=True
                    raise Refused('billing anomaly')
                choice=raw['choices'][0]
                msg=choice['message']
                e.update(finish=choice.get('finish_reason'),response=msg.get('tool_calls') or msg.get('content'))
                if not e['model'] or e['finish'] not in ('stop','tool_calls'):raise Refused('incomplete completion')
                if tools:
                    calls=msg['tool_calls']
                    if len(calls)!=1 or calls[0]['type']!='function':raise Refused('single tool required')
                    fn=calls[0]['function']
                    allowed={t['function']['name'] for t in tools}
                    if fn['name'] not in allowed or strict_json(fn['arguments'])!={}:raise Refused('unsafe tool')
                    result=fn['name']
                else:
                    result=exact(strict_json(msg['content']),fields)
                e['ok']=True
                return result,e
            except Exception as exc:
                e['error']=str(exc) if isinstance(exc,Refused) else type(exc).__name__
                if attempt>=self.retries or e.get('http') not in (502,503,504):
                    raise Refused(e['error']) from None
            finally:
                e['latency_ms']=round((time.perf_counter()-start)*1000,1)
                append(self.trace,json.loads(encode(e).replace(self.key,'[redacted]')))
        raise Refused('retry limit')

if __name__=='__main__':
    for name,info in discover().items():
        print(name,info['usable'],info['schema'],info['tools'],info['inputs'])

