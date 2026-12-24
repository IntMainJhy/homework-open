import base64
import http.client
import importlib.util
import json
import tempfile
import threading
import unittest
from pathlib import Path

from listing_review.demo.server import DemoRunner, DemoServer
from listing_review.evaluate import evaluate
from listing_review.skills.audit import AuditLog


ROOT = Path(__file__).resolve().parents[1]


class DemoTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.audit_path = Path(temporary.name) / "demo-audit.jsonl"

    def start_server(self):
        server = DemoServer(("127.0.0.1", 0), DemoRunner(self.audit_path))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def stop():
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        self.addCleanup(stop)
        return server.server_address[1]

    def request(self, port, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def test_http_demo_serves_static_files_and_actual_review(self):
        port = self.start_server()
        status, html = self.request(port, "GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"static/app.js", html)

        for path in (
            "/static/styles.css", "/static/app.js", "/materials/clean.png",
            "/static/art/basalt-landscape.jpg", "/static/art/lava-vein.jpg",
            "/static/fonts/inter.woff2", "/static/fonts/playfair-display.woff2", "/static/fonts/jetbrains-mono.woff2",
        ):
            status, content = self.request(port, "GET", path)
            self.assertEqual(status, 200, path)
            self.assertTrue(content)
        status, _ = self.request(port, "GET", "/materials/../rules/v2.json")
        self.assertEqual(status, 404)

        status, content = self.request(port, "GET", "/api/cases")
        self.assertEqual(status, 200)
        cases = json.loads(content)
        self.assertEqual(len(cases), 7)
        self.assertIn("injected-initial-ocr-miss", {case["id"] for case in cases})

        headers = {"Content-Type": "application/json"}
        for invalid in ([], {"case": "unknown"}, {"case": 1}):
            status, content = self.request(port, "POST", "/api/run", json.dumps(invalid), headers)
            self.assertEqual(status, 400)
            self.assertTrue(json.loads(content)["error"])

        status, content = self.request(port, "POST", "/api/run", json.dumps({"case": "modify"}), headers)
        self.assertEqual(status, 200)
        response = json.loads(content)
        report = response["report"]
        self.assertEqual(report["recommendation"], "建议修改")
        self.assertEqual(len(report["results"]), 4)
        self.assertEqual(response["events"][-1]["run_id"], report["run_id"])
        self.assertEqual(response["events"][-1]["event"], "final")
        self.assertIsNone(response["evaluation"])

    @unittest.skipUnless(
        importlib.util.find_spec("rapidocr_onnxruntime") and importlib.util.find_spec("cv2"),
        "安装图片检测依赖后运行商家提交流程测试",
    )
    def test_merchant_submission_review_and_catalog(self):
        port = self.start_server()
        headers = {"Content-Type": "application/json"}
        status, data = self.request(port, "GET", "/api/config")
        self.assertEqual(status, 200)
        self.assertIn("家居", json.loads(data)["categories"])
        image = base64.b64encode((ROOT / "examples/materials/product-cup.jpg").read_bytes()).decode()
        payload = {
            "title": "简约陶瓷马克杯", "description": "日常饮水", "category": "家居",
            "price": 39.9, "attributes": {"材质": "陶瓷", "尺寸": "10cm"}, "images": [image],
        }
        status, data = self.request(port, "POST", "/api/products", json.dumps({**payload, "images": ["not an image"]}), headers)
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(self.request(port, "GET", "/api/products")[1]), [])
        status, data = self.request(port, "POST", "/api/products", json.dumps(payload), headers)
        self.assertEqual(status, 201, data)
        record = json.loads(data)
        self.assertEqual(record["status"], "待人工终审")
        self.assertEqual(record["report"]["recommendation"], "建议通过")
        self.assertIsNone(record["human_review"])
        self.assertEqual(len(record["report"]["results"]), 4)
        identifier = record["id"]
        image_url = record["product"]["images"][0]["url"]
        self.assertEqual(self.request(port, "GET", image_url), (200, base64.b64decode(image)))
        review_url = f"/api/products/{identifier}/human-review"
        human = {"reviewer": "审核员", "decision": "通过", "reason": "核查原始图片与资料"}
        status, data = self.request(port, "POST", review_url, json.dumps(human), headers)
        self.assertEqual(status, 200, data)
        self.assertEqual(json.loads(data)["status"], "人工通过")
        self.assertEqual(json.loads(data)["events"][-1]["event"], "human_review")
        self.assertEqual(self.request(port, "POST", review_url, json.dumps(human), headers)[0], 400)
        # 新的 Runner 从磁盘及审计日志读取同一商品状态。
        stored = DemoRunner(self.audit_path).products.list_products()
        self.assertEqual(stored[0]["id"], identifier)
        self.assertEqual(stored[0]["status"], "人工通过")
        self.assertEqual(self.request(port, "GET", f"/api/products/{identifier}")[0], 200)
        self.assertEqual(self.request(port, "GET", f"/uploads/{identifier}/product.json")[0], 404)
        phone = base64.b64encode((ROOT / "examples/materials/phone.png").read_bytes()).decode()
        status, data = self.request(port, "POST", "/api/products", json.dumps({**payload, "images": [phone]}), headers)
        self.assertEqual(status, 201, data)
        blocked = json.loads(data)
        self.assertEqual(blocked["status"], "审核已拦截")
        self.assertEqual(blocked["report"]["recommendation"], "建议驳回")
        self.assertEqual(self.request(port, "POST", f"/api/products/{blocked['id']}/human-review", json.dumps(human), headers)[0], 400)
        self.assertEqual(len(json.loads(self.request(port, "GET", "/api/products")[1])), 2)

    def test_evaluation_case_filter(self):
        manifest = ROOT / "evaluation" / "cases.json"
        rules = ROOT / "rules" / "v2.json"
        audit = AuditLog(self.audit_path)
        result = evaluate(manifest, rules, audit, case_ids={"structured-pass"})
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["passed"], 1)
        self.assertEqual(result["cases"][0]["id"], "structured-pass")
        with self.assertRaises(ValueError):
            evaluate(manifest, rules, audit, case_ids={"missing"})

    def test_demo_displays_evaluation_actual_result_even_if_expected_result_not_met(self):
        runner = DemoRunner(self.audit_path, self.audit_path.parent / "missing-rules.json")
        result = runner.run_case("injected-initial-ocr-miss")
        self.assertEqual(result["report"]["status"], "待复核")
        self.assertFalse(result["evaluation"]["passed"])
        self.assertEqual(result["events"][-1]["event"], "final")

    @unittest.skipUnless(
        importlib.util.find_spec("rapidocr_onnxruntime") and importlib.util.find_spec("cv2"),
        "安装 requirements-images.txt 可运行实际图片演示测试",
    )
    def test_demo_runs_single_injected_ocr_case(self):
        runner = DemoRunner(self.audit_path)
        result = runner.run_case("injected-initial-ocr-miss")
        self.assertTrue(result["evaluation"]["passed"])
        self.assertEqual(result["report"]["status"], "待人工终审")
        self.assertEqual(result["report"]["results"][0]["decision"], "通过")
        self.assertEqual(result["report"]["results"][-1]["decision"], "驳回")
        self.assertTrue(any(event["event"] == "verification_compared" for event in result["events"]))


if __name__ == "__main__":
    unittest.main()
