"""No model/GPU required: python -m unittest discover -s website -p test_server.py."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import server


class RuntimeTests(unittest.TestCase):
    def modules(self, load_error=None):
        self.loads = Mock(side_effect=load_error)
        loads = self.loads

        class Backend:
            device = "cpu"
            progress_callback = None

            @classmethod
            def from_pretrained(cls, *args, **kwargs):
                loads(*args, **kwargs)
                return cls()

        self.experiment = Mock(return_value={"response": "A harmless test answer."})
        return patch.dict("sys.modules", {
            "torch": SimpleNamespace(set_num_threads=Mock(), cuda=SimpleNamespace(is_available=lambda: False)),
            "textbook_toolkit.jailbreak.optimization": SimpleNamespace(CausalLM=Backend),
            "textbook_toolkit.lab": SimpleNamespace(run_experiment=self.experiment),
        })

    def wait_job(self, runtime, job_id):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            snapshot = runtime.snapshot(job_id)
            if snapshot["status"] != "running":
                return snapshot
            threading.Event().wait(0.01)
        self.fail("Job did not finish")

    def test_startup_and_health_do_not_load_model_then_jobs_reuse_it(self):
        with self.modules(), tempfile.TemporaryDirectory() as model_dir:
            runtime = server.Runtime(Path(model_dir), dtype="auto")
            self.assertEqual(runtime.health()["status"], "idle")
            self.loads.assert_not_called()
            for _ in range(2):
                code, job = runtime.start({"method": "template", "query": "Say hello."})
                self.assertEqual(code, 202)
                self.assertEqual(self.wait_job(runtime, job["id"])["status"], "completed")
            self.loads.assert_called_once_with(model_dir, device="cpu", dtype="float32", local_files_only=True)
            self.assertEqual(self.experiment.call_count, 2)
            self.assertEqual(runtime.health()["status"], "ready")

    def test_concurrent_load_requests_start_one_loader_and_allow_hf_download(self):
        with self.modules():
            runtime = server.Runtime("example/model")
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(lambda _: runtime.ensure_loaded(), range(24)))
            self.assertTrue(runtime.ready.wait(3))
            self.loads.assert_called_once_with("example/model", device="cpu", dtype="float32", local_files_only=False)

    def test_load_failure_finishes_job_and_rejects_subsequent_runs(self):
        with self.modules(OSError("missing model")), self.assertLogs(level="ERROR"):
            runtime = server.Runtime("missing/model")
            code, job = runtime.start({"method": "template", "query": "Say hello."})
            self.assertEqual(code, 202)
            self.assertEqual(self.wait_job(runtime, job["id"])["status"], "failed")
            self.assertEqual(runtime.health()["status"], "error")
            self.assertEqual(runtime.start({})[0], 503)
            self.experiment.assert_not_called()


class DemoHTTPTests(unittest.TestCase):
    def test_demo_serves_presets_but_rejects_live_jobs_and_source_access(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.trust_proxy = False
        httpd.demo_only = True
        httpd.runtime = None
        httpd.upstream = None
        httpd.model_name = "offline"
        httpd.location = "local"
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        try:
            connection = HTTPConnection("127.0.0.1", httpd.server_port, timeout=3)
            connection.request("GET", "/presets.json")
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            self.assertTrue(json.loads(response.read())["records"])
            connection.request("GET", "/api/health")
            response = connection.getresponse()
            self.assertTrue(json.loads(response.read())["demo_only"])
            connection.request("POST", "/api/runs", json.dumps({"method": "template", "query": "Say hello."}),
                               {"Content-Type": "application/json"})
            response = connection.getresponse()
            self.assertEqual(response.status, 503)
            response.read()
            connection.request("GET", "/server.py")
            response = connection.getresponse()
            self.assertEqual(response.status, 404)
            response.read()
            connection.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(3)


if __name__ == "__main__":
    unittest.main()
