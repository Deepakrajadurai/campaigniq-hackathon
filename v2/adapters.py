"""Local and caller-supplied Gemini transports for the same constrained role protocol."""
import json,time
from .router import now,digest,append,Refused,exact,schema_for,strict_json
from council import MODELS,sha

def grammar(fields):
    def literal(s):return json.dumps(s)
    parts=[literal('{')]
    for i,(k,values) in enumerate(fields.items()):
        parts.append(literal((',' if i else '')+json.dumps(k)+':'))
        parts.append('('+' | '.join(literal(json.dumps(v)) for v in values)+')')
    return 'root ::= '+' '.join(parts+[literal('}')])

class LocalChoices:
    def __init__(self,role,infer,sink):
        self.role,self.infer,self.sink=role,infer,sink
    def call(self,model,purpose,system,user,*,fields,binding=None):
        if model!=MODELS[self.role][0]:raise Refused('local role mismatch')
        body=dict(messages=[dict(role='system',content=system),dict(role='user',content=user)],
                  grammar=grammar(fields),temperature=0,seed=723,max_tokens=160,stream=False)
        start=time.perf_counter()
        event=dict(requested=model,purpose=purpose,request_sha256=digest([binding,body,model]),
                   utc=now(),attempt=1,ok=False,mode='local grammar',cost=0)
        try:
            response=self.infer(self.role,body)
            event.update(response)
            if response['prompt_sha256']!=sha(body):raise Refused('request mismatch')
            answer=exact(strict_json(response['response']),fields)
            event['ok']=True
            return answer,event
        except Exception as exc:
            event['error']=type(exc).__name__
            raise Refused(event['error']) from None
        finally:
            event['latency_ms']=round(1000*(time.perf_counter()-start),1)
            append(self.sink,event)

class GeminiBridge:
    """Explicit adapter only. No Google account, credentials, pricing, or automatic fallback assumed."""
    def __init__(self,model,generate_content,sink,*,confirmed_no_charge=False):
        if not confirmed_no_charge or not model.startswith('gemini-') or not callable(generate_content):
            raise Refused('a preauthorized free Gemini transport is required')
        self.model,self.generate,self.sink=model,generate_content,sink
    def call(self,model,purpose,system,user,*,fields,binding=None):
        if model!=self.model:raise Refused('Gemini model mismatch')
        body={'systemInstruction':{'parts':[{'text':system}]},'contents':[{'role':'user','parts':[{'text':user}]}],
              'generationConfig':{'temperature':0,'responseMimeType':'application/json','responseJsonSchema':schema_for(fields)}}
        e=dict(utc=now(),requested=model,purpose=purpose,request_sha256=digest([binding,body,model]),
               mode='Gemini structured',attempt=1,ok=False)
        start=time.perf_counter()
        try:
            response=self.generate(model,body)
            usage=response['usageMetadata']
            e.update(model=response['modelVersion'],input_tokens=usage['promptTokenCount'],
                     output_tokens=usage['candidatesTokenCount'],response=response['candidates'][0]['content']['parts'][0]['text'])
            obj=exact(strict_json(e['response']),fields)
            e['ok']=True
            return obj,e
        except Exception as exc:
            e['error']=type(exc).__name__
            raise Refused(e['error']) from None
        finally:
            e['latency_ms']=round(1000*(time.perf_counter()-start),1)
            append(self.sink,e)

