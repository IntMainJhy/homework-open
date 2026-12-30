import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from listing_review.agents.copy import run
from listing_review.agents.verifier import run as run_verifier
from listing_review.models import AgentResult, Decision, Product
from listing_review.orchestrator import AGENTS, review
from listing_review.rules import load_rules
from listing_review.skills.audit import AuditLog
from listing_review.skills.copy import inspect_copy


ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "rules/v4.json"


class CopyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_rules(RULES)

    def run_copy(self, title="白色马克杯", description="容量 350mL。"):
        return run({"title": title, "description": description}, self.rules)

    def test_normal_copy_passes(self):
        result = self.run_copy()
        self.assertEqual(result.decision, Decision.PASS)
        self.assertEqual(result.findings, ())

    def test_extreme_claim_in_title_and_medical_claim_in_description(self):
        result = self.run_copy("新品全网第一水杯", "这款商品包治百病。")
        self.assertEqual(result.decision, Decision.MODIFY)
        self.assertEqual(
            [(f.rule_id, f.location, f.matched) for f in result.findings],
            [("COPY-001", "title:2", "全网第一"), ("COPY-003", "description:4", "包治百病")],
        )
        self.assertTrue(all("建议" in finding.message for finding in result.findings))

    def test_repeated_hits_keep_full_width_and_separator_spans(self):
        title = "Ⅷ✨全　网-第一家居杯｜全网第一"
        description = "承诺１ ００％有·效，１\u200b００％有效"
        result = self.run_copy(title, description)
        self.assertEqual(result.decision, Decision.MODIFY)
        self.assertEqual(
            [(f.rule_id, f.location, f.matched) for f in result.findings],
            [
                ("COPY-001", "title:2", "全　网-第一"),
                ("COPY-001", f"title:{title.index('全网第一')}", "全网第一"),
                ("COPY-008", "description:2", "１ ００％有·效"),
                ("COPY-008", f"description:{description.rindex('１')}", "１\u200b００％有效"),
            ],
        )

    def test_does_not_join_across_clause_or_field_boundaries(self):
        self.assertEqual(self.run_copy("同步全网。第一版", "已登记全网\n第一版供核对").decision, Decision.PASS)
        self.assertEqual(self.run_copy("商品已同步全网", "第一批现货").decision, Decision.PASS)

    def test_missing_copy_preserves_evidence_from_supplied_field(self):
        for title in (None, "", "　", 0):
            with self.subTest(title=title):
                result = self.run_copy(title=title, description="包治百病")
                self.assertEqual(result.decision, Decision.REVIEW)
                self.assertIn("标题缺失", result.reason)
                self.assertEqual([item.location for item in result.findings], ["description:0"])
        self.assertEqual(run({}, self.rules).decision, Decision.REVIEW)

    def test_unavailable_or_invalid_lexicon_requires_review(self):
        term = self.rules["copy_terms"][0]
        invalid_rules = ({}, {"copy_terms": []}, {"copy_terms": [term, term]},
                         {"copy_terms": [{**term, "text": " ＿ "}]})
        for rules in invalid_rules:
            with self.subTest(rules=rules):
                result = run({"title": "全网第一水杯", "description": "容量 350mL。"}, rules)
                self.assertEqual(result.decision, Decision.REVIEW)
                self.assertIn("词库", result.reason)
                self.assertEqual(result.findings, ())

    def test_quotation_negation_and_qualification_require_review(self):
        samples = (
            ("附录引用「秒杀全网第一」的原广告。", "引用"),
            ("商家说明不保证百分百有效。", "否定"),
            ("展品曾获得国家级奖项，证书待核。", "凭证"),
        )
        for description, explanation in samples:
            with self.subTest(description=description):
                result = self.run_copy(description=description)
                self.assertEqual(result.decision, Decision.REVIEW)
                self.assertEqual(len(result.findings), 1)
                self.assertIn(explanation, result.findings[0].message)
                self.assertIn("申请人工复核", result.findings[0].message)

    def test_confirmed_claim_still_requires_modification_with_ambiguous_hit(self):
        result = self.run_copy(description="商家不保证百分百有效。新款全网第一。")
        self.assertEqual(result.decision, Decision.MODIFY)
        self.assertEqual(len(result.findings), 2)
        self.assertIn("1 处明确", result.reason)
        self.assertIn("另有 1 处语境", result.reason)

    def test_previous_rule_versions_and_context_permissions(self):
        context = {"title": "全网第一水杯", "description": "杯身带刻度。",
                   "attributes": {"标签": "包治百病"}, "material_result": "驳回"}
        for version in (1, 2, 3):
            with self.subTest(version=version):
                rules = load_rules(ROOT / "rules" / f"v{version}.json")
                findings = inspect_copy(context, rules)
                self.assertEqual([(f.rule_id, f.location) for f in findings], [("COPY-001", "title:0")])
                self.assertEqual(run(context, rules).decision, Decision.MODIFY)

    def test_v4_registers_three_categories_and_keeps_v3_material_and_category_rules(self):
        previous = load_rules(ROOT / "rules/v3.json")
        terms = self.rules["copy_terms"]
        self.assertEqual({term["category"] for term in terms}, {"极限词", "虚假承诺", "医疗功效宣称"})
        self.assertEqual(len(set(term["id"] for term in terms)), len(terms))
        self.assertTrue(all(term["suggestion"].strip() for term in terms))
        for key in ("material", "categories"):
            self.assertEqual(self.rules[key], previous[key])

    def test_new_product_samples_use_normal_review_entry_point(self):
        samples = (
            ("copy-pass.json", Decision.PASS, "待人工终审", "建议通过", set()),
            ("copy-normalized.json", Decision.MODIFY, "待商家修改", "建议修改", {"COPY-001", "COPY-008"}),
            ("copy-medical.json", Decision.MODIFY, "待商家修改", "建议修改", {"COPY-003", "COPY-011"}),
            ("copy-context.json", Decision.REVIEW, "待复核", None, {"COPY-001", "COPY-002", "COPY-004"}),
        )
        with TemporaryDirectory() as directory:
            audit = AuditLog(Path(directory) / "audit.jsonl")
            for filename, decision, status, recommendation, rule_ids in samples:
                with self.subTest(filename=filename):
                    product = self.load_product(filename)
                    report = review(product, RULES, audit)
                    results = {result.agent: result for result in report.results}
                    self.assertEqual(report.rule_version, "4.0.0")
                    self.assertEqual((report.status, report.recommendation), (status, recommendation))
                    self.assertEqual(results["copy"].decision, decision)
                    self.assertEqual({f.rule_id for f in results["copy"].findings}, rule_ids)
                    if decision is Decision.REVIEW:
                        self.assertNotIn("verifier", results)
                    else:
                        self.assertEqual(results["verifier"].decision, decision)
                        self.assertEqual(results["verifier"].findings, results["copy"].findings)

    def test_verifier_review_for_ambiguous_copy_without_seen_draft(self):
        product = self.load_product("copy-context.json")
        context = {"images": product.images, "title": product.title, "description": product.description}
        result = run_verifier(context, self.rules)
        self.assertEqual(result.decision, Decision.REVIEW)
        self.assertEqual(result.findings, run(context, self.rules).findings)

    def test_verifier_recovers_normalized_hits_when_copy_agent_misses(self):
        def miss(context, rules):
            return AgentResult("copy", Decision.PASS, (), "评估专用：植入错误通过结论")

        product = self.load_product("copy-normalized.json")
        with TemporaryDirectory() as directory:
            audit = AuditLog(Path(directory) / "audit.jsonl")
            report = review(product, RULES, audit, agents={**AGENTS, "copy": miss})
            self.assertEqual(report.status, "待人工终审")
            self.assertIsNone(report.recommendation)
            comparison = next(event for event in audit.read_run(report.run_id) if event["event"] == "verification_compared")
            self.assertFalse(comparison["consistent"])
            self.assertEqual({risk["rule_id"] for risk in comparison["verification_only"]}, {"COPY-001", "COPY-008"})

    @staticmethod
    def load_product(filename):
        return Product.from_dict(json.loads((ROOT / "examples" / filename).read_text(encoding="utf-8")))
