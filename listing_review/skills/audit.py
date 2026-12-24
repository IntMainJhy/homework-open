"""Skill 3：结构化审计，输入记录授权字段及摘要哈希。"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


class AuditLog:
    def __init__(self, path: Path):
        self.path = path

    def record(self, run_id: str, event: str, **details) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "time": datetime.now(timezone.utc).isoformat(),
            "run_id": run_id, "event": event, **details,
        }
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n")

    @staticmethod
    def input_summary(context: dict) -> dict:
        encoded = json.dumps(context, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return {"fields": sorted(context), "sha256": hashlib.sha256(encoded).hexdigest()}
