# 商品上架资料审核 · Case 17

开源技术创新应用课程综合智能体系统项目，采用**生成—验证**编排模式，对商品素材、文案、类目属性及价格进行预审，再由独立 Agent 复核风险。输出审核建议及可追溯审计记录，由人工终审决定是否上架。

组长：余江昊（IntMainJhy）

仓库：https://github.com/IntMainJhy/homework-open

## 快速启动

需要 Python 3.11+，首版基于 Python 标准库，无需安装依赖、配置模型或申请 API Key。

```bash
git clone https://github.com/IntMainJhy/homework-open.git
cd homework-open
python3 -m listing_review examples/pass.json
python3 -m listing_review examples/sensitive.json
python3 -m listing_review examples/modify.json
python3 -m unittest discover -s tests -v
```

CLI 输出 JSON 报告。默认将审计日志追加到 `var/audit.jsonl`，支持 `--rules rules/v1.json --audit var/demo.jsonl` 自定义路径。

| 样例 | 预期结果 |
| --- | --- |
| `pass.json` | 建议通过，待人工终审 |
| `sensitive.json` | 素材命中手机号，立即建议驳回 |
| `modify.json` | 文案违规与必填属性缺失，建议修改 |

当前是供全组协作的可运行项目底座。Agent 的初版决策依据确定性规则，后续各负责人可扩展其推理逻辑与工具调用。素材工具当前接收结构化 OCR、二维码和标识检测结果，组长后续可接入真实图片检测组件。

## 审核流程

```mermaid
flowchart TD
    A[提交商品资料] --> B[Agent 1 素材合规]
    B -->|敏感信息命中| R[建议驳回]
    B -->|检查失败| F[待复核]
    B -->|素材通过| C[Agent 2 文案审核]
    C --> D[Agent 3 类目属性审核]
    D --> E[汇总初审结论]
    D --> V[Agent 4 独立复核]
    A -. 仅原始资料和规则 .-> V
    E --> G[调度器比对风险证据]
    V --> G
    G -->|不一致| H[人工终审]
    G -->|发现可修正风险| M[建议修改]
    G -->|双方通过| P[建议通过] --> H
```

每次派活校验六项委托契约。Agent 层负责依据工具证据作出判断，Skill 层提供可重复调用的确定性能力。

## 模块与协作分工

| 负责人 | Agent | Skill / 文件 |
| --- | --- | --- |
| 余江昊（组长） | 素材合规 `agents/material.py` | `skills/scheduler.py`、`skills/contracts.py`、`skills/audit.py`、`skills/material.py` |
| 成员 A | 文案违禁词 `agents/copy.py` | `skills/copy.py` |
| 成员 B | 类目属性 `agents/category.py` | `skills/category.py` |
| 成员 C | 独立复核 `agents/verifier.py` | `skills/verifier.py` |

以上角色待组内确定对应姓名；登记表中的第 5 位成员可负责测试评估、界面展示与集成验收，具体安排由小组确认。

```
listing_review/
├── agents/           # 四个 Agent 的决策入口
├── skills/           # 七个自研 Skill 的代码入口
├── models.py         # 输入、证据及输出数据契约
├── rules.py          # 规则版本加载
├── orchestrator.py   # 主调度及生成—验证结论汇总
└── __main__.py       # CLI 入口
rules/                # 版本化教学规则库
examples/             # 合成商品资料样例
tests/                # 流程回归及植入漏判测试
docs/                 # 协作接口、规则治理和验收操作
```

后续开发请从 main 创建个人分支，通过 Pull Request 合并，修改共享数据契约前先在组内讨论。具体接口、规则版本管理、生成验证隔离、漏判评估与人工终审说明见 [协作与验收说明](docs/development.md)。
