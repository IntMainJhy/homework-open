# 演示说明与操作流程

本文档由陈凌逸（系统交互、测试与集成）维护，说明如何复现本地 Web 演示、课堂演示流程以及本轮新增的交互能力。

## 1. 环境准备

需要 Python 3.11 或 3.12（3.13 无法安装 `rapidocr-onnxruntime`）。所有模型推理在本机完成，运行时不请求外部服务。

```bash
git clone https://github.com/IntMainJhy/homework-open.git
cd homework-open
python3.12 -m venv .venv
source .venv/bin/activate          # Windows PowerShell：.venv\Scripts\Activate.ps1
python -m pip install -r requirements-images.txt
```

确认基线可运行：

```bash
python -m unittest discover -s tests -v
python -m listing_review.evaluate
```

## 2. 启动演示服务

```bash
python -m listing_review.demo                 # 默认 http://127.0.0.1:8765/
python -m listing_review.demo --port 8766     # 端口占用时
python -m listing_review.demo --rules rules/v1.json   # 切换规则版本做回溯演示
```

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--port` | 8765 | 本地监听端口，仅绑定 127.0.0.1 |
| `--rules` | `rules/v2.json` | 审核使用的规则版本 |
| `--audit` | `var/demo/audit.jsonl` | 审计日志；商品与图片存于同目录 `audit-products/` |

`var/` 已被 Git 忽略，演示数据不会进入仓库。删除该目录即可清空演示状态。

## 3. 本轮新增的交互能力

| 能力 | 位置 | 说明 |
| --- | --- | --- |
| 风险坐标高亮 | 审核工作台 · 原始商品资料 | 按 `bbox` 在原图上叠加风险框，图片加载完成后换算为百分比定位；点击右侧证据或图片上的框可双向定位 |
| 整改重提 | 审核工作台 · 详情右上角 | 载入原商品资料到提交页，未重新上传的图片沿用原记录；提交后生成新的 `run_id`，并在「整改历史」中保留完整链路 |
| 审核记录筛选 | 审核工作台 · 左侧列表 | 关键词（标题、类目、运行编号）+ 状态（待终审、需整改、已通过）组合筛选 |
| 样例人工终审 | 审核工作台 · 教学样例 | 教学样例运行后可直接登记终审决定，无需先提交商品 |
| 规则版本展示 | 审核工作台 · 统计区与结论卡 | 列出仓库内可用规则版本与内容指纹，标注当前启用版本；结论卡显示本次运行的规则版本与指纹 |

### 新增接口

| 请求 | 参数或返回 |
| --- | --- |
| `GET /api/rules` | 返回 `[{file, version, digest, active}]`，`active` 表示是否为当前启用版本 |
| `POST /api/products/{id}/resubmit` | 整改重提。请求体可只带需要修改的字段；`images` 省略时沿用原记录图片。返回新记录，含 `resubmitted_from` 与 `history` 整改链 |
| `POST /api/runs/{run_id}/human-review` | 对教学样例等无商品记录的运行登记终审。含 `reviewer`、`decision`、`reason`；重复登记返回 400，未知 `run_id` 返回 404 |

原有人工终审接口 `POST /api/products/{id}/human-review` 保持不变。两种终审入口共用同一套校验：仅「待人工终审」状态可登记「通过」，已登记过的运行不可重复登记。

## 4. 课堂演示流程（约 8 分钟）

### 第 1 步：正常商品通过（1 分钟）

1. 打开首页，点击「载入示例商品」，再点「提交并开始审核」。
2. 审核完成后自动进入审核工作台：四个 Agent 全部「通过」，结论为「建议通过 / 待人工终审」。
3. 在「人工终审」面板填写审核人、选择「通过」、填写理由并登记，状态变为「人工通过」。

![正常样例人工通过](screenshots/06-case-pass-human-approved.jpg)

### 第 2 步：素材敏感信息拦截与坐标高亮（2 分钟）

1. 提交页填写任意商品信息，上传 `examples/materials/phone.png` 作为图片后提交。
2. 结论显示「建议驳回 / 审核已拦截」，Agent 2–4 标记为「已跳过」，执行日志中留有跳过记录。
3. 在「原始商品资料」的图片上可以看到红色风险框；点击右侧「风险命中记录」中的证据，图片上对应的框会高亮；反向点击框也能定位到证据。

![风险坐标高亮](screenshots/01-risk-bbox-highlight.jpg)

### 第 3 步：整改重提与历史链路（2 分钟）

1. 在被拦截的记录上点击「整改重提」，页面回到提交页并预填原商品资料，顶部出现「正在整改重提」提示。
2. 修改标题等字段后提交（不重新上传图片则沿用原图）。
3. 新记录生成新的 `run_id`，「整改历史」面板列出两次提交及各自状态，可点击「查看」回溯任一次记录。

![整改重提表单](screenshots/02-resubmit-form.jpg)

![整改历史](screenshots/03-resubmit-history.jpg)

### 第 4 步：教学样例与人工终审（2 分钟）

1. 左侧切换到「教学样例」，依次运行「图片二维码」「违禁标识」「文案与属性缺陷」「图片读取失败」「初审 OCR 漏判」。
2. 「文案与属性缺陷」运行后结论为「待商家修改」，此时「通过」选项被禁用，只能登记「驳回」或「要求修改」。
3. 「初审 OCR 漏判」展示独立复核重新发现风险、结论转人工终审的过程。

![教学样例人工终审](screenshots/04-case-human-review.jpg)

![违禁标识样例](screenshots/05-case-prohibited-mark.jpg)

### 第 5 步：规则版本回溯（1 分钟）

1. 工作台顶部列出 `1.0.0（v1.json）` 与 `2.0.0（v2.json）`，当前版本带「当前」标记。
2. 结论卡显示本次运行的规则版本与内容指纹，可与 `GET /api/rules` 返回的 `digest` 逐一核对。
3. 需要对比时用 `--rules rules/v1.json` 重启服务重跑同一商品，两次 `rule_version` 与 `rule_digest` 均不同，审计日志按 `run_id` 各自留痕。

## 5. 演示注意事项

- 首次运行图片样例会加载 OCR 模型，耗时明显长于后续运行，属正常现象。
- 教学样例与商品提交都通过子进程调用现有 CLI，界面展示的是后端真实运行结果，不是前端模拟数据。
- 被门禁拦截、待修改或证据不足的商品必须整改重提后才能人工通过，界面会禁用「通过」选项并给出原因。
- 商品展示页仅供本地课堂演示，实际平台上架仍由人工操作员执行。
