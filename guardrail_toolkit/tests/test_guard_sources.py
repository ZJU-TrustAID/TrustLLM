"""Model guidance does not restrict the shared source-selection workflow."""
from copy import deepcopy
import json
import pytest
from guardrail_toolkit.settings import EnvironmentSettings, snapshot
from test_settings import config
from test_server import running_server, send


@pytest.mark.parametrize('repo', ['Alibaba-AAIG/YuFeng-XGuard-Reason-8B',
                                  'Alibaba-AAIG/YuFeng-XGuard-Alternate-Version', 'Org/Other-Guard'])
def test_repositories_are_editable_and_persist_without_loading(tmp_path, config, repo):
    settings = EnvironmentSettings(tmp_path, config)
    state = snapshot(config)
    state['models']['guard'] = {'source':'hf', 'repo':repo,
                               'extra':{'device':'cuda:5', 'idle_unload_minutes':7}}
    with running_server(settings=settings) as (guard, base):
        code, report = send(base, {'role':'guard','entry':state['models']['guard']}, endpoint='/api/models/validate')
        assert code == 200 and report['ok']
        code, result = send(base, state, endpoint='/api/config')
        assert code == 200 and result['config']['models']['guard']['repo'] == repo
        assert not guard.calls
    restored = EnvironmentSettings(tmp_path, config).describe()['config']['models']['guard']
    assert restored['repo'] == repo
    assert restored['extra']['device'] == 'cuda:5'
    assert restored['extra']['idle_unload_minutes'] == 7


def test_local_paths_use_original_metadata_checks_without_version_fingerprint(tmp_path, config):
    local = tmp_path / 'different-xguard-version'
    local.mkdir()
    (local / 'config.json').write_text('{}')
    (local / 'tokenizer_config.json').write_text(json.dumps({'id2risk':{'sec':'Safe'}, 'chat_template':'different-template'}))
    settings = EnvironmentSettings(tmp_path, config)
    state = snapshot(config)
    state['models']['guard']['path'] = str(local)
    settings.save(state)
    assert EnvironmentSettings(tmp_path, config).saved['guard']['model'] == str(local)
    before = (tmp_path / 'config.local.json').read_bytes()
    (local / 'tokenizer_config.json').write_text('{}')
    with pytest.raises(ValueError): settings.save(state)
    assert (tmp_path / 'config.local.json').read_bytes() == before


def test_source_defaults_cover_both_roles_and_keep_configured_values(tmp_path, config):
    settings = EnvironmentSettings(tmp_path, config)
    defaults = settings.describe()['source_defaults']
    assert defaults['guard']['local_path']['path'] == config['guard']['model']
    assert defaults['guard']['hf']['repo'] == 'Alibaba-AAIG/YuFeng-XGuard-Reason-8B'
    assert defaults['target']['local_path']['path'] == config['qwen']['model']
    assert defaults['target']['hf']['repo'] == 'Qwen/Qwen3.5-9B'
    state = snapshot(config)
    state['models']['guard'] = {'source':'hf', 'repo':'Org/Chosen-Version'}
    settings.save(state)
    defaults = settings.describe()['source_defaults']['guard']
    assert defaults['hf']['repo'] == 'Org/Chosen-Version'
    assert defaults['local_path']['path'] == config['guard']['model']
