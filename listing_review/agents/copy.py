"""Agent 2：成员 A 负责文案检查及修改建议。"""

from listing_review.models import AgentResult, Decision
from listing_review.skills.copy import inspect_copy


def run(context: dict, rules: dict) -> AgentResult:
    findings = inspect_copy(context, rules)
    if not context["title"].strip() or not context["description"].strip():
        return AgentResult("copy", Decision.REVIEW, findings, "标题或详情缺失，需补充")
    if findings:
        return AgentResult("copy", Decision.MODIFY, findings, "文案命中教学词库，可修改或提出人工申诉")
    return AgentResult("copy", Decision.PASS, (), "文案未命中教学词库")
