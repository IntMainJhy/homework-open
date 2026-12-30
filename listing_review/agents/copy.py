"""Agent 2：成员 A 负责文案检查及修改建议。"""

from listing_review.models import AgentResult, Decision
from listing_review.skills.copy import analyze_copy


def run(context: dict, rules: dict) -> AgentResult:
    inspection = analyze_copy(context, rules)
    findings = inspection.findings
    if not inspection.lexicon_available:
        return AgentResult("copy", Decision.REVIEW, (), "文案词库缺失或无效，需重新加载规则快照")
    if inspection.missing_fields:
        field_names = {"title": "标题", "description": "详情"}
        missing = "、".join(field_names[field] for field in inspection.missing_fields)
        return AgentResult("copy", Decision.REVIEW, findings, f"{missing}缺失，需补充文案")
    confirmed = inspection.confirmed_count
    if confirmed:
        reason = f"发现 {confirmed} 处明确的教学规则命中，建议按证据修改"
        if confirmed < len(findings):
            reason += f"。另有 {len(findings) - confirmed} 处语境需人工核实"
        return AgentResult("copy", Decision.MODIFY, findings, reason)
    if findings:
        return AgentResult("copy", Decision.REVIEW, findings, "命中词的语境需核实，可提交原文或凭证申请人工复核")
    return AgentResult("copy", Decision.PASS, (), "文案未命中教学词库")
