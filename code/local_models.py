"""Short-lived, authenticated llama.cpp servers. All inference stays on loopback."""
import contextlib
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import time
from council import MODELS,sha
from evidence import compact


def request(port,key,body=None):
    con=http.client.HTTPConnection('127.0.0.1',port,timeout=120 if body else 1)
    try:
        con.request('POST' if body else 'GET','/v1/chat/completions' if body else '/health',
                    compact(body).encode() if body else None,
                    {'Content-Type':'application/json','Authorization':'Bearer '+key})
        response=con.getresponse()
        data=response.read()
        if response.status!=200:
            raise OSError('Model HTTP status '+str(response.status))
        return json.loads(data)
    finally:
        con.close()


@contextlib.contextmanager
def local_server(folder,role,device=None,model_spec=None):
    folder=Path(folder).resolve()
    exe=folder/'bin'/('llama-server.exe' if os.name=='nt' else 'llama-server')
    model,filename,expected=model_spec or MODELS[role]
    weight=folder/filename
    with weight.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=expected:
            raise ValueError('Incorrect weight file for '+model)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    command=[exe,'-m',weight,'--host','127.0.0.1','--port',str(port),'--offline','--no-ui',
             '--no-slots','-np','4','-c','12288' if model_spec else '8192','--alias',role]
    if device:
        command+=['--device',device,'-ngl','99' if device!='none' else '0']
    key=secrets.token_urlsafe(32)
    log=Path(__file__).resolve().parents[1]/'results'/(role+'.log')
    with log.open('wb') as stream:
        process=subprocess.Popen(command,stdout=stream,stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),env=dict({k:v for k,v in os.environ.items() if not any(w in k.upper() for w in ('KEY','TOKEN','SECRET','PASSWORD'))},LLAMA_API_KEY=key))
        try:
            until=time.monotonic()+120
            while process.poll() is None and time.monotonic()<until:
                try:
                    if request(port,key).get('status')=='ok':
                        break
                except OSError:
                    pass
                time.sleep(.2)
            else:
                raise RuntimeError(f'Cannot start {role}. Inspect {log.name}.')
            def infer(selected,body):
                if selected!=role:
                    raise ValueError('Role mismatch')
                result=request(port,key,dict(body,model=role))
                usage=result['usage']
                answer=result['choices'][0]
                if answer['finish_reason']!='stop' or usage['total_tokens']!=usage['prompt_tokens']+usage['completion_tokens']:
                    raise ValueError('Incomplete model response')
                return dict(model=model,engine=result.get('system_fingerprint','llama.cpp'),
                            prompt_sha256=sha(body),response=answer['message']['content'],
                            input_tokens=usage['prompt_tokens'],output_tokens=usage['completion_tokens'])
            yield infer
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=20)


@contextlib.contextmanager
def servers(folder,device=None):
    with contextlib.ExitStack() as stack:
        services={role:stack.enter_context(local_server(folder,role,device)) for role in MODELS}
        yield lambda role,body:services[role](role,body)
