# 商品文案审核交付说明

第二组 Case 17 · 肖云天 · Agent 2 与文案审核 Skill

Agent 2 审核商品标题和详情，给出修改、待复核或通过的建议。每条文案证据都包含当前词库的编号、字段与原文下标、原文片段和处理建议。最终上架由人工决定。

## 文案审核方式

- 分别扫描 `title` 和 `description`。逐字符进行 Unicode NFKC 兼容归一化，识别全角数字、百分号和常见的词内空格、连字符、下划线、中点等分隔符。换行和句末标点保留为边界。命中下标从 0 开始，按原文 Unicode 字符计算。重复出现的词分别记录。
- 明确的宣传语命中时建议修改。引文、否定或资质表述中的命中需要核对原句或凭证。商家可以提供完整原文和依据申请人工复核。明确命中与语境歧义同时出现时，建议修改明确命中项，并保留待核实的证据。
- 关键字段缺失或词库不可用时待复核。标题或详情有一项缺失时，保留另一项中的命中。两个字段齐全且无命中时通过。
- 调度器给独立复核派发原始文案和同版本规则。复核端重新调用确定性扫描函数，根据自己的证据作出结论。两端共享匹配口径，因此植入漏判测试验证的是复核能否发现初审错误通过，覆盖不了两端共同的词库遗漏。语境规则基于命中附近的措辞，复杂表达交人工判断。

## 词库版本管理

[`rules/v4.json`](../rules/v4.json) 是供组内审阅的 `4.0.0` 快照，从 `3.0.0` 扩展，包含 12 条课堂规则。演示时显式使用 `--rules rules/v4.json`。

| 分类 | 编号 | 示例 |
| --- | --- | --- |
| 极限词 | COPY-001、004 至 007 | 全网第一、国家级、全网最低价 |
| 虚假承诺 | COPY-002、008 至 010 | 百分百有效、100%有效、永不失效 |
| 医疗功效宣称 | COPY-003、011、012 | 包治百病、彻底根治、药到病除 |

每条规则包含唯一 `id`、分类 `category`、命中词 `text`、风险说明 `message` 和修改建议 `suggestion`。后续新增词条时，从最新快照建立新版本，为新增项分配未使用的编号，保留历史快照和既有编号。变更应附明确命中与歧义语境样例，检查初审和独立复核的编号、位置与结果，再由组长确认启用版本。审核报告中的 `rule_version`、`rule_digest` 和 `run_id` 用于复现和追溯。课堂词库中的风险分类供本项目预审使用。

## 运行与结果

从仓库根目录运行。下表中的结构化样例可直接用 Python 3.11 或 3.12 运行。

```bash
python -m listing_review examples/copy-pass.json --rules rules/v4.json
python -m listing_review examples/copy-normalized.json --rules rules/v4.json
python -m listing_review examples/copy-medical.json --rules rules/v4.json
python -m listing_review examples/copy-context.json --rules rules/v4.json
python -m unittest discover -s tests -p test_copy.py -v
```

| 合成商品样例 | Agent 2 实际结论 | 原文证据和流程结果 |
| --- | --- | --- |
| [合格水杯](../examples/copy-pass.json) | 通过 | 无证据。系统建议通过，待人工终审。 |
| [重复命中与全角变体](../examples/copy-normalized.json) | 修改 | COPY-001 两次命中 `title:1` 和 `title:13`，COPY-008 命中 `description:2`。复核证据一致，待商家修改。 |
| [医疗功效宣称](../examples/copy-medical.json) | 修改 | COPY-003 命中 `description:10`，COPY-011 命中 `description:15`。复核证据一致，待商家修改。 |
| [引用、否定与资质语境](../examples/copy-context.json) | 待复核 | 三条证据分别在 `description:10`、`description:23` 和 `description:34`。需核对原文和资质凭证。 |

文案专项 13 项测试通过，覆盖合格文案、标题和详情命中、重复命中、全角字符与分隔符、关键字段缺失、词库异常、语境歧义和版本兼容。植入初审错误通过时，独立复核检出规范化后的 COPY-001 和 COPY-008，调度器记录证据差异并将该次审核转为待人工终审。
