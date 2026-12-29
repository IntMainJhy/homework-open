# 成员 B（朱新可）类目属性模块交付说明

对应任务书第五节：Agent 3 类目属性 与 Skill 6 类目属性工具包。
公共契约（`models.py`、`orchestrator.py`、`contracts.py`）未改动，通过统一 `run(context, rules)` 入口集成主流程。

## 1. 交付内容

| 文件 | 说明 |
| --- | --- |
| `listing_review/skills/category.py` | 类目匹配、同义映射、必填项、属性类型/允许值、类目属性清单核对与价格区间检查，输出 CAT- 编号证据 |
| `listing_review/agents/category.py` | Agent 3 决策入口：通过 / 修改 / 待复核研判与可解释理由 |
| `rules/v3.json` | 类目规则新版本：新增 `synonyms`、`attribute_specs`、`known_attributes` 配置，价格上下限仍全部来自规则 |
| `examples/category-unknown.json` 等 4 份 | 新增合成商品样例（未知类目、属性缺陷、异常价格、同义词通过） |
| `tests/test_category.py` | 18 项验收测试，含契约校验与端到端集成 |

## 2. 规则编号口径

| 编号 | 含义 | 证据位置 |
| --- | --- | --- |
| CAT-001 | 类目为空、格式异常或无法匹配（含同义词），需商家确认类目 | `category` |
| CAT-002 | 必填属性缺失、空字符串或空值 | `attributes.字段` |
| CAT-003 | 价格缺失、非数字、非正、超出类目教学区间 | `price` |
| CAT-004 | 属性类型不符、取值不在允许清单、缺少数字规格 | `attributes.字段` |
| CAT-005 | 属性不在该类目教学清单内（疑似误填其他类目） | `attributes.字段` |

CAT-004 / CAT-005 为本次按任务书扩展的编号（基础缺失规则保持 CAT-002），请组长在 PR 评审时确认是否登记进规则治理文档。

## 3. 决策口径

- 三项检查全部通过 → `PASS`，findings 为空。
- 命中 CAT-001 → `MODIFY`，理由为“请商家确认类目后重新提交”；类目未知时不再执行属性与价格检查，避免误报。
- 命中 CAT-002/003/004/005 → `MODIFY`，汇总为可修改事项清单，理由附命中编号。
- 规则库缺失/为空，或类目、属性字段格式异常 → `REVIEW` 转人工复核，不猜测结论。
- 文本比较统一做 NFKC 标准化并忽略首尾空白，尺码允许值大小写不敏感；`Finding.matched` 保留命中值，手机号等敏感串仍由调度器统一脱敏。

## 4. 兼容性

- `rules/v1.json`、`rules/v2.json` 无扩展配置时自动退回基础检查（不产生 CAT-004/005），组长基线测试 `test_copy_and_category_require_changes` 与评估集 `copy-and-category` 用例结果不变。
- 新增的 `rules/v3.json` 复用 v2 的素材与词库配置，仅扩展类目；`rules.load_rules` 现有校验可直接加载，建议后续由组长补充对 `synonyms` / `attribute_specs` 的格式校验。

## 5. 运行步骤与结果

环境：Python 3.12 虚拟环境，安装 `requirements-images.txt`。

```bash
python -m unittest discover -s tests -v
python -m listing_review.evaluate
python -m listing_review examples/category-attrs.json --rules rules/v3.json
```

验收结果（2026-12-27）：

- 单元测试 49 项全部通过（基线 31 项 + 本模块新增 18 项），无跳过。
- 评估集 `python -m listing_review.evaluate` 通过 14 / 14。
- CLI 样例 `category-attrs.json`：类目「服装」经同义映射归入「服饰」，输出 CAT-002（面料缺失）、CAT-004（尺码 XXXL 超出允许清单）、CAT-005（误填电池容量），系统状态「待商家修改」，建议「建议修改」，run_id 已写入审计日志可回溯。
- CLI 样例 `category-pass.json`：同义词「居家」归入「家居」，属性与价格合规，四 Agent 全部通过，状态「待人工终审」，建议「建议通过」。
- 回归样例 `modify.json`（v1 规则）：首条属性证据位置仍为 `attributes.尺寸`，与组长基线一致。

## 6. 待组内确认事项

1. CAT-004 / CAT-005 编号登记与 `rules/v3.json` 合并（组长）。
2. 若需要把 4 份新样例接入 `evaluation/cases.json` 端到端演示（陈凌逸），建议按 v3 规则运行并分别断言 CAT-001、CAT-002/004/005、CAT-003 与通过场景。
3. 基于文案的类目识别需要扩展调度契约授权字段，本次未实现，需先与组长确认。
