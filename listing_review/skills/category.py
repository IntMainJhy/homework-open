"""Skill 6：成员 B 的类目属性和价格工具包。

规则 v3 起类目支持三类扩展配置，均从规则快照读取，缺失时退回 v1/v2 基础检查：
- synonyms：同义映射，将商家填写的别名归一到已登记类目。
- attribute_specs：必填属性的类型与允许值约束（type / allowed / require_digit）。
- known_attributes：类目允许的属性清单，用于识别与类目不匹配的误填属性。
"""

import math
import unicodedata

from listing_review.models import Finding


def _text(value: object) -> str:
    """NFKC 标准化并去除首尾空白，保证全角与半角文本可比较。"""
    return unicodedata.normalize("NFKC", str(value)).strip()


def _is_blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _fmt(value: float) -> str:
    return f"{value:g}"


def resolve_category(raw: object, categories: dict) -> str | None:
    """把原始类目文本映射到已登记类目名，先精确匹配再查同义映射，无法匹配返回 None。"""
    if not isinstance(raw, str):
        return None
    name = _text(raw).casefold()
    if not name:
        return None
    for key in categories:
        if _text(key).casefold() == name:
            return key
    for key, config in categories.items():
        synonyms = config.get("synonyms") if isinstance(config, dict) else None
        if isinstance(synonyms, list) and any(
            isinstance(alias, str) and _text(alias).casefold() == name for alias in synonyms
        ):
            return key
    return None


def _check_spec(name: str, value: object, spec: dict, canonical: str) -> tuple[Finding, ...]:
    findings = []
    kind = spec.get("type")
    if kind == "number" and not _number(value):
        return (Finding("CAT-004", f"attributes.{name}", _text(value) or "空值",
                        f"属性「{name}」应为数值，请按类目「{canonical}」的属性规范填写"),)
    if kind == "string" and not isinstance(value, str):
        return (Finding("CAT-004", f"attributes.{name}", _text(value) or "空值",
                        f"属性「{name}」应为文本，请按类目「{canonical}」的属性规范填写"),)
    if spec.get("require_digit") and isinstance(value, str) and not any(
        ch.isdigit() for ch in unicodedata.normalize("NFKC", value)
    ):
        findings.append(Finding("CAT-004", f"attributes.{name}", _text(value),
                                f"属性「{name}」需包含数字规格（如 40×40cm、12个月），当前未检出数字"))
    allowed = spec.get("allowed")
    if isinstance(allowed, list) and allowed:
        options = {_text(item).casefold() for item in allowed if isinstance(item, str)}
        if _text(value).casefold() not in options:
            listed = "/".join(_text(item) for item in allowed if isinstance(item, str))
            findings.append(Finding("CAT-004", f"attributes.{name}", _text(value),
                                    f"属性「{name}」取值不在允许清单内，可选：{listed}"))
    return tuple(findings)


def _check_attributes(canonical: str, config: dict, attributes: dict) -> tuple[Finding, ...]:
    required = config.get("required_attributes")
    required = [name for name in required if isinstance(name, str)] if isinstance(required, list) else []
    specs = config.get("attribute_specs")
    specs = specs if isinstance(specs, dict) else {}
    known = config.get("known_attributes")
    known = [name for name in known if isinstance(name, str)] if isinstance(known, list) else None

    findings: list[Finding] = []
    for name in required:
        if _is_blank(attributes.get(name)):
            findings.append(Finding("CAT-002", f"attributes.{name}", name,
                                    f"类目「{canonical}」必填属性「{name}」缺失或为空，请补充"))
    for name in sorted(attributes, key=_text):
        value = attributes[name]
        if not isinstance(name, str) or _is_blank(value):
            continue
        spec = specs.get(name)
        if isinstance(spec, dict):
            findings.extend(_check_spec(name, value, spec, canonical))
        if known is not None and name not in known:
            findings.append(Finding("CAT-005", f"attributes.{name}", name,
                                    f"属性「{name}」不属于类目「{canonical}」的教学属性清单，请确认是否误填"))
    return tuple(findings)


def _check_price(canonical: str, config: dict, price: object) -> tuple[Finding, ...]:
    minimum, maximum = config.get("price_min"), config.get("price_max")
    bounds = f"教学参考区间 {_fmt(minimum)}-{_fmt(maximum)} 元" if _number(minimum) and _number(maximum) else "教学参考区间"
    if price is None:
        return (Finding("CAT-003", "price", "价格缺失", f"请补充商品价格，类目「{canonical}」{bounds}"),)
    if isinstance(price, bool) or not isinstance(price, (int, float)):
        return (Finding("CAT-003", "price", "价格格式异常", "价格必须为数字，请核对后重新提交"),)
    if not math.isfinite(price):
        return (Finding("CAT-003", "price", "价格超出有效范围", "价格不是有限数值，请核对后重新提交"),)
    if price <= 0:
        return (Finding("CAT-003", "price", _fmt(price), f"价格须大于 0，请核对实际售价（类目「{canonical}」{bounds}）"),)
    if _number(minimum) and _number(maximum) and minimum <= maximum and not minimum <= price <= maximum:
        return (Finding("CAT-003", "price", _fmt(price),
                        f"价格超出类目「{canonical}」合理区间，{bounds}，请核对价格或类目"),)
    return ()


def inspect_category(context: dict, rules: dict) -> tuple[Finding, ...]:
    """按规则快照检查类目匹配、必填属性、属性类型与价格区间，返回可复现的证据清单。"""
    categories = rules["categories"]
    raw = context.get("category")
    if not isinstance(raw, str):
        return (Finding("CAT-001", "category", "类目格式异常", "类目字段应为文本，需商家确认后重新提交"),)
    canonical = resolve_category(raw, categories)
    if canonical is None:
        return (Finding("CAT-001", "category", _text(raw) or "空类目",
                        "类目为空或未匹配到已登记类目，需商家确认类目"),)
    config = categories[canonical]
    attributes = context.get("attributes")
    if not isinstance(attributes, dict):
        return (Finding("CAT-002", "attributes", "属性格式异常",
                        f"类目「{canonical}」的属性应为对象，请补充完整属性资料"),)
    findings = list(_check_attributes(canonical, config, attributes))
    findings.extend(_check_price(canonical, config, context.get("price")))
    return tuple(findings)
