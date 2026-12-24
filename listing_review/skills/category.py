"""Skill 6：成员 B 的类目属性和价格工具包。"""

import math

from listing_review.models import Finding


def inspect_category(context: dict, rules: dict) -> tuple[Finding, ...]:
    category = rules["categories"].get(context["category"])
    if category is None:
        return (Finding("CAT-001", "category", "未知类目", "需商家确认类目"),)
    findings = []
    for name in category["required_attributes"]:
        value = context["attributes"].get(name)
        if value is None or value == "" or (isinstance(value, str) and not value.strip()):
            findings.append(Finding("CAT-002", f"attributes.{name}", name, "缺少类目必填属性"))
    price = context["price"]
    if price is None or not math.isfinite(price) or not category["price_min"] <= price <= category["price_max"]:
        findings.append(Finding("CAT-003", "price", "价格异常", "需核对教学规则中的类目价格范围"))
    return tuple(findings)
