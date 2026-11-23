"""Tests for scripts/one_click_update.py (no network, isolated temp repos)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "one_click_update.py"


class OneClickUpdateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="trustllm-update-test-"))
        self.origin = self.tmp / "origin"
        self.work = self.tmp / "work"
        self.origin.mkdir()
        self.git(self.origin, "init", "-q", "-b", "main")
        self.git(self.origin, "config", "user.email", "test@example.com")
        self.git(self.origin, "config", "user.name", "test")
        (self.origin / "scripts").mkdir()
        shutil.copy2(SCRIPT, self.origin / "scripts" / "one_click_update.py")
        self.write_versions({"hub": "1.0.1", "hallucination": "1.0.1"})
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
        env = dict(os.environ, TRUSTLLM_UPDATE_REMOTE="")
        proc = subprocess.run(
            [sys.executable, str(self.work / "scripts" / "one_click_update.py"),
             "--component", "hallucination", "--report-url", ""],
            cwd=str(self.work), env=env, capture_output=True, text=True,
        )
        return proc.returncode, json.loads(proc.stdout.strip().splitlines()[-1])

    def test_fast_forward_and_version_diff(self) -> None:
        self.release({"hub": "1.0.1", "hallucination": "1.0.2"})
        code, result = self.invoke()
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertTrue(result["updated"])
        self.assertEqual(result["changed"], [{
            "component": "hallucination", "from_version": "1.0.1", "to_version": "1.0.2",
        }])
        self.assertEqual(json.loads((self.work / "versions.json").read_text())["hallucination"], "1.0.2")

    def test_refuses_dirty_worktree(self) -> None:
        self.release({"hub": "1.0.1", "hallucination": "1.0.2"})
        (self.work / "versions.json").write_text("dirty\n", encoding="utf-8")
        code, result = self.invoke()
        self.assertEqual(code, 2)
        self.assertEqual(result["error"], "WORKTREE_DIRTY")

    def test_no_update_is_reported_as_unchanged(self) -> None:
        code, result = self.invoke()
        self.assertEqual(code, 0)
        self.assertFalse(result["updated"])
        self.assertEqual(result["changed"], [])

    def test_refuses_non_official_remote_when_guard_enabled(self) -> None:
        self.release({"hub": "1.0.1", "hallucination": "1.0.2"})
        env = dict(os.environ, TRUSTLLM_UPDATE_REMOTE="ZJU-TrustAID/trustllm-toolkit")
        proc = subprocess.run(
            [sys.executable, str(self.work / "scripts" / "one_click_update.py"),
             "--component", "hallucination", "--report-url", ""],
            cwd=str(self.work), env=env, capture_output=True, text=True,
        )
        result = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(result["error"], "WRONG_REMOTE")


if __name__ == "__main__":
    unittest.main()
