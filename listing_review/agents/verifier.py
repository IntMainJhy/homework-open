"""Agent 4：成员 C 依据原始资料独立检查，输出复核意见。"""

from listing_review.models import AgentResult, Decision
from listing_review.skills.verifier import inspect_independently


def run(context: dict, rules: dict) -> AgentResult:
    findings, complete = inspect_independently(context, rules)
    if not complete:
        return AgentResult("verifier", Decision.REVIEW, findings, "复核资料不完整")
    if any(finding.rule_id.startswith("MAT-") for finding in findings):
        return AgentResult("verifier", Decision.REJECT, findings, "独立复核发现素材风险")
    if findings:
        return AgentResult("verifier", Decision.MODIFY, findings, "独立复核发现文案风险")
    return AgentResult("verifier", Decision.PASS, (), "独立复核未发现素材或文案风险")
