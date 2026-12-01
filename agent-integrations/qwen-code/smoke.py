"""Run the installed Qwen CLI against a local synthetic model and verify emitted events."""
import http.server
import json
import os
import pathlib
import sqlite3
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request

root = pathlib.Path(__file__).resolve().parents[2]
class Model(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream')
        self.end_headers()
        for delta, reason in [({'role':'assistant','content':'Synthetic answer'},None), ({},'stop')]:
            item={'id':'chatcmpl-fixture','object':'chat.completion.chunk','created':int(time.time()),
                  'model':'fixture','choices':[{'index':0,'delta':delta,'finish_reason':reason}]}
            self.wfile.write(('data: '+json.dumps(item)+'\n\n').encode())
        self.wfile.write(b'data: [DONE]\n\n')

with tempfile.TemporaryDirectory(prefix='amc-qwen-') as tmp:
    folder=pathlib.Path(tmp)
    qhome=folder/'qwen'
    qhome.mkdir()
    (qhome/'settings.json').write_text(json.dumps({'telemetry':{'enabled':False}}))
    subprocess.run(['python3',str(root/'agent-integrations/qwen-code/install.py'),'install',
                    '--settings',str(qhome/'settings.json'),'--capture-content'],check=True)
    project=folder/('amc-qwen-runtime-' + folder.name.removeprefix('amc-qwen-'))
    project.mkdir()
    with http.server.ThreadingHTTPServer(('127.0.0.1',0),Model) as receiver:
        threading.Thread(target=receiver.serve_forever,daemon=True).start()
        env=dict(os.environ,HOME=str(folder),QWEN_HOME=str(qhome),QWEN_RUNTIME_DIR=str(folder/'runtime'),
                 AMC_ENDPOINT='http://127.0.0.1:9/api/agents/events',
                 AMC_SPOOL=str(folder/'spool'),QWEN_CODE_SYSTEM_SETTINGS_PATH=str(folder/'no-system-settings.json'))
        for name in ('OPENAI_API_KEY','OPENAI_BASE_URL','QWEN_CODE_MCP_APPROVALS_PATH','QWEN_CODE_TRUSTED_FOLDERS_PATH'):
            env.pop(name,None)
        result=subprocess.run(['qwen','-p','Synthetic AMC hook test','--auth-type','openai','--openai-api-key',
                               'fixture-only','--openai-base-url',f'http://127.0.0.1:{receiver.server_port}/v1',
                               '-m','fixture','--max-wall-time','15s','--max-tool-calls','0'],
                              env=env,cwd=project,capture_output=True,text=True,timeout=35)
        print('Qwen exit:',result.returncode,'stdout:',result.stdout,'stderr:',result.stderr[-500:])
        with sqlite3.connect(folder/'spool/queue.sqlite3') as db:
            events=[json.loads(row[0]) for row in db.execute('SELECT body FROM pending ORDER BY id')]
        print([(x['eventType'], sorted(x['payload'])) for x in events])
        if 'AMC_BASE' in env:
            env['AMC_ENDPOINT']=env['AMC_BASE']+'/api/agents/events'
        assert result.returncode == 0
        kinds = [x['eventType'] for x in events]
        assert kinds[:3] == ['SESSION_START', 'TASK_START', 'TASK_STOPPED']
        assert kinds[3:] in ([], ['SESSION_END'])
        assert events[1]['payload']['prompt'] == 'Synthetic AMC hook test'
        assert events[2]['payload']['summary'] == 'Synthetic answer'

        if 'AMC_BASE' in env:
            run_url = env['AMC_BASE'] + '/api/agents/runs/' + events[1]['runId']
            deadline = time.monotonic() + 10
            while True:
                subprocess.run([str(root/'agent-integrations/agent-reporter.py'),'flush'],env=env,check=True)
                try:
                    with urllib.request.urlopen(run_url, timeout=3) as response:
                        run = json.load(response)
                    if run['status'] == 'STOPPED' or time.monotonic() >= deadline:
                        break
                except urllib.error.HTTPError as exc:
                    if exc.code != 404 or time.monotonic() >= deadline:
                        raise
                time.sleep(0.2)
            assert run['status'] == 'STOPPED' and run['summary'] == 'Synthetic answer'
            assert run['connectivity'] in {'UNKNOWN', 'CLOSED'}
            page = urllib.request.urlopen(env['AMC_BASE'] + '/ui/agents').read()
            assert b'id="agent-runs"' in page
        print('PASS: native Qwen hooks delivered an honest STOPPED outcome; project:', project.name)
