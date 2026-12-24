"""生成—验证调度、隔离委托、失败降级及汇总。"""

from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from listing_review.agents import category, copy, material, verifier
from listing_review.models import AgentResult, Decision, Product, ReviewReport
from listing_review.rules import load_rules
from listing_review.skills.audit import AuditLog
from listing_review.skills.contracts import Delegation, validate_contract
from listing_review.skills.scheduler import build_plan


AGENTS = {
    "material": material.run,
    "copy": copy.run,
    "category": category.run,
    "verifier": verifier.run,
}


def _evidence(results: tuple[AgentResult, ...]) -> set:
    return {
        (finding.rule_id, finding.location, finding.matched)
        for result in results for finding in result.findings
    }


def review(product: Product, rule_path: Path, audit: AuditLog, agents: dict | None = None) -> ReviewReport:
    run_id = str(uuid4())
    version = None
    results = []
    handlers = AGENTS if agents is None else agents

    def finish(recommendation: str | None, status: str, reason: str) -> ReviewReport:
        report = ReviewReport(run_id, product.product_id, version, recommendation, status, reason, tuple(results))
        audit.record(run_id, "final", report=report.to_dict())
        return report

    try:
        rules = load_rules(rule_path)
        version = rules["version"]
    except (OSError, ValueError, KeyError, TypeError):
        return finish(None, "待复核", "规则文件无法加载或校验失败")

    audit.record(run_id, "start", product_id=product.product_id, rule_version=version)
    for step in build_plan():
        context = {field: deepcopy(getattr(product, field)) for field in step.fields}
        contract = Delegation(
            step.goal, context, step.fields, "AgentResult",
            step.completion, step.failure
        )
        try:
            validate_contract(contract, step.fields)
            audit.record(
                run_id, "dispatch", agent=step.agent, rule_version=version,
                input=audit.input_summary(context), goal=contract.goal, permissions=contract.permissions,
                expected_output=contract.expected_output, completion_criteria=contract.completion_criteria,
                failure_behavior=contract.failure_behavior
            )
            result = handlers[step.agent](context, deepcopy(rules))
            if not isinstance(result, AgentResult) or result.agent != step.agent or not isinstance(result.decision, Decision):
                raise ValueError("Agent 输出不符合契约")
        except Exception as error:
            audit.record(run_id, "agent_error", agent=step.agent, error_type=type(error).__name__, rule_version=version)
            return finish(None, "待复核", f"{step.agent} 执行失败，需要人工复核")
        results.append(result)
        audit.record(run_id, "agent_result", rule_version=version, result=result.to_dict())
        if step.agent == "material" and result.decision is Decision.REJECT:
            return finish("建议驳回", "审核已拦截", result.reason)
        if result.decision is Decision.REVIEW:
            return finish(None, "待复核", result.reason)

    material_result, copy_result, category_result, verification = results
    draft_risk = _evidence((material_result, copy_result))
    verification_risk = _evidence((verification,))
    expected = Decision.MODIFY if copy_result.decision is Decision.MODIFY else Decision.PASS
    if draft_risk != verification_risk or verification.decision != expected:
        return finish(None, "待人工终审", "出稿与独立复核结论存在差异，请人工核对全部证据")
    if category_result.decision is Decision.MODIFY or copy_result.decision is Decision.MODIFY:
        return finish("建议修改", "待商家修改", "请依据命中记录修改资料后重新提交")
    if all(result.decision is Decision.PASS for result in results):
        return finish("建议通过", "待人工终审", "各审核环节及独立复核均通过，等待人工决定")
    return finish(None, "待复核", "审核结论无法自动汇总")
