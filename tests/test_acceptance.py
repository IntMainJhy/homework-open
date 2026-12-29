"""端到端验收：覆盖任务书要求的七类场景与演示工作台增量接口。"""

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
from listing_review.models import Product
from listing_review.orchestrator import review
from listing_review.rules import load_snapshot
from listing_review.skills.audit import AuditLog


ROOT = Path(__file__).resolve().parents[1]
IMAGES_READY = bool(
    importlib.util.find_spec("rapidocr_onnxruntime") and importlib.util.find_spec("cv2")
)


def load(name: str) -> Product:
    path = ROOT / "examples" / name
    return Product.from_dict(json.loads(path.read_text(encoding="utf-8")))


class AcceptanceTests(unittest.TestCase):
    """按验收清单逐项验证实际后端运行结果。"""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.audit_path = Path(temporary.name) / "acceptance.jsonl"
        self.audit = AuditLog(self.audit_path)

    def run_review(self, name: str, rules: str = "rules/v2.json"):
        path = ROOT / "examples" / name
        return review(load(name), ROOT / rules, self.audit, image_root=path.parent)

    def test_normal_product_passes_all_agents(self):
        report = self.run_review("pass.json")
        self.assertEqual(report.status, "待人工终审")
        self.assertEqual(report.recommendation, "建议通过")
        self.assertEqual([result.agent for result in report.results], ["material", "copy", "category", "verifier"])
        self.assertTrue(all(not result.findings for result in report.results))

    @unittest.skipUnless(IMAGES_READY, "安装 requirements-images.txt 后运行图片素材验收")
    def test_material_hit_blocks_and_skips_following_agents(self):
        report = self.run_review("image_phone.json")
        self.assertEqual(report.status, "审核已拦截")
        self.assertEqual(report.recommendation, "建议驳回")
        self.assertEqual(len(report.results), 1)
        finding = report.results[0].findings[0]
        self.assertEqual(finding.rule_id, "MAT-001")
        # 素材坐标用于界面高亮，必须带图片编号与像素框。
        self.assertIsNotNone(finding.image_id)
        self.assertIsNotNone(finding.bbox)
        events = self.audit.read_run(report.run_id)
        skipped = {event["agent"] for event in events if event["event"] == "skipped"}
        self.assertEqual(skipped, {"copy", "category", "verifier"})

    def test_copy_and_category_defects_require_modification(self):
        report = self.run_review("modify.json")
        self.assertEqual(report.status, "待商家修改")
        self.assertEqual(report.recommendation, "建议修改")
        rules = {finding.rule_id for result in report.results for finding in result.findings}
        self.assertLessEqual({"COPY-001", "CAT-002"}, rules)

    @unittest.skipUnless(IMAGES_READY, "安装 requirements-images.txt 后运行图片素材验收")
    def test_unreadable_image_goes_to_review(self):
        report = self.run_review("image_unavailable.json")
        self.assertEqual(report.status, "待复核")
        self.assertIsNone(report.recommendation)
        self.assertEqual(len(report.results), 1)

    def test_injected_miss_is_caught_by_independent_verification(self):
        result = evaluate(
            ROOT / "evaluation" / "cases.json", ROOT / "rules" / "v2.json", self.audit,
            case_ids={"injected-copy-miss", "injected-phone-miss"},
        )
        self.assertEqual(result["passed"], result["total"])
        for outcome in result["cases"]:
            self.assertEqual(outcome["status"], "待人工终审")
            self.assertTrue(outcome["verification_rule_ids"])

    def test_human_review_is_recorded_and_traceable(self):
        report = self.run_review("pass.json")
        self.audit.record_human_review(report.run_id, "陈凌逸", "通过", "已核对原始资料与规则版本")
        events = self.audit.read_run(report.run_id)
        human = events[-1]
        self.assertEqual(human["event"], "human_review")
        self.assertEqual(human["reviewer"], "陈凌逸")
        self.assertEqual(human["rule_version"], report.rule_version)
        self.assertEqual(human["system_recommendation"], report.recommendation)
        with self.assertRaises(ValueError):
            self.audit.record_human_review(report.run_id, "陈凌逸", "通过", "")

    def test_rule_version_is_reproducible_and_traceable(self):
        first = self.run_review("pass.json", "rules/v1.json")
        second = self.run_review("pass.json", "rules/v2.json")
        self.assertEqual(first.rule_version, "1.0.0")
        self.assertEqual(second.rule_version, "2.0.0")
        self.assertNotEqual(first.rule_digest, second.rule_digest)
        self.assertEqual(first.rule_digest, load_snapshot(ROOT / "rules" / "v1.json").digest)
        self.assertEqual(second.rule_digest, load_snapshot(ROOT / "rules" / "v2.json").digest)
        for report in (first, second):
            start = self.audit.read_run(report.run_id)[0]
            self.assertEqual(start["event"], "start")
            self.assertEqual(start["rule_version"], report.rule_version)
            self.assertEqual(start["rule_digest"], report.rule_digest)


class WorkbenchTests(unittest.TestCase):
    """演示工作台增量接口：规则版本、整改重提与样例人工终审。"""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.audit_path = Path(temporary.name) / "workbench.jsonl"
        server = DemoServer(("127.0.0.1", 0), DemoRunner(self.audit_path))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def stop():
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        self.addCleanup(stop)
        self.port = server.server_address[1]

    def request(self, method, path, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=300)
        headers = {"Content-Type": "application/json"} if body is not None else {}
        try:
            connection.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_rule_versions_expose_version_and_digest(self):
        status, versions = self.request("GET", "/api/rules")
        self.assertEqual(status, 200)
        files = {item["file"]: item for item in versions}
        rule_files = {path.name for path in (ROOT / "rules").glob("*.json")}
        self.assertEqual(set(files), rule_files)
        self.assertEqual([item["file"] for item in versions if item["active"]], ["v2.json"])
        for item in versions:
            snapshot = load_snapshot(ROOT / "rules" / item["file"])
            self.assertEqual(item["version"], snapshot.rules["version"])
            self.assertEqual(item["digest"], snapshot.digest)

    def test_teaching_case_supports_human_review(self):
        status, data = self.request("POST", "/api/run", {"case": "modify"})
        self.assertEqual(status, 200)
        run_id = data["report"]["run_id"]
        self.assertEqual(data["report"]["status"], "待商家修改")

        blocked = self.request("POST", f"/api/runs/{run_id}/human-review", {
            "reviewer": "陈凌逸", "decision": "通过", "reason": "尝试直接通过",
        })
        self.assertEqual(blocked[0], 400)

        status, result = self.request("POST", f"/api/runs/{run_id}/human-review", {
            "reviewer": "陈凌逸", "decision": "要求修改", "reason": "命中极限词与必填属性缺失",
        })
        self.assertEqual(status, 200, result)
        self.assertEqual(result["human_review"]["decision"], "要求修改")
        self.assertEqual(result["events"][-1]["event"], "human_review")

        again = self.request("POST", f"/api/runs/{run_id}/human-review", {
            "reviewer": "陈凌逸", "decision": "驳回", "reason": "重复登记",
        })
        self.assertEqual(again[0], 400)
        self.assertEqual(self.request("POST", "/api/runs/not-a-run/human-review", {
            "reviewer": "陈凌逸", "decision": "驳回", "reason": "编号无效",
        })[0], 400)
        self.assertEqual(self.request("POST", "/api/runs/00000000-0000-0000-0000-000000000000/human-review", {
            "reviewer": "陈凌逸", "decision": "驳回", "reason": "运行不存在",
        })[0], 404)

    @unittest.skipUnless(IMAGES_READY, "安装 requirements-images.txt 后运行整改重提验收")
    def test_resubmission_keeps_history_and_reuses_images(self):
        image = base64.b64encode((ROOT / "examples/materials/phone.png").read_bytes()).decode()
        payload = {
            "title": "全网第一陶瓷杯", "description": "日常饮水", "category": "家居",
            "price": 39.9, "attributes": {"材质": "陶瓷"}, "images": [image],
        }
        status, first = self.request("POST", "/api/products", payload)
        self.assertEqual(status, 201, first)
        self.assertEqual(first["status"], "审核已拦截")
        self.assertIsNone(first["resubmitted_from"])

        status, second = self.request("POST", f"/api/products/{first['id']}/resubmit", {
            "title": "简约陶瓷杯", "attributes": {"材质": "陶瓷", "尺寸": "10cm"},
        })
        self.assertEqual(status, 201, second)
        self.assertEqual(second["resubmitted_from"], first["id"])
        self.assertNotEqual(second["report"]["run_id"], first["report"]["run_id"])
        self.assertEqual(second["product"]["title"], "简约陶瓷杯")
        self.assertEqual(second["product"]["images"][0]["image_id"], "image-1")
        self.assertEqual([item["id"] for item in second["history"]], [second["id"], first["id"]])

        # 原图含手机号，沿用图片后仍应被素材门禁拦截。
        self.assertEqual(second["report"]["recommendation"], "建议驳回")
        status, listing = self.request("GET", "/api/products")
        self.assertEqual(status, 200)
        self.assertEqual({item["id"] for item in listing}, {first["id"], second["id"]})
        self.assertTrue(all("history" not in item and "events" not in item for item in listing))

        status, invalid = self.request("POST", f"/api/products/{first['id']}/resubmit", {"images": ["not-an-image"]})
        self.assertEqual(status, 400)
        self.assertTrue(invalid["error"])


if __name__ == "__main__":
    unittest.main()
