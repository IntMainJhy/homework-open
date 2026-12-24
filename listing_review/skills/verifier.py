"""Skill 7：成员 C 的独立复核工具包。只接收原始证据与规则。"""

import re
import unicodedata

from listing_review.models import Finding


def inspect_independently(context: dict, rules: dict) -> tuple[tuple[Finding, ...], bool]:
    findings = []
    complete = bool(context["images"]) and bool(context["title"].strip()) and bool(context["description"].strip())
    for index, image in enumerate(context["images"]):
        location = f"images[{index}]"
        text = image.get("ocr_text")
        labels = image.get("labels")
        if image.get("scan_status") != "complete" or not isinstance(text, str):
            complete = False
        if isinstance(text, str):
            normalized = unicodedata.normalize("NFKC", text)
            for match in re.finditer(r"(?<![0-9])1[3-9][0-9](?:[ -]*[0-9]){8}(?![0-9])", normalized):
                digits = re.sub(r"\D", "", match.group())
                findings.append(Finding("MAT-001", f"{location}.ocr_text:{match.start()}", digits[:3] + "****" + digits[-4:], "独立复核发现手机号"))
        if image.get("qr_detected") is True:
            findings.append(Finding("MAT-002", f"{location}.qr_detected", "二维码", "独立复核发现二维码"))
        elif image.get("qr_detected") is not False:
            complete = False
        if not isinstance(labels, list) or any(not isinstance(label, str) for label in labels):
            complete = False
        else:
            for forbidden in rules["material"]["forbidden_labels"]:
                if forbidden in labels:
                    findings.append(Finding("MAT-003", f"{location}.labels", forbidden, "独立复核发现违禁标识"))
    for field in ("title", "description"):
        for term in rules["copy_terms"]:
            for match in re.finditer(re.escape(term["text"]), context[field]):
                findings.append(Finding(term["id"], f"{field}:{match.start()}", term["text"], "独立复核发现违禁词"))
    return tuple(findings), complete
