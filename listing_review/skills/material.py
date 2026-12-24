"""Skill 4：素材工具包，处理结构化 OCR、二维码和标识检测结果。"""

import re
import unicodedata

from listing_review.models import Finding


PHONE = re.compile(r"(?<!\d)1[3-9]\d(?:[\s-]*\d){8}(?!\d)")


def inspect_material(images: list[dict], rules: dict) -> tuple[tuple[Finding, ...], bool]:
    findings = []
    complete = bool(images)
    for index, image in enumerate(images):
        location = f"images[{index}]"
        text = image.get("ocr_text")
        if image.get("scan_status") != "complete" or not isinstance(text, str):
            complete = False
        if isinstance(text, str):
            for match in PHONE.finditer(unicodedata.normalize("NFKC", text)):
                digits = re.sub(r"\D", "", match.group())
                findings.append(Finding(
                    "MAT-001", f"{location}.ocr_text:{match.start()}", digits[:3] + "****" + digits[-4:], "图片含手机号"
                ))
        if image.get("qr_detected") is True:
            findings.append(Finding("MAT-002", f"{location}.qr_detected", "二维码", "图片含二维码"))
        elif image.get("qr_detected") is not False:
            complete = False
        labels = image.get("labels")
        if not isinstance(labels, list) or any(not isinstance(label, str) for label in labels):
            complete = False
            continue
        for forbidden in rules["material"]["forbidden_labels"]:
            if forbidden in labels:
                findings.append(Finding("MAT-003", f"{location}.labels", forbidden, "图片含违禁标识"))
    return tuple(findings), complete
