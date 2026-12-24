"""CLI：商品审核、审计回溯与人工终审。"""

import argparse
import json
from pathlib import Path

from listing_review.models import Product
from listing_review.orchestrator import review
from listing_review.skills.audit import AuditLog


def main() -> None:
    parser = argparse.ArgumentParser(description="商品上架资料多智能体预审")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("input", nargs="?", type=Path, help="商品 JSON 资料")
    mode.add_argument("--trace", metavar="RUN_ID", help="按运行编号回溯审计事件")
    mode.add_argument("--human-review", metavar="RUN_ID", help="记录人工终审决定")
    parser.add_argument("--rules", type=Path, default=Path("rules/v2.json"), help="指定版本的规则文件")
    parser.add_argument("--audit", type=Path, default=Path("var/audit.jsonl"), help="审计日志路径")
    parser.add_argument("--agent-timeout", type=float, default=60.0, help="每个 Agent 执行时间上限（秒）")
    parser.add_argument("--scan-timeout", type=float, default=120.0, help="每轮独立图片扫描等待上限（秒）")
    parser.add_argument("--reviewer", help="人工审核人标识")
    parser.add_argument("--decision", choices=("通过", "驳回", "要求修改"), help="人工终审决定")
    parser.add_argument("--reason", help="人工终审理由")
    args = parser.parse_args()
    audit = AuditLog(args.audit)
    try:
        if args.trace:
            output = audit.read_run(args.trace)
        elif args.human_review:
            if not all((args.reviewer, args.decision, args.reason)):
                parser.error("人工终审需要 --reviewer、--decision 和 --reason")
            output = audit.record_human_review(args.human_review, args.reviewer, args.decision, args.reason)
        else:
            product = Product.from_dict(json.loads(args.input.read_text(encoding="utf-8")))
            report = review(
                product, args.rules, audit, image_root=args.input.resolve().parent,
                agent_timeout=args.agent_timeout, scan_timeout=args.scan_timeout,
            )
            output = report.to_dict()
    except (OSError, ValueError, TypeError) as error:
        parser.exit(2, f"操作未完成：{error}\n")
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
