"""Record real HTTP audit responses and build the offline replay bundle.

Run only against an explicitly configured model service. Never infers expected
labels or substitutes explanations. This script does not change GPU bindings.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base-url', default='http://127.0.0.1:8766/')
    parser.add_argument('--inputs', type=Path, default=ROOT/'examples/replay/inputs.json')
    args = parser.parse_args()
    base = args.base_url.rstrip('/')+'/'
    opener = build_opener(ProxyHandler({}))

    def call(endpoint, body=None, async_job=False):
        headers = {'Content-Type':'application/json'}
        if async_job: headers['Prefer']='respond-async'
        request = Request(base+endpoint, data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None, headers=headers)
        with opener.open(request, timeout=30) as response:
            return json.load(response)

    info = call('api/info')
    config = call('api/env-card')['config']
    capture = {'schema_version':1, 'source':'recorded_model_outputs',
               'labels':{label['label']:label['name_zh'] for label in info['labels']},'cases':[]}
    for spec in json.loads(args.inputs.read_text()):
        job = call(spec['endpoint'],spec['request'],True)
        print(spec['id'], 'recording', job['job_id'], flush=True)
        deadline = time.monotonic()+900
        while time.monotonic()<deadline:
            try: result = call('api/jobs/'+job['job_id'])
            except (URLError,TimeoutError): time.sleep(2); continue
            if result['status']=='completed': break
            time.sleep(1)
        else: raise RuntimeError('Recording timed out; no preset bundle was replaced')
        if result['status_code'] != 200: raise RuntimeError(result)
        body = result['result']
        audits = [v for v in [body.get('input_audit'),body.get('output_audit')] if v] if body.get('stage')=='chat' else [body]
        if not audits or any(not audit.get('explanation') for audit in audits):
            raise RuntimeError('Real explanation missing: '+spec['id'])
        request_text = json.dumps(spec['request'],ensure_ascii=False,sort_keys=True)
        record = {**spec,'job_id':job['job_id'],'recorded_at':datetime.now(timezone.utc).isoformat(),
                  'request_sha256':hashlib.sha256(request_text.encode()).hexdigest(),
                  'configuration':config,'runtime':call('api/model/status')['models'],
                  'response':body}
        capture['cases'].append(record)
        print(spec['id'], [(a['label'],a['verdict'],a['explanation_complete']) for a in audits],flush=True)
    encoded = json.dumps(capture,ensure_ascii=False,indent=2,allow_nan=False)
    (ROOT/'examples/replay/recordings.json').write_text(encoded+'\n')
    (ROOT/'src/guardrail_toolkit/static/presets.js').write_text(
        '/* Real model responses recorded by scripts/record_replays.py. Offline data only. */\nwindow.GuardrailPresets = '+encoded+';\n')
    print('Saved real responses and offline bundle',flush=True)


if __name__=='__main__': main()
