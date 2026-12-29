"""本地商家商品库：保管上传资料、关联审核记录和人工终审意见。"""

import base64
import binascii
import json
import math
import re
import shutil
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from threading import Lock
from uuid import uuid4

from listing_review.models import Product
from listing_review.skills.audit import AuditLog


MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGES = 5
MAX_REQUEST_BYTES = 36 * 1024 * 1024
IMAGE_FORMATS = {"PNG": ("png", "image/png"), "JPEG": ("jpg", "image/jpeg"), "WEBP": ("webp", "image/webp")}
PRODUCT_ID = re.compile(r"[a-f0-9]{32}")
IMAGE_NAME = re.compile(r"image-[1-5]\.(png|jpg|webp)")


def _text(value, label: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"请填写{label}（最多 {limit} 字）")
    return value.strip()


def _decode_image(data: object) -> tuple[bytes, str]:
    from PIL import Image

    if not isinstance(data, str) or len(data) > (MAX_IMAGE_BYTES + 2) // 3 * 4:
        raise ValueError("单张图片大小不得超过 5 MB")
    try:
        raw = base64.b64decode(data, validate=True)
        if not raw or len(raw) > MAX_IMAGE_BYTES:
            raise ValueError("图片大小无效")
        with Image.open(BytesIO(raw)) as image:
            image_format = image.format
            if image_format not in IMAGE_FORMATS or image.width * image.height > 24_000_000:
                raise ValueError("请上传 2400 万像素以内的 PNG、JPG 或 WebP 图片")
            if getattr(image, "n_frames", 1) != 1:
                raise ValueError("请上传静态商品图片")
            image.verify()
    except (binascii.Error, OSError, Image.DecompressionBombError) as error:
        raise ValueError("图片无法读取，请重新选择") from error
    return raw, IMAGE_FORMATS[image_format][0]


def _fields(payload: dict) -> dict:
    """校验并归一化商品文本、属性与价格字段。"""
    attributes = payload.get("attributes", {})
    if not isinstance(attributes, dict) or len(attributes) > 30 or any(
        not isinstance(key, str) or not 1 <= len(key.strip()) <= 50
        or not isinstance(value, str) or len(value) > 300 for key, value in attributes.items()
    ):
        raise ValueError("属性格式无效")
    price = payload.get("price")
    if type(price) not in (int, float) or not math.isfinite(price) or price < 0:
        raise ValueError("请填写有效的非负价格")
    return {
        "title": _text(payload.get("title"), "商品标题", 120),
        "description": _text(payload.get("description"), "商品详情", 3000),
        "category": _text(payload.get("category"), "类目", 100),
        "attributes": attributes,
        "price": price,
    }


class ProductStore:
    def __init__(self, root: Path, audit: AuditLog):
        self.root = root.resolve()
        self.audit = audit
        self.lock = Lock()

    def _directory(self, identifier: str) -> Path:
        if not PRODUCT_ID.fullmatch(identifier):
            raise FileNotFoundError("商品不存在")
        return self.root / identifier

    def _record(self, identifier: str) -> dict:
        path = self._directory(identifier) / "record.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def image(self, identifier: str, name: str) -> tuple[Path, str]:
        if not IMAGE_NAME.fullmatch(name):
            raise FileNotFoundError("图片不存在")
        record = self._record(identifier)
        if not any(image["url"] == f"/uploads/{identifier}/{name}" for image in record["product"]["images"]):
            raise FileNotFoundError("图片不存在")
        content_type = next(mime for extension, mime in IMAGE_FORMATS.values() if name.endswith(f".{extension}"))
        return self._directory(identifier) / name, content_type

    def _create(self, fields: dict, sources: list, run_input, resubmitted_from: str | None = None) -> dict:
        """写入商品资料与图片，执行审核并落盘记录。sources 为 base64 字符串或 (文件名, 字节)。"""
        identifier = uuid4().hex
        product = {"product_id": identifier, **fields, "images": []}
        directory = self._directory(identifier)
        directory.mkdir(parents=True)
        try:
            for index, source in enumerate(sources, 1):
                if isinstance(source, tuple):
                    name, raw = source
                else:
                    raw, extension = _decode_image(source)
                    name = f"image-{index}.{extension}"
                (directory / name).write_bytes(raw)
                product["images"].append({
                    "image_id": f"image-{index}",
                    "image_type": "main" if index == 1 else "detail",
                    "path": name,
                })
            Product.from_dict(product)
            input_path = directory / "product.json"
            input_path.write_text(json.dumps(product, ensure_ascii=False, allow_nan=False), encoding="utf-8")
            result = run_input(input_path)
            preview = {**product, "images": [
                {"image_id": image["image_id"], "image_type": image["image_type"],
                 "url": f"/uploads/{identifier}/{image['path']}"} for image in product["images"]
            ]}
            record = {
                "id": identifier, "product": preview,
                "submitted_at": datetime.now(timezone.utc).isoformat(),
                "report": result["report"], "elapsed_ms": result["elapsed_ms"],
                "resubmitted_from": resubmitted_from,
            }
            # 写入标记才使商品对列表可见，审核失败时清理未完成记录。
            temporary = directory / "record.tmp"
            temporary.write_text(json.dumps(record, ensure_ascii=False, allow_nan=False), encoding="utf-8")
            temporary.replace(directory / "record.json")
        except Exception:
            shutil.rmtree(directory, ignore_errors=True)
            raise
        return self.detail(identifier)

    def submit(self, payload: dict, run_input) -> dict:
        images = payload.get("images")
        if not isinstance(images, list) or not 1 <= len(images) <= MAX_IMAGES:
            raise ValueError("请上传 1 至 5 张商品图片")
        return self._create(_fields(payload), images, run_input)

    def resubmit(self, identifier: str, payload: dict, run_input) -> dict:
        """基于既有商品整改重提：未提供的字段与图片沿用原记录。"""
        record = self._record(identifier)
        original = record["product"]
        merged = {
            key: payload[key] if key in payload else original.get(key)
            for key in ("title", "description", "category", "attributes", "price")
        }
        images = payload.get("images")
        if images is None:
            sources = []
            for image in original["images"]:
                name = image["url"].rsplit("/", 1)[-1]
                if not IMAGE_NAME.fullmatch(name):
                    raise ValueError("原记录图片无法沿用，请重新上传")
                sources.append((name, (self._directory(identifier) / name).read_bytes()))
        elif not isinstance(images, list) or not 1 <= len(images) <= MAX_IMAGES:
            raise ValueError("请上传 1 至 5 张商品图片")
        else:
            sources = images
        return self._create(_fields(merged), sources, run_input, resubmitted_from=identifier)

    def _history(self, identifier: str, limit: int = 20) -> list[dict]:
        """沿 resubmitted_from 回溯整改链，最新在前。"""
        chain = []
        seen = set()
        current = identifier
        while current and current not in seen and len(chain) < limit:
            seen.add(current)
            try:
                record = self._record(current)
            except (OSError, ValueError):
                break
            chain.append({
                "id": record["id"], "run_id": record["report"]["run_id"],
                "submitted_at": record["submitted_at"], "status": record["report"]["status"],
            })
            current = record.get("resubmitted_from")
        return chain

    def detail(self, identifier: str) -> dict:
        record = self._record(identifier)
        events = self.audit.read_run(record["report"]["run_id"])
        human = next((event for event in reversed(events) if event["event"] == "human_review"), None)
        return {
            **record, "events": events, "human_review": human,
            "status": self.status(record, human), "history": self._history(identifier),
        }

    @staticmethod
    def status(record: dict, human: dict | None) -> str:
        if human is not None:
            return {"通过": "人工通过", "驳回": "人工驳回", "要求修改": "待商家修改"}[human["decision"]]
        return record["report"]["status"]

    def list_products(self) -> list[dict]:
        items = []
        for path in self.root.glob("*/record.json"):
            record = self.detail(path.parent.name)
            items.append({key: value for key, value in record.items() if key not in ("events", "history")})
        return sorted(items, key=lambda item: item["submitted_at"], reverse=True)

    def human_review(self, identifier: str, data: dict) -> dict:
        reviewer = _text(data.get("reviewer"), "审核人", 100)
        reason = _text(data.get("reason"), "终审理由", 1000)
        decision = data.get("decision")
        if decision not in ("通过", "驳回", "要求修改"):
            raise ValueError("请选择人工终审决定")
        with self.lock:
            record = self.detail(identifier)
            if record["human_review"] is not None:
                raise ValueError("本次审核已登记人工决定，修改后请重新提交")
            if decision == "通过" and record["report"]["status"] != "待人工终审":
                raise ValueError("当前资料需要整改或补充证据，重新提交后方可人工通过")
            self.audit.record_human_review(record["report"]["run_id"], reviewer, decision, reason)
            return self.detail(identifier)
