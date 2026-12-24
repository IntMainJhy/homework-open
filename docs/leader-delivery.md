# Case 17 组长模块交付说明

课程项目为商品上架资料审核，采用生成—验证模式。

组长为余江昊。

## 负责内容与代码入口

| 课程要求 | 实现位置 | 验收方式 |
| --- | --- | --- |
| 编排调度器 | `skills/scheduler.py`、`orchestrator.py` | 执行计划、素材敏感信息早停、生成—复核隔离、结论汇总、超时及异常降级 |
| 委托契约校验器 | `skills/contracts.py` | 六项契约检查、上下文字段与权限核对、Agent 输出结构及证据授权检查 |
| 审计日志器 | `skills/audit.py` | 按 run_id 追溯输入、输出、决定、命中位置、规则指纹、复核差异与人工意见 |
| 素材合规工具包 | `skills/material.py`、`image_evidence.py` | 本地 OCR、二维码轮廓、教学违禁标识模板检索、像素框与脱敏值 |
| Agent 1 素材合规 | `agents/material.py` | 基于命中证据和扫描完整性进行风险研判与门禁决策 |

Agent 1 通过素材工具包取得确定性证据，综合所有主图与详情图的风险类型和证据完整性形成结论。已确认的手机号、二维码、违禁标识均触发立即阻断，素材缺失或识别不确定时进入待复核。

## 验收操作

建议使用 Python 3.11 或 3.12，安装 `requirements-images.txt`。从项目根目录执行以下命令。

```bash
python -m listing_review examples/image_phone.json
```

该合成示例的详情图中包含演示号码。输出片段如下。

```json
{
  "recommendation": "建议驳回",
  "status": "审核已拦截",
  "results": [
    {
      "agent": "material",
      "decision": "驳回",
      "findings": [
        {
          "rule_id": "MAT-001",
          "location": "images[1].ocr_text:0",
          "matched": "138****0000",
          "image_id": "detail-2"
        }
      ]
    }
  ]
}
```

实际报告还包含图片像素坐标、研判理由、运行编号及规则内容指纹。按 run_id 执行 `python -m listing_review --trace <RUN_ID>`，可查看执行计划、委托和另外三个 Agent 的跳过记录。

## 自动化测试与评估

```bash
python -m unittest discover -s tests -v
python -m listing_review.evaluate
```

在本地 Python 3.12、RapidOCR ONNX 及 OpenCV 图片模式下，本版验证结果如下。

| 指标 | 结果 |
| --- | --- |
| 单元、流程与 Web 接口测试 | 31 / 31 |
| 课程评估用例 | 14 / 14 |
| 敏感信息早停用例 | 4 / 4 |
| 植入漏判独立复核检出 | 6 / 6 |

已覆盖真实图片 OCR 手机号、二维码、教学标识模板、图片读取失败、结构化素材不完整、委托字段越权、复核上下文隔离、Agent 和图片扫描超时、初审 OCR 采集漏判、图片前后内容变化、规则模板指纹变化以及人工终审记录。

每次主分支推送或 Pull Request 会启动 GitHub Actions 自动验收。演示页面已纳入 `listing_review/demo/`，运行 `python -m listing_review.demo` 可通过浏览器提交商品资料和真实图片、查看审核报告与审计轨迹、登记人工终审意见，并在商品展示页查看审核状态与详情。以上指标针对仓库合成评估集。素材识别的实际效果依赖图片清晰度、OCR 模型能力与标识库覆盖范围，后续可增量扩充不同画质和风险类别的验收素材。

四项课题规定的交付内容，包括违禁词库版本管理规则、生成—验证隔离说明、植入漏判评估集、人工终审操作说明，均在本仓库提供。[查看完整说明](development.md)
