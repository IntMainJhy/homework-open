"""Skill 2：校验六项委托契约、权限及 Agent 输出。"""

from dataclasses import dataclass, replace

from listing_review.models import AgentResult, Decision, Finding
from listing_review.skills.material import redact_phones


@dataclass(frozen=True)
class Delegation:
    goal: str
    context: dict
    permissions: tuple[str, ...]
    expected_output: str
    completion_criteria: str
    failure_behavior: str


def validate_contract(delegation: Delegation, allowed_fields: tuple[str, ...]) -> None:
    for field in ("goal", "expected_output", "completion_criteria", "failure_behavior"):
        value = getattr(delegation, field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"契约缺少 {field}")
    if delegation.permissions != allowed_fields or not delegation.permissions:
        raise ValueError("Agent 权限不符合授权清单")
    if not isinstance(delegation.context, dict) or set(delegation.context) != set(allowed_fields):
        raise ValueError("Agent 上下文字段与授权不一致")


def _location_allowed(location: str, fields: tuple[str, ...]) -> bool:
    return any(location == field or location.startswith((f"{field}.", f"{field}:", f"{field}[")) for field in fields)


def validate_result(result: AgentResult, agent: str, allowed_fields: tuple[str, ...], rule_prefixes: tuple[str, ...]) -> AgentResult:
    if not isinstance(result, AgentResult) or result.agent != agent or not isinstance(result.decision, Decision):
        raise ValueError("Agent 输出身份或结论格式不符合契约")
    if not isinstance(result.reason, str) or not result.reason.strip():
        raise ValueError("Agent 必须提供结论理由")
    if not isinstance(result.findings, (tuple, list)):
        raise ValueError("Agent 风险证据必须为数组")
    if result.decision is Decision.PASS and result.findings:
        raise ValueError("通过结论与风险证据不一致")
    if result.decision in (Decision.REJECT, Decision.MODIFY) and not result.findings:
        raise ValueError("驳回或修改结论缺少风险依据")

    findings = []
    for finding in result.findings:
        if not isinstance(finding, Finding):
            raise ValueError("风险证据必须遵循 Finding 契约")
        if not all(isinstance(value, str) and value.strip() for value in (
            finding.rule_id, finding.location, finding.matched, finding.message
        )):
            raise ValueError("风险证据缺失编号、位置、命中内容或说明")
        if not finding.rule_id.startswith(rule_prefixes) or not _location_allowed(finding.location, allowed_fields):
            raise ValueError("风险证据超出 Agent 授权范围")
        if finding.image_id is not None and not isinstance(finding.image_id, str):
            raise ValueError("图片标识必须是字符串")
        if finding.bbox is not None:
            if not isinstance(finding.bbox, (tuple, list)) or len(finding.bbox) != 4 or any(type(point) is not int for point in finding.bbox):
                raise ValueError("风险坐标格式无效")
            x1, y1, x2, y2 = finding.bbox
            if not (0 <= x1 <= x2 and 0 <= y1 <= y2):
                raise ValueError("风险坐标范围无效")
        findings.append(replace(
            finding, matched=redact_phones(finding.matched), message=redact_phones(finding.message),
            image_id=redact_phones(finding.image_id) if finding.image_id is not None else None,
        ))
    return replace(result, findings=tuple(findings), reason=redact_phones(result.reason))
