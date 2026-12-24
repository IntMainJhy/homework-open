"""Agent 1：基于素材证据进行多步骤风险研判和敏感信息门禁决策。"""

from collections import Counter

from listing_review.models import AgentResult, Decision
from listing_review.skills.material import inspect_material


_RISK_NAMES = {
    "MAT-001": "手机号",
    "MAT-002": "二维码",
    "MAT-003": "违禁标识",
}


def run(context: dict, rules: dict) -> AgentResult:
    images = context["images"]
    findings, complete = inspect_material(images, rules)

    # 已确认的敏感风险优先于扫描不确定性，任何一个主图或详情图命中均早停。
    if findings:
        counts = Counter(finding.rule_id for finding in findings)
        reasons = "、".join(f"{_RISK_NAMES[rule_id]} {count} 处" for rule_id, count in counts.items())
        reason = f"检查 {len(images)} 张图片，发现{reasons}，建议驳回并停止后续审核"
        return AgentResult("material", Decision.REJECT, findings, reason)

    # 证据缺失或检测失败时先请求人工确认，避免误将未知风险当作安全。
    if not complete:
        incomplete = [image.get("image_id", "未命名图片") for image in images if image.get("scan_status") != "complete"]
        detail = "、".join(incomplete) if incomplete else "图片资料或检测结果缺失"
        return AgentResult("material", Decision.REVIEW, (), f"检测范围不完整（{detail}），需补充素材或人工复核")

    return AgentResult(
        "material", Decision.PASS, (),
        f"已检查 {len(images)} 张图片的 OCR、二维码及违禁标识证据，当前规则未命中素材风险",
    )
