"""Skill 4：从 OCR、二维码及标识证据中检索风险和位置。"""

import re
import unicodedata

from listing_review.models import Finding


# 教学规则识别大陆 11 位手机号，支持 OCR 中常见的空白、分隔符与全角数字。
_SEPARATOR = r"[\s.\-‐‑‒–—]*"
PHONE = re.compile(rf"(?<![0-9])1{_SEPARATOR}[3-9](?:{_SEPARATOR}[0-9]){{9}}(?![0-9])")


def mask_phone(number: str) -> str:
    digits = re.sub(r"[^0-9]", "", number)
    return digits[:3] + "****" + digits[-4:]


def redact_phones(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    if not PHONE.search(normalized):
        return text
    return PHONE.sub(lambda match: mask_phone(match.group()), normalized)


def _bbox_for_range(regions: list, start: int, end: int) -> tuple[int, int, int, int] | None:
    boxes = [
        region["bbox"] for region in regions
        if region["start"] < end and region["end"] > start
    ]
    if not boxes:
        return None
    return (
        min(box[0] for box in boxes), min(box[1] for box in boxes),
        max(box[2] for box in boxes), max(box[3] for box in boxes),
    )


def inspect_material(images: list[dict], rules: dict) -> tuple[tuple[Finding, ...], bool]:
    findings = []
    complete = bool(images)
    for index, image in enumerate(images):
        location = f"images[{index}]"
        image_id = image.get("image_id") or f"image-{index + 1}"
        text = image.get("ocr_text")
        if image.get("scan_status") != "complete" or not isinstance(text, str):
            complete = False
        if isinstance(text, str):
            normalized = unicodedata.normalize("NFKC", text)
            for match in PHONE.finditer(normalized):
                findings.append(Finding(
                    "MAT-001", f"{location}.ocr_text:{match.start()}", mask_phone(match.group()),
                    "图片含未脱敏手机号", image_id,
                    _bbox_for_range(image.get("ocr_regions", []), match.start(), match.end()),
                ))

        if image.get("qr_detected") is True:
            boxes = image.get("qr_boxes") or [None]
            for box_index, box in enumerate(boxes):
                position = f"{location}.qr_detected" if box_index == 0 else f"{location}.qr_boxes[{box_index}]"
                findings.append(Finding(
                    "MAT-002", position, "二维码", "图片含二维码",
                    image_id, tuple(box) if box is not None else None,
                ))
        elif image.get("qr_detected") is not False:
            complete = False

        labels = image.get("labels")
        if not isinstance(labels, list) or any(not isinstance(label, str) for label in labels):
            complete = False
            labels = []
        for forbidden in rules["material"]["forbidden_labels"]:
            text_match = -1
            if isinstance(text, str):
                text_match = unicodedata.normalize("NFKC", text).casefold().find(
                    unicodedata.normalize("NFKC", forbidden).casefold()
                )
            if forbidden in labels or text_match != -1:
                box = image.get("label_boxes", {}).get(forbidden)
                if box is not None:
                    box = tuple(box)
                elif text_match != -1:
                    box = _bbox_for_range(image.get("ocr_regions", []), text_match, text_match + len(forbidden))
                findings.append(Finding(
                    "MAT-003", f"{location}.labels", forbidden, "图片含教学规则库中的违禁标识",
                    image_id, box,
                ))
    return tuple(findings), complete
