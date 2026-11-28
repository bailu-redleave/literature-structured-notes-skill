# 基础 Agent 在真实论文阅读中的典型失败模式与改进经验

本文件沉淀了在真实科研文献阅读与结构化笔记任务中，基础 Agent（未加载本 Skill）最常出现的 7 类失败案例，以及本 Skill 对应的工程化防线与可复核证据指标。

---

## 1. 失败模式对照表（Before vs. After）

| # | 常见失败模式 | 基础 Agent 典型表现 | 本 Skill 的针对性防线 | 可机检验证信号 |
|-|-|-|-|-|
| 1 | **通用模板漂移（对不上）** | 将包含“理论推导 -> 装置标定 -> 误差分析 -> 案例应用”的论文强行压缩为 4 条通用摘要，打乱论证顺序、丢失章节承接。 | `ingest_paper.py` 提取真实章节树；`plan_contract.py` 锁定原始章节队列；`verify_notes.py` 校验 `section_alignment_score` 与 `section_order_monotonic`。 | 覆盖率 + 顺序逆序数（`section_order_inversions == 0`） |
| 2 | **漏记结论前提条件（留得住失效）** | 只摘录“截留率 99.92% / 准确率 92.3%”，忽略了“仅在 48 小时内、单盐体系 <= 150 g/L、温度 60°C 下测试”等关键约束。 | `paper_card` 强制拆分 `experimental_or_method_conditions`、`validity_preconditions`、`limitations`；`query_index.py --extract-terms` 主动扫描全文前提/局限句；`verify_notes.py` 审计非空性。 | `preconditions` / `limitations` 警告清零 + 前提锚点命中 |
| 3 | **页码偏移与引文编造（找不回）** | 仅写“见第 3 节”，或因忘记页眉/封面页导致页码全部偏 1 页，甚至将自己改写的句子写成“原文引文”。 | `query_index.py` 输出带 `[p.X \| sec_Y \| P{X}.{Z}]` 前缀的原文切片；`verify_notes.py` 对每条 `quote` 做归一化子串/模糊比对，对错页自动返回 `suggested_page` 供快速修复。 | `anchor_hit_rate`、`numeric_grounding_rate` |
| 4 | **双栏错序与页眉页脚污染** | 直接用普通 `pdftotext` 读取 IEEE/Nature 双栏论文，左右栏跨行拼接，且每页顶部的会议页眉把跨页段落切碎并误判为章节标题。 | `ingest_paper.py` 通过 `reorder_bbox_blocks` 对双栏+跨栏大图分区排序，并通过 `strip_running_headers_footers` 识别并剔除高频重复页眉页脚。 | `two_column_layout` 风险标注 + `running_headers_footers` 剥离记录 |
| 5 | **缩写与双语术语重复、口径冲突（用不上）** | 同一篇笔记里同时出现 `"Retrieval-Augmented Generation"`、`"RAG"`、`"检索增强生成"` 三条重复知识点；或不同章节引用了互相矛盾的数值却未察觉。 | `query_index.py --extract-terms` 预提取 `Full Term (ACR)`；`verify_notes.py` 结合 `config/parser_config.json` 中英同义词组检测 `duplicate_clusters`，并对中英文指标执行 `detect_internal_numeric_conflicts`。 | `duplicate_cluster_count == 0`、`conflict_count` 显式披露 |
| 6 | **被错误领域标签带偏或强行补造缺失值** | 输入元数据标错领域，或论文未报告某个参数（如进料流速、学习率），基础 Agent 凭领域常识编造“典型值”。 | `plan_contract.py` 执行 `audit_metadata_labels` 交叉核查并在发现偏差时写入 `uncertainty.conflicts`；`SKILL.md` 强制区分 `not_reported` / `unverifiable` / `conflict`。 | `label_audit` 记录 + `uncertainty.not_reported` 显式台账 |
| 7 | **预算耗尽或中途超时导致空交付** | 在超长论文（>30 页）上把全文直接塞进上下文，耗尽 token 或请求次数，最后未能写出合规 `result.json`。 | `plan_contract.py` 在第 5–8 次请求即落盘合法 `partial` 检查点；对超长文生成 `reading_chunks` 分治读取；`SKILL.md` 设定请求数与耗时收尾护栏。 | 任意时刻 `/app/output/result.json` 均为合法契约 JSON |

---

## 2. 实践经验要点

1. **先切片、后综合，优于整篇灌入**：借助 `query_index.py` 按章读取与正则检索，不仅减少 LLM token 消耗，而且因为每段自带 `P{page}.{idx}`，几乎彻底消除页码幻觉。
2. **引文严禁翻译**：在中文任务读取英文论文时，解读与摘要使用中文，术语采用 `中文 (Original Term, ACR)`，而 `anchor.quote` 始终保留原文语种——这是机器回链核验率达到 100% 的关键。
3. **区分“机器可判”与“人工必审”**：页码、引文、表层数值、契约字段和缩写去重交给 Python 确定性判定；OCR 模糊表格、损坏公式图像和论文内部自相矛盾则自动汇总至 `human_review_checklist`，让人工复核聚焦在真正高价值的 5% 边界点上。
