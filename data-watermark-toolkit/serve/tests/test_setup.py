"""Exercise the real Linux installer with a fake conda/pip boundary.

These tests create only temporary prefixes and never install packages. The Hub
integration cases use its real manifest loader and provisioning function when
the Hub package is on PYTHONPATH.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
import yaml


CHAPTER = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(os.name != "posix" or BASH is None,
                                reason="The chapter installer targets Linux/bash")

FAKE_CONDA = r'''#!__PYTHON__
import json
import os
from pathlib import Path
import sys

base = Path(__file__).resolve().parents[1]
state_file = base / "state.json"
state = json.loads(state_file.read_text())
args = sys.argv[1:]
with (base / "calls.jsonl").open("a") as log:
    log.write(json.dumps(args) + "\n")

def save():
    state_file.write_text(json.dumps(state))

if args[:2] == ["info", "--json"]:
    print(json.dumps({"root_prefix": str(base), "envs_dirs": [str(base / "envs")],
                      "envs": [str(base)] + state["envs"]}))
elif args[:2] == ["info", "--base"]:
    print(base)
elif args[:2] == ["env", "list"]:
    if "--json" in args:
        print(json.dumps({"envs": [str(base)] + state["envs"]}))
    else:
        print("base * " + str(base))
        for prefix in state["envs"]:
            print(Path(prefix).name + " " + prefix)
elif args and args[0] == "create":
    if state.get("fail") == "create":
        print("FAKE_CREATE_FAILED", file=sys.stderr)
        raise SystemExit(71)
    flag = "--prefix" if "--prefix" in args else "-p"
    if flag in args:
        prefix = Path(args[args.index(flag) + 1])
    else:
        flag = "--name" if "--name" in args else "-n"
        prefix = base / "envs" / args[args.index(flag) + 1]
    prefix.mkdir(parents=True, exist_ok=True)
    (prefix / "bin").mkdir(exist_ok=True)
    (prefix / "conda-meta").mkdir(exist_ok=True)
    if str(prefix) not in state["envs"]:
        state["envs"].append(str(prefix))
    save()
elif args and args[0] == "run":
    flag = "--prefix" if "--prefix" in args else "-p"
    if flag not in args:
        print("Expected an exact environment prefix", file=sys.stderr)
        raise SystemExit(97)
    prefix = Path(args[args.index(flag) + 1])
    if str(prefix) not in state["envs"]:
        print("Unknown prefix", file=sys.stderr)
        raise SystemExit(98)
    try:
        command = args[args.index("python") + 1:]
    except ValueError:
        print("Expected python", file=sys.stderr)
        raise SystemExit(99)
    if command[:1] == ["-I"]:
        command = command[1:]
    pip = command[:2] == ["-m", "pip"]
    if pip and state.get("fail") == "pip":
        print("FAKE_PIP_FAILED", file=sys.stderr)
        raise SystemExit(72)
    if not pip and state.get("fail") == "check":
        print("FAKE_CHECK_FAILED", file=sys.stderr)
        raise SystemExit(73)
    if command[:1] == ["-c"] and "sys.prefix" in command[1]:
        if "json.dumps" in command[1]:
            print(json.dumps({"prefix": str(prefix)}))
        else:
            print(prefix)
    elif not pip:
        print("FAKE_ENV_CHECK_OK")
else:
    print("Unsupported fake conda call: " + repr(args), file=sys.stderr)
    raise SystemExit(96)
'''


class FakeConda:
    def __init__(self, base: Path, existing: bool = False, name: str = "test-datamark"):
        self.base = base
        self.bin = base / "bin"
        self.bin.mkdir(parents=True)
        (base / "envs").mkdir()
        self.conda = self.bin / "conda"
        self.conda.write_text(FAKE_CONDA.replace("__PYTHON__", sys.executable),
                              encoding="utf-8", newline="\n")
        self.conda.chmod(0o755)
        (self.bin / "python").symlink_to(sys.executable)
        self.name = name
        self.prefix = base / "envs" / name
        if existing:
            self.prefix.mkdir()
            (self.prefix / "bin").mkdir()
            (self.prefix / "conda-meta").mkdir()
        self.state_path = base / "state.json"
        self.state_path.write_text(json.dumps({"envs": [str(self.prefix)] if existing else []}))

    def calls(self):
        log = self.base / "calls.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def fail(self, action):
        state = json.loads(self.state_path.read_text())
        state["fail"] = action
        self.state_path.write_text(json.dumps(state))

    def environment(self):
        env = dict(os.environ)
        for key in ("HUB_CONDA_BIN", "HUB_CONDA_ENV", "HUB_TORCH_REQUIREMENTS_FILE",
                    "HUB_REQUIREMENTS_FILE", "HUB_CHECK_CUDA"):
            env.pop(key, None)
        env.update({"HUB_CONDA_BIN": str(self.conda), "HUB_CONDA_ENV": self.name,
                    "HUB_PYTHON_VERSION": "3.11",
                    "CONDA_EXE": str(self.conda),
                    "PATH": str(self.bin) + os.pathsep + env.get("PATH", "")})
        return env


def run_setup(fake, *, env=None):
    return subprocess.run([BASH, str(CHAPTER / "setup.sh")], cwd=CHAPTER,
                          env=env or fake.environment(), text=True, capture_output=True,
                          timeout=30)


def assert_success(result):
    assert result.returncode == 0, result.stdout + result.stderr


def test_missing_environment_is_created_once_and_prefix_is_reused(tmp_path):
    fake = FakeConda(tmp_path / "conda")
    assert_success(run_setup(fake))
    assert_success(run_setup(fake))
    calls = fake.calls()
    creates = [args for args in calls if args[:1] == ["create"]]
    assert len(creates) == 1
    assert str(fake.prefix) in creates[0]
    assert any(arg.startswith("python=3.11") for arg in creates[0])
    runs = [args for args in calls if args[:1] == ["run"]]
    assert runs
    assert all(str(fake.prefix) in args and "-n" not in args for args in runs)
    assert all("-I" in args for args in runs)
    assert json.loads(fake.state_path.read_text())["envs"] == [str(fake.prefix)]


def test_existing_environment_is_not_recreated(tmp_path):
    fake = FakeConda(tmp_path / "conda", existing=True)
    assert_success(run_setup(fake))
    assert not any(args[:1] == ["create"] for args in fake.calls())
    assert any("pip" in args and "install" in args for args in fake.calls())


def test_explicit_conda_binary_has_priority(tmp_path):
    chosen = FakeConda(tmp_path / "chosen")
    other = FakeConda(tmp_path / "other")
    env = chosen.environment()
    env["CONDA_EXE"] = str(other.conda)
    env["PATH"] = str(other.bin) + os.pathsep + env["PATH"]
    assert_success(run_setup(chosen, env=env))
    assert chosen.calls()
    assert not other.calls()


def test_invalid_explicit_conda_fails_instead_of_falling_back(tmp_path):
    fake = FakeConda(tmp_path / "conda")
    env = fake.environment()
    env["HUB_CONDA_BIN"] = str(tmp_path / "not-a-conda")
    result = run_setup(fake, env=env)
    assert result.returncode != 0
    assert not fake.calls()


@pytest.mark.parametrize("use_conda_exe", [True, False])
def test_conda_exe_and_path_fallbacks(tmp_path, use_conda_exe):
    fake = FakeConda(tmp_path / "conda")
    env = fake.environment()
    env.pop("HUB_CONDA_BIN")
    if not use_conda_exe:
        env["CONDA_EXE"] = str(tmp_path / "invalid-conda-exe")
    assert_success(run_setup(fake, env=env))
    assert fake.calls()


def test_environment_name_cannot_be_a_path(tmp_path):
    fake = FakeConda(tmp_path / "conda")
    env = fake.environment()
    env["HUB_CONDA_ENV"] = "../another-environment"
    result = run_setup(fake, env=env)
    assert result.returncode != 0
    assert not fake.calls()


@pytest.mark.parametrize("action,marker", [
    ("create", "FAKE_CREATE_FAILED"), ("pip", "FAKE_PIP_FAILED"),
    ("check", "FAKE_CHECK_FAILED"),
])
def test_installer_propagates_failures(tmp_path, action, marker):
    fake = FakeConda(tmp_path / "conda")
    fake.fail(action)
    result = run_setup(fake)
    assert result.returncode != 0
    assert marker in result.stdout + result.stderr


def test_unwritable_existing_environment_does_not_install_elsewhere(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root bypasses a directory's write permission bits")
    fake = FakeConda(tmp_path / "conda", existing=True)
    fake.prefix.chmod(0o555)
    try:
        result = run_setup(fake)
        assert result.returncode != 0
        assert not any("pip" in args and "install" in args for args in fake.calls())
        assert not any(args[:1] == ["create"] for args in fake.calls())
        assert json.loads(fake.state_path.read_text())["envs"] == [str(fake.prefix)]
    finally:
        fake.prefix.chmod(0o755)


@pytest.mark.parametrize("include_owned_prefix", [False, True])
def test_foreign_or_ambiguous_environment_name_is_rejected(tmp_path, include_owned_prefix):
    fake = FakeConda(tmp_path / "conda", existing=include_owned_prefix)
    foreign = tmp_path / "another-conda" / "envs" / fake.name
    foreign.mkdir(parents=True)
    (foreign / "conda-meta").mkdir()
    state = json.loads(fake.state_path.read_text())
    state["envs"].append(str(foreign))
    fake.state_path.write_text(json.dumps(state))
    result = run_setup(fake)
    assert result.returncode != 0
    assert not any(args[:1] == ["create"] for args in fake.calls())
    assert not any(args[:1] == ["run"] for args in fake.calls())
    assert json.loads(fake.state_path.read_text())["envs"] == state["envs"]


def test_optional_cuda_check_is_forwarded_without_training(tmp_path):
    fake = FakeConda(tmp_path / "conda")
    env = fake.environment()
    env["HUB_CHECK_CUDA"] = "1"
    assert_success(run_setup(fake, env=env))
    checks = [args for args in fake.calls()
              if any(arg.endswith("/scripts/check_environment.py") for arg in args)]
    assert len(checks) == 1
    assert "--check-cuda" in checks[0]


def test_dependency_files_include_full_training_and_hub_requirements():
    text = (CHAPTER / "toolkit/requirements-deploy.txt").read_text(encoding="utf-8").lower()
    assert "bitsandbytes" in text
    assert "pyyaml" in text
    assert "transformers" in text and "peft" in text


def _temporary_manifest(tmp_path, fake):
    directory = tmp_path / "chapter"
    directory.mkdir()
    shutil.copyfile(CHAPTER / "setup.sh", directory / "setup.sh")
    (directory / "toolkit").symlink_to(CHAPTER / "toolkit", target_is_directory=True)
    data = yaml.safe_load((CHAPTER / "chapter.yaml").read_text(encoding="utf-8"))
    data["setup"]["conda_env"] = fake.name
    (directory / "chapter.yaml").write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return directory


def test_hub_real_missing_and_existing_environment_paths(tmp_path, monkeypatch):
    hub_setup = pytest.importorskip("trustllm_hub.env_setup")
    registry = pytest.importorskip("trustllm_hub.registry")
    fake = FakeConda(tmp_path / "conda")
    # Existing Hub contract inherits a matching PATH/CONDA_EXE. It does not
    # currently pass conda_bin into the setup script as a separate variable.
    env = fake.environment()
    env.pop("HUB_CONDA_BIN")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("HUB_CONDA_BIN", raising=False)
    directory = _temporary_manifest(tmp_path, fake)
    manifest = registry.load_manifest(directory / "chapter.yaml")
    log = tmp_path / "hub-install.log"
    assert hub_setup.ensure_chapter_env(manifest, conda_bin=str(fake.conda), log_path=log) is True
    before = fake.calls()
    assert hub_setup.ensure_chapter_env(manifest, conda_bin=str(fake.conda), log_path=log) is False
    after = fake.calls()
    assert len([args for args in after if args[:1] == ["create"]]) == 1
    assert all(args[:2] == ["env", "list"] for args in after[len(before):])
    assert fake.name in log.read_text(encoding="utf-8")
