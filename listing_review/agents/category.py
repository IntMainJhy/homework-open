"""Agent 3：成员 B 负责类目、属性与合理价格检查。"""

from listing_review.models import AgentResult, Decision
from listing_review.skills.category import inspect_category


def run(context: dict, rules: dict) -> AgentResult:
    findings = inspect_category(context, rules)
    if findings:
        return AgentResult("category", Decision.MODIFY, findings, "请核对类目并按清单修正商品属性及价格")
    return AgentResult("category", Decision.PASS, (), "已满足教学类目规则")
