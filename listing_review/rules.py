"""每次审核固定一个规则版本，所有 Agent 使用同一份快照。"""

import json
from pathlib import Path


def load_rules(path: Path) -> dict:
    with path.open(encoding="utf-8") as file:
        rules = json.load(file)
    if not isinstance(rules, dict) or not isinstance(rules.get("version"), str) or not rules["version"]:
        raise ValueError("规则文件缺少版本")
    for key in ("material", "copy_terms", "categories"):
        if key not in rules:
            raise ValueError(f"规则文件缺少 {key}")
    material = rules["material"]
    if not isinstance(material, dict) or not isinstance(material.get("forbidden_labels"), list):
        raise ValueError("素材规则格式无效")
    if not isinstance(rules["copy_terms"], list) or not rules["copy_terms"]:
        raise ValueError("文案词库不可为空")
    for term in rules["copy_terms"]:
        if not isinstance(term, dict) or not all(isinstance(term.get(key), str) and term[key] for key in ("id", "text", "message")):
            raise ValueError("文案词库条目格式无效")
    if not isinstance(rules["categories"], dict) or not rules["categories"]:
        raise ValueError("类目规则不可为空")
    for category in rules["categories"].values():
        if not isinstance(category, dict) or not isinstance(category.get("required_attributes"), list):
            raise ValueError("类目规则格式无效")
        minimum, maximum = category["price_min"], category["price_max"]
        if not isinstance(minimum, (int, float)) or not isinstance(maximum, (int, float)) or not 0 < minimum <= maximum:
            raise ValueError("价格范围无效")
    return rules
