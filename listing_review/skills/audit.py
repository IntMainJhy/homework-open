"""Skill 3：JSONL 结构化审计，记录脱敏输入、结果、规则版本及执行轨迹。"""

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from listing_review.skills.material import redact_phones


def _redact(value):
    if isinstance(value, str):
        return redact_phones(value)
    if isinstance(value, dict):
        return {
            redact_phones(key): item if key in ("sha256", "rule_digest", "image_sha256", "run_id") else _redact(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redact(item) for item in value]
    return value


def _canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


class AuditLog:
    def __init__(self, path: Path):
        self.path = path

    def record(self, run_id: str, event: str, **details) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            **_redact(details), "time": datetime.now(timezone.utc).isoformat(),
            "run_id": run_id, "event": event,
        }
        encoded = (json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
        # 单次追加一个完整事件，使并发的审核运行可以共享同一日志文件。
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            if os.write(fd, encoded) != len(encoded):
                raise OSError("审计日志未完整写入")
        finally:
            os.close(fd)

    @staticmethod
    def input_summary(context: dict) -> dict:
        encoded = _canonical(context).encode("utf-8")
        return {
            "fields": sorted(context),
            "sha256": hashlib.sha256(encoded).hexdigest(),
            "snapshot": _redact(context),
        }

    def read_run(self, run_id: str) -> list[dict]:
        events = []
        with self.path.open(encoding="utf-8") as file:
            for line_number, line in enumerate(file, 1):
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                    if not isinstance(event, dict):
                        raise ValueError("事件格式无效")
                except ValueError as error:
                    raise ValueError(f"审计日志第 {line_number} 行损坏") from error
                if event.get("run_id") == run_id:
                    events.append(event)
        if not events:
            raise ValueError("未找到对应审核运行")
        return events

    def record_human_review(self, run_id: str, reviewer: str, decision: str, reason: str) -> dict:
        if not reviewer.strip() or not reason.strip():
            raise ValueError("人工终审必须填写审核人和理由")
        if decision not in ("通过", "驳回", "要求修改"):
            raise ValueError("人工终审决定无效")
        events = self.read_run(run_id)
        final = next((event for event in reversed(events) if event["event"] == "final"), None)
        if final is None:
            raise ValueError("审核运行尚未完成")
        report = final["report"]
        details = {
            "reviewer": reviewer, "decision": decision, "reason": reason,
            "rule_version": report["rule_version"], "rule_digest": report.get("rule_digest"),
            "system_recommendation": report["recommendation"], "system_status": report["status"],
        }
        self.record(run_id, "human_review", **details)
        return {"run_id": run_id, **_redact(details)}
