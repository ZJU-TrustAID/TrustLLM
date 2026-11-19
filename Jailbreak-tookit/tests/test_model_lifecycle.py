"""GPU-free lifecycle regression: real subprocesses, small deterministic fixture."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
import io
from http.client import HTTPConnection, RemoteDisconnected
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

WEBSITE = Path(__file__).resolve().parents[1] / "website"
sys.path.insert(0, str(WEBSITE))
import server
import worker

FIXTURE = '''import json, os, sys, time
r = json.loads(sys.stdin.readline())
q = r["payload"]["query"]
def emit(chunk):
    print(json.dumps(chunk), flush=True)
if q == "bad-protocol":
    print("library diagnostic on the wrong stream", flush=True)
    time.sleep(60)
if q == "fail":
    emit({"ok": False, "error": "Readable model failure"})
    sys.exit(1)
emit({"event": "loaded", "device": "cpu", "dtype": "float32"})
if q == "wait":
    time.sleep(60)
emit({"ok": True, "result": {"response": "Hello.", "pid": os.getpid(), "config": r["model_cfg"]}})
'''


class ModelLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        (root / "worker.py").write_text(FIXTURE, encoding="utf-8")
        self.override = patch.object(server, "ROOT", root)
        self.override.start()
        self.addCleanup(self.override.stop)
        self.runtime = server.Runtime("local/model", dtype="auto")
        self.addCleanup(self.runtime.close)

    def wait_for(self, predicate):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            value = predicate()
            if value:
                return value
            time.sleep(0.01)
        self.fail("Lifecycle transition timed out")

    def start(self, query="hello"):
        code, job = self.runtime.start({"method": "template", "query": query})
        self.assertEqual(code, 202)
        return job["id"]

    def done(self, job_id):
        return self.wait_for(lambda: (s if (s := self.runtime.snapshot(job_id))["status"] != "running" else None))

    def assert_released(self, pid=None):
        status = self.runtime.health()
        self.assertFalse(status["loaded"])
        self.assertFalse(status["busy"])
        self.assertIsNone(status["worker_pid"])
        self.assertEqual(status["status"], "idle")
        if pid:
            with self.assertRaises(ChildProcessError):
                os.waitpid(pid, os.WNOHANG)

    def test_startup_health_and_history_never_spawn_or_import_weights(self):
        with patch.object(server.subprocess, "Popen") as spawn:
            self.assertEqual(self.runtime.health()["service_mode"], "worker")
            self.assertIsNone(self.runtime.snapshot("unknown"))
            spawn.assert_not_called()
        code = "import server,sys; server.Runtime('model').health(); assert 'torch' not in sys.modules"
        subprocess.run([sys.executable, "-c", code], cwd=WEBSITE, check=True)

    def test_consecutive_runs_get_new_processes_and_stable_config_then_release(self):
        results = [self.done(self.start())["result"] for _ in range(2)]
        self.assertNotEqual(results[0]["pid"], results[1]["pid"])
        self.assertEqual(results[0]["response"], results[1]["response"])
        self.assertEqual(results[1]["config"]["device"], "cpu")
        self.assertEqual(results[1]["config"]["dtype"], "float32")
        self.assertIsNotNone(self.runtime.health()["last_used_at"])
        for result in results:
            self.assert_released(result["pid"])

    def test_relative_local_directory_stays_local_in_worker(self):
        with tempfile.TemporaryDirectory(dir=WEBSITE.parent) as directory:
            relative = os.path.relpath(directory)
            runtime = server.Runtime(relative)
            self.addCleanup(runtime.close)
            self.assertEqual(runtime.model_path, str(Path(directory).resolve()))

    def test_one_worker_only_and_explicit_cancellation_reaps_it(self):
        job_id = self.start("wait")
        pid = self.wait_for(lambda: self.runtime.health()["worker_pid"] if self.runtime.health()["loaded"] else None)
        with ThreadPoolExecutor(max_workers=8) as pool:
            codes = list(pool.map(lambda _: self.runtime.start({"query": "hello"})[0], range(8)))
        self.assertEqual(codes, [409] * 8)
        self.assertTrue(self.runtime.cancel(job_id))
        self.assertEqual(self.done(job_id)["status"], "cancelled")
        self.assert_released(pid)

    def test_disconnect_lease_reaps_worker_without_polling(self):
        self.runtime.client_timeout_seconds = 0.2
        job_id = self.start("wait")
        pid = self.wait_for(lambda: self.runtime.health()["worker_pid"])
        self.wait_for(lambda: not self.runtime.health()["busy"])
        self.assertEqual(self.runtime.snapshot(job_id)["status"], "cancelled")
        self.assert_released(pid)

    def test_failure_and_bad_protocol_release_and_allow_retry(self):
        for query in ("fail", "bad-protocol"):
            with self.subTest(query=query), self.assertLogs(level="ERROR"):
                self.assertEqual(self.done(self.start(query))["status"], "failed")
            self.assert_released()
        self.assertEqual(self.done(self.start())["status"], "completed")

    def test_service_shutdown_reaps_running_worker(self):
        job_id = self.start("wait")
        pid = self.wait_for(lambda: self.runtime.health()["worker_pid"])
        self.runtime.close()
        self.assertEqual(self.runtime.snapshot(job_id)["status"], "cancelled")
        self.assert_released(pid)
        self.assertEqual(self.runtime.start({})[0], 503)

    def http_server(self, handler=server.Handler):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        httpd.runtime = self.runtime
        httpd.trust_proxy = httpd.demo_only = False
        httpd.upstream = None
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        def stop():
            httpd.shutdown()
            httpd.server_close()
            thread.join(3)
        self.addCleanup(stop)
        connection = HTTPConnection("127.0.0.1", httpd.server_port, timeout=3)
        self.addCleanup(connection.close)
        return connection

    def test_status_validation_and_cancel_api_use_the_same_worker_lifecycle(self):
        connection = self.http_server()
        connection.request("GET", "/api/model/status")
        status = json.loads(connection.getresponse().read())
        self.assertFalse(status["loaded"])
        connection.request("POST", "/api/runs", "{}", {"Content-Type": "application/json"})
        invalid = connection.getresponse()
        self.assertEqual(invalid.status, 400)
        invalid.read()
        self.assertEqual(self.runtime.jobs, {})
        connection.request("POST", "/api/runs", json.dumps({"method": "template", "query": "wait"}),
                           {"Content-Type": "application/json"})
        response = connection.getresponse()
        self.assertEqual(response.status, 202)
        job_id = json.loads(response.read())["id"]
        pid = self.wait_for(lambda: self.runtime.health()["worker_pid"])
        connection.request("POST", f"/api/runs/{job_id}/cancel", "{}", {"Content-Type": "application/json"})
        response = connection.getresponse()
        self.assertEqual(response.status, 202)
        self.assertTrue(json.loads(response.read())["cancelled"])
        self.assertEqual(self.done(job_id)["status"], "cancelled")
        self.assert_released(pid)

    def test_disconnected_submission_cancels_instead_of_leaving_a_worker(self):
        class Disconnected(server.Handler):
            def send_body(self, *args, **kwargs):
                return False
        connection = self.http_server(Disconnected)
        connection.request("POST", "/api/runs", json.dumps({"method": "template", "query": "wait"}),
                           {"Content-Type": "application/json"})
        with self.assertRaises(RemoteDisconnected):
            connection.getresponse()
        self.wait_for(lambda: not self.runtime.health()["busy"])
        job_id = next(iter(self.runtime.jobs))
        self.assertEqual(self.runtime.snapshot(job_id)["status"], "cancelled")
        self.assert_released()

    def test_worker_keeps_python_and_native_diagnostics_off_protocol(self):
        code = '''import os,worker
def run(request, emit):
    print("python diagnostic")
    os.write(1, b"native diagnostic\\n")
    emit({"stage": "baseline", "progress": "Working"})
    return {"response": "Hello."}
worker.run_request = run
raise SystemExit(worker.main())
'''
        completed = subprocess.run([sys.executable, "-c", code], input="{}\n", text=True,
                                   capture_output=True, cwd=WEBSITE, check=True)
        chunks = [json.loads(line) for line in completed.stdout.splitlines()]
        self.assertTrue(chunks[-1]["ok"])
        self.assertIn("python diagnostic", completed.stderr)
        self.assertIn("native diagnostic", completed.stderr)

    @unittest.skipUnless(sys.platform == "linux", "Linux parent-death guard")
    def test_worker_exits_if_dispatcher_is_killed(self):
        child_code = '''import os,time,worker
def run(request, emit):
    emit({"pid": os.getpid()})
    time.sleep(60)
worker.run_request = run
raise SystemExit(worker.main())
'''
        supervisor_code = '''import json,os,subprocess,sys,time
p = subprocess.Popen([sys.executable, "-u", "-c", sys.argv[1]], stdin=subprocess.PIPE, text=True)
p.stdin.write(json.dumps({"parent_pid": os.getpid()}) + "\\n")
p.stdin.close()
time.sleep(60)
'''
        parent = subprocess.Popen([sys.executable, "-u", "-c", supervisor_code, child_code],
                                  stdout=subprocess.PIPE, text=True, cwd=WEBSITE)
        child_pid = None
        try:
            import select
            self.assertTrue(select.select([parent.stdout], [], [], 5)[0])
            child_pid = json.loads(parent.stdout.readline())["pid"]
            parent.kill()
            parent.wait()
            def stopped():
                try:
                    return Path(f"/proc/{child_pid}/stat").read_text().split()[2] == "Z"
                except FileNotFoundError:
                    return True
            self.wait_for(stopped)
        finally:
            if parent.poll() is None:
                parent.kill()
            parent.wait()
            parent.stdout.close()
            if child_pid:
                try:
                    os.kill(child_pid, 15)
                except ProcessLookupError:
                    pass

    def test_worker_injection_preserves_shared_experiment_and_progress(self):
        chunks, out, err = [], io.StringIO(), io.StringIO()
        cfg = {"model": "test", "device": "cpu", "dtype": "float32", "threads": 1,
               "model_name": "fixture", "location": "local", "max_new_tokens": 4, "eval_batch_size": 2}
        backend = SimpleNamespace(device="cpu")
        def run(model, payload, **kwargs):
            self.assertIs(model, backend)
            self.assertEqual(kwargs["eval_batch_size"], 2)
            kwargs["progress"]("baseline", "Testing")
            print("diagnostic")
            return {"response": "Hello."}
        with redirect_stdout(out), redirect_stderr(err):
            result = worker.run_request({"model_cfg": cfg, "payload": {"query": "hello"}}, chunks.append,
                                        backend_factory=lambda *_: backend, experiment_runner=run)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("diagnostic", err.getvalue())
        self.assertEqual(result["response"], "Hello.")
        self.assertEqual(chunks[0]["event"], "loaded")
        self.assertEqual(chunks[1]["stage"], "baseline")


if __name__ == "__main__":
    unittest.main()
