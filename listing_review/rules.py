"""版本化规则快照：一次运行固定 JSON 规则和标识模板内容。"""

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LabelTemplate:
    label: str
    threshold: float
    data: bytes


@dataclass(frozen=True)
class RuleSnapshot:
    rules: dict
    digest: str
    templates: tuple[LabelTemplate, ...]


def _strings(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and item.strip() for item in value)


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def load_rules(path: Path) -> dict:
    with path.open(encoding="utf-8") as file:
        rules = json.load(file)
    if not isinstance(rules, dict) or not isinstance(rules.get("version"), str) or not rules["version"].strip():
        raise ValueError("规则文件缺少版本")
    for key in ("material", "copy_terms", "categories"):
        if key not in rules:
            raise ValueError(f"规则文件缺少 {key}")

    material = rules["material"]
    if not isinstance(material, dict) or not _strings(material.get("forbidden_labels")) or not material["forbidden_labels"]:
        raise ValueError("素材标识规则格式无效")
    confidence = material.get("ocr_min_confidence", 0.65)
    if not _number(confidence) or not 0 <= confidence <= 1:
        raise ValueError("OCR 置信度设置无效")
    templates = material.get("label_templates", [])
    if not isinstance(templates, list):
        raise ValueError("标识模板配置须为数组")
    for template in templates:
        if not isinstance(template, dict) or template.get("label") not in material["forbidden_labels"]:
            raise ValueError("标识模板必须关联已登记的违禁标识")
        if not isinstance(template.get("path"), str) or not template["path"].strip():
            raise ValueError("标识模板路径无效")
        threshold = template.get("threshold")
        if not _number(threshold) or not 0.5 <= threshold <= 1:
            raise ValueError("标识模板匹配阈值无效")

    terms = rules["copy_terms"]
    if not isinstance(terms, list) or not terms:
        raise ValueError("文案词库不可为空")
    term_ids = set()
    for term in terms:
        if not isinstance(term, dict) or not all(isinstance(term.get(key), str) and term[key].strip() for key in ("id", "text", "message")):
            raise ValueError("文案词库条目格式无效")
        if term["id"] in term_ids or not term["id"].startswith("COPY-"):
            raise ValueError("文案规则 ID 重复或格式无效")
        term_ids.add(term["id"])

    if not isinstance(rules["categories"], dict) or not rules["categories"]:
        raise ValueError("类目规则不可为空")
    for category in rules["categories"].values():
        if not isinstance(category, dict) or not _strings(category.get("required_attributes")):
            raise ValueError("类目规则格式无效")
        minimum, maximum = category.get("price_min"), category.get("price_max")
        if not _number(minimum) or not _number(maximum) or not 0 < minimum <= maximum:
            raise ValueError("价格范围无效")
    return rules


def load_snapshot(path: Path) -> RuleSnapshot:
    rules = load_rules(path)
    directory = path.resolve().parent
    templates = []
    fingerprints = []
    for template in rules["material"].get("label_templates", []):
        template_path = (directory / template["path"]).resolve()
        if not template_path.is_relative_to(directory):
            raise ValueError("标识模板须位于规则文件目录内")
        data = template_path.read_bytes()
        if not data:
            raise ValueError("标识模板文件为空")
        templates.append(LabelTemplate(template["label"], template["threshold"], data))
        fingerprints.append(hashlib.sha256(data).hexdigest())

    content = {"rules": rules, "template_sha256": fingerprints}
    canonical = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return RuleSnapshot(rules, digest, tuple(templates))
