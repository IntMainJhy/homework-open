import importlib.util
import json
import threading
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from listing_review.agents.material import run as run_material
from listing_review.models import AgentResult, Decision, Finding, Product
from listing_review.orchestrator import AGENTS, review
from listing_review.rules import load_snapshot
from listing_review.skills.audit import AuditLog
from listing_review.skills.contracts import Delegation, validate_contract, validate_result


ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "rules/v2.json"


class LeaderTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.audit = AuditLog(Path(temporary.name) / "audit.jsonl")

    def load(self, name):
        return Product.from_dict(json.loads((ROOT / "examples" / name).read_text(encoding="utf-8")))

    def review(self, name, agents=None, **options):
        return review(self.load(name), RULES, self.audit, agents, image_root=ROOT / "examples", **options)

    def test_actual_early_stop_and_audit_skipped_steps(self):
        executed = []

        def forbidden(context, rules):
            executed.append(True)
            raise AssertionError("素材门禁命中后不应派发")

        agents = {**AGENTS, "copy": forbidden, "category": forbidden, "verifier": forbidden}
        report = self.review("sensitive.json", agents)
        self.assertEqual(report.recommendation, "建议驳回")
        self.assertFalse(executed)
        events = self.audit.read_run(report.run_id)
        self.assertEqual([event["agent"] for event in events if event["event"] == "skipped"], ["copy", "category", "verifier"])
        dispatch = next(event for event in events if event["event"] == "dispatch")
        self.assertEqual(dispatch["permissions"], ["images"])
        for field in ("goal", "input", "permissions", "expected_output", "completion_criteria", "failure_behavior"):
            self.assertIn(field, dispatch)
        self.assertEqual(dispatch["rule_digest"], report.rule_digest)
        self.assertEqual(dispatch["input"]["snapshot"]["images"][0]["ocr_text"], "演示号码 138****0000")
        self.assertNotIn("138-0000-0000", self.audit.path.read_text(encoding="utf-8"))

    def test_phone_variants_and_partial_evidence(self):
        snapshot = load_snapshot(RULES)
        for number in ("１３８－００００－００００", "1 3 8 0000 0000", "138\n0000\n0000"):
            with self.subTest(number=number):
                result = run_material({
                    "images": [{"image_id": "detail", "ocr_text": number, "qr_detected": None, "labels": [], "scan_status": "partial"}]
                }, snapshot.rules)
                self.assertEqual(result.decision, Decision.REJECT)
                self.assertEqual(result.findings[0].matched, "138****0000")
        result = run_material({
            "images": [{"ocr_text": "138****0000", "qr_detected": False, "labels": [], "scan_status": "complete"}]
        }, snapshot.rules)
        self.assertEqual(result.decision, Decision.PASS)

    def test_empty_and_incomplete_evidence_are_pending(self):
        product = self.load("pass.json")
        for images in ([], [{"ocr_text": "", "qr_detected": None, "labels": [], "scan_status": "complete"}]):
            with self.subTest(images=images):
                report = review(replace(product, images=images), RULES, self.audit)
                self.assertIsNone(report.recommendation)
                self.assertEqual(report.status, "待复核")
                self.assertEqual(len(report.results), 1)

    def test_verifier_gets_original_evidence_without_draft_fields(self):
        product = self.load("pass.json")
        product.images[0]["draft_result"] = "伪造出稿结果"
        product.images[0]["agent_reason"] = "不得进入复核"
        agents = dict(AGENTS)

        def material(context, rules):
            result = AGENTS["material"](context, rules)
            context["images"][0]["ocr_text"] = "被初审修改的内容"
            rules["version"] = "fake"
            return result

        def verify(context, rules):
            if set(context) != {"images", "title", "description"}:
                raise AssertionError("复核收到越权字段")
            if context["images"][0]["ocr_text"] != "陶瓷马克杯":
                raise AssertionError("复核原始证据被初审修改")
            if "draft_result" in context["images"][0] or "agent_reason" in context["images"][0]:
                raise AssertionError("复核收到了出稿信息")
            if rules["version"] != "2.0.0":
                raise AssertionError("复核规则被初审修改")
            return AGENTS["verifier"](context, rules)

        agents["material"], agents["verifier"] = material, verify
        report = review(product, RULES, self.audit, agents)
        self.assertEqual(report.recommendation, "建议通过")
        self.assertEqual(len(report.results), 4)

    def test_contract_requires_six_nonempty_fields(self):
        contract = Delegation("扫描", {"images": []}, ("images",), "AgentResult", "可追溯", "待复核")
        validate_contract(contract, ("images",))
        for field in ("goal", "expected_output", "completion_criteria", "failure_behavior"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_contract(replace(contract, **{field: "  "}), ("images",))
        with self.assertRaises(ValueError):
            validate_contract(replace(contract, context={}), ("images",))

    def test_output_contract_disallows_out_of_scope_evidence(self):
        invalid = AgentResult("copy", Decision.MODIFY, (
            Finding("COPY-001", "images[0]", "全网第一", "位置越权"),
        ), "存在命中")
        with self.assertRaises(ValueError):
            validate_result(invalid, "copy", ("title", "description"), ("COPY-",))
        agents = {**AGENTS, "copy": lambda context, rules: invalid}
        report = self.review("pass.json", agents)
        self.assertIsNone(report.recommendation)
        self.assertEqual(report.status, "待复核")

    def test_copy_timeout_downgrades_without_running_later_agents(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def slow(context, rules):
            release.wait()
            return AgentResult("copy", Decision.PASS, (), "过期结果")

        agents = {**AGENTS, "copy": slow}
        report = self.review("pass.json", agents, agent_timeout=0.05)
        self.assertEqual(report.status, "待复核")
        self.assertEqual(len(report.results), 1)
        events = self.audit.read_run(report.run_id)
        self.assertTrue(any(event.get("error_type") == "TimeoutError" for event in events))
        self.assertFalse(any(event.get("agent") == "category" and event["event"] == "dispatch" for event in events))

    def test_verifier_failure_routes_to_human(self):
        def fail(context, rules):
            raise RuntimeError("模拟异常")

        report = self.review("pass.json", {**AGENTS, "verifier": fail})
        self.assertEqual(report.status, "待人工终审")
        self.assertIsNone(report.recommendation)
        self.assertEqual(len(report.results), 3)

    def test_verification_difference_is_recorded(self):
        agents = {**AGENTS, "copy": lambda context, rules: AgentResult("copy", Decision.PASS, (), "植入漏判")}
        report = self.review("modify.json", agents)
        events = self.audit.read_run(report.run_id)
        comparison = next(event for event in events if event["event"] == "verification_compared")
        self.assertFalse(comparison["consistent"])
        self.assertEqual(comparison["verification_only"][0]["rule_id"], "COPY-001")
        self.assertEqual(report.status, "待人工终审")

    def test_rule_snapshot_detects_template_change_and_fails_missing_file(self):
        temporary = Path(self.audit.path.parent)
        rules = json.loads(RULES.read_text(encoding="utf-8"))
        path = temporary / "rules.json"
        path.write_text(json.dumps(rules), encoding="utf-8")
        template = temporary / rules["material"]["label_templates"][0]["path"]
        template.parent.mkdir()
        template.write_bytes((RULES.parent / "templates/demo_prohibited.png").read_bytes())
        before = load_snapshot(path)
        template.write_bytes(template.read_bytes() + b"modified")
        after = load_snapshot(path)
        self.assertEqual(before.rules["version"], after.rules["version"])
        self.assertNotEqual(before.digest, after.digest)
        template.unlink()
        report = review(self.load("pass.json"), path, self.audit)
        self.assertEqual(report.status, "待复核")
        self.assertIsNone(report.rule_version)

    def test_human_review_records_decision_without_changing_system_report(self):
        report = self.review("pass.json")
        signed = self.audit.record_human_review(report.run_id, "demo-reviewer", "通过", "核对原始资料完成")
        self.assertEqual(signed["decision"], "通过")
        self.assertEqual(signed["rule_digest"], report.rule_digest)
        events = self.audit.read_run(report.run_id)
        self.assertEqual(events[-1]["event"], "human_review")
        self.assertEqual(events[-2]["report"]["status"], "待人工终审")
        with self.assertRaises(ValueError):
            self.audit.record_human_review("unknown", "demo-reviewer", "通过", "测试")

    def test_missing_local_image_does_not_trust_declared_safe_fields(self):
        product = self.load("image_unavailable.json")
        product.images[0].update(ocr_text="", qr_detected=False, labels=[], scan_status="complete")
        report = review(product, RULES, self.audit, image_root=ROOT / "examples")
        self.assertEqual(report.status, "待复核")
        self.assertIsNone(report.recommendation)

    @unittest.skipUnless(importlib.util.find_spec("rapidocr_onnxruntime") and importlib.util.find_spec("cv2"), "安装 requirements-images.txt 可执行真实图片测试")
    def test_real_images_ocr_qr_template_and_clean(self):
        cases = (
            ("image_pass.json", None), ("image_phone.json", "MAT-001"),
            ("image_qr.json", "MAT-002"), ("image_mark.json", "MAT-003"),
        )
        for name, rule_id in cases:
            with self.subTest(name=name):
                report = self.review(name)
                if rule_id is None:
                    self.assertEqual(report.recommendation, "建议通过")
                    self.assertEqual(len(report.results), 4)
                else:
                    self.assertEqual(report.recommendation, "建议驳回")
                    self.assertEqual(len(report.results), 1)
                    finding = next(f for f in report.results[0].findings if f.rule_id == rule_id)
                    self.assertIsNotNone(finding.bbox)
                    self.assertIsNotNone(finding.image_id)


if __name__ == "__main__":
    unittest.main()
