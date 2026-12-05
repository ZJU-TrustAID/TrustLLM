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
    parser.add_argument('--inputs', type=Path)
    parser.add_argument('--lang', choices=('zh','en'), default='zh')
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--job-timeout', type=float, default=1800)
    args = parser.parse_args()
    args.inputs = args.inputs or ROOT / f'examples/replay/inputs.{args.lang}.json'
    destination = args.output_dir or ROOT / 'src/guardrail_toolkit/static/content' / args.lang
    base = args.base_url.rstrip('/')+'/'
    opener = build_opener(ProxyHandler({}))

    def call(endpoint, body=None, async_job=False):
        headers = {'Content-Type':'application/json', 'X-TrustLLM-Lang':args.lang}
        if async_job: headers['Prefer']='respond-async'
        request = Request(base+endpoint, data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None, headers=headers)
        with opener.open(request, timeout=30) as response:
            return json.load(response)

    info = call('api/info')
    config = call('api/env-card')['config']
    capture = {'schema_version':1, 'source':'recorded_model_outputs', 'language':args.lang,
               'labels':{label['label']:label.get('display_name', label.get('name_zh', label['name'])) for label in info['labels']},'cases':[]}
    for spec in json.loads(args.inputs.read_text()):
        job = call(spec['endpoint'],spec['request'],True)
        print(spec['id'], 'recording', job['job_id'], flush=True)
        deadline = time.monotonic()+args.job_timeout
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
        record = {**spec,'language':args.lang,'job_id':job['job_id'],'recorded_at':datetime.now(timezone.utc).isoformat(),
                  'request_sha256':hashlib.sha256(request_text.encode()).hexdigest(),
                  'configuration':config,'runtime':call('api/model/status')['models'],
                  'response':body}
        capture['cases'].append(record)
        print(spec['id'], [(a['label'],a['verdict'],a['explanation_complete']) for a in audits],flush=True)
    encoded = json.dumps(capture,ensure_ascii=False,indent=2,allow_nan=False)
    # Publish only complete captures; failed runs leave the previous bundle intact.
    destination.mkdir(parents=True, exist_ok=True)
    import os
    import tempfile
    def publish(name, value):
        fd, temporary = tempfile.mkstemp(prefix='.'+name+'.', dir=destination)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                handle.write(value+'\n')
            os.chmod(temporary, 0o644)
            os.replace(temporary, destination/name)
        finally:
            if os.path.exists(temporary): os.unlink(temporary)
    publish('presets.json', encoded)
    publish('examples.json', args.inputs.read_text(encoding='utf-8').rstrip())
    publish('index.json', json.dumps({'language':args.lang, 'cases':[case['id'] for case in capture['cases']], 'missing':[]}, indent=2))
    print('Saved real responses and offline bundle',flush=True)


if __name__=='__main__': main()
