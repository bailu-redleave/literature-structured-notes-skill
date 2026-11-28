# 任务类型适配与 Output Contract 优先级指南

`section_summaries`、`paper_card` 与 `knowledge_items` 是本 Skill 保障**章节对齐、前提留存、锚点回链与复用性**的标准中间/下游层，但**绝不能替代 `/input/case.json` 中原始 `output_contract` 要求的最终字段**。

---

## 1. 五类典型科研阅读任务与输出映射

| 任务类型 | 典型信号（`task.md` / `case.json`） | `result.json` 优先填充方式 | 必保底线 |
|-|-|-|-|
| **A. 全篇结构化笔记与论文卡片** | 要求章节摘要、研究问题/方法/结论/局限、论文卡片、知识点 | 原样填充 `output_contract` 字段 + 完整 `section_summaries`、`paper_card`、`knowledge_items` | 章节顺序单调不倒序，结论附前提条件，每条带原语种引文锚点 |
| **B. 指定问题问答（Reading QA）** | `questions[]` 或 `task.md` 列出多个待回答问题 | 严格按 `output_contract` 的问答字段（如 `answers`）逐题作答，每题附 `anchors` 与 `epistemic`（`observed_in_source` / `derived_inference`） | 原文未提及答 `not_reported`，页面不可读答 `unverifiable`，绝不猜答 |
| **C. 指定章节/参数精准提取** | 仅要求提取第 2–3 节、实验表、超参或变量定义 | 先用 `refine_structure.py scope --include ...` 标定范围，按 `output_contract` 输出目标字段，保留完整章节树但标记范围外章节 `in_scope: false` | 不把范围外章节误记为 `not_reported`；保留单位、样本量与误差区间 |
| **D. 论断核验 / 矛盾排查** | 要求核对论文论断、表格与正文是否一致 | 在 `output_contract` 核验字段及 `uncertainty.conflicts` 中并列保留双方原文锚点与具体数值差异 | 严禁擅自二选一掩盖冲突；若无法裁决则标记 `human_confirm_required` |
| **E. 双语总结 / 术语表 / 多篇对比** | 多篇输入或要求中英对照笔记、对比表、可编辑报告 | 术语写作 `目标语 (Original Term, ACR)`，**`anchor.quote` 保持原文语种**；多篇输出 `paper_cards` + `comparison_row.csv`；如要求 `.docx`/`.pptx`/`.html` 必须同步渲染 PDF/PNG 预览 | 论文未展开的缩写严禁凭先验知识补写全称并当成原文事实 |

---

## 2. 认知纪律自查（Epistemic Discipline）

1. **原文事实 vs. 推断**：直接来自原文的论断标 `observed_in_source`；跨段归纳或由原数推算的差值/比例必须显式标注 `derived_inference` 及依据，不得冒充原文逐字结论。
2. **作者局限 vs. 处理缺口**：`paper_card.limitations` 仅记录作者在原文中承认或展示的局限（附锚点）；本次因扫描模糊、公式乱码或预算截断导致的缺口记入 `uncertainty.unverifiable`，两者严格分开。
3. **机器核验 ≠ 逻辑蕴涵**：`verify_notes.py` 证明 `quote` 真实存在于所引页码，**不能自动证明论断在逻辑上由该句推出**；Agent 在定稿前必须逐条复核语义蕴涵、分母、对照基线与置信区间。
