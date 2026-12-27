"""Skill 7：成员 C 的独立复核工具包。只接收原始证据与同版本规则。"""

from __future__ import annotations

import re
import unicodedata

from listing_review.models import Finding


# 与素材工具包同一教学口径：大陆 11 位手机号，覆盖全角、空白、横杠与跨行分隔。
_SEPARATOR = r"[\s.\-‐‑‒–—]*"
_PHONE = re.compile(rf"(?<![0-9])1{_SEPARATOR}[3-9](?:{_SEPARATOR}[0-9]){{9}}(?![0-9])")
_ALLOWED_FIELDS = frozenset({"images", "title", "description"})


def authorized_fields_only(context: object) -> bool:
    """复核上下文只能包含独立重采的 images、title、description。"""
    return isinstance(context, dict) and set(context) == _ALLOWED_FIELDS


def inspect_independently(context: dict, rules: dict) -> tuple[tuple[Finding, ...], bool]:
    findings: list[Finding] = []
    complete = True

    if not isinstance(context, dict):
        return (), False

    images = context.get("images")
    title = context.get("title")
    description = context.get("description")
    if not isinstance(images, list) or not images:
        complete = False
        images = images if isinstance(images, list) else []
    if not isinstance(title, str) or not title.strip():
        complete = False
    if not isinstance(description, str) or not description.strip():
        complete = False

    material_rules = rules.get("material") if isinstance(rules, dict) else None
    forbidden_labels = []
    if isinstance(material_rules, dict) and isinstance(material_rules.get("forbidden_labels"), list):
        forbidden_labels = [
            label for label in material_rules["forbidden_labels"] if isinstance(label, str) and label
        ]
        if len(forbidden_labels) != len(material_rules["forbidden_labels"]):
            complete = False
    else:
        complete = False

    for index, image in enumerate(images):
        image_findings, image_complete = _inspect_image(index, image, forbidden_labels)
        findings.extend(image_findings)
        complete = complete and image_complete

    copy_findings, copy_complete = _inspect_copy(title, description, rules)
    findings.extend(copy_findings)
    complete = complete and copy_complete
    return tuple(findings), complete


def _inspect_image(index: int, image: object, forbidden_labels: list[str]) -> tuple[list[Finding], bool]:
    findings: list[Finding] = []
    complete = True
    location = f"images[{index}]"
    if not isinstance(image, dict):
        return findings, False

    image_id = image.get("image_id") if isinstance(image.get("image_id"), str) and image.get("image_id") else f"image-{index + 1}"
    text = image.get("ocr_text")
    labels = image.get("labels")
    if image.get("scan_status") != "complete" or not isinstance(text, str):
        complete = False

    normalized = unicodedata.normalize("NFKC", text) if isinstance(text, str) else ""
    if isinstance(text, str):
        for match in _PHONE.finditer(normalized):
            start = match.start()
            if start >= len(text):
                complete = False
                continue
            findings.append(Finding(
                "MAT-001", f"{location}.ocr_text:{start}", _mask_phone(match.group()),
                "独立复核发现未脱敏手机号", image_id,
                _bbox_for_range(image.get("ocr_regions", []), start, match.end()),
            ))

    qr_detected = image.get("qr_detected")
    if qr_detected is True:
        boxes = image.get("qr_boxes") or [None]
        if not isinstance(boxes, list) or not boxes:
            boxes = [None]
        for box_index, box in enumerate(boxes):
            position = f"{location}.qr_detected" if box_index == 0 else f"{location}.qr_boxes[{box_index}]"
            findings.append(Finding(
                "MAT-002", position, "二维码", "独立复核发现二维码",
                image_id, _as_bbox(box),
            ))
    elif qr_detected is not False:
        complete = False

    if not isinstance(labels, list) or any(not isinstance(label, str) for label in labels):
        complete = False
        labels = []

    for forbidden in forbidden_labels:
        text_match = -1
        if isinstance(text, str):
            text_match = normalized.casefold().find(unicodedata.normalize("NFKC", forbidden).casefold())
        if forbidden in labels or text_match != -1:
            box = None
            label_boxes = image.get("label_boxes")
            if isinstance(label_boxes, dict):
                box = _as_bbox(label_boxes.get(forbidden))
            if box is None and text_match != -1:
                box = _bbox_for_range(
                    image.get("ocr_regions", []), text_match, text_match + len(forbidden),
                )
            findings.append(Finding(
                "MAT-003", f"{location}.labels", forbidden, "独立复核发现教学规则库中的违禁标识",
                image_id, box,
            ))
    return findings, complete


def _inspect_copy(title: object, description: object, rules: object) -> tuple[list[Finding], bool]:
    """按当前词库做与文案模块相同的精确命中和 title:/description: 位置表达。"""
    findings: list[Finding] = []
    terms = rules.get("copy_terms") if isinstance(rules, dict) else None
    if not isinstance(terms, list) or not terms:
        return findings, False

    complete = True
    fields = {"title": title, "description": description}
    for field, text in fields.items():
        if not isinstance(text, str):
            complete = False
            continue
        for term in terms:
            if not isinstance(term, dict):
                complete = False
                continue
            rule_id, needle, message = term.get("id"), term.get("text"), term.get("message")
            if not all(isinstance(value, str) and value for value in (rule_id, needle, message)):
                complete = False
                continue
            start = text.find(needle)
            while start != -1:
                findings.append(Finding(rule_id, f"{field}:{start}", needle, message))
                start = text.find(needle, start + len(needle))
    return findings, complete


def _mask_phone(number: str) -> str:
    digits = re.sub(r"[^0-9]", "", unicodedata.normalize("NFKC", number))
    return digits[:3] + "****" + digits[-4:]


def _as_bbox(value: object) -> tuple[int, int, int, int] | None:
    if not isinstance(value, (tuple, list)) or len(value) != 4:
        return None
    try:
        box = tuple(int(point) for point in value)
    except (TypeError, ValueError):
        return None
    x1, y1, x2, y2 = box
    if 0 <= x1 <= x2 and 0 <= y1 <= y2:
        return box
    return None


def _bbox_for_range(regions: object, start: int, end: int) -> tuple[int, int, int, int] | None:
    if not isinstance(regions, list):
        return None
    boxes = []
    for region in regions:
        if not isinstance(region, dict):
            continue
        region_start, region_end = region.get("start"), region.get("end")
        box = _as_bbox(region.get("bbox"))
        if type(region_start) is int and type(region_end) is int and box and region_start < end and region_end > start:
            boxes.append(box)
    if not boxes:
        return None
    return (
        min(box[0] for box in boxes), min(box[1] for box in boxes),
        max(box[2] for box in boxes), max(box[3] for box in boxes),
    )
