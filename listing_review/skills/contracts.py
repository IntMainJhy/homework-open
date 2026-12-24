"""Skill 2：派发前校验六项委托契约及授权字段。"""

from dataclasses import dataclass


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
        if not getattr(delegation, field).strip():
            raise ValueError(f"契约缺少 {field}")
    if delegation.permissions != allowed_fields:
        raise ValueError("Agent 权限不符合授权清单")
    if set(delegation.context) != set(allowed_fields):
        raise ValueError("Agent 上下文字段与授权不一致")
