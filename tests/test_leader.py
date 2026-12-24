import importlib.util
import json
import threading
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from listing_review.agents.material import run as run_material
from listing_review.image_evidence import prepare_images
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

    def test_output_contract_checks_rule_registry_and_source_positions(self):
        context = {"title": "全网第一", "description": "测试"}
        rules = load_snapshot(RULES).rules
        for rule_id, location in (("COPY-999", "title:0"), ("COPY-001", "title:99"), ("COPY-001", "title:invalid")):
            with self.subTest(rule=rule_id, location=location), self.assertRaises(ValueError):
                result = AgentResult("copy", Decision.MODIFY, (
                    Finding(rule_id, location, "全网第一", "模拟错误输出"),
                ), "需修改")
                validate_result(result, "copy", ("title", "description"), ("COPY-",), context=context, rules=rules)

        image_context = {"images": [{"image_id": "main", "ocr_text": "", "width": 100, "height": 100}]}
        for finding in (
            Finding("MAT-002", "images[3].qr_detected", "二维码", "位置错误"),
            Finding("MAT-002", "images[0].qr_detected", "二维码", "图片标识错误", "detail"),
            Finding("MAT-002", "images[0].qr_detected", "二维码", "坐标错误", "main", (0, 0, 120, 100)),
        ):
            with self.subTest(finding=finding), self.assertRaises(ValueError):
                result = AgentResult("material", Decision.REJECT, (finding,), "素材违规")
                validate_result(result, "material", ("images",), ("MAT-",), context=image_context, rules=rules)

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

    def test_initial_image_scan_timeout_fails_closed(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def slow(*args):
            release.wait()
            return []

        with patch("listing_review.orchestrator.prepare_images", side_effect=slow):
            report = self.review("pass.json", scan_timeout=0.05)
        self.assertEqual(report.status, "待复核")
        self.assertIsNone(report.recommendation)
        self.assertFalse(report.results)
        events = self.audit.read_run(report.run_id)
        self.assertTrue(any(event.get("phase") == "material_gate" and event.get("error_type") == "TimeoutError" for event in events))

    def test_verification_scan_timeout_routes_to_human(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def slow(*args):
            release.wait()
            return []

        initial = prepare_images(self.load("pass.json").images, load_snapshot(RULES), ROOT / "examples")
        calls = 0

        def scan(*args):
            nonlocal calls
            calls += 1
            return initial if calls == 1 else slow(*args)

        with patch("listing_review.orchestrator.prepare_images", side_effect=scan):
            report = self.review("pass.json", scan_timeout=0.05)
        self.assertEqual(report.status, "待人工终审")
        self.assertEqual(len(report.results), 3)
        self.assertTrue(any(event.get("phase") == "verification" and event.get("error_type") == "TimeoutError" for event in self.audit.read_run(report.run_id)))

    def test_image_content_change_between_scans_blocks_verification(self):
        initial = prepare_images(self.load("pass.json").images, load_snapshot(RULES), ROOT / "examples")
        initial[0]["image_sha256"] = "a" * 64
        changed = [{**initial[0], "image_sha256": "b" * 64}]
        with patch("listing_review.orchestrator.prepare_images", side_effect=[initial, changed]):
            report = self.review("pass.json")
        self.assertEqual(report.status, "待人工终审")
        self.assertIsNone(report.recommendation)
        self.assertEqual(len(report.results), 3)
        self.assertTrue(any(event["event"] == "input_changed" for event in self.audit.read_run(report.run_id)))

    def test_verification_rescans_original_evidence_after_initial_ocr_miss(self):
        first = prepare_images(self.load("pass.json").images, load_snapshot(RULES), ROOT / "examples")
        first[0]["image_id"] = "main-1"
        first[0]["image_sha256"] = "f" * 64
        second = [{**first[0], "ocr_text": "138-0000-0000"}]
        calls = []

        def collect(images, snapshot, root):
            if images != self.load("image_pass.json").images:
                raise AssertionError("复核未收到原始图片输入")
            calls.append(images)
            return first if len(calls) == 1 else second

        with patch("listing_review.orchestrator.prepare_images", side_effect=collect):
            report = self.review("image_pass.json")
        self.assertEqual(len(calls), 2)
        self.assertEqual(report.results[0].decision, Decision.PASS)
        self.assertEqual(report.results[-1].decision, Decision.REJECT)
        self.assertEqual(report.status, "待人工终审")
        events = self.audit.read_run(report.run_id)
        self.assertTrue(any(event["event"] == "verification_input_prepared" for event in events))
        comparison = next(event for event in events if event["event"] == "verification_compared")
        self.assertEqual(comparison["verification_only"][0]["rule_id"], "MAT-001")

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
