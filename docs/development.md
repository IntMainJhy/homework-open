# 协作接口与验收说明

## 1. 输入与输出契约

商品输入为 JSON 对象，使用 `examples/pass.json` 的结构化证据模式，或者使用 `examples/image_phone.json` 的本地图片模式。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| product_id | string | 商品标识，必填 |
| title, description | string | 商品标题与详情 |
| category | string | 类目 |
| attributes | object | 类目属性 |
| price | number / null | 价格，单位元 |
| images | array | 主图或详情图的本地路径、结构化原始检测证据 |

本地图片输入格式如下。

```json
{
  "image_id": "detail-1",
  "image_type": "detail",
  "path": "materials/phone.png"
}
```

相对路径以商品 JSON 所在目录为基准，也支持绝对路径。本地模式自动运行 OCR、二维码轮廓检测与违禁标识识别。路径存在时以实际文件的检测结果为准；扫描器失败、缺失图片或 OCR 置信度过低时转待复核，已确认的违规证据优先触发门禁。

结构化证据可以直接提供 `image_id`、`ocr_text`、`qr_detected`、`labels`、`scan_status`，便于各 Agent 联调。检测完整时使用 `complete`，二维码检测未知时使用 null。实际上传的图片使用本地图片模式。

### Agent 统一接口

```python
from listing_review.models import AgentResult, Decision, Finding

def run(context: dict, rules: dict) -> AgentResult:
    return AgentResult("copy", Decision.PASS, (), "文案检查通过")
```

Agent 可以依据自己的工具、模型或业务策略生成结论。结论值使用 `Decision.PASS`、`REJECT`、`MODIFY`、`REVIEW`；证据由 `Finding(rule_id, location, matched, message)` 构成，素材证据可追加 `image_id`、`bbox`。图片像素框为 `[x1, y1, x2, y2]`，OCR 字符位置使用 NFKC 标准化后的文本下标，位置从 0 开始。素材、文案与属性规则编号分别使用 MAT-、COPY-、CAT- 前缀。

通过结论对应空风险清单；驳回或修改结论须有风险证据。调度器会检查身份、结论类型、理由、证据结构、位置字段与权限，同时检查文案规则是否已登记、素材规则是否受支持、命中位置是否在原始资料范围内，以及图片编号和坐标是否对应，结果异常时降级。

系统级 `recommendation` 取建议通过、建议驳回或建议修改，存在需人工判断的不确定性时为空；`status` 用于区分审核已拦截、待复核、待商家修改与待人工终审。

### 调度调用接口

```python
from pathlib import Path
from listing_review.models import Product
from listing_review.orchestrator import review
from listing_review.skills.audit import AuditLog

# data 为业务层接收的商品 JSON 对象。
report = review(
    Product.from_dict(data),
    Path("rules/v2.json"),
    AuditLog(Path("var/audit.jsonl")),
    image_root=Path("examples"),
    agent_timeout=60,
    scan_timeout=120,
)
print(report.to_dict())
```

各 Agent 负责人在自己的模块中保留公开 `run` 入口即可获得主流程集成，无需直接操作审核调度器或日志文件。

## 2. 委托与生成—验证隔离说明

调度器在派发前构建目标、上下文、权限、预期输出、完成标准、失败行为六项委托契约。

| Agent | 可读业务字段 | 写入内容 |
| --- | --- | --- |
| 素材合规 | images | 素材命中与检测完整性判断 |
| 文案违禁词 | title, description | 命中词与位置 |
| 类目属性 | category, attributes, price | 属性与价格检查 |
| 独立复核 | images, title, description | 独立复核意见 |

初审开始前，图片采集适配层从原始路径生成 OCR、二维码、标识、坐标、扫描状态等观测值。独立复核阶段重新从原始资料运行一轮独立采集，使用相同规则快照，并核验两次图片内容指纹；内容变化时转人工终审。结构化资料模式对原始检测结果重新投影。各 Agent 均获得授权信息的独立输入副本及规则副本。

调度器先生成审核稿，随后独立运行复核 Agent。通过、修改、驳回的一致性判断与风险证据差集比较仅在调度器中发生。独立复核超时或异常、发现漏判或存在结论分歧时，进入人工终审。

素材命中敏感信息时直接结束后续派发。素材扫描不完整、规则库加载失败、委托或输出契约不符合、生成阶段异常和超时均转待复核。默认每个 Agent 的执行等待时限为 60 秒，通过 `--agent-timeout` 调整。每轮图片扫描等待时限为 120 秒，通过 `--scan-timeout` 调整。初审素材扫描超时进入待复核，独立复核扫描超时进入待人工终审。运行超时后的迟到结果由调度器丢弃，进程内的外部调用仍需设置相应的 I/O 时限。

## 3. 规则版本管理规范

| 规则版本 | 文件 | 内容 |
| --- | --- | --- |
| 1.0.0 | `rules/v1.json` | 首版合成资料规则 |
| 2.0.0 | `rules/v2.json` | 增加 OCR 置信度、实际图片标识模板及版本内容快照 |

- 每次审核读取固定的规则版本和标识模板文件，形成一次性规则快照。日志及报告记录版本号与 SHA-256 内容指纹。
- 新增、删除或修改词库、类目、检测阈值或模板时创建新版本文件，旧文件和旧模板应保持可用。模板内容发生变化时也需提升规则版本。
- 文案词库每一条规则包括唯一 ID、命中词和行为说明。素材规则包括违禁标识名称、OCR 置信度阈值及标识模板的匹配阈值。
- 更新规则前由组员评审内容、适用类目和误报样例，更新评估集后重新运行测试，并在 Pull Request 中记录版本变化和验收结果。
- 素材标识模板位于规则文件所在目录中，并通过内容指纹纳入同一版本快照。课程标识模板为合成图案；可以按实际平台规则增补经确认的标识素材。
- 申诉或问题复现时，使用对应运行的规则版本、内容指纹及原始资料重新审核。

当前词库、标识和价格范围均为教学范围。真实平台场景需要经过对应业务规则核验及更充分的样本验证。

## 4. 植入漏判评估集

`evaluation/cases.json` 为机器可读的评估集清单，包含结构化正常审核、文案与类目修正、真实图片手机号/二维码/标识、不可读取图片、人工注入初审 Agent 漏判、初审 OCR 采集漏判等场景。图片为课程合成测试素材。

安装图片检测依赖后执行以下命令。

```bash
python -m unittest discover -s tests -v
python -m listing_review.evaluate
```

评估器会将指定生成 Agent 的结果替换为无风险通过，或将首轮 OCR 观测值清空，仅在评估运行中注入错误。复核阶段从原始资料和当前规则重新采集证据，其命中规则应与评估清单中的预期风险一致。报告记录执行 Agent 数量、审核建议、最终状态、命中规则、独立复核命中及每次运行编号。

本版验收结果以及相应命令见 [组长交付说明](leader-delivery.md)。

## 5. 审计与人工终审操作说明

审核报告和审计事件都包含 run_id、规则版本和规则指纹。审计日志按同一 run_id 关联下列事件。

| 事件 | 内容 |
| --- | --- |
| start | 商品标识、计划、规则版本与内容指纹 |
| input_prepared / verification_input_prepared | 初审与复核的图片编号、检测状态、文件内容指纹 |
| input_changed | 前后扫描发现图片内容指纹发生变化 |
| dispatch | 六项委托和脱敏输入快照 |
| agent_result | Agent 结论、说明、风险规则及位置 |
| agent_error / skipped | 异常类型及未派发原因 |
| draft_generated | 初审稿（只留在调度器审计侧） |
| verification_compared | 独立复核与初审的一致性及证据差集 |
| final | 系统级报告与建议 |
| human_review | 人工审核人、决定、理由及对应规则版本 |

手机号在审计文本和命中值中进行遮盖。日志保存在本地 `var/` 并由 Git 忽略。实际原始资料需由审核方自行按业务要求保管。

### 人工终审步骤

1. 使用 CLI 提交商品资料，复制结果中的 run_id。
2. 执行 `python -m listing_review --trace <RUN_ID>`，查看委托、命中规则、命中位置、初审结论和复核差异。
3. 根据原始商品资料、相应版本规则及审计记录，人工决定通过、驳回或要求修改。对待复核项先确认缺失证据；发现误报时记录人工理由。
4. 执行 `python -m listing_review --human-review <RUN_ID> --reviewer 审核员 --decision 通过 --reason "已经核对原始图片与规则"`，登记人工终审意见。
5. 平台实际的上架动作由具备权限的人工操作员执行。重新提交修改后的资料会创建新的 run_id。

人工终审登记作为新的审计事件追加，保存原系统建议和人工决定的关联，便于事后追溯。

## 6. 组内后续开发接口

- 组长：维护编排、委托契约、审计、素材工具包、规则版本以及整体集成与评估。
- 成员 A：完善文案上下文判断、词库内容与误报申诉流程。
- 成员 B：完善类目映射、属性类型、匹配及价格规则。
- 成员 C：完善独立复核策略，补充更多漏判和原始数据边界样例。
- 其他成员：在已接入商品提交、图片上传、人工终审和商品展示的 Web 工作台基础上完善风险坐标高亮、整改重提体验、历史筛选与端到端验收。

成员模块变更后通过现有统一契约和主流程完成集成测试。

## 7. 浏览器演示开发入口

安装 `requirements-images.txt` 后，从项目根目录执行 `python -m listing_review.demo`，访问 `http://127.0.0.1:8765/`。

| 文件 | 职责 |
| --- | --- |
| `listing_review/demo/__main__.py` | 本地 HTTP 服务启动与端口、规则、审计参数 |
| `listing_review/demo/server.py` | 商品、演示样例、请求处理、CLI 调用及审计结果回传 |
| `listing_review/demo/products.py` | 商品持久化、上传校验、图片路径及人工决定 |
| `listing_review/demo/static/index.html` | 商家提交、审核工作台、商品展示三个页面 |
| `listing_review/demo/static/styles.css` | 页面布局、状态样式与响应式设计 |
| `listing_review/demo/static/app.js` | 表单、实时预览、图片上传、审核和终审、商品筛选及详情 |

以下接口由 Web 工作台调用，其他组员开发时可复用。

| 请求 | 参数或返回 |
| --- | --- |
| `GET /api/config` | 当前规则版本和类目属性配置 |
| `GET /api/products` | 商品资料、报告与最新人工终审状态列表 |
| `POST /api/products` | 商品 JSON，`images` 为 1–5 张图片的 Base64 字符串数组，每张最多 5 MB。返回商品、报告、事件和状态 |
| `GET /api/products/{id}` | 查询一件商品的原始资料、报告和审计事件 |
| `POST /api/products/{id}/human-review` | 人工决定 JSON，含 `reviewer`、`decision`、`reason`，返回更新后的记录 |
| `GET /uploads/{id}/{filename}` | 读取对应本地商品图片 |
| `GET /api/cases` | 返回演示样例 ID、名称、介绍、商品字段及图片地址 |
| `POST /api/run` | JSON 请求体为 `{"case": "image_phone"}`，返回实际报告 `report`、审计事件 `events`、耗时 `elapsed_ms`，漏判样例附带评估结果 `evaluation` |
| `GET /api/rules` | 返回仓库内可用规则版本的 `file`、`version`、`digest` 与 `active`（是否为当前启用版本） |
| `POST /api/products/{id}/resubmit` | 整改重提。请求体可只带需修改的字段，`images` 省略时沿用原记录图片；返回新记录，含 `resubmitted_from` 与 `history` 整改链 |
| `POST /api/runs/{run_id}/human-review` | 对教学样例等无商品记录的运行登记人工终审，含 `reviewer`、`decision`、`reason`；重复登记返回 400，未知 `run_id` 返回 404 |

普通样例通过现有审核 CLI 执行，植入初审 OCR 漏判样例在独立进程中执行评估器的指定用例。界面根据审核报告和审计事件展示 Agent 通过、驳回、修改、待复核、已跳过和异常状态。

提交商品页面把表单转换为 `Product` 的 JSON 数据，图片文件保存至商品目录，并使用现有 CLI 调用 `orchestrator.review`。人工终审意见使用 `AuditLog.record_human_review` 追加记录。系统建议通过后仍需要审核员明确填写审核人、决定及理由。被门禁拦截、待修改或证据不足的商品需整改重提后才可通过。商品展示是本地资料预览，人工通过状态来自审计记录。

风险坐标高亮、整改重提、审核记录筛选、样例人工终审与规则版本展示已实现，演示流程见 [演示说明与操作流程](demo-guide.md)，端到端结果见 [端到端验收结果](acceptance-report.md)。

本地演示日志默认保存于 `var/demo/audit.jsonl`，每件商品原始图片与记录保存于同目录的 `audit-products/`。所有本地数据均由 Git 忽略。服务支持 `--port`、`--rules` 和 `--audit` 参数，单个评估样例可执行 `python -m listing_review.evaluate --case injected-initial-ocr-miss` 复现。
