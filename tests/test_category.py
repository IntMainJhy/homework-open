"""成员 B 类目属性模块验收测试：类目匹配、属性约束、价格检查与端到端集成。"""

import json
import tempfile
import unittest
from pathlib import Path

from listing_review.agents import category as category_agent
from listing_review.models import Decision, Product
from listing_review.orchestrator import review
from listing_review.skills.audit import AuditLog
from listing_review.skills.category import inspect_category, resolve_category
from listing_review.skills.contracts import validate_result

ROOT = Path(__file__).resolve().parents[1]
CATEGORY_FIELDS = ("category", "attributes", "price")


def load_rules(name):
    return json.loads((ROOT / "rules" / name).read_text(encoding="utf-8"))


def context(category="家居", attributes=None, price=99.0):
    return {"category": category, "attributes": {"材质": "陶瓷", "尺寸": "40×40cm"} if attributes is None else attributes, "price": price}


class SkillCategoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_rules("v3.json")

    def rule_ids(self, findings):
        return [finding.rule_id for finding in findings]

    def test_three_normal_categories_pass(self):
        cases = (
            context("家居", {"材质": "陶瓷", "尺寸": "40×40cm"}, 88.0),
            context("服饰", {"尺码": "M", "面料": "纯棉"}, 129.0),
            context("食品", {"净含量": "500g", "保质期": "12个月"}, 45.0),
        )
        for item in cases:
            self.assertEqual(inspect_category(item, self.rules), (), item["category"])

    def test_synonym_mapping(self):
        self.assertEqual(resolve_category("服装", self.rules["categories"]), "服饰")
        self.assertEqual(resolve_category(" 居家 ", self.rules["categories"]), "家居")
        self.assertEqual(resolve_category("零食", self.rules["categories"]), "食品")
        self.assertEqual(inspect_category(context("服装", {"尺码": "L", "面料": "涤纶"}, 60.0), self.rules), ())

    def test_unknown_and_empty_category(self):
        findings = inspect_category(context("数码", {"蓝牙版本": "5.3"}, 199.0), self.rules)
        self.assertEqual(self.rule_ids(findings), ["CAT-001"])
        self.assertEqual(findings[0].location, "category")
        self.assertEqual(self.rule_ids(inspect_category(context("", {}, 10.0), self.rules)), ["CAT-001"])
        self.assertEqual(self.rule_ids(inspect_category(context("   ", {}, 10.0), self.rules)), ["CAT-001"])

    def test_required_missing_empty_and_type_mismatch(self):
        findings = inspect_category(context("家居", {"尺寸": "40×40cm"}, 88.0), self.rules)
        self.assertEqual(self.rule_ids(findings), ["CAT-002"])
        self.assertEqual(findings[0].location, "attributes.材质")
        for blank in ("", "   ", None):
            self.assertEqual(self.rule_ids(inspect_category(context("家居", {"材质": blank, "尺寸": "40cm"}, 88.0), self.rules)), ["CAT-002"])
        mismatch = inspect_category(context("食品", {"净含量": 500, "保质期": "12个月"}, 45.0), self.rules)
        self.assertEqual(self.rule_ids(mismatch), ["CAT-004"])
        self.assertEqual(mismatch[0].location, "attributes.净含量")

    def test_spec_allowed_values_and_digit_requirement(self):
        self.assertEqual(inspect_category(context("服饰", {"尺码": "xl", "面料": "棉"}, 100.0), self.rules), ())
        findings = inspect_category(context("服饰", {"尺码": "XXXL", "面料": "棉"}, 100.0), self.rules)
        self.assertEqual(self.rule_ids(findings), ["CAT-004"])
        findings = inspect_category(context("家居", {"材质": "陶瓷", "尺寸": "大号"}, 88.0), self.rules)
        self.assertEqual(self.rule_ids(findings), ["CAT-004"])
        self.assertIn("数字", findings[0].message)

    def test_attribute_not_matching_category(self):
        findings = inspect_category(context("食品", {"净含量": "500g", "保质期": "12个月", "尺码": "M"}, 45.0), self.rules)
        self.assertEqual(self.rule_ids(findings), ["CAT-005"])
        self.assertEqual(findings[0].location, "attributes.尺码")

    def test_price_missing_non_positive_and_abnormal(self):
        self.assertEqual(self.rule_ids(inspect_category(context("家居", {"材质": "陶瓷", "尺寸": "40cm"}, None), self.rules)), ["CAT-003"])
        for bad in (0, -12.5):
            findings = inspect_category(context("家居", {"材质": "陶瓷", "尺寸": "40cm"}, bad), self.rules)
            self.assertEqual(self.rule_ids(findings), ["CAT-003"])
        findings = inspect_category(context("食品", {"净含量": "500g", "保质期": "12个月"}, 99999.0), self.rules)
        self.assertEqual(findings[0].matched, "99999")
        self.assertEqual(self.rule_ids(inspect_category(context("家居", {"材质": "陶瓷", "尺寸": "40cm"}, "99"), self.rules)), ["CAT-003"])

    def test_price_range_boundaries(self):
        self.assertEqual(inspect_category(context("家居", {"材质": "陶瓷", "尺寸": "40cm"}, 1), self.rules), ())
        self.assertEqual(inspect_category(context("家居", {"材质": "陶瓷", "尺寸": "40cm"}, 10000), self.rules), ())
        self.assertEqual(self.rule_ids(inspect_category(context("家居", {"材质": "陶瓷", "尺寸": "40cm"}, 0.99), self.rules)), ["CAT-003"])
        self.assertEqual(self.rule_ids(inspect_category(context("家居", {"材质": "陶瓷", "尺寸": "40cm"}, 10000.01), self.rules)), ["CAT-003"])

    def test_v1_v2_backward_compatible(self):
        for name in ("v1.json", "v2.json"):
            rules = load_rules(name)
            self.assertEqual(self.rule_ids(inspect_category(context("数码", {}, 10.0), rules)), ["CAT-001"])
            # 旧版本没有属性规格与清单，不再产生 CAT-004 / CAT-005。
            findings = inspect_category(context("服饰", {"尺码": "XXXL", "面料": "棉", "电池容量": "5000mAh"}, 100.0), rules)
            self.assertEqual(findings, ())


class AgentCategoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_rules("v3.json")

    def validate(self, result, ctx):
        return validate_result(result, "category", CATEGORY_FIELDS, ("CAT-",), context=ctx, rules=self.rules)

    def test_pass_modify_and_unknown_category_decisions(self):
        good = context("家居", {"材质": "陶瓷", "尺寸": "40×40cm"}, 88.0)
        result = category_agent.run(good, self.rules)
        self.assertIs(result.decision, Decision.PASS)
        self.assertEqual(result.findings, ())
        self.validate(result, good)

        broken = context("服饰", {"尺码": "XXXL"}, 100.0)
        result = self.validate(category_agent.run(broken, self.rules), broken)
        self.assertIs(result.decision, Decision.MODIFY)
        self.assertTrue(result.findings)

        unknown = context("数码", {"蓝牙版本": "5.3"}, 199.0)
        result = self.validate(category_agent.run(unknown, self.rules), unknown)
        self.assertIs(result.decision, Decision.MODIFY)
        self.assertEqual(result.findings[0].rule_id, "CAT-001")
        self.assertIn("商家确认", result.reason)

    def test_unavailable_rules_downgrade_to_review(self):
        result = category_agent.run(context(), {})
        self.assertIs(result.decision, Decision.REVIEW)
        self.assertEqual(result.findings, ())
        result = category_agent.run(context(), {"categories": {}})
        self.assertIs(result.decision, Decision.REVIEW)

    def test_malformed_context_downgrade_to_review(self):
        broken = {"category": 123, "attributes": {}, "price": 10.0}
        result = category_agent.run(broken, self.rules)
        self.assertIs(result.decision, Decision.REVIEW)
        self.assertEqual(result.findings[0].rule_id, "CAT-001")
        broken = {"category": "家居", "attributes": ["材质"], "price": 10.0}
        result = category_agent.run(broken, self.rules)
        self.assertIs(result.decision, Decision.REVIEW)

    def test_findings_stay_within_authorized_locations(self):
        for item in (
            context("数码", {}, 10.0),
            context("家居", {"尺寸": "大号"}, 88.0),
            context("食品", {"净含量": "500g", "保质期": "12个月", "尺码": "M"}, 45.0),
            context("家居", {"材质": "陶瓷", "尺寸": "40cm"}, None),
        ):
            result = self.validate(category_agent.run(item, self.rules), item)
            for finding in result.findings:
                self.assertTrue(finding.location in CATEGORY_FIELDS or finding.location.startswith("attributes."))
                self.assertIsNone(finding.image_id)
                self.assertIsNone(finding.bbox)


class CategoryEndToEndTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.audit = AuditLog(Path(temporary.name) / "audit.jsonl")
        self.rules = ROOT / "rules/v3.json"

    def load(self, example):
        return Product.from_dict(json.loads((ROOT / "examples" / example).read_text(encoding="utf-8")))

    def category_findings(self, report):
        result = next(item for item in report.results if item.agent == "category")
        return {finding.rule_id for finding in result.findings}

    def test_unknown_category_goes_to_merchant_changes(self):
        report = review(self.load("category-unknown.json"), self.rules, self.audit, image_root=ROOT / "examples")
        self.assertEqual(report.status, "待商家修改")
        self.assertEqual(report.recommendation, "建议修改")
        self.assertIn("CAT-001", self.category_findings(report))

    def test_attribute_violations_reported(self):
        report = review(self.load("category-attrs.json"), self.rules, self.audit, image_root=ROOT / "examples")
        self.assertEqual(report.status, "待商家修改")
        self.assertEqual(self.category_findings(report), {"CAT-002", "CAT-004", "CAT-005"})

    def test_abnormal_price_reported(self):
        report = review(self.load("category-price.json"), self.rules, self.audit, image_root=ROOT / "examples")
        self.assertIn("CAT-003", self.category_findings(report))

    def test_synonym_sample_passes(self):
        report = review(self.load("category-pass.json"), self.rules, self.audit, image_root=ROOT / "examples")
        self.assertEqual(report.recommendation, "建议通过")
        self.assertEqual(report.status, "待人工终审")
        self.assertEqual(self.category_findings(report), set())

    def test_leader_baseline_regression(self):
        report = review(self.load("modify.json"), ROOT / "rules/v1.json", self.audit)
        self.assertEqual(report.recommendation, "建议修改")
        self.assertEqual(report.results[2].findings[0].location, "attributes.尺寸")


if __name__ == "__main__":
    unittest.main()
