"""CLI: python -m listing_review examples/pass.json"""

import argparse
import json
from pathlib import Path

from listing_review.models import Product
from listing_review.orchestrator import review
from listing_review.skills.audit import AuditLog


def main() -> None:
    parser = argparse.ArgumentParser(description="商品上架资料多智能体预审（教学初版）")
    parser.add_argument("input", type=Path, help="商品 JSON 资料")
    parser.add_argument("--rules", type=Path, default=Path("rules/v1.json"), help="指定版本的规则文件")
    parser.add_argument("--audit", type=Path, default=Path("var/audit.jsonl"), help="审计日志路径")
    args = parser.parse_args()
    try:
        product = Product.from_dict(json.loads(args.input.read_text(encoding="utf-8")))
        report = review(product, args.rules, AuditLog(args.audit))
    except (OSError, ValueError, TypeError) as error:
        parser.exit(2, f"审核未完成：{error}\n")
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
