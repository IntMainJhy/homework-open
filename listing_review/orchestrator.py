"""执行生成—验证计划，隔离委托上下文、记录证据并处理失败降级。"""

import math
from copy import deepcopy
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from uuid import uuid4

from listing_review.agents import category, copy, material, verifier
from listing_review.image_evidence import prepare_images
from listing_review.models import AgentResult, Decision, Product, ReviewReport
from listing_review.rules import load_snapshot
from listing_review.skills.audit import AuditLog
from listing_review.skills.contracts import Delegation, validate_contract, validate_result
from listing_review.skills.scheduler import build_plan


AGENTS = {
    "material": material.run,
    "copy": copy.run,
    "category": category.run,
    "verifier": verifier.run,
}


def _evidence(results: tuple[AgentResult, ...]) -> set[tuple[str, str, str]]:
    return {
        (finding.rule_id, finding.location, finding.matched)
        for result in results for finding in result.findings
    }


def _risk_list(evidence: set[tuple[str, str, str]]) -> list[dict]:
    return [
        {"rule_id": rule_id, "location": location, "matched": matched}
        for rule_id, location, matched in sorted(evidence)
    ]


def _bounded_call(call, timeout: float):
    responses = Queue(maxsize=1)

    def execute() -> None:
        try:
            responses.put((call(), None))
        except Exception as error:
            responses.put((None, error))

    # 超时后迟到结果不会进入审核报告。
    Thread(target=execute, daemon=True).start()
    try:
        result, error = responses.get(timeout=timeout)
    except Empty as error:
        raise TimeoutError("执行超时") from error
    if error is not None:
        raise error
    return result


def review(
    product: Product, rule_path: Path, audit: AuditLog, agents: dict | None = None,
    *, image_root: Path | None = None, agent_timeout: float = 60.0, scan_timeout: float = 120.0,
) -> ReviewReport:
    if not math.isfinite(agent_timeout) or agent_timeout <= 0:
        raise ValueError("Agent 超时设置须为正数")
    if not math.isfinite(scan_timeout) or scan_timeout <= 0:
        raise ValueError("图片扫描超时设置须为正数")
    run_id = str(uuid4())
    version = None
    digest = None
    results = []
    attempted = set()
    plan = build_plan()
    handlers = AGENTS if agents is None else agents

    def finish(recommendation: str | None, status: str, reason: str) -> ReviewReport:
        for step in plan:
            if step.agent not in attempted:
                audit.record(
                    run_id, "skipped", agent=step.agent, phase=step.phase,
                    rule_version=version, rule_digest=digest, reason=reason,
                )
        report = ReviewReport(run_id, product.product_id, version, recommendation, status, reason, tuple(results), digest)
        audit.record(run_id, "final", rule_version=version, rule_digest=digest, report=report.to_dict())
        return report

    try:
        snapshot = load_snapshot(rule_path)
        rules = snapshot.rules
        version, digest = rules["version"], snapshot.digest
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
        audit.record(run_id, "start", product_id=product.product_id, rule_version=None, rule_digest=None)
        audit.record(run_id, "rule_error", rule_file=rule_path.name, error_type=type(error).__name__)
        return finish(None, "待复核", "规则文件无法加载或校验失败")

    audit.record(
        run_id, "start", product_id=product.product_id, rule_version=version, rule_digest=digest,
        plan=[{"agent": step.agent, "phase": step.phase, "permissions": step.fields} for step in plan],
    )

    # 初审与复核分别采集证据，原始图片来源与规则版本在整个流程中保持一致。
    fields = {field for step in plan for field in step.fields}
    source = {field: deepcopy(getattr(product, field)) for field in fields}
    raw_images = source["images"]
    root = image_root or Path.cwd()

    def collect(phase: str) -> list[dict]:
        images = _bounded_call(
            lambda: prepare_images(deepcopy(raw_images), deepcopy(snapshot), root), scan_timeout
        )
        audit.record(
            run_id, "input_prepared" if phase == "material_gate" else "verification_input_prepared",
            phase=phase, rule_version=version, rule_digest=digest,
            images=[
                {key: image.get(key) for key in ("image_id", "image_type", "source", "image_sha256", "scan_status", "scan_errors")}
                for image in images
            ],
        )
        return images

    try:
        source["images"] = collect("material_gate")
    except Exception as error:
        audit.record(run_id, "input_error", phase="material_gate", error_type=type(error).__name__, rule_version=version, rule_digest=digest)
        reason = "素材检测超时，需要人工复核" if isinstance(error, TimeoutError) else "图片检测准备失败，需要补充素材"
        return finish(None, "待复核", reason)

    for step in plan:
        if step.phase == "verification":
            audit.record(
                run_id, "draft_generated", rule_version=version, rule_digest=digest,
                results=[result.to_dict() for result in results],
            )
            try:
                verification_images = collect("verification")
            except Exception as error:
                audit.record(run_id, "input_error", phase="verification", error_type=type(error).__name__, rule_version=version, rule_digest=digest)
                return finish(None, "待人工终审", "独立素材采集失败或超时，请人工核查原始素材")
            initial_identity = [(image.get("image_id"), image.get("image_sha256")) for image in source["images"]]
            verification_identity = [(image.get("image_id"), image.get("image_sha256")) for image in verification_images]
            if initial_identity != verification_identity:
                audit.record(run_id, "input_changed", phase="verification", rule_version=version, rule_digest=digest)
                return finish(None, "待人工终审", "初审与复核的图片内容发生变化，请核对原始素材后重新审核")
            source["images"] = verification_images

        context = {field: deepcopy(source[field]) for field in step.fields}
        contract = Delegation(step.goal, context, step.fields, "AgentResult", step.completion, step.failure)
        attempted.add(step.agent)
        operation = "contract_validation"
        try:
            validate_contract(contract, step.fields)
            audit.record(
                run_id, "dispatch", agent=step.agent, phase=step.phase, rule_version=version, rule_digest=digest,
                input=audit.input_summary(context), goal=contract.goal, permissions=contract.permissions,
                expected_output=contract.expected_output, completion_criteria=contract.completion_criteria,
                failure_behavior=contract.failure_behavior,
            )
            operation = "agent_execution"
            result = _bounded_call(lambda: handlers[step.agent](deepcopy(context), deepcopy(rules)), agent_timeout)
            operation = "output_validation"
            result = validate_result(result, step.agent, step.fields, step.rule_prefixes, context=context, rules=rules)
            if step.agent == "material" and result.decision is Decision.MODIFY:
                raise ValueError("素材门禁必须给出通过、驳回或待复核")
        except Exception as error:
            audit.record(
                run_id, "agent_error", agent=step.agent, phase=step.phase, error_type=type(error).__name__,
                operation=operation, rule_version=version, rule_digest=digest,
                detail=str(error) if operation != "agent_execution" else None,
            )
            status = "待人工终审" if step.phase == "verification" else "待复核"
            failure = "执行超时" if isinstance(error, TimeoutError) else "执行或契约校验失败"
            return finish(None, status, f"{step.agent} {failure}，需要人工核查")
        results.append(result)
        audit.record(
            run_id, "agent_result", agent=step.agent, phase=step.phase,
            rule_version=version, rule_digest=digest, result=result.to_dict(),
        )
        if step.agent == "material" and result.decision is Decision.REJECT:
            return finish("建议驳回", "审核已拦截", result.reason)
        if result.decision is Decision.REVIEW and step.phase != "verification":
            return finish(None, "待复核", result.reason)

    material_result, copy_result, category_result, verification = results
    draft_risk = _evidence((material_result, copy_result))
    verification_risk = _evidence((verification,))
    expected = copy_result.decision
    consistent = draft_risk == verification_risk and verification.decision is expected
    audit.record(
        run_id, "verification_compared", rule_version=version, rule_digest=digest, consistent=consistent,
        draft_decision=expected, verification_decision=verification.decision,
        draft_only=_risk_list(draft_risk - verification_risk),
        verification_only=_risk_list(verification_risk - draft_risk),
    )
    if verification.decision is Decision.REVIEW:
        return finish(None, "待人工终审", f"独立复核未完成：{verification.reason}，请人工核查差异证据")
    if not consistent:
        return finish(None, "待人工终审", "出稿与独立复核结论存在差异，请人工核对全部证据")

    if Decision.REJECT in (copy_result.decision, category_result.decision):
        return finish("建议驳回", "待人工终审", "初审存在驳回结论，独立复核一致，请人工处理")
    if Decision.MODIFY in (copy_result.decision, category_result.decision):
        return finish("建议修改", "待商家修改", "请依据命中记录修改资料后重新提交")
    if all(result.decision is Decision.PASS for result in results):
        return finish("建议通过", "待人工终审", "各审核环节及独立复核均通过，等待人工决定")
    return finish(None, "待复核", "审核结论无法自动汇总")
