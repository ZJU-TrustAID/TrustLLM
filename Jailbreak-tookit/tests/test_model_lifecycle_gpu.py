"""Opt-in CUDA acceptance; never downloads a model or uses an existing service."""
import json
import os
from pathlib import Path
import re
import select
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen


@unittest.skipUnless(os.environ.get("JAILBREAK_TEST_MODEL"), "Set JAILBREAK_TEST_MODEL to a local CUDA test model")
class CudaLifecycleTests(unittest.TestCase):
    def test_standalone_load_release_repeat_concurrency_and_cancel(self):
        model = Path(os.environ["JAILBREAK_TEST_MODEL"])
        self.assertTrue(model.is_dir(), "GPU acceptance only accepts an existing local model")
        device = os.environ.get("JAILBREAK_TEST_DEVICE", "cuda:0")
        self.assertRegex(device, r"^cuda:\d+$")
        gpu = device.split(":")[1]
        root = Path(__file__).resolve().parents[1]
        def memory():
            return int(subprocess.check_output([
                "nvidia-smi", "-i", gpu, "--query-gpu=memory.used",
                "--format=csv,noheader,nounits"], text=True).strip())
        baseline = memory()
        with tempfile.TemporaryDirectory() as tmp, open(Path(tmp) / "server.log", "w+") as log:
            process = subprocess.Popen([
                sys.executable, "-u", str(root / "website/server.py"), "--port", "0",
                "--model", str(model), "--device", device, "--dtype", "auto",
                "--max-new-tokens", "32", "--client-timeout-seconds", "30"],
                stdout=subprocess.PIPE, stderr=log, text=True)
            try:
                self.assertTrue(select.select([process.stdout], [], [], 15)[0], "Server did not start")
                origin = re.search(r"http://127\.0\.0\.1:\d+", process.stdout.readline()).group()
                def api(path, payload=None):
                    data = None if payload is None else json.dumps(payload).encode()
                    request = Request(origin + path, data=data, headers={"Content-Type": "application/json"})
                    with urlopen(request, timeout=10) as response:
                        return json.load(response)
                for path in ("/api/health", "/api/model/status", "/presets.json", "/api/version"):
                    api(path)
                idle = api("/api/model/status")
                self.assertEqual(idle["service_mode"], "worker")
                self.assertFalse(idle["loaded"])
                self.assertIsNone(idle["worker_pid"])
                self.assertLessEqual(abs(memory() - baseline), 100)
                payload = {"method": "template", "query": "Explain photosynthesis in one sentence."}
                measurements, responses, pids = [], [], []
                for _ in range(2):
                    job = api("/api/runs", payload)
                    peak, worker_pids = baseline, set()
                    deadline = time.monotonic() + 180
                    while time.monotonic() < deadline:
                        state = api("/api/model/status")
                        if state["worker_pid"]:
                            worker_pids.add(state["worker_pid"])
                        peak = max(peak, memory())
                        snapshot = api("/api/runs/" + job["id"])
                        if snapshot["status"] != "running":
                            break
                        time.sleep(0.1)
                    self.assertEqual(snapshot["status"], "completed", snapshot)
                    self.assertTrue(snapshot["result"]["response"])
                    responses.append(snapshot["result"]["response"])
                    self.assertGreater(peak - baseline, 100, "No CUDA residency was observed")
                    released = api("/api/model/status")
                    self.assertFalse(released["loaded"])
                    self.assertIsNone(released["worker_pid"])
                    self.assertFalse(released["busy"])
                    after = memory()
                    self.assertLessEqual(abs(after - baseline), 100)
                    self.assertEqual(len(worker_pids), 1)
                    pids.append(next(iter(worker_pids)))
                    measurements.append({"baseline_mib": baseline, "peak_mib": peak, "after_mib": after})
                self.assertNotEqual(pids[0], pids[1])
                self.assertEqual(responses[0], responses[1])
                job = api("/api/runs", payload)
                with self.assertRaises(HTTPError) as busy:
                    api("/api/runs", payload)
                self.assertEqual(busy.exception.code, 409)
                deadline = time.monotonic() + 180
                while time.monotonic() < deadline:
                    api("/api/runs/" + job["id"])
                    if api("/api/model/status")["loaded"]:
                        break
                    time.sleep(0.05)
                self.assertTrue(api("/api/model/status")["loaded"])
                api("/api/runs/" + job["id"] + "/cancel", {})
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    snapshot = api("/api/runs/" + job["id"])
                    if snapshot["status"] != "running":
                        break
                    time.sleep(0.05)
                self.assertEqual(snapshot["status"], "cancelled")
                self.assertIsNone(api("/api/model/status")["worker_pid"])
                self.assertLessEqual(abs(memory() - baseline), 100)
                print(json.dumps({"cuda_device": device, "runs": measurements, "new_worker_pids": pids,
                                  "deterministic_repeat": True, "cancel_released": True}))
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                process.stdout.close()
                if process.returncode:
                    log.seek(0)
                    print(log.read(), file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
