"""Pending configurations switch at request boundaries without restarting HTTP."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import json

import pytest

from guardrail_toolkit.lifecycle import ModelLifecycle
from guardrail_toolkit.settings import EnvironmentSettings, snapshot
from test_settings import config
from test_lifecycle import Model, Clock, Timer
from test_server import running_server, FakeGuard, send, urlopen


@pytest.fixture
def runtime(tmp_path, config):
    clock=Clock();guard=Model();qwen=Model()
    lifecycle=ModelLifecycle(guard,qwen,timer_factory=Timer,clock=clock,wall_clock=clock)
    settings=EnvironmentSettings(tmp_path,config)
    made=[]
    def factory(section, config):
        model=Model();model.config=deepcopy(config[section]);made.append((section,model));return model
    yield settings,lifecycle,guard,qwen,clock,made,factory
    lifecycle.close()


def test_only_changed_model_is_released_and_replaced(runtime,config):
    settings,lifecycle,guard,qwen,_,made,factory=runtime
    with lifecycle.request():
        lifecycle.guard.check_input('hello');lifecycle.generator.generate('hello')
    state=snapshot(config);state['models']['target']['extra']['device']='cuda:4'
    settings.save(state,on_idle_change=lifecycle.update_idle_minutes)
    assert guard.loaded and qwen.loaded and not made
    assert settings.describe()['pending']
    with lifecycle.request():
        settings.apply_pending(lifecycle,factory)
        assert guard.loaded and not qwen.loaded
        assert qwen.reasons==['config-change'] and not guard.reasons
        assert lifecycle.generator.model is made[-1][1]
        assert not lifecycle.generator.model.loaded
        lifecycle.generator.generate('hello')
    assert made[0][1].config['device']=='cuda:4'
    assert not settings.describe()['pending']
    assert lifecycle.status()['models']['qwen']['unload_at'] is not None
    lifecycle.unload()
    assert not guard.loaded and not made[0][1].loaded


def test_policy_and_seed_edits_do_not_reload_and_policy_updates_idle_deadline(runtime,config):
    settings,lifecycle,guard,qwen,clock,made,factory=runtime
    with lifecycle.request(): lifecycle.guard.check_input('hello')
    clock.now+=100
    state=snapshot(config);state['env']['seed']=17
    state['models']['guard']['extra']['idle_unload_minutes']=2
    settings.save(state,on_idle_change=lifecycle.update_idle_minutes)
    assert lifecycle.status()['models']['guard']['unload_at']==1120
    assert guard.loaded and not made and not guard.reasons
    with lifecycle.request():
        applied=settings.apply_pending(lifecycle,factory)
        assert applied['seed']==17
        lifecycle.guard.check_input('hello')
    assert not made
    clock.now+=120;lifecycle._timers['guard'].fire()
    assert guard.reasons==['idle'] and not guard.loaded


def test_save_during_audit_does_not_change_running_models(runtime,config):
    settings,lifecycle,guard,qwen,_,made,factory=runtime
    with lifecycle.request():
        before=settings.apply_pending(lifecycle,factory)
        lifecycle.guard.check_input('hello')
        state=snapshot(config);state['env']['seed']=13
        state['models']['guard']['extra']['device']='cuda:5'
        settings.save(state,on_idle_change=lifecycle.update_idle_minutes)
        assert before['seed']==0 and settings.active['seed']==0
        assert not made and guard.loaded
        lifecycle.generator.generate('hello')
    with lifecycle.request():
        after=settings.apply_pending(lifecycle,factory)
        assert after['seed']==13
        assert lifecycle.guard.model is not guard and lifecycle.generator.model is qwen
    assert [name for name,_ in made]==['guard']


def test_newer_save_during_reconfiguration_is_kept_pending(runtime,config):
    settings,lifecycle,_,_,_,_,factory=runtime
    state=snapshot(config);state['models']['guard']['extra']['device']='cuda:5'
    settings.save(state)
    entered,release=Event(),Event()
    def slow_factory(*args):
        entered.set();assert release.wait(5);return factory(*args)
    def apply():
        with lifecycle.request():return settings.apply_pending(lifecycle,slow_factory)
    with ThreadPoolExecutor(max_workers=1) as pool:
        work=pool.submit(apply)
        try:
            assert entered.wait(2)
            state['env']['seed']=99
            settings.save(state,on_idle_change=lifecycle.update_idle_minutes)
        finally:release.set()
        assert work.result(timeout=2)['seed']==0
    assert settings.describe()['pending']
    with lifecycle.request():assert settings.apply_pending(lifecycle,factory)['seed']==99
    assert not settings.describe()['pending']


def test_failed_preparation_keeps_previous_models_and_can_be_corrected(runtime,config):
    settings,lifecycle,guard,qwen,_,_,factory=runtime
    with lifecycle.request():lifecycle.guard.check_input('hello')
    state=snapshot(config);state['models']['guard']['extra']['device']='cuda:5';settings.save(state)
    def failing(*args):raise ValueError('模型不兼容')
    with pytest.raises(ValueError):
        with lifecycle.request():settings.apply_pending(lifecycle,failing)
    assert guard.loaded and not guard.reasons and settings.describe()['pending']
    settings.save(snapshot(config))
    with lifecycle.request():settings.apply_pending(lifecycle,factory)
    assert lifecycle.guard.model is guard and not settings.describe()['pending']


def test_http_server_applies_edit_on_next_audit_and_reports_new_model(tmp_path,config):
    settings=EnvironmentSettings(tmp_path,config);made=[]
    def factory(section, updated):
        assert section=='guard'
        guard=FakeGuard()
        guard.metadata=lambda:{'state':guard.state,'labels':[], 'device':updated[section]['device']}
        made.append(guard);return guard
    with running_server(settings=settings,model_factory=factory) as (old,base):
        assert send(base,{'text':'before'})[0]==200
        state=snapshot(config);state['models']['guard']['extra']['device']='cuda:5'
        code,saved=send(base,state,endpoint='/api/config')
        assert code==200 and saved['pending'] and not saved['restart_required'] and not made
        assert send(base,{'text':'after'})[0]==200
        assert made[0].calls[0][1]=='after' and old.calls[-1][1]=='before'
        with urlopen(base+'/api/info') as response:assert json.load(response)['device']=='cuda:5'
        with urlopen(base+'/api/env-card') as response:assert not json.load(response)['pending']
        assert send(base,{},endpoint='/api/model/unload')[0]==200
