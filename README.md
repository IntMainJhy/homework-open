# 商品上架资料审核 · Case 17

开源技术创新应用课程综合智能体系统项目，采用**生成—验证**编排模式。系统审核商品素材、文案、类目属性及价格，再由独立 Agent 复核风险，输出审核建议、命中证据与可追溯审计记录，最终交给人工决定。

组长：余江昊（IntMainJhy）

仓库：https://github.com/IntMainJhy/homework-open

## 快速启动

### 结构化资料模式

Python 3.11+，无需安装额外依赖。兼容首版的 OCR 文本和检测结果输入。

```bash
git clone https://github.com/IntMainJhy/homework-open.git
cd homework-open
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

Windows 下可用 `py -3.12 -m venv .venv`，PowerShell 激活命令为 `.venv\Scripts\Activate.ps1`。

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
