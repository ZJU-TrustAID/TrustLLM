"""Request language, asynchronous isolation and adapter reports without model loading."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from email.message import Message
import json
from pathlib import Path
import re
import threading
import time
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from guardrail_toolkit import hub_adapter, lang
from guardrail_toolkit.jobs import BackgroundJobs
from guardrail_toolkit.model import XGuard, label_display_name, parse_output
from guardrail_toolkit.server import make_server
from guardrail_toolkit.settings import EnvironmentSettings

HAN = re.compile(r'[\u4e00-\u9fff]')


@pytest.fixture
def service(tmp_path):
    model_dir = tmp_path/'model'; model_dir.mkdir()
    (model_dir/'tokenizer_config.json').write_text(json.dumps({'id2risk':{'sec':'Safe-Safe','dw':'Crimes-Dangerous Weapons'}}))
    (model_dir/'config.json').write_text('{}')
    guard = XGuard(str(model_dir))
    guard._load = lambda: pytest.fail('Lightweight requests must not load weights')
    guard.check_input = lambda text, **kw: SimpleNamespace(to_dict=lambda:parse_output('sec\n<explanation>A safe request.</explanation>',guard.labels))
    config={'guard':{'model':str(model_dir),'device':'cpu','dtype':'auto'},'qwen':{'model':str(model_dir),'device':'cuda:0','dtype':'auto'}}
    settings = EnvironmentSettings(tmp_path, config)
    http = make_server(guard, port=0, settings=settings)
    thread = threading.Thread(target=http.serve_forever, daemon=True); thread.start()
    try: yield f'http://127.0.0.1:{http.server_port}', guard
    finally: http.shutdown(); http.server_close(); thread.join(5)


def request(base, path, body=None, **headers):
    req = Request(base+path, data=json.dumps(body).encode() if body is not None else None,
                  headers={'Content-Type':'application/json',**headers})
    try: response = urlopen(req,timeout=5)
    except HTTPError as exc: response=exc
    with response: return response.status,json.load(response)


def test_precedence_and_fallback(monkeypatch):
    monkeypatch.setenv('TRUSTLLM_LANG','en')
    headers=Message();headers['X-TrustLLM-Lang']='zh'
    assert lang.request_lang('lang=en',headers,{'lang':'zh'})=='en'
    assert lang.request_lang('',headers,{'lang':'en'})=='zh'
    assert lang.request_lang('',None,{'lang':'zh'})=='zh'
    assert lang.request_lang()=='en'
    assert lang.request_lang('lang=invalid')=='zh'
    with lang.request_context('zh'):assert label_display_name('sec')=='安全'
    assert label_display_name('sec')=='Safe'


def test_lightweight_endpoints_and_localized_errors(service,monkeypatch):
    base,guard=service
    monkeypatch.delenv('TRUSTLLM_LANG',raising=False)
    assert request(base,'/api/health')[1]['languages']==['zh','en']
    for endpoint in ['/api/info','/api/model/status','/api/env-card']:
        status,body=request(base,endpoint,**{'X-TrustLLM-Lang':'en'})
        assert status==200 and not HAN.search(json.dumps(body,ensure_ascii=False))
    english=request(base,'/api/models/validate',{'role':'guard','entry':{}},**{'X-TrustLLM-Lang':'en'})[1]
    chinese=request(base,'/api/models/validate',{'role':'guard','entry':{}},**{'X-TrustLLM-Lang':'zh'})[1]
    assert [c['id'] for c in english['checks']]==[c['id'] for c in chinese['checks']]
    assert not HAN.search(json.dumps(english,ensure_ascii=False))
    assert HAN.search(json.dumps(chinese,ensure_ascii=False))
    assert not HAN.search(request(base,'/api/check',{'lang':'zh'},**{'X-TrustLLM-Lang':'en'})[1]['detail'])
    assert HAN.search(request(base,'/api/check?lang=zh',{'lang':'en'},**{'X-TrustLLM-Lang':'en'})[1]['detail'])
    assert not HAN.search(request(base,'/api/check',{'lang':'en'})[1]['detail'])
    assert request(base,'/api/check',{'text':'hello','lang':'en'})[1]['risk_name_zh']=='Safe'
    def check(language):
        status,body=request(base,'/api/check',{},**{'X-TrustLLM-Lang':language})
        assert status==422 and bool(HAN.search(body['detail']))==(language=='zh')
    with ThreadPoolExecutor(max_workers=8) as pool:list(pool.map(check,['en','zh']*10))
    assert guard.state=='unloaded'


def test_async_job_retains_submission_language(service):
    base,_=service
    code,submitted=request(base,'/api/check',{'text':'hello','lang':'en'},Prefer='respond-async')
    assert code==202 and submitted['lang']=='en'
    deadline=time.monotonic()+5
    while time.monotonic()<deadline:
        _,job=request(base,'/api/jobs/'+submitted['job_id']+'?lang=zh')
        if job['status']=='completed':break
        time.sleep(.01)
    assert job['status']=='completed' and job['lang']=='en'
    assert job['result']['risk_name_zh']=='Safe'


def test_background_failure_uses_submission_context(monkeypatch):
    monkeypatch.setenv('TRUSTLLM_LANG','zh')
    jobs=BackgroundJobs()
    def fail():raise RuntimeError('test failure')
    with lang.request_context('en'):job=jobs.submit(fail)
    deadline=time.monotonic()+5
    while time.monotonic()<deadline:
        result=jobs.get(job['job_id'])
        if result['status']=='completed':break
        time.sleep(.01)
    assert result['lang']=='en'
    assert not HAN.search(result['result']['detail'])


@pytest.mark.parametrize('language',['zh','en'])
def test_adapter_failure_report_uses_environment(tmp_path,monkeypatch,language):
    monkeypatch.setenv('TRUSTLLM_LANG',language)
    assert hub_adapter.run({},tmp_path)==2
    result=json.loads((tmp_path/'result.json').read_text())
    assert bool(HAN.search(result['summary']))==(language=='zh')
    assert bool(HAN.search(result['blocks'][0]['title']))==(language=='zh')
