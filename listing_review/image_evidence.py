"""素材 Skill 的图片采集适配层：从本地文件独立提取原始检测证据。"""

import hashlib
import math
import unicodedata
from pathlib import Path

from listing_review.rules import LabelTemplate, RuleSnapshot


_MAX_IMAGE_BYTES = 20 * 1024 * 1024
_MAX_PIXELS = 24_000_000


def _bounding_box(points, width: int, height: int) -> list[int]:
    xs = [min(width, max(0, int(round(point[0])))) for point in points]
    ys = [min(height, max(0, int(round(point[1])))) for point in points]
    return [min(xs), min(ys), max(xs), max(ys)]


def _blank_evidence(image_id: str, image_type: str) -> dict:
    return {
        "image_id": image_id, "image_type": image_type, "ocr_text": None,
        "qr_detected": None, "labels": None, "scan_status": "partial",
        "scan_errors": [], "ocr_regions": [], "qr_boxes": [], "label_boxes": {},
    }


def _box(value: object) -> bool:
    return (
        isinstance(value, (tuple, list)) and len(value) == 4
        and all(isinstance(item, (int, float)) and not isinstance(item, bool) and math.isfinite(item) for item in value)
        and 0 <= value[0] <= value[2] and 0 <= value[1] <= value[3]
    )


def _provided_evidence(image: dict, image_id: str, image_type: str) -> dict:
    """兼容旧的 OCR 输入，只投影原始证据字段，隔离任何额外信息。"""
    evidence = _blank_evidence(image_id, image_type)
    text, qr, labels = image.get("ocr_text"), image.get("qr_detected"), image.get("labels")
    evidence["source"] = "provided"
    if isinstance(text, str):
        evidence["ocr_text"] = unicodedata.normalize("NFKC", text)
    else:
        evidence["scan_errors"].append("OCR_RESULT_MISSING")
    if type(qr) is bool:
        evidence["qr_detected"] = qr
    else:
        evidence["scan_errors"].append("QR_RESULT_MISSING")
    if isinstance(labels, list) and all(isinstance(label, str) for label in labels):
        evidence["labels"] = list(labels)
    else:
        evidence["scan_errors"].append("LABEL_RESULT_MISSING")
    if image.get("scan_status") != "complete" or image.get("scan_errors"):
        evidence["scan_errors"].append("SOURCE_SCAN_INCOMPLETE")

    # 原有客户端可提供标准化位置；只保留具备正确结构的坐标。
    regions = image.get("ocr_regions", [])
    if isinstance(regions, list):
        for region in regions:
            if not isinstance(region, dict) or not _box(region.get("bbox")):
                continue
            start, end = region.get("start"), region.get("end")
            if type(start) is int and type(end) is int and 0 <= start < end <= len(evidence["ocr_text"] or ""):
                evidence["ocr_regions"].append({"start": start, "end": end, "bbox": [round(point) for point in region["bbox"]]})
    qr_boxes = image.get("qr_boxes", [])
    if isinstance(qr_boxes, list):
        evidence["qr_boxes"] = [[round(point) for point in box] for box in qr_boxes if _box(box)]
    if isinstance(image.get("label_boxes"), dict):
        evidence["label_boxes"] = {
            label: [round(point) for point in box] for label, box in image["label_boxes"].items()
            if isinstance(label, str) and _box(box)
        }
    evidence["scan_status"] = "partial" if evidence["scan_errors"] else "complete"
    return evidence


class ImageScanner:
    def __init__(self, snapshot: RuleSnapshot):
        self.snapshot = snapshot
        self._ocr = None

    def _read_image(self, path: Path, evidence: dict):
        import cv2
        import numpy as np
        from PIL import Image

        if path.stat().st_size > _MAX_IMAGE_BYTES:
            raise ValueError("IMAGE_TOO_LARGE")
        data = path.read_bytes()
        evidence["image_sha256"] = hashlib.sha256(data).hexdigest()
        # 先读取尺寸再解码，控制极端输入的资源消耗。
        from io import BytesIO

        with Image.open(BytesIO(data)) as image:
            if image.width * image.height > _MAX_PIXELS:
                raise ValueError("IMAGE_TOO_LARGE")
        decoded = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if decoded is None or decoded.size == 0:
            raise ValueError("IMAGE_DECODE_FAILED")
        evidence["width"], evidence["height"] = decoded.shape[1], decoded.shape[0]
        return decoded

    def _scan_ocr(self, image, evidence: dict) -> None:
        from rapidocr_onnxruntime import RapidOCR

        if self._ocr is None:
            self._ocr = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
        entries, _ = self._ocr(image, text_score=0.0)
        minimum = self.snapshot.rules["material"].get("ocr_min_confidence", 0.65)
        lines = []
        offset = 0
        for box, text, confidence in entries or []:
            text = unicodedata.normalize("NFKC", text)
            if not text:
                continue
            confidence = float(confidence)
            if not math.isfinite(confidence):
                confidence = 0.0
            end = offset + len(text)
            evidence["ocr_regions"].append({
                "start": offset, "end": end, "bbox": _bounding_box(box, evidence["width"], evidence["height"]),
                "confidence": round(confidence, 4),
            })
            lines.append(text)
            offset = end + 1
            if confidence < minimum and "OCR_LOW_CONFIDENCE" not in evidence["scan_errors"]:
                evidence["scan_errors"].append("OCR_LOW_CONFIDENCE")
        evidence["ocr_text"] = "\n".join(lines)

    @staticmethod
    def _scan_qr(image, evidence: dict) -> None:
        import cv2

        detector = cv2.QRCodeDetector()
        detected, points = detector.detectMulti(image)
        if detected and points is not None:
            evidence["qr_boxes"] = [_bounding_box(box, evidence["width"], evidence["height"]) for box in points]
        else:
            detected, points = detector.detect(image)
            if detected and points is not None:
                evidence["qr_boxes"] = [_bounding_box(box, evidence["width"], evidence["height"]) for box in points]
        # 检测轮廓即可命中，避免因二维码无法解码而放行。
        evidence["qr_detected"] = bool(detected)

    @staticmethod
    def _match_template(gray, template: LabelTemplate) -> list[int] | None:
        import cv2
        import numpy as np

        target = cv2.imdecode(np.frombuffer(template.data, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        if target is None or min(target.shape) < 8 or target.std() < 1:
            raise ValueError("LABEL_TEMPLATE_INVALID")
        best_score = -1.0
        best_box = None
        for scale in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
            width = round(target.shape[1] * scale)
            height = round(target.shape[0] * scale)
            if width > gray.shape[1] or height > gray.shape[0] or min(width, height) < 8:
                continue
            resized = cv2.resize(target, (width, height), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
            scores = cv2.matchTemplate(gray, resized, cv2.TM_CCOEFF_NORMED)
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            if score > best_score:
                best_score = score
                best_box = [x, y, x + width, y + height]
        return best_box if best_score >= template.threshold else None

    def _scan_labels(self, image, evidence: dict) -> None:
        import cv2

        labels = []
        evidence["labels"] = labels
        text = evidence["ocr_text"] or ""
        for label in self.snapshot.rules["material"]["forbidden_labels"]:
            if unicodedata.normalize("NFKC", label).casefold() in text.casefold():
                labels.append(label)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        for template in self.snapshot.templates:
            box = self._match_template(gray, template)
            if box is not None:
                if template.label not in labels:
                    labels.append(template.label)
                evidence["label_boxes"][template.label] = box

    def scan(self, path: Path, image_id: str, image_type: str) -> dict:
        evidence = _blank_evidence(image_id, image_type)
        evidence["source"] = "local_image"
        try:
            image = self._read_image(path, evidence)
        except ImportError:
            evidence["scan_errors"].append("IMAGE_DEPENDENCIES_MISSING")
            return evidence
        except (OSError, ValueError):
            evidence["scan_errors"].append("IMAGE_UNREADABLE_OR_TOO_LARGE")
            return evidence
        except Exception:
            evidence["scan_errors"].append("IMAGE_DECODE_FAILED")
            return evidence

        # 各检测器独立执行。即使 OCR 失败，仍应记录二维码或标识命中。
        for name, detector in (
            ("OCR", self._scan_ocr), ("QR", self._scan_qr), ("LABEL", self._scan_labels),
        ):
            try:
                detector(image, evidence)
            except Exception:
                evidence["scan_errors"].append(f"{name}_SCAN_FAILED")
        evidence["scan_status"] = "partial" if evidence["scan_errors"] else "complete"
        return evidence


def prepare_images(images: list[dict], snapshot: RuleSnapshot, image_root: Path) -> list[dict]:
    scanner = ImageScanner(snapshot)
    prepared = []
    for index, image in enumerate(images):
        image_id = image.get("image_id")
        if not isinstance(image_id, str) or not image_id.strip():
            image_id = f"image-{index + 1}"
        image_type = image.get("image_type")
        if image_type not in ("main", "detail"):
            image_type = "main" if index == 0 else "detail"

        if "path" in image:
            path = image["path"]
            if not isinstance(path, str) or not path.strip():
                evidence = _blank_evidence(image_id, image_type)
                evidence["source"] = "local_image"
                evidence["scan_errors"].append("IMAGE_PATH_INVALID")
            else:
                evidence = scanner.scan(image_root / Path(path).expanduser(), image_id, image_type)
        else:
            evidence = _provided_evidence(image, image_id, image_type)
            if isinstance(evidence["labels"], list) and isinstance(evidence["ocr_text"], str):
                for label in snapshot.rules["material"]["forbidden_labels"]:
                    if unicodedata.normalize("NFKC", label).casefold() in evidence["ocr_text"].casefold() and label not in evidence["labels"]:
                        evidence["labels"].append(label)
        prepared.append(evidence)
    return prepared
