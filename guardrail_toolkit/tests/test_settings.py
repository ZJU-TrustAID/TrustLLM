from copy import deepcopy
import json
from pathlib import Path

import pytest

from guardrail_toolkit.settings import EnvironmentSettings, load_card_overrides, resolve_devices, snapshot, validate_entry
from guardrail_toolkit.launcher import build_commands, qwen_env
from test_server import running_server, send, urlopen


@pytest.fixture
def config(tmp_path):
    for name in ('guard', 'target'):
        model = tmp_path / name
        model.mkdir()
        (model / 'config.json').write_text('{"model_type":"test"}')
        (model / 'tokenizer.json').write_text('{"model":{"vocab":{"a":0}}}')
        (model / 'model.safetensors').write_bytes(b'weights')
        (model / 'tokenizer_config.json').write_text(json.dumps({'id2risk': {'sec': 'Safe'}}))
    return {'guard': {'model': str(tmp_path/'guard'), 'device':'cuda:4','dtype':'bfloat16','command':['python'],'idle_unload_minutes':30},
            'qwen': {'model':str(tmp_path/'target'),'device':'cuda:5','dtype':'bfloat16','command':['vllm'],
                     'port':8767,'gpu_memory_utilization':0.45,'idle_unload_minutes':15},
            'web': {'host':'127.0.0.1','port':8782}, 'startup_timeout':3600,'seed':0}


def test_settings_endpoints_save_both_bindings_without_loading_or_changing_active_models(tmp_path, config):
    settings=EnvironmentSettings(tmp_path,config)
    with running_server(settings=settings) as (guard, base):
        for endpoint in ['/api/env-card','/api/models/local']:
            with urlopen(base+endpoint) as response:
                assert json.load(response)
        assert not guard.calls
        state=snapshot(config)
        state['models']['guard']['extra'].update(device='cuda:5',idle_unload_minutes=12)
        state['models']['target']['extra'].update(device='cuda:4',idle_unload_minutes=7)
        state['env'].update(dtype='float16',seed=42)
        status,body=send(base,state,endpoint='/api/config')
        assert status==200 and body['pending'] and not body['restart_required']
        assert body['active']['models']['guard']['extra']['device']=='cuda:4'
        saved=json.loads((tmp_path/'config.local.json').read_text())
        assert saved['guard']['device']=='cuda:5' and saved['qwen']['device']=='cuda:4'
        assert saved['guard']['idle_unload_minutes']==12 and saved['qwen']['idle_unload_minutes']==7
        assert saved['seed']==42
        assert saved['guard']['command']==['python']
        assert not guard.calls
        assert send(base,state,endpoint='/api/config',Origin='https://example.org')[0]==403
        code,report=send(base,{'role':'guard','entry':state['models']['guard']},endpoint='/api/models/validate')
        assert code==200 and report['ok']


def test_hub_restart_uses_saved_devices_but_keeps_launch_ports_and_commands(tmp_path, config):
    settings=EnvironmentSettings(tmp_path,config)
    state=snapshot(config)
    state['models']['guard']['extra']['device']='cuda:5'
    state['models']['target']['extra']['device']='cuda:4'
    settings.save(state)
    hub=deepcopy(config)
    hub['guard']['device']=hub['qwen']['device']='cuda:0'
    hub['web']['port']=9876
    hub['guard']['command']=['/custom/python']
    merged=load_card_overrides(hub,tmp_path)
    assert merged['guard']['device']=='cuda:5' and merged['qwen']['device']=='cuda:4'
    assert merged['web']['port']==9876 and merged['guard']['command']==['/custom/python']
    qwen,guard=build_commands(merged,tmp_path)
    assert guard[guard.index('--device')+1]=='cuda:5'
    assert qwen_env(merged,{})['CUDA_VISIBLE_DEVICES']=='4'
    assert not EnvironmentSettings(tmp_path,merged).describe()['restart_required']


@pytest.mark.parametrize('field,value',[('device','cuda:4,5'),('device','cpu'),('idle_unload_minutes',-1),('idle_unload_minutes',float('nan'))])
def test_invalid_target_settings_leave_existing_file_intact(tmp_path,config,field,value):
    settings=EnvironmentSettings(tmp_path,config); state=snapshot(config); settings.save(state)
    original=(tmp_path/'config.local.json').read_bytes()
    state['models']['target']['extra'][field]=value
    with pytest.raises(ValueError): settings.save(state)
    assert (tmp_path/'config.local.json').read_bytes()==original


def test_guard_validation_requires_native_labels_and_rejects_api(tmp_path,config):
    entry=snapshot(config)['models']['guard']
    (Path(entry['path'])/'tokenizer_config.json').write_text('{}')
    assert not validate_entry(entry,'guard')['ok']
    assert validate_entry(entry,'target')['ok']
    assert not validate_entry({'source':'api'},'guard')['ok']
    assert not validate_entry({'source':'hf','repo':'invalid'},'target')['ok']
    assert validate_entry({'source':'hf','repo':'Qwen/Qwen3.5-9B'},'target')['ok']


def test_auto_resolution_is_lightweight_and_prefers_distinct_cards(monkeypatch):
    monkeypatch.setattr('guardrail_toolkit.settings.gpu_devices',lambda:[{'index':4,'memory_free_mb':40000},{'index':5,'memory_free_mb':30000}])
    config={'guard':{'device':'auto'},'qwen':{'device':'auto'}}
    assert resolve_devices(config)=={'guard':{'device':'cuda:4'},'qwen':{'device':'cuda:5'}}
    assert config['guard']['device']=='auto'
    config['qwen']['device']='cuda:4'
    assert resolve_devices(config)['guard']['device']=='cuda:5'


def test_template_is_copied_without_style_changes():
    root=Path(__file__).resolve().parents[2]
    assert (root/'guardrail_toolkit/src/guardrail_toolkit/static/env-card.js').read_bytes()==(root/'hallucination/web_demo/static/env-card.js').read_bytes()


def test_hub_yaml_adapter_honors_each_role_device(tmp_path, config, monkeypatch):
    from guardrail_toolkit import hub_adapter
    seen = {}
    class Guard:
        def __init__(self, model, *, device, dtype):
            seen['guard'] = device
        def check_input(self, *args, **kwargs):
            from test_server import FakeResult
            return FakeResult()
        check_output = check_input
    class Process:
        def __init__(self, model, *, device, **kwargs):
            seen['target'] = device
            self.port = kwargs['port']
        def __enter__(self): return self
        def __exit__(self, *args): pass
    class Generator:
        def __init__(self, **kwargs): pass
        def generate(self, *args, **kwargs):
            return {'response':'answer', 'truncated':False}
    monkeypatch.setattr('guardrail_toolkit.model.XGuard',Guard)
    monkeypatch.setattr('guardrail_toolkit.generation.LocalQwen',Generator)
    monkeypatch.setattr(hub_adapter,'VllmProcess',Process)
    state=snapshot(config)
    assert hub_adapter.run({'models':state['models'],'common':{'device':'cuda:0'},
                            'chapter_params':{'text':'hello','mode':'full'}},tmp_path)==0
    assert seen=={'guard':'cuda:4','target':'cuda:5'}
