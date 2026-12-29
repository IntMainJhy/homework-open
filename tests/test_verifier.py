import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from listing_review.agents.copy import run as run_copy
from listing_review.agents.material import run as run_material
from listing_review.agents.verifier import run as run_verifier
from listing_review.image_evidence import prepare_images
from listing_review.models import AgentResult, Decision, Product
from listing_review.orchestrator import AGENTS, review
from listing_review.rules import load_snapshot
from listing_review.skills.audit import AuditLog
from listing_review.skills.copy import inspect_copy
from listing_review.skills.verifier import inspect_independently


ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "rules/v2.json"


def _clean_image(**overrides):
    image = {
        "image_id": "main",
        "ocr_text": "陶瓷马克杯",
        "qr_detected": False,
        "labels": [],
        "scan_status": "complete",
    }
    image.update(overrides)
    return image


def _context(**overrides):
    context = {
        "images": [_clean_image()],
        "title": "简约陶瓷马克杯",
        "description": "适合日常饮水，容量 350mL。",
    }
    context.update(overrides)
    return context


class VerifierTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.audit = AuditLog(Path(temporary.name) / "audit.jsonl")
        self.rules = load_snapshot(RULES).rules

    def load(self, name):
        return Product.from_dict(json.loads((ROOT / "examples" / name).read_text(encoding="utf-8")))

    def review(self, name, agents=None, **options):
        return review(self.load(name), RULES, self.audit, agents, image_root=ROOT / "examples", **options)

    def test_normal_agreement_passes_without_findings(self):
        result = run_verifier(_context(), self.rules)
        self.assertEqual(result.decision, Decision.PASS)
        self.assertEqual(result.findings, ())
        report = self.review("pass.json")
        self.assertEqual(report.results[-1].decision, Decision.PASS)
        self.assertEqual(report.recommendation, "建议通过")

    def test_copy_scan_matches_copy_module_locations(self):
        context = _context(title="全网第一家居杯", description="本品包治百病，包治百病。")
        copy_findings = inspect_copy({"title": context["title"], "description": context["description"]}, self.rules)
        verifier_findings, complete = inspect_independently(context, self.rules)
        self.assertTrue(complete)
        copy_keys = {(item.rule_id, item.location, item.matched) for item in copy_findings}
        verifier_copy = {
            (item.rule_id, item.location, item.matched)
            for item in verifier_findings if item.rule_id.startswith("COPY-")
        }
        self.assertEqual(copy_keys, verifier_copy)
        self.assertEqual(run_copy({"title": context["title"], "description": context["description"]}, self.rules).decision, Decision.MODIFY)
        self.assertEqual(run_verifier(context, self.rules).decision, Decision.MODIFY)

    def test_missed_copy_violation_is_caught(self):
        agents = {**AGENTS, "copy": lambda context, rules: AgentResult("copy", Decision.PASS, (), "植入漏判")}
        report = self.review("modify.json", agents)
        verification = report.results[-1]
        self.assertEqual(verification.decision, Decision.MODIFY)
        self.assertEqual(verification.findings[0].rule_id, "COPY-001")
        self.assertEqual(verification.findings[0].location, "title:0")
        self.assertEqual(report.status, "待人工终审")

    def test_missed_phone_is_caught(self):
        agents = {**AGENTS, "material": lambda context, rules: AgentResult("material", Decision.PASS, (), "植入漏判")}
        report = self.review("sensitive.json", agents)
        verification = report.results[-1]
        self.assertEqual(verification.decision, Decision.REJECT)
        self.assertEqual(verification.findings[0].rule_id, "MAT-001")
        self.assertEqual(verification.findings[0].matched, "138****0000")
        self.assertEqual(report.status, "待人工终审")

    def test_phone_variants_fullwidth_space_hyphen_and_linebreak(self):
        samples = (
            "１３８－００００－００００",
            "1 3 8 0000 0000",
            "138-0000-0000",
            "138\n0000\n0000",
            "138 0000 0000",
        )
        for number in samples:
            with self.subTest(number=number):
                result = run_verifier(_context(images=[_clean_image(ocr_text=number)]), self.rules)
                self.assertEqual(result.decision, Decision.REJECT)
                self.assertEqual(result.findings[0].rule_id, "MAT-001")
                self.assertEqual(result.findings[0].matched, "138****0000")
                self.assertTrue(result.findings[0].location.startswith("images[0].ocr_text:"))

    def test_missed_qr_code_is_caught(self):
        agents = {**AGENTS, "material": lambda context, rules: AgentResult("material", Decision.PASS, (), "植入漏判")}
        report = self.review("verifier_qr.json", agents)
        verification = report.results[-1]
        self.assertEqual(verification.decision, Decision.REJECT)
        self.assertEqual(verification.findings[0].rule_id, "MAT-002")
        self.assertEqual(report.status, "待人工终审")

    def test_missed_logo_is_caught(self):
        agents = {**AGENTS, "material": lambda context, rules: AgentResult("material", Decision.PASS, (), "植入漏判")}
        report = self.review("verifier_label.json", agents)
        verification = report.results[-1]
        self.assertEqual(verification.decision, Decision.REJECT)
        self.assertTrue(any(finding.rule_id == "MAT-003" for finding in verification.findings))
        self.assertEqual(report.status, "待人工终审")

    def test_first_pass_ocr_miss_is_caught_on_rescan(self):
        first = prepare_images(self.load("image_pass.json").images, load_snapshot(RULES), ROOT / "examples")
        first[0]["image_sha256"] = "f" * 64
        second = [{**first[0], "ocr_text": "联系电话 138-0000-0000", "scan_status": "complete"}]
        calls = []

        def collect(images, snapshot, root):
            calls.append(images)
            return first if len(calls) == 1 else second

        with patch("listing_review.orchestrator.prepare_images", side_effect=collect):
            report = self.review("image_pass.json")
        self.assertEqual(report.results[0].decision, Decision.PASS)
        self.assertEqual(report.results[-1].decision, Decision.REJECT)
        self.assertEqual(report.results[-1].findings[0].rule_id, "MAT-001")
        self.assertEqual(report.status, "待人工终审")

    def test_incomplete_scan_returns_review(self):
        result = run_verifier(_context(images=[_clean_image(scan_status="partial", qr_detected=None)]), self.rules)
        self.assertEqual(result.decision, Decision.REVIEW)
        self.assertEqual(result.findings, ())

    def test_confirmed_risk_kept_when_scan_also_incomplete(self):
        result = run_verifier(_context(images=[
            _clean_image(ocr_text="138-0000-0000"),
            _clean_image(image_id="detail", scan_status="partial", qr_detected=None, ocr_text=None),
        ]), self.rules)
        self.assertEqual(result.decision, Decision.REJECT)
        self.assertEqual(result.findings[0].rule_id, "MAT-001")
        self.assertIn("已保留确认证据", result.reason)

    def test_missing_copy_returns_review(self):
        result = run_verifier(_context(title="  ", description=""), self.rules)
        self.assertEqual(result.decision, Decision.REVIEW)

    def test_context_overreach_is_rejected_without_using_draft_fields(self):
        context = _context()
        context["draft_reason"] = "初审建议驳回"
        context["findings"] = [{"rule_id": "MAT-001"}]
        context["audit"] = [{"event": "draft_generated"}]
        result = run_verifier(context, self.rules)
        self.assertEqual(result.decision, Decision.REVIEW)
        self.assertEqual(result.findings, ())
        self.assertIn("越权", result.reason)

        dirty = _context(title="全网第一家居杯")
        dirty["copy_result"] = "通过"
        overreach = run_verifier(dirty, self.rules)
        self.assertEqual(overreach.decision, Decision.REVIEW)
        self.assertEqual(overreach.findings[0].rule_id, "COPY-001")

    def test_verifier_dispatch_excludes_first_review_records(self):
        captured = {}

        def verify(context, rules):
            captured["fields"] = set(context)
            captured["rules_version"] = rules["version"]
            self.assertNotIn("reason", context)
            self.assertNotIn("findings", context)
            self.assertNotIn("audit", context)
            return AGENTS["verifier"](context, rules)

        report = self.review("pass.json", {**AGENTS, "verifier": verify})
        self.assertEqual(captured["fields"], {"images", "title", "description"})
        self.assertEqual(captured["rules_version"], "2.0.0")
        self.assertEqual(report.results[-1].decision, Decision.PASS)

    def test_material_and_verifier_agree_on_structured_hits(self):
        context = {"images": [_clean_image(ocr_text="演示号码 138-0000-0000", qr_detected=True, labels=["违禁标识"])]}
        material = run_material(context, self.rules)
        verifier = run_verifier({**context, "title": "简约陶瓷马克杯", "description": "适合日常饮水。"}, self.rules)
        self.assertEqual(material.decision, Decision.REJECT)
        self.assertEqual(verifier.decision, Decision.REJECT)
        self.assertEqual(
            {(item.rule_id, item.location, item.matched) for item in material.findings},
            {(item.rule_id, item.location, item.matched) for item in verifier.findings},
        )


if __name__ == "__main__":
    unittest.main()
