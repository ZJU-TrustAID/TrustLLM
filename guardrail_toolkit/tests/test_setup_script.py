"""Execute the real setup script with a fake conda; no package/GPU downloads."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "setup.sh"


@pytest.fixture
def setup_runner(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    record = tmp_path / "commands.jsonl"
    conda = bin_dir / "conda"
    conda.write_text(f"#!{sys.executable}\n" + '''
import json, os, pathlib, sys
args = sys.argv[1:]
with open(os.environ['SETUP_TEST_LOG'], 'a') as log:
    log.write(json.dumps({'args': args, 'cwd': os.getcwd()}) + '\\n')
if args == ['env', 'list']:
    if os.environ.get('SETUP_TEST_FAIL') == 'query': sys.exit(7)
    print('# conda environments:')
    print('base /test/conda')
    print('selected-env-extra /test/conda/envs/selected-env-extra')
    if pathlib.Path(os.environ['SETUP_TEST_MARKER']).exists():
        print('selected-env /test/conda/envs/selected-env')
if 'create' in args:
    pathlib.Path(os.environ['SETUP_TEST_MARKER']).touch()
if 'install' in args and os.environ.get('SETUP_TEST_FAIL') == 'install': sys.exit(9)
''')
    conda.chmod(0o755)
    env = {**os.environ, 'PATH': str(bin_dir) + os.pathsep + os.environ['PATH'],
           'HUB_CONDA_ENV': 'selected-env', 'ALIGNMENT_ENV_NAME': 'legacy-env',
           'SETUP_TEST_LOG': str(record), 'SETUP_TEST_MARKER': str(tmp_path / 'exists')}

    def run(fail=''):
        record.write_text('')
        result = subprocess.run(['bash', str(SCRIPT)], cwd=tmp_path, env={**env, 'SETUP_TEST_FAIL': fail},
                                capture_output=True, text=True, timeout=20)
        commands = [json.loads(line) for line in record.read_text().splitlines()]
        return result, commands
    return run


def test_create_then_rerun_in_hub_selected_environment(setup_runner):
    first, commands = setup_runner()
    assert first.returncode == 0, first.stderr
    assert sum('create' in c['args'] for c in commands) == 1
    for command in commands:
        args = command['args']
        if '-n' in args:
            assert args[args.index('-n') + 1] == 'selected-env'
    install = next(c['args'] for c in commands if 'install' in c['args'])
    assert '--no-input' in install
    assert str(SCRIPT.parents[0]) in install[install.index('-e') + 1]
    assert any(c['args'][-3:] == ['-m', 'pip', 'check'] for c in commands)
    assert any('-c' in c['args'] for c in commands)
    second, commands = setup_runner()
    assert second.returncode == 0, second.stderr
    assert not any('create' in c['args'] or 'update' in c['args'] or '--prune' in c['args'] for c in commands)
    assert any('install' in c['args'] for c in commands)


@pytest.mark.parametrize('failure,code', [('query', 7), ('install', 9)])
def test_failure_propagates_without_running_later_steps(setup_runner, failure, code):
    result, commands = setup_runner(failure)
    assert result.returncode == code
    if failure == 'query':
        assert [c['args'] for c in commands] == [['env', 'list']]
    else:
        assert 'install' in commands[-1]['args']
    assert 'Environment ready' not in result.stdout
    assert '已就绪' not in result.stdout
