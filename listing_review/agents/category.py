"""Agent 3：成员 B 负责类目、属性与合理价格检查。

只读取授权字段 category、attributes、price 及规则快照 rules["categories"]，
不访问标题、详情与素材。资料格式异常或规则不可用时转待复核，
类目无法匹配时提醒商家确认，其余命中汇总为可修改事项。
"""

from listing_review.models import AgentResult, Decision, Finding
from listing_review.skills.category import inspect_category, resolve_category


def run(context: dict, rules: dict) -> AgentResult:
    categories = rules.get("categories") if isinstance(rules, dict) else None
    if not isinstance(categories, dict) or not categories:
        return AgentResult("category", Decision.REVIEW, (), "类目规则库不可用或为空，无法完成自动检查，转人工复核")

    raw, attributes = context.get("category"), context.get("attributes")
    if not isinstance(raw, str) or not isinstance(attributes, dict):
        finding = Finding("CAT-001", "category", "资料格式异常",
                          "类目或属性字段不符合提交格式，需商家确认后重新提交")
        return AgentResult("category", Decision.REVIEW, (finding,), "类目资料格式异常，无法执行自动检查，转人工复核")

    findings = inspect_category(context, rules)
    if not findings:
        canonical = resolve_category(raw, categories)
        return AgentResult("category", Decision.PASS, (),
                           f"类目「{canonical}」必填属性齐全、取值合规，价格位于教学区间")
    if any(finding.rule_id == "CAT-001" for finding in findings):
        return AgentResult("category", Decision.MODIFY, findings, "类目为空或无法匹配，请商家确认类目后重新提交")
    kinds = "、".join(sorted({finding.rule_id for finding in findings}))
    return AgentResult("category", Decision.MODIFY, findings,
                       f"属性或价格不满足类目规则（命中 {kinds}），请按证据清单修改后重新提交")
