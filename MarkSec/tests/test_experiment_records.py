import json
import sys
import yaml
import pytest
from fastapi.testclient import TestClient
from src.api.app import create_app
from src.api.experiment_records import RecordStore, config_hash


def configuration():
    return {'version':1,'chapter':7,'toolkit':'marksec','common':{'device':'cpu','dtype':'float32','seed':17},
            'models':{'default':{'source':'hf','repo':'test/model'}},
            'chapter_params':{'prompt':'Explain retrieval','watermark':'KGW','attack':'SIRA','self_information_threshold':27}}


def test_preview_worker_record_export_share_snapshot(monkeypatch,tmp_path):
    monkeypatch.setenv('MARKSEC_WORKSPACE', str(tmp_path))
    app=create_app()
    app.state.engine.command=[sys.executable,'-u','-c',
        "import sys,json; p=json.loads(sys.stdin.readline()); print(json.dumps({'type':'result','result':{'variants':[], 'received':p}}))"]
    client=TestClient(app)
    payload={'config':configuration()}
    preview=client.post('/v1/experiments/preview',json=payload)
    assert preview.status_code==200,preview.text
    expected=preview.json()
    response=client.post('/v1/experiments/stream',json=payload)
    assert response.status_code==200,response.text
    events=[json.loads(line) for line in response.text.splitlines()]
    rid=events[0]['record_id']
    record=client.get('/v1/records/'+rid).json()
    assert record['state']=='succeeded'
    assert record['config']==expected['config']==yaml.safe_load(expected['yaml'])
    assert record['config_hash']==expected['config_hash']==events[0]['config_hash']
    assert record['result']['experiment_config']==record['config']
    received=record['result']['received']
    assert received['settings']['model_id']=='test/model'
    assert received['settings']['seed']==17
    assert received['params']['attack']=='SIRA'
    assert received['params']['self_information_threshold']==27
    assert yaml.safe_load(client.get(f'/v1/records/{rid}/export/yaml').text)==record['config']
    restarted=TestClient(create_app())
    assert restarted.get('/v1/records/'+rid).json()==record
    assert restarted.get('/v1/records').json()[0]['id']==rid
    assert app.state.engine.active_runs==0


def test_record_snapshot_and_path_safety(tmp_path):
    store=RecordStore(tmp_path); config=configuration();record=store.begin(config)
    config['chapter_params']['attack']='LLMP'
    store.finish(record,'stopped',partial='partial text')
    saved=store.get(record['id'])
    assert saved['config']['chapter_params']['attack']=='SIRA'
    assert saved['partial_text']=='partial text'
    assert saved['config_hash']==config_hash(saved['config'])
    for name in ['../escape','/tmp/escape','x/y']:
        with pytest.raises(ValueError):store.get(name)
    foreign=tmp_path/'sessions'/'foreign';foreign.mkdir();(foreign/'config.yaml').write_text('toolkit: other')
    with pytest.raises(FileNotFoundError):store.get('foreign')


def test_invalid_combinations_and_conflicting_seed(monkeypatch,tmp_path):
    monkeypatch.setenv('MARKSEC_WORKSPACE',str(tmp_path));client=TestClient(create_app())
    config=configuration();config['chapter_params']['seed']=99
    assert client.post('/v1/experiments/preview',json={'config':config}).status_code==422
    config=configuration();config['chapter_params'].update(watermark='UW',attack='SA')
    assert client.post('/v1/experiments/preview',json={'config':config}).status_code==422


def test_worker_failure_saves_partial(monkeypatch,tmp_path):
    monkeypatch.setenv('MARKSEC_WORKSPACE',str(tmp_path));app=create_app()
    app.state.engine.command=[sys.executable,'-u','-c',"import sys,json; sys.stdin.readline(); print(json.dumps({'type':'delta','text':'partial'})); print('bad json')"]
    client=TestClient(app);response=client.post('/v1/experiments/stream',json={'config':configuration()})
    events=[json.loads(line) for line in response.text.splitlines()]
    record=client.get('/v1/records/'+events[0]['record_id']).json()
    assert record['state']=='failed' and record['partial_text']=='partial'
    assert app.state.engine.active_runs==0
