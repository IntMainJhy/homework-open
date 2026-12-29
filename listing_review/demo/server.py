"""本地演示 HTTP 接口。审核执行始终复用项目 CLI 与审计记录。"""

import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from listing_review.demo.products import MAX_REQUEST_BYTES, ProductStore
from listing_review.rules import load_rules, load_snapshot
from listing_review.skills.audit import AuditLog


ROOT = Path(__file__).resolve().parents[2]
STATIC = Path(__file__).resolve().parent / "static"
DEFAULT_AUDIT = ROOT / "var" / "demo" / "audit.jsonl"
DEFAULT_RULES = ROOT / "rules" / "v2.json"
MATERIALS = {"clean.png", "phone.png", "qr.png", "forbidden.png"}
RUN_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


@dataclass(frozen=True)
class DemoCase:
    id: str
    title: str
    description: str
    input_file: str
    evaluation_case: str | None = None


CASES = (
    DemoCase("image_pass", "正常图片", "四个 Agent 审核后，等待人工终审", "image_pass.json"),
    DemoCase("image_phone", "图片手机号", "真实 OCR 识别详情图中的演示手机号", "image_phone.json"),
    DemoCase("image_qr", "图片二维码", "检测二维码轮廓并提前拦截", "image_qr.json"),
    DemoCase("image_mark", "违禁标识", "匹配教学标识图案", "image_mark.json"),
    DemoCase("modify", "文案与属性缺陷", "命中全网第一并发现必填属性缺失", "modify.json"),
    DemoCase("image_unavailable", "图片读取失败", "扫描证据缺失，转入待复核", "image_unavailable.json"),
    DemoCase(
        "injected-initial-ocr-miss", "初审 OCR 漏判", "课程评估注入首轮采集漏判，独立复核重新发现风险",
        "image_phone.json", evaluation_case="injected-initial-ocr-miss",
    ),
)
CASE_MAP = {case.id: case for case in CASES}


class DemoRunError(RuntimeError):
    """演示执行错误。"""


def case_data(case: DemoCase) -> dict:
    data = json.loads((ROOT / "examples" / case.input_file).read_text(encoding="utf-8"))
    images = []
    for image in data["images"]:
        item = {
            key: image.get(key)
            for key in ("image_id", "image_type", "ocr_text", "scan_status", "qr_detected", "labels")
        }
        path = image.get("path")
        if isinstance(path, str) and Path(path).name in MATERIALS:
            item["url"] = f"/materials/{Path(path).name}"
        images.append(item)

    product = {
        key: data.get(key)
        for key in ("product_id", "title", "description", "category", "attributes", "price")
    }
    product["images"] = images
    return {"id": case.id, "title": case.title, "description": case.description, "product": product}


class DemoRunner:
    def __init__(self, audit_path: Path = DEFAULT_AUDIT, rule_path: Path = DEFAULT_RULES):
        self.audit = AuditLog(audit_path.resolve())
        self.rule_path = rule_path.resolve()
        self.products = ProductStore(self.audit.path.parent / (self.audit.path.stem + "-products"), self.audit)

    def rule_versions(self) -> list[dict]:
        """列出仓库内可用的规则版本及其内容指纹，供版本回溯演示。"""
        versions = []
        for path in sorted((ROOT / "rules").glob("*.json")):
            try:
                snapshot = load_snapshot(path)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            versions.append({
                "file": path.name, "version": snapshot.rules["version"],
                "digest": snapshot.digest, "active": path.resolve() == self.rule_path,
            })
        return versions

    def run_human_review(self, run_id: str, data: dict) -> dict:
        """对教学样例等无商品记录的运行登记人工终审。"""
        if not RUN_ID.fullmatch(run_id):
            raise ValueError("运行编号格式无效")
        reviewer = data.get("reviewer")
        reason = data.get("reason")
        decision = data.get("decision")
        if not isinstance(reviewer, str) or not reviewer.strip() or len(reviewer) > 100:
            raise ValueError("请填写审核人（最多 100 字）")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
            raise ValueError("请填写终审理由（最多 1000 字）")
        if decision not in ("通过", "驳回", "要求修改"):
            raise ValueError("请选择人工终审决定")
        events = self.audit.read_run(run_id)
        if any(event["event"] == "human_review" for event in events):
            raise ValueError("本次审核已登记人工决定")
        final = next((event for event in reversed(events) if event["event"] == "final"), None)
        if final is None:
            raise ValueError("审核运行尚未完成")
        if decision == "通过" and final["report"]["status"] != "待人工终审":
            raise ValueError("当前资料需要整改或补充证据，重新提交后方可人工通过")
        self.audit.record_human_review(run_id, reviewer.strip(), decision, reason.strip())
        events = self.audit.read_run(run_id)
        human = next((event for event in reversed(events) if event["event"] == "human_review"), None)
        return {"run_id": run_id, "report": final["report"], "events": events, "human_review": human}

    def run_case(self, identifier: str) -> dict:
        case = CASE_MAP.get(identifier)
        if case is None:
            raise ValueError("请选择有效的演示样例")

        if case.evaluation_case is not None:
            command = [
                sys.executable, "-m", "listing_review.evaluate",
                "--manifest", str(ROOT / "evaluation" / "cases.json"), "--case", case.evaluation_case,
            ]
        else:
            command = [sys.executable, "-m", "listing_review", str(ROOT / "examples" / case.input_file)]
        result = self._execute(command, case.evaluation_case)
        return {"case": case_data(case), **result}

    def run_input(self, path: Path) -> dict:
        return self._execute([sys.executable, "-m", "listing_review", str(path)])

    def _execute(self, command: list[str], evaluation_case: str | None = None) -> dict:
        start = time.perf_counter()
        command.extend(["--rules", str(self.rule_path), "--audit", str(self.audit.path)])

        # 子进程独立运行，评估用 OCR 漏判注入互不影响普通审核请求。
        result = subprocess.run(
            command, cwd=ROOT, capture_output=True, encoding="utf-8", timeout=540,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        if result.returncode and not (evaluation_case is not None and result.returncode == 1):
            raise DemoRunError(result.stderr.strip() or "审核运行未完成")
        try:
            output = json.loads(result.stdout)
            outcome = output["cases"][0] if evaluation_case is not None else None
            run_id = outcome["run_id"] if outcome is not None else output["run_id"]
            events = self.audit.read_run(run_id)
            report = next(event["report"] for event in reversed(events) if event["event"] == "final")
        except (ValueError, KeyError, IndexError, TypeError, StopIteration) as error:
            raise DemoRunError("审核未产生完整报告，请检查审计日志") from error

        return {
            "report": report,
            "events": events,
            "elapsed_ms": round((time.perf_counter() - start) * 1000),
            "evaluation": {"passed": outcome["passed"], "case_id": outcome["id"]} if outcome is not None else None,
        }


class DemoServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], runner: DemoRunner):
        self.runner = runner
        super().__init__(address, DemoHandler)


class DemoHandler(BaseHTTPRequestHandler):
    server: DemoServer

    def _send_bytes(self, data: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, data, status: int = 200) -> None:
        encoded = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send_bytes(encoded, "application/json; charset=utf-8", status)

    def _serve_file(self, path: Path, content_type: str) -> None:
        try:
            data = path.read_bytes()
        except OSError:
            self.send_error(404)
            return
        self._send_bytes(data, content_type)

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        static_files = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/static/styles.css": ("styles.css", "text/css; charset=utf-8"),
            "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/static/art/basalt-landscape.jpg": ("art/basalt-landscape.jpg", "image/jpeg"),
            "/static/art/lava-vein.jpg": ("art/lava-vein.jpg", "image/jpeg"),
            "/static/fonts/inter.woff2": ("fonts/inter.woff2", "font/woff2"),
            "/static/fonts/playfair-display.woff2": ("fonts/playfair-display.woff2", "font/woff2"),
            "/static/fonts/jetbrains-mono.woff2": ("fonts/jetbrains-mono.woff2", "font/woff2"),
        }
        if path in static_files:
            name, content_type = static_files[path]
            self._serve_file(STATIC / name, content_type)
            return
        if path == "/api/cases":
            try:
                cases = [case_data(case) for case in CASES]
            except (OSError, ValueError, KeyError):
                self._send_json({"error": "无法读取演示样例，请检查 examples 目录"}, 500)
                return
            self._send_json(cases)
            return
        if path == "/api/config":
            try:
                rules = load_rules(self.server.runner.rule_path)
                self._send_json({"version": rules["version"], "categories": rules["categories"]})
            except (OSError, ValueError, KeyError):
                self._send_json({"error": "无法读取规则文件"}, 500)
            return
        if path == "/api/rules":
            self._product_response(self.server.runner.rule_versions)
            return
        if path == "/api/products":
            self._product_response(self.server.runner.products.list_products)
            return
        parts = path.split("/")
        if len(parts) == 4 and parts[1:3] == ["api", "products"]:
            self._product_response(lambda: self.server.runner.products.detail(parts[3]))
            return
        if len(parts) == 4 and parts[1] == "uploads":
            try:
                file, mime = self.server.runner.products.image(parts[2], parts[3])
                self._serve_file(file, mime)
            except (OSError, ValueError, KeyError):
                self.send_error(404)
            return
        if path == "/materials/product-cup.jpg":
            self._serve_file(ROOT / "examples" / "materials" / "product-cup.jpg", "image/jpeg")
            return
        if path in {f"/materials/{name}" for name in MATERIALS}:
            self._serve_file(ROOT / "examples" / "materials" / path.rsplit("/", 1)[-1], "image/png")
            return
        self.send_error(404)

    def _product_response(self, operation, success: int = 200) -> None:
        try:
            self._send_json(operation(), success)
        except FileNotFoundError:
            self._send_json({"error": "商品不存在"}, 404)
        except (ValueError, OverflowError) as error:
            self._send_json({"error": str(error)}, 400)
        except ImportError:
            self._send_json({"error": "请先安装 requirements-images.txt"}, 503)
        except (DemoRunError, OSError, subprocess.TimeoutExpired) as error:
            self._send_json({"error": f"运行失败：{error}"}, 500)

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        parts = path.split("/")
        human = len(parts) == 5 and parts[1:3] == ["api", "products"] and parts[4] == "human-review"
        resubmit = len(parts) == 5 and parts[1:3] == ["api", "products"] and parts[4] == "resubmit"
        run_human = len(parts) == 5 and parts[1:3] == ["api", "runs"] and parts[4] == "human-review"
        if path not in ("/api/run", "/api/products") and not (human or resubmit or run_human):
            self.send_error(404)
            return
        if self.headers.get_content_type() != "application/json":
            self._send_json({"error": "请求须为 JSON 格式"}, 415)
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
            limit = MAX_REQUEST_BYTES if path == "/api/products" or resubmit else 8192
            if not 1 <= size <= limit:
                raise ValueError("请求参数格式或大小有误")
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError("请求须为 JSON 对象")
        except (ValueError, UnicodeError) as error:
            self._send_json({"error": str(error)}, 400)
            return

        runner = self.server.runner
        if path == "/api/products":
            self._product_response(lambda: runner.products.submit(payload, runner.run_input), 201)
        elif resubmit:
            self._product_response(lambda: runner.products.resubmit(parts[3], payload, runner.run_input), 201)
        elif human:
            self._product_response(lambda: runner.products.human_review(parts[3], payload))
        elif run_human:
            self._run_response(lambda: runner.run_human_review(parts[3], payload))
        else:
            identifier = payload.get("case")
            if not isinstance(identifier, str) or identifier not in CASE_MAP:
                self._send_json({"error": "请选择有效的演示样例"}, 400)
                return
            self._product_response(lambda: runner.run_case(identifier))

    def _run_response(self, operation) -> None:
        try:
            self._send_json(operation())
        except ValueError as error:
            message = str(error)
            self._send_json({"error": message}, 404 if "未找到对应审核运行" in message else 400)
        except OSError as error:
            self._send_json({"error": f"审计日志读取失败：{error}"}, 500)
