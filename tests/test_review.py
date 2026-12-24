import json
import tempfile
import unittest
from pathlib import Path

from listing_review.models import AgentResult, Decision, Product
from listing_review.orchestrator import AGENTS, review
from listing_review.skills.audit import AuditLog
from listing_review.skills.contracts import Delegation, validate_contract


ROOT = Path(__file__).resolve().parents[1]


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.audit = AuditLog(Path(temporary.name) / "audit.jsonl")
        self.rules = ROOT / "rules/v1.json"

    def load(self, example):
        return Product.from_dict(json.loads((ROOT / "examples" / example).read_text(encoding="utf-8")))

    def test_pass_requires_verification_and_human_review(self):
        report = review(self.load("pass.json"), self.rules, self.audit)
        self.assertEqual(report.recommendation, "建议通过")
        self.assertEqual(report.status, "待人工终审")
        self.assertEqual([result.agent for result in report.results], ["material", "copy", "category", "verifier"])

    def test_sensitive_material_stops_and_masks_phone(self):
        report = review(self.load("sensitive.json"), self.rules, self.audit)
        self.assertEqual(report.recommendation, "建议驳回")
        self.assertEqual(len(report.results), 1)
        self.assertEqual(report.results[0].findings[0].matched, "138****0000")
        log = self.audit.path.read_text(encoding="utf-8")
        self.assertNotIn("138-0000-0000", log)
        self.assertIn("1.0.0", log)

    def test_copy_and_category_require_changes(self):
        report = review(self.load("modify.json"), self.rules, self.audit)
        self.assertEqual(report.recommendation, "建议修改")
        self.assertEqual(report.results[1].findings[0].location, "title:0")
        self.assertEqual(report.results[2].findings[0].location, "attributes.尺寸")

    def test_injected_copy_miss_is_caught_by_isolated_verifier(self):
        agents = dict(AGENTS)
        agents["copy"] = lambda context, rules: AgentResult("copy", Decision.PASS, (), "植入漏判")

        def independent(context, rules):
            self.assertEqual(set(context), {"images", "title", "description"})
            self.assertEqual(context["title"], "全网第一家居杯")
            self.assertEqual(rules["version"], "1.0.0")
            return AGENTS["verifier"](context, rules)

        agents["verifier"] = independent
        report = review(self.load("modify.json"), self.rules, self.audit, agents)
        self.assertEqual(report.status, "待人工终审")
        self.assertIsNone(report.recommendation)
        self.assertEqual(report.results[-1].findings[0].rule_id, "COPY-001")

    def test_injected_sensitive_miss_is_caught_by_verifier(self):
        agents = dict(AGENTS)
        agents["material"] = lambda context, rules: AgentResult("material", Decision.PASS, (), "植入漏判")
        report = review(self.load("sensitive.json"), self.rules, self.audit, agents)
        self.assertEqual(report.status, "待人工终审")
        self.assertIsNone(report.recommendation)
        self.assertEqual(report.results[-1].decision, Decision.REJECT)

    def test_missing_rule_file_downgrades(self):
        report = review(self.load("pass.json"), Path("missing.json"), self.audit)
        self.assertEqual(report.status, "待复核")
        self.assertIsNone(report.recommendation)

    def test_incomplete_scan_downgrades(self):
        product = self.load("pass.json")
        product.images[0]["qr_detected"] = None
        report = review(product, self.rules, self.audit)
        self.assertEqual(report.status, "待复核")
        self.assertEqual(len(report.results), 1)

    def test_contract_rejects_extra_context(self):
        invalid = Delegation("复核", {"title": "sample", "draft": "pass"}, ("title",), "意见", "有证据", "人工复核")
        with self.assertRaises(ValueError):
            validate_contract(invalid, ("title",))


if __name__ == "__main__":
    unittest.main()
