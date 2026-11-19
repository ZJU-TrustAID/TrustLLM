from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
import yaml

from alignment_toolkit import load_experiment
from alignment_toolkit.output_paths import materialize_models
from alignment_toolkit.trl_runner import TRLRunner
from alignment_toolkit.evaluation import resolve_evaluation_model
from test_console import server, ControlledProcess, manager


def build(tmp_path, monkeypatch, workflow='sft', **changes):
    monkeypatch.setattr(server,'PROJECT_ROOT',tmp_path)
    return server.build_training_config({'model_source':'local','model':str(tmp_path/'base'),
        'workflow':workflow,'output_auto':True,**changes},'test')


def experiment_path(config):
    return Path(config['output']['root']) / config['pipeline']['name']


@pytest.mark.parametrize('method',['sft','dpo','rlhf'])
def test_default_output_and_runner_agree(tmp_path,monkeypatch,method):
    config=build(tmp_path,monkeypatch,method)
    output=experiment_path(config)
    assert output==tmp_path/'base'/'aligned'/method
    assert all(stage['training']['overwrite_output_dir'] for stage in config['pipeline']['stages'])
    path=tmp_path/'config.yaml';path.write_text(yaml.safe_dump(config))
    spec=load_experiment(path);runner=TRLRunner(project_root=tmp_path)
    for stage in spec.stages:
        expected=output/stage.stage_id if method=='rlhf' else output
        assert runner._output_dir(spec,stage)==expected
    final=runner._output_dir(spec,spec.stages[-1])
    assert resolve_evaluation_model(spec,path)[0]==str(final)
    assert not output.exists(), 'preview/validation must not create training or download directories'


def test_method_path_is_stable_across_parameters_data_and_jobs(tmp_path,monkeypatch):
    baseline=build(tmp_path,monkeypatch,'dpo',beta=.1)
    changed=build(tmp_path,monkeypatch,'dpo',beta=.3)
    assert experiment_path(baseline)==experiment_path(changed)
    same=server.build_training_config({'model_source':'local','model':str(tmp_path/'base'),'workflow':'dpo','output_auto':True,'beta':.1},'different-job')
    assert experiment_path(same)==experiment_path(baseline)
    irrelevant=build(tmp_path,monkeypatch,'dpo',ppo_kl=.8)
    assert experiment_path(irrelevant)==experiment_path(baseline)
    changed_data=build(tmp_path,monkeypatch,'dpo',datasets={'preference':{'id':'other/dataset'}})
    assert experiment_path(changed_data)==experiment_path(baseline)


def test_hf_default_is_beneath_local_models_and_revision_isolated(tmp_path,monkeypatch):
    config=build(tmp_path,monkeypatch,'sft',model_source='huggingface',model='org/model')
    ref=config['models']['base']
    assert ref['id']=='org/model' and ref['local_dir']==str(tmp_path/'models/org/model')
    assert experiment_path(config)==Path(ref['local_dir'])/'aligned/sft'
    revised=build(tmp_path,monkeypatch,'sft',model_source='huggingface',model='org/model',revision='refs/pr/2')
    assert revised['models']['base']['local_dir']!=ref['local_dir']
    assert not (tmp_path/'models').exists()


def test_materialize_hf_once_for_all_roles_before_local_training(tmp_path,monkeypatch):
    downloads=[]
    def download(**kwargs):
        downloads.append(kwargs)
        destination=Path(kwargs['local_dir']);destination.mkdir(parents=True)
        (destination/'config.json').write_text('{}')
        return str(destination)
    monkeypatch.setitem(sys.modules,'huggingface_hub',SimpleNamespace(snapshot_download=download))
    ref={'source':'huggingface','id':'org/model','revision':'v1','local_dir':str(tmp_path/'models/org/model')}
    original={'base':ref,'policy':ref,'reference':ref}
    before=deepcopy(original)
    prepared=materialize_models(original)
    assert len(downloads)==1
    assert downloads[0]=={'repo_id':'org/model','revision':'v1','local_dir':ref['local_dir']}
    assert all(m=={'source':'local','id':ref['local_dir']} for m in prepared.values())
    assert original==before
    assert materialize_models({'base':{'source':'local','id':'/local/model'}})=={'base':{'source':'local','id':'/local/model'}}
    assert len(downloads)==1


def test_manual_path_is_exact_and_cannot_replace_base(tmp_path,monkeypatch):
    config=build(tmp_path,monkeypatch,output_auto=False,output_root='custom/output')
    assert experiment_path(config)==tmp_path/'custom/output'
    assert config['pipeline']['stages'][0]['training']['output_dir']==str(tmp_path/'custom/output')
    for path in [str(tmp_path/'base'),str(tmp_path)]:
        with pytest.raises(ValueError,match='基座模型'):
            build(tmp_path,monkeypatch,output_auto=False,output_root=path)


def test_existing_results_allow_new_training(manager,tmp_path,monkeypatch):
    config=build(tmp_path,monkeypatch)
    output=experiment_path(config);output.mkdir(parents=True);(output/'weights.bin').write_bytes(b'old')
    process=ControlledProcess()
    monkeypatch.setattr(server.subprocess,'Popen',lambda *a,**kw:process)
    try:
        job=manager.start({'model_source':'local','model':str(tmp_path/'base'),'workflow':'sft','output_auto':True})
        assert job['status']=='running'
        saved=yaml.safe_load(Path(job['config_path']).read_text())
        assert saved['pipeline']['stages'][0]['training']['overwrite_output_dir'] is True
        assert job['output_dir']==str(output)
    finally:
        process.finish(0)
        for reader in manager.readers:
            reader.join(5)


@pytest.mark.parametrize('method',['sft','dpo','rlhf'])
def test_custom_lora_reaches_every_training_stage(tmp_path,monkeypatch,method):
    config=build(tmp_path,monkeypatch,method,lora=True,lora_rank=8,lora_alpha=64,lora_dropout=.15)
    for stage in config['pipeline']['stages']:
        options=stage['training']['lora']
        assert (options['r'],options['lora_alpha'],options['lora_dropout'])==(8,64,.15)
    disabled=build(tmp_path,monkeypatch,method,lora=False,lora_rank=0,lora_alpha=None,lora_dropout='unused')
    assert all('lora' not in stage['training'] for stage in disabled['pipeline']['stages'])


@pytest.mark.parametrize('field,value',[
    ('lora_rank',0),('lora_rank',1.5),('lora_rank',True),
    ('lora_alpha',-1),('lora_alpha',None),('lora_alpha',2.5),
    ('lora_dropout',-.1),('lora_dropout',1.1),('lora_dropout',float('nan')),
    ('lora_dropout',float('inf')),('lora_dropout','0.1'),
])
def test_invalid_lora_rejected(tmp_path,monkeypatch,field,value):
    with pytest.raises(ValueError,match='LoRA'):
        build(tmp_path,monkeypatch,**{field:value})
