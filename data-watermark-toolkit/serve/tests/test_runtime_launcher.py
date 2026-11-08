"""Verify explicit runtime selection and argument-preserving CLI dispatch."""
import json
import os
from pathlib import Path
import sys

import pytest

from serve import runtime_launcher as launcher


def config(tmp_path, value):
    path = tmp_path / 'runtime.local.json'
    path.write_text(json.dumps(value))
    return path


def test_absent_or_disabled_config_keeps_callers_python(tmp_path, monkeypatch):
    monkeypatch.delenv('DATAMARK_PYTHON', raising=False)
    assert launcher.configured_python(tmp_path / 'absent') is None
    assert launcher.configured_python(config(tmp_path, {'python': ''})) is None
    monkeypatch.setenv('DATAMARK_PYTHON', '')
    assert launcher.configured_python(config(tmp_path, {'python': '/missing'})) is None


def test_environment_override_has_priority(tmp_path, monkeypatch):
    monkeypatch.setenv('DATAMARK_PYTHON', sys.executable)
    assert launcher.configured_python(config(tmp_path, {'python': '/missing'})) == Path(sys.executable)


@pytest.mark.parametrize('value', [[], {'python': 3}, {'python': 'relative/python'}, {'python': '/definitely/missing/python'}])
def test_bad_configuration_does_not_silently_fallback(tmp_path, monkeypatch, value):
    monkeypatch.delenv('DATAMARK_PYTHON', raising=False)
    with pytest.raises(RuntimeError):
        launcher.configured_python(config(tmp_path, value))


def test_invalid_json_is_reported(tmp_path, monkeypatch):
    monkeypatch.delenv('DATAMARK_PYTHON', raising=False)
    path = tmp_path / 'runtime.local.json'
    path.write_text('{')
    with pytest.raises(RuntimeError, match='无法读取'):
        launcher.configured_python(path)


def test_same_interpreter_stops_dispatch_loop(monkeypatch, capsys):
    monkeypatch.setattr(launcher, 'configured_python', lambda: Path(sys.executable))
    monkeypatch.setattr(os, 'execve', lambda *args: pytest.fail('same runtime must not execute again'))
    launcher.ensure_runtime(module='serve.hub_adapter')
    assert sys.executable in capsys.readouterr().err


@pytest.mark.parametrize('entry', ['script', 'module'])
def test_dispatch_preserves_argv_and_cleans_inherited_overlays(tmp_path, monkeypatch, entry):
    target = tmp_path / 'new-python'
    target.touch()
    monkeypatch.setattr(launcher, 'configured_python', lambda: target)
    monkeypatch.setattr(sys, 'argv', ['old-entry', '--config', 'a file.json', '--seed', '0'])
    monkeypatch.setenv('PYTHONPATH', '/unrelated/site-packages')
    monkeypatch.setenv('PYTHONHOME', '/old/base')
    monkeypatch.setenv('LD_LIBRARY_PATH', '/old/cuda')
    monkeypatch.setenv('CUDA_VISIBLE_DEVICES', '4')
    calls = []
    monkeypatch.setattr(os, 'execve', lambda *args: calls.append(args))
    launcher.ensure_runtime(**({'script': '/chapter/serve/server.py'} if entry == 'script'
                              else {'module': 'serve.hub_adapter'}))
    program, argv, env = calls[0]
    assert program == str(target)
    assert argv[-4:] == ['--config', 'a file.json', '--seed', '0']
    assert argv[1:-4] == ([str(Path('/chapter/serve/server.py').resolve())] if entry == 'script' else ['-m', 'serve.hub_adapter'])
    assert all(name not in env for name in ['PYTHONPATH', 'PYTHONHOME', 'LD_LIBRARY_PATH'])
    assert env['PYTHONNOUSERSITE'] == '1' and env['CUDA_VISIBLE_DEVICES'] == '4'


def test_bad_deployment_configuration_exits_before_execution(monkeypatch, capsys):
    def fail():
        raise RuntimeError('broken deployment config')
    monkeypatch.setattr(launcher, 'configured_python', fail)
    with pytest.raises(SystemExit) as exc:
        launcher.ensure_runtime(module='serve.hub_adapter')
    assert exc.value.code == 2
    assert 'broken deployment config' in capsys.readouterr().err
