"""Skill 5：成员 A 的文案词库检索接口，返回精确字符位置。"""

from listing_review.models import Finding


def inspect_copy(context: dict, rules: dict) -> tuple[Finding, ...]:
    findings = []
    for field in ("title", "description"):
        text = context[field]
        for term in rules["copy_terms"]:
            start = text.find(term["text"])
            while start != -1:
                findings.append(Finding(term["id"], f"{field}:{start}", term["text"], term["message"]))
                start = text.find(term["text"], start + len(term["text"]))
    return tuple(findings)
