"""Tests for scripts/one_click_update.py (no network, isolated temp repos)."""
from __future__ import annotations

import json
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "one_click_update.py"


class OneClickUpdateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="trustllm-update-test-"))
        self.fake_modules = self.tmp / "fake-modules"
        pip = self.fake_modules / "pip"
        pip.mkdir(parents=True)
        (pip / "__init__.py").write_text("")
        (pip / "__main__.py").write_text(
            "import json, sys\nfrom pathlib import Path\n"
            f"root = Path({str(self.tmp)!r})\n"
            "(root / 'pip-args.json').write_text(json.dumps(sys.argv[1:]))\n"
            "print('test pip install')\n"
            "sys.exit(1 if (root / 'fail-pip').exists() else 0)\n"
        )
        self.origin = self.tmp / "origin"
        self.work = self.tmp / "work"
        self.origin.mkdir()
        self.git(self.origin, "init", "-q", "-b", "main")
        self.git(self.origin, "config", "user.email", "test@example.com")
        self.git(self.origin, "config", "user.name", "test")
        (self.origin / "scripts").mkdir()
        shutil.copy2(SCRIPT, self.origin / "scripts" / "one_click_update.py")
        self.write_versions({"hub": "1.0.1"})
        self.git(self.origin, "add", ".")
        self.git(self.origin, "commit", "-qm", "base")
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.work)], check=True)
        self.git(self.work, "config", "user.email", "test@example.com")
        self.git(self.work, "config", "user.name", "test")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def git(cwd: Path, *args: str) -> None:
        subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True)

    def write_versions(self, values: dict[str, str]) -> None:
        (self.origin / "versions.json").write_text(json.dumps(values) + "\n", encoding="utf-8")

    def release(self, values: dict[str, str], message: str = "release") -> None:
        self.write_versions(values)
        self.git(self.origin, "add", "versions.json")
        self.git(self.origin, "commit", "-qm", message)

    def invoke(self) -> tuple[int, dict]:
        env = dict(os.environ, TRUSTLLM_UPDATE_REMOTE="", PYTHONPATH=str(self.fake_modules))
        proc = subprocess.run(
            [sys.executable, str(self.work / "scripts" / "one_click_update.py"),
             "--component", "hub", "--report-url", ""],
            cwd=str(self.work), env=env, capture_output=True, text=True,
        )
        return proc.returncode, json.loads(proc.stdout.strip().splitlines()[-1])

    def test_fast_forward_and_version_diff(self) -> None:
        self.release({"hub": "1.0.2"})
        code, result = self.invoke()
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertTrue(result["updated"])
        self.assertTrue(result["dependencies_installed"])
        args = json.loads((self.tmp / "pip-args.json").read_text())
        self.assertEqual(args, ["install", "--disable-pip-version-check", "-e", str(self.work.resolve() / "hub")])
        self.assertEqual(result["changed"], [{
            "component": "hub", "from_version": "1.0.1", "to_version": "1.0.2",
        }])
        self.assertEqual(json.loads((self.work / "versions.json").read_text())["hub"], "1.0.2")

    def test_refuses_dirty_worktree(self) -> None:
        self.release({"hub": "1.0.2"})
        (self.work / "versions.json").write_text("dirty\n", encoding="utf-8")
        code, result = self.invoke()
        self.assertEqual(code, 2)
        self.assertEqual(result["error"], "WORKTREE_DIRTY")

    def test_no_update_is_reported_as_unchanged(self) -> None:
        code, result = self.invoke()
        self.assertEqual(code, 0)
        self.assertFalse(result["updated"])
        self.assertFalse(result["dependencies_installed"])
        self.assertFalse((self.tmp / "pip-args.json").exists())
        self.assertEqual(result["changed"], [])

    def test_refuses_non_official_remote_when_guard_enabled(self) -> None:
        self.release({"hub": "1.0.2"})
        env = dict(os.environ, TRUSTLLM_UPDATE_REMOTE="ZJU-TrustAID/TrustLLM")
        proc = subprocess.run(
            [sys.executable, str(self.work / "scripts" / "one_click_update.py"),
             "--component", "hub", "--report-url", ""],
            cwd=str(self.work), env=env, capture_output=True, text=True,
        )
        result = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(result["error"], "WRONG_REMOTE")

    def test_failed_install_retries_without_new_commits(self) -> None:
        self.release({"hub": "1.0.2"})
        (self.tmp / "fail-pip").touch()
        code, result = self.invoke()
        self.assertEqual(code, 2)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "DEPENDENCY_INSTALL_FAILED")
        self.assertTrue((self.work / ".git/trustllm-update-dependencies.log").is_file())
        # Git has advanced already; retry still installs and requests a restart.
        self.assertEqual(json.loads((self.work / "versions.json").read_text())["hub"], "1.0.2")
        (self.tmp / "fail-pip").unlink()
        code, result = self.invoke()
        self.assertEqual(code, 0)
        self.assertTrue(result["updated"])
        self.assertTrue(result["dependencies_installed"])
        self.assertEqual(result["changed"], [{"component": "hub", "from_version": "1.0.1", "to_version": "1.0.2"}])
        code, result = self.invoke()
        self.assertEqual(code, 0)
        self.assertFalse(result["updated"])

    def test_install_timeout_terminates_pip_process_group(self) -> None:
        spec = importlib.util.spec_from_file_location("hub_updater_test", SCRIPT)
        updater = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(updater)
        process = Mock(pid=12345)
        process.wait.side_effect = [subprocess.TimeoutExpired("pip", 1800), -9]
        with patch.object(updater.subprocess, "Popen", return_value=process), patch.object(updater.os, "killpg") as kill:
            with self.assertRaises(updater.UpdateError) as error:
                updater.install_dependencies(self.work, self.work / ".git")
        self.assertEqual(error.exception.code, "DEPENDENCY_INSTALL_TIMEOUT")
        kill.assert_called_once_with(12345, updater.signal.SIGKILL)


if __name__ == "__main__":
    unittest.main()
