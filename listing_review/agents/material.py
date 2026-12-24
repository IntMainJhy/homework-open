"""Agent 1：组长负责素材合规及敏感信息门禁。"""

from listing_review.models import AgentResult, Decision
from listing_review.skills.material import inspect_material


def run(context: dict, rules: dict) -> AgentResult:
    findings, complete = inspect_material(context["images"], rules)
    if findings:
        return AgentResult("material", Decision.REJECT, findings, "素材命中风险，立即停止后续审核")
    if not complete:
        return AgentResult("material", Decision.REVIEW, (), "图片扫描结果不完整，需补充或人工复核")
    return AgentResult("material", Decision.PASS, (), "已提供的扫描结果未命中素材规则")
