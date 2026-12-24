"""Skill 1：制定生成—验证执行计划。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    agent: str
    fields: tuple[str, ...]
    goal: str
    completion: str
    failure: str


def build_plan() -> tuple[Step, ...]:
    return (
        Step("material", ("images",), "检查素材中的敏感信息与违禁标识", "记录命中位置及扫描完整性", "命中敏感信息即驳回，扫描异常待复核"),
        Step("copy", ("title", "description"), "检查文案违禁词", "记录命中词、字段及字符位置", "词库或文案缺失时待复核"),
        Step("category", ("category", "attributes", "price"), "检查类目、属性及价格", "列出缺失项、异常价格", "类目未知时要求商家确认"),
        Step("verifier", ("images", "title", "description"), "独立检查素材与文案", "提交独立风险证据及复核意见", "复核异常或结论不一致时转人工终审"),
    )
