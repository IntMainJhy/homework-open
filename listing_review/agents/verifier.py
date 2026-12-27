"""Agent 4：成员 C 依据原始资料独立检查，输出复核意见。"""

from listing_review.models import AgentResult, Decision
from listing_review.skills.verifier import authorized_fields_only, inspect_independently


def run(context: dict, rules: dict) -> AgentResult:
    findings, complete = inspect_independently(context if isinstance(context, dict) else {}, rules)
    material_hits = [finding for finding in findings if finding.rule_id.startswith("MAT-")]
    copy_hits = [finding for finding in findings if finding.rule_id.startswith("COPY-")]

    if not authorized_fields_only(context):
        extra = sorted(set(context) - {"images", "title", "description"}) if isinstance(context, dict) else ["<invalid>"]
        reason = "复核上下文超出授权范围，未使用初审理由、命中清单或审计记录"
        if extra:
            reason = f"{reason}（越权字段：{'、'.join(extra)}）"
        return AgentResult("verifier", Decision.REVIEW, findings, reason)

    # 已确认的素材风险优先于扫描不确定性，证据在扫描异常时仍予保留。
    if material_hits:
        reason = f"独立复核发现 {len(material_hits)} 处素材风险，建议驳回"
        if not complete:
            reason = f"{reason}；同时存在扫描不完整或资料缺失，已保留确认证据"
        return AgentResult("verifier", Decision.REJECT, findings, reason)

    if not complete:
        reason = "复核资料缺失、扫描不完整或规则不可用，需人工确认"
        if copy_hits:
            reason = f"{reason}；已保留 {len(copy_hits)} 处文案命中证据"
        return AgentResult("verifier", Decision.REVIEW, findings, reason)

    if copy_hits:
        return AgentResult(
            "verifier", Decision.MODIFY, findings,
            f"独立复核按当前词库发现 {len(copy_hits)} 处文案风险，可修改后重提",
        )

    image_count = len(context["images"]) if isinstance(context.get("images"), list) else 0
    return AgentResult(
        "verifier", Decision.PASS, (),
        f"独立复核已检查 {image_count} 张图片及标题、详情，当前规则未发现素材或文案风险",
    )
