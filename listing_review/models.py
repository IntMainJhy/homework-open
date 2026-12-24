"""跨模块的输入、风险证据与审核结果契约。"""

from dataclasses import asdict, dataclass
from enum import StrEnum
import math


class Decision(StrEnum):
    PASS = "通过"
    REJECT = "驳回"
    MODIFY = "修改"
    REVIEW = "待复核"


@dataclass(frozen=True)
class Finding:
    rule_id: str
    location: str
    matched: str  # 敏感内容须脱敏
    message: str
    image_id: str | None = None
    bbox: tuple[int, int, int, int] | None = None  # 像素坐标 [x1, y1, x2, y2]


@dataclass(frozen=True)
class AgentResult:
    agent: str
    decision: Decision
    findings: tuple[Finding, ...]
    reason: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Product:
    product_id: str
    title: str
    description: str
    category: str
    attributes: dict
    price: float | None
    images: list[dict]

    @classmethod
    def from_dict(cls, data: dict) -> "Product":
        if not isinstance(data, dict):
            raise ValueError("商品资料应为 JSON 对象")
        product_id = data.get("product_id")
        if not isinstance(product_id, str) or not product_id.strip():
            raise ValueError("product_id 为必填字符串")
        text_fields = ("title", "description", "category")
        for field in text_fields:
            if not isinstance(data.get(field, ""), str):
                raise ValueError(f"{field} 必须是字符串")
        attributes = data.get("attributes", {})
        images = data.get("images", [])
        if not isinstance(attributes, dict):
            raise ValueError("attributes 必须是对象")
        if not isinstance(images, list) or any(not isinstance(image, dict) for image in images):
            raise ValueError("images 必须是对象数组")
        price = data.get("price")
        if price is not None and (isinstance(price, bool) or not isinstance(price, (int, float))):
            raise ValueError("price 必须是数字")
        if price is not None:
            try:
                if not math.isfinite(price):
                    raise ValueError("price 必须是有限数字")
            except OverflowError as error:
                raise ValueError("price 超出可处理的数值范围") from error
        return cls(
            product_id, *(data.get(field, "") for field in text_fields),
            attributes, price, images
        )


@dataclass(frozen=True)
class ReviewReport:
    run_id: str
    product_id: str
    rule_version: str | None
    recommendation: str | None
    status: str
    reason: str
    results: tuple[AgentResult, ...]
    rule_digest: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)
