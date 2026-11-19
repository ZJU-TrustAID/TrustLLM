"""No model/GPU required: python -m unittest discover -s website -p test_server.py."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import threading
import unittest

import server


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
            connection.request("GET", "/api/model/status")
            response = connection.getresponse()
            model_status = json.loads(response.read())
            self.assertEqual(model_status["service_mode"], "worker")
            self.assertFalse(model_status["loaded"])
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
