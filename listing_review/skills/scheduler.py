"""Skill 1：定义生成—验证执行计划、阶段和证据授权范围。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    agent: str
    fields: tuple[str, ...]
    goal: str
    completion: str
    failure: str
    phase: str
    rule_prefixes: tuple[str, ...]


def build_plan() -> tuple[Step, ...]:
    return (
        Step(
            "material", ("images",), "检查素材中的敏感信息与违禁标识",
            "列出手机号、二维码、标识命中位置，证据完整才可通过",
            "确认敏感信息即早停驳回，检测异常转待复核",
            "material_gate", ("MAT-",),
        ),
        Step(
            "copy", ("title", "description"), "检查文案违禁词",
            "记录命中词、字段及字符位置",
            "词库、文案或执行异常时待复核",
            "generation", ("COPY-",),
        ),
        Step(
            "category", ("category", "attributes", "price"), "检查类目、属性及价格",
            "列出缺失项、异常价格",
            "类目未知要求商家确认，执行异常待复核",
            "generation", ("CAT-",),
        ),
        Step(
            "verifier", ("images", "title", "description"), "依据原始证据独立复查素材与文案",
            "独立提交风险证据及复核意见",
            "复核无法完成或初审结论不一致时转人工终审",
            "verification", ("MAT-", "COPY-"),
        ),
    )
