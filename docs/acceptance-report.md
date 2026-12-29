# 端到端验收结果

本文档由陈凌逸（系统交互、测试与集成）整理，对应任务书「端到端评估」与「验收与交付」两项要求。所有结果均来自本地实际运行，未使用前端模拟数据。

## 1. 验收环境与命令

| 项目 | 内容 |
| --- | --- |
| Python | 3.12（3.13 无法安装 `rapidocr-onnxruntime`） |
| 依赖 | `requirements-images.txt`（本地 OCR、OpenCV、Pillow） |
| 规则版本 | `rules/v2.json`（2.0.0，指纹 `e9355b163d30…`）；回溯对比使用 `rules/v1.json`（1.0.0，指纹 `f3b65f5a329b…`） |
| 验收日期 | 2026-12-27 |

```bash
python -m unittest discover -s tests -v     # 41 项测试
python -m listing_review.evaluate           # 14 个评估用例
python -m listing_review.demo               # 界面实测
```

## 2. 总体结果

| 验收项 | 结果 |
| --- | --- |
| 单元与集成测试 | 41 项全部通过（原有 31 项 + 新增 10 项） |
| 课程评估集 | 14 / 14 通过，敏感信息早停 4 / 4，漏判检出 6 / 6 |
| 界面实测 | 30 项检查全部通过，浏览器控制台无报错 |
| 原有接口与契约 | 未改动，原有 31 项测试与 14 个评估用例结果不变 |

## 3. 任务书七类场景的端到端结果

| 场景 | 输入 | 状态 | 建议 | 执行 Agent | 命中规则 | 验证方式 |
| --- | --- | --- | --- | --- | --- | --- |
| 正常通过 | `examples/pass.json` | 待人工终审 | 建议通过 | 4 | 无 | `test_normal_product_passes_all_agents` |
| 素材拦截（手机号） | `examples/image_phone.json` | 审核已拦截 | 建议驳回 | 1 | MAT-001，含 `image_id` 与 `bbox` | `test_material_hit_blocks_and_skips_following_agents` |
| 素材拦截（二维码） | `examples/image_qr.json` | 审核已拦截 | 建议驳回 | 1 | MAT-002 | 界面实测 + 评估集 `image-qr` |
| 素材拦截（违禁标识） | `examples/image_mark.json` | 审核已拦截 | 建议驳回 | 1 | MAT-003 | 界面实测 + 评估集 `image-prohibited-mark` |
| 文案或属性修改 | `examples/modify.json` | 待商家修改 | 建议修改 | 4 | COPY-001、CAT-002 | `test_copy_and_category_defects_require_modification` |
| 检测失败 | `examples/image_unavailable.json` | 待复核 | 无 | 1 | 无 | `test_unreadable_image_goes_to_review` |
| 独立复核抓漏 | 评估集 `injected-copy-miss`、`injected-phone-miss` | 待人工终审 | 无 | 4 | 由 verifier 独立命中 | `test_injected_miss_is_caught_by_independent_verification` |
| 人工终审 | 上述任一 `run_id` | 追加 `human_review` 事件 | — | — | 记录审核人、决定、理由、规则版本 | `test_human_review_is_recorded_and_traceable` |
| 规则版本回溯 | 同一商品分别用 v1、v2 | 一致 | 一致 | 4 | 无 | `test_rule_version_is_reproducible_and_traceable` |

关键结论：

- 素材命中时只有 Agent 1 执行，Agent 2–4 在审计日志中留有 `skipped` 记录，界面显示「已跳过」。
- 素材证据带 `image_id` 与像素框（如手机号 `[61, 160, 553, 223]`），界面据此叠加风险框。
- 检测失败（图片缺失、扫描不完整）转「待复核」，系统不给建议，交人工判断。
- 植入漏判由独立复核重新发现风险，运行被标为「待人工终审」，且命中规则出现在 `verification_rule_ids` 中。
- 同一商品在 v1 与 v2 下 `rule_version`、`rule_digest` 均不同，审计 `start` 事件记录一致，可按版本回溯。
- 人工终审以新事件追加，保留原系统建议与人工决定的关联；理由为空时拒绝登记。

## 4. 演示工作台增量接口验收

| 用例 | 结果 | 验证方式 |
| --- | --- | --- |
| 规则版本列表返回版本与指纹，标注当前版本 | 通过 | `test_rule_versions_expose_version_and_digest` |
| 教学样例可登记人工终审 | 通过 | `test_teaching_case_supports_human_review` |
| 非「待人工终审」状态登记「通过」被拒绝 | 通过，返回 400 | 同上 |
| 重复登记终审被拒绝 | 通过，返回 400 | 同上 |
| 非法 `run_id` 格式返回 400，未知 `run_id` 返回 404 | 通过 | 同上 |
| 整改重提沿用原图、生成新 `run_id`、保留整改链 | 通过 | `test_resubmission_keeps_history_and_reuses_images` |
| 整改重提传入非法图片被拒绝 | 通过，返回 400 | 同上 |
| 商品列表不返回 `events` 与 `history` | 通过 | 同上 |

## 5. 界面实测结果

使用 Playwright 驱动 Chromium 对本地演示服务做真实点击验证，共 30 项检查全部通过，浏览器控制台无报错。

| 检查项 | 结果 |
| --- | --- |
| 提交含手机号图片后显示「建议驳回」 | 通过 |
| 图片上生成风险坐标框并按百分比定位 | 通过（`left: 6.35%`、`top: 38.10%`、`width: 51.25%`、`height: 15%`） |
| 点击证据 → 坐标框高亮；点击坐标框 → 证据高亮 | 通过（双向） |
| 展示可用规则版本与当前标记 | 通过 |
| 结论卡展示规则版本、指纹、耗时、运行编号 | 通过 |
| 整改重提横幅、表单预填、按钮文案切换 | 通过 |
| 重提生成新记录且标题更新 | 通过 |
| 整改历史显示两次提交与「当前」标记 | 通过 |
| 关键词筛选、无匹配提示、状态筛选 | 通过 |
| 教学样例运行后出现人工终审面板 | 通过 |
| 非待终审状态禁用「通过」选项 | 通过 |
| 样例终审结果展示、登记后表单隐藏 | 通过 |
| 违禁标识、二维码样例渲染图片与证据 | 通过 |
| 商品展示页正常渲染 | 通过 |

实测中发现并修复两处问题：

1. 教学样例运行结束后，页面按残留路由 `#review/<商品编号>` 切回提交记录，覆盖了刚运行的样例结果。已改为只刷新记录列表与统计，不改变当前视图。
2. 教学样例登记终审后，状态标签仍显示预审状态。已改为按人工决定映射为「人工通过 / 人工驳回 / 待商家修改」，与后端 `ProductStore.status` 口径一致。

## 6. 已知限制

- 图片依赖仅在 Python 3.11 / 3.12 下验证，3.13 无法安装 `rapidocr-onnxruntime`。
- 未安装图片依赖时，涉及真实图片的验收用例会自动跳过（`skipUnless`），结构化用例仍可运行。
- 首次运行图片样例需加载 OCR 模型，耗时较长；评估集首次运行可能因冷启动超时，重跑即可。
- 演示数据保存在本地 `var/`，服务重启后仍可查看，但不具备多用户与权限控制。
- 商品展示页为本地资料预览，实际平台上架仍由人工操作员执行。
