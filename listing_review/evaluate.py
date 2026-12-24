"""运行可复现的课程验收评估集，并报告敏感信息早停与漏判检出率。"""

import argparse
import json
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from listing_review.image_evidence import prepare_images
from listing_review.models import AgentResult, Decision, Product
from listing_review.orchestrator import AGENTS, review
from listing_review.skills.audit import AuditLog


def evaluate(
    manifest_path: Path, rule_path: Path, audit: AuditLog,
    *, case_ids: set[str] | None = None,
) -> dict:
    cases = json.loads(manifest_path.read_text(encoding="utf-8"))
    if case_ids is not None:
        unknown = case_ids - {case["id"] for case in cases}
        if unknown:
            raise ValueError(f"未找到评估用例：{', '.join(sorted(unknown))}")
        cases = [case for case in cases if case["id"] in case_ids]
    project_root = manifest_path.resolve().parent.parent
    outcomes = []
    for case in cases:
        input_path = project_root / case["input"]
        product = Product.from_dict(json.loads(input_path.read_text(encoding="utf-8")))
        handlers = dict(AGENTS)
        injected = case.get("inject_miss")
        scan_miss = case.get("inject_scan_miss")
        if injected:
            if injected not in ("material", "copy"):
                raise ValueError("注入漏判只能用于生成阶段")

            def miss(context, rules, agent=injected):
                return AgentResult(agent, Decision.PASS, (), "评估专用：植入错误通过结论")

            handlers[injected] = miss

        scanner = nullcontext()
        if scan_miss:
            if scan_miss != "MAT-001":
                raise ValueError("目前支持注入初审 OCR 手机号漏判")
            scans = 0

            def miss_first_scan(images, snapshot, root):
                nonlocal scans
                evidence = prepare_images(images, snapshot, root)
                scans += 1
                if scans == 1:
                    for image in evidence:
                        image["ocr_text"] = ""
                        image["ocr_regions"] = []
                return evidence

            scanner = patch("listing_review.orchestrator.prepare_images", side_effect=miss_first_scan)

        with scanner:
            report = review(product, rule_path, audit, handlers, image_root=input_path.parent)
        findings = {
            finding.rule_id for result in report.results for finding in result.findings
        }
        expected_rules = set(case.get("expected_rules", []))
        # 漏判样例必须由独立复核发现风险并进入人工终审。
        verification_rules = {
            finding.rule_id
            for result in report.results if result.agent == "verifier"
            for finding in result.findings
        }
        success = (
            report.status == case["expected_status"]
            and report.recommendation == case["expected_recommendation"]
            and len(report.results) == case["executed_agents"]
            and expected_rules <= findings
            and (not (injected or scan_miss) or expected_rules <= verification_rules)
        )
        outcomes.append({
            "id": case["id"], "group": case.get("group"), "passed": success,
            "run_id": report.run_id, "rule_version": report.rule_version,
            "rule_digest": report.rule_digest, "status": report.status,
            "recommendation": report.recommendation, "executed_agents": len(report.results),
            "rule_ids": sorted(findings), "verification_rule_ids": sorted(verification_rules),
        })

    def metrics(group: str) -> dict:
        subset = [outcome for outcome in outcomes if outcome["group"] == group]
        count = sum(item["passed"] for item in subset)
        return {"passed": count, "total": len(subset), "rate": count / len(subset) if subset else None}

    return {
        "passed": sum(outcome["passed"] for outcome in outcomes), "total": len(outcomes),
        "sensitive_gate": metrics("sensitive_gate"), "injected_miss": metrics("injected_miss"),
        "cases": outcomes,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("evaluation/cases.json"))
    parser.add_argument("--rules", type=Path, default=Path("rules/v2.json"))
    parser.add_argument("--audit", type=Path, default=Path("var/evaluation.jsonl"))
    parser.add_argument("--case", action="append", metavar="CASE_ID", help="仅运行指定评估用例，可重复指定")
    args = parser.parse_args()
    try:
        report = evaluate(args.manifest, args.rules, AuditLog(args.audit), case_ids=set(args.case) if args.case else None)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(2, f"评估未完成：{error}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["passed"] != report["total"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
