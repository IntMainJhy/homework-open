# 商品上架资料审核 · Case 17

开源技术创新应用课程综合智能体系统项目，采用**生成—验证**编排模式。系统审核商品素材、文案、类目属性及价格，再由独立 Agent 复核风险，输出审核建议、命中证据与可追溯审计记录，最终交给人工决定。

组长：余江昊（IntMainJhy）

仓库：https://github.com/IntMainJhy/homework-open

## 快速启动

### 浏览器演示（推荐）

使用 Python 3.11 或 3.12，安装本地图片检测依赖后启动演示服务。

```bash
git clone https://github.com/IntMainJhy/homework-open.git
cd homework-open
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-images.txt
python -m listing_review.demo
```

在浏览器打开 [http://127.0.0.1:8765/](http://127.0.0.1:8765/)，进入品审 Web 工作台。

- **提交商品审核**：填写标题、类目、价格、详情与属性，上传主图、详情图。点击「载入示例商品」也可立即体验。
- **审核工作台**：查看提交记录、四个 Agent、规则版本、风险位置及审计轨迹，并登记人工终审决定。教学样例标签页提供原来的七个预设用例。
- **商品展示**：查看已提交商品的预览、规格、价格、审核状态，按人工通过状态筛选。商品展示仅供本地课堂演示。

Windows PowerShell 下可使用 `py -3.12 -m venv .venv` 建立虚拟环境，用 `.venv\Scripts\Activate.ps1` 激活后执行相同的安装和启动命令。端口占用时可以运行 `python -m listing_review.demo --port 8766`。

前端采用黑曜石、玄武岩与熔岩橙视觉体系，图片和 Inter、Playfair Display、JetBrains Mono 字体全部随仓库提供，运行时无需请求外部 CDN。字体许可证见 `listing_review/demo/static/fonts/`。

服务只在本地监听，默认审计日志写入 `var/demo/audit.jsonl`，商品与上传素材保存在 `var/demo/audit-products/`，重启后可继续查看。静态界面、商品存储与接口位于 `listing_review/demo/`，组员可以继续完善商品编辑、风险坐标展示及端到端验收。运行 `python -m listing_review.demo --help` 查看规则版本、端口和审计日志参数。

### 结构化资料模式

从仓库根目录运行，Python 3.11+ 无需额外图片依赖。兼容首版的 OCR 文本和检测结果输入。

```bash
python3 -m listing_review examples/pass.json
python3 -m listing_review examples/sensitive.json
python3 -m listing_review examples/modify.json
```

### 本地图片审核模式

建议使用 Python 3.11 或 3.12。安装本地 OCR 与 OpenCV 图片检测依赖，模型推理在本机完成。

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-images.txt

python -m listing_review examples/image_pass.json
python -m listing_review examples/image_phone.json
python -m listing_review examples/image_qr.json
python -m listing_review examples/image_mark.json
```

| 样例 | 预期结果 |
| --- | --- |
| `pass.json` / `image_pass.json` | 建议通过，待人工终审 |
| `sensitive.json` / `image_phone.json` | 命中手机号，立即建议驳回 |
| `image_qr.json` | 命中二维码，立即建议驳回 |
| `image_mark.json` | 命中教学违禁标识模板，立即建议驳回 |
| `image_unavailable.json` | 素材缺失，待复核 |
| `modify.json` | 文案命中与必填属性缺失，建议修改 |

默认规则为 `rules/v2.json`，旧版 `--rules rules/v1.json` 仍可用于课堂复现。CLI 输出 JSON 报告，审计日志默认追加至 `var/audit.jsonl`。

## 审核流程

```mermaid
flowchart TD
    A[提交商品资料] --> B[原始素材证据采集]
    B --> C[Agent 1 素材合规]
    C -->|命中敏感信息| R[建议驳回]
    C -->|资料或检测异常| F[待复核]
    C -->|素材通过| D[Agent 2 文案审核]
    D --> E[Agent 3 类目属性审核]
    E --> G[汇总初审证据]
    E --> S[独立素材再检测]
    A -. 原始图片与授权文案 .-> S
    S --> V[Agent 4 独立复核]
    G --> H[调度器比对证据与结论]
    V --> H
    H -->|复核异常或不一致| T[人工终审]
    H -->|存在可修正风险| M[建议修改]
    H -->|双方通过| P[建议通过] --> T
```

每次派活校验六项委托契约，保留执行计划、规则版本、内容指纹、权限范围、脱敏输入、Agent 结论、命中位置、跳过原因和复核差异。Agent 1 结合确定性工具输出进行证据研判，确认手机号、二维码及违禁标识后立即关闭后续审核通道。扫描不完整时转人工复核。独立复核阶段重新扫描本地图片，并核验两次图片内容指纹，发现初审采集漏判或资料变化时转人工终审。

## 验证与追溯

结构化和实际图片测试均包含在自动化用例中。真实图片用例要求安装图片检测依赖。主分支推送和 Pull Request 会触发 [GitHub Actions 自动验收](https://github.com/IntMainJhy/homework-open/actions)。

```bash
python -m unittest discover -s tests -v
python -m listing_review.evaluate
python -m listing_review.evaluate --case injected-initial-ocr-miss
```

从审核报告复制 run_id，可查询该次执行轨迹并记录人工终审。

```bash
python -m listing_review --trace <RUN_ID>
python -m listing_review --human-review <RUN_ID> --reviewer 审核员 --decision 通过 --reason "原始资料和规则核对完成"
```

## 模块与协作分工

| 负责人 | Agent | Skill / 文件 |
| --- | --- | --- |
| 余江昊（组长） | 素材合规 `agents/material.py` | `skills/scheduler.py`、`skills/contracts.py`、`skills/audit.py`、`skills/material.py` |
| 成员 A | 文案违禁词 `agents/copy.py` | `skills/copy.py` |
| 成员 B | 类目属性 `agents/category.py` | `skills/category.py` |
| 成员 C | 独立复核 `agents/verifier.py` | `skills/verifier.py` |

第 5 位成员可承担测试评估、界面展示与集成验收。各成员按小组确认的分工进行开发。

```
listing_review/
├── agents/           # 四个 Agent 的决策入口
├── skills/           # 七个确定性 Skill
├── image_evidence.py # 素材工具包的本地图片采集适配层
├── models.py         # 共用输入、证据及输出数据契约
├── rules.py          # 规则版本与模板快照
├── orchestrator.py   # 主调度及生成—验证结论汇总
├── evaluate.py       # 验收评估运行器
├── demo/             # 本地 Web 工作台、商品记录存储与 HTML、CSS、JS
└── __main__.py       # CLI 入口、审计查询和人工终审登记
rules/                # 版本化教学规则库、标识模板
examples/             # 合成商品资料及实际图片测试素材
evaluation/           # 评估用例清单（含植入漏判）
tests/                # 模块及流程回归测试
docs/                 # 接口、规则治理、验收操作和组长交付说明
```

组员开发接口仍为 `run(context: dict, rules: dict) -> AgentResult`，请通过个人分支与 Pull Request 合并。共享数据契约变更建议先讨论后同步。

- [协作接口与四项验收说明](docs/development.md)
- [组长负责模块及验收结果](docs/leader-delivery.md)
- [演示说明与操作流程](docs/demo-guide.md)
- [端到端验收结果](docs/acceptance-report.md)
- [第二组成员开发任务书（Word）](docs/第二组商品上架资料审核开发任务书.docx)
