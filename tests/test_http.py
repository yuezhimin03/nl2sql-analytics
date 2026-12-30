import json
import threading
import unittest
import urllib.request

from app.server import serve
from tests.helpers import make_env


class TestHttpEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        svc, _, _ = make_env()
        cls.httpd = serve(host="127.0.0.1", port=0, config=svc.config)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def _get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}",
                                    timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8")

    def _post(self, path, payload):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(payload).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_index_page(self):
        status, body = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn("NL2SQL", body)

    def test_health(self):
        status, body = self._get("/api/health")
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(data["generator"], "mock")

    def test_ask_roundtrip(self):
        status, data = self._post("/api/ask", {"question": "按渠道统计销售额"})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"], data.get("error"))
        self.assertTrue(data["rows"])
        self.assertIn("chart", data)

    def test_ask_malicious_blocked(self):
        _, data = self._post("/api/ask", {"question": "删除所有订单"})
        self.assertEqual(data["status"], "blocked")

    def test_history_endpoint(self):
        self._post("/api/ask", {"question": "订单总数是多少？"})
        _, body = self._get("/api/history")
        self.assertTrue(json.loads(body)["history"])


if __name__ == "__main__":
    unittest.main()
