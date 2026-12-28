import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from starlette.testclient import TestClient
from p2_mcp.console import app, PORT

BASE = f"http://127.0.0.1:{PORT}"


class ConsoleTests(unittest.TestCase):
    def test_real_roundtrip(self):
        with TemporaryDirectory() as tmp, patch("p2_mcp.records.ROOT", Path(tmp)):
            with TestClient(app, base_url=BASE) as client:
                self.assertIn("项目查询", client.get("/").text)
                self.assertEqual(client.get("/api/status").json()["count"], 0)
                self.assertEqual(client.post("/api/query").status_code, 403)
                client.headers.update({"origin": BASE, "x-lab":"console"})
                self.assertEqual(client.post("/api/write").status_code, 409)
                query = client.post("/api/query").json()
                self.assertEqual(query["total"], 120)
                preview = query["preview"]
                for field in ("项目数据统计报告", "P001", "120 条", "Bob", "生成时间", "统计摘要"):
                    self.assertIn(field, preview)
                self.assertLessEqual(len(preview), 1000)
                self.assertEqual(client.get("/api/status").json()["preview"], preview)
                result = client.post("/api/write").json()
                self.assertEqual(result["last"], [1,"P001","bob",preview])
                self.assertEqual([e["tool"] for e in result["events"]], ["write_report","query_data"])
                self.assertEqual(client.post("/api/write").status_code, 409)
                self.assertEqual(client.get("/api/status").json()["count"], 1)
