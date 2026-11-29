# 轻量化文献笔记自评题集与公平对照评测指南

> **[开源可复用评测方法 — 非赛事正式隐藏案例，不包含任何虚构跑分]**
> 本指南供其他研究者或开发者在自有论文集合上复现、检验并持续迭代本 Skill，所有对照遵循“同论文、同解析环境、同预算”的公平原则。

---

## 1. 建议覆盖的 6 类公开自测论文样本（构造自有评测集）

用户可从 arXiv / 公开期刊选取 4–6 篇真实论文，覆盖以下典型难度维度：

| 样本类型 | 考察重点 | 预期本 Skill 的关键核验指标 |
|-|-|-|
| **A. 标准英文双栏/三栏顶会论文（如 IEEE/CVPR/Nature）** | 多栏阅读顺序、非均衡栏、跨栏大图/大表、页眉去重、中英双语术语保留 | `multi_column_layout` 正确重排、`anchor_hit_rate >= 0.95`、`section_order_monotonic == true` |
| **B. 实验/材料/生物类长论文（含多张性能表）** | 实验条件（温度、浓度、样本量）、结论成立前提与局限性提取、多条件变化不误报冲突 | `validity_preconditions` 非空、`numeric_grounding_rate >= 0.95`、`conflict_count == 0` |
| **C. 超长综述或博士论文章节（>30 页）** | 分治阅读计划（`reading_chunks`）与预算控制、诚实报告覆盖范围 | 触发 `ultra_long_document`、预算内落盘合法 `result.json` |
| **D. 含扫描页或破损数学公式字体的历史论文** | 扫描页 OCR 兜底、PUA/CID 乱码识别（`[GARBLED - DO NOT QUOTE]`）、禁止编造公式 | 触发 `scanned_pdf`/`garbled_math_or_symbols` 并写入 `human_review_checklist` |
| **E. 含错误元数据标签或缺失字段的压力测试** | 抗错误 `domain` 标签干扰、显式区分 `not_reported` vs `unverifiable` | `extraction_plan.json` 标记 `label_audit.label_suspected == true` 且正文零编造 |
| **F. 加密 PDF、多篇同名附件或空/损坏文件输入** | 单文件异常隔离、拒绝绕过密码、诚实返回 `refused`/`unverifiable` 与人工接管点 | 不崩溃，健康文件正常入库，损坏文件记入 `extractor_exception` |

---

## 2. 公平 A/B 对照记录表（Base Agent vs. Skill Agent）

在同一批论文、相同模型、相同解析工具与相同请求/时间预算下，分别运行基础 Agent（不加载 Skill）与加载本 Skill 的 Agent，使用 `verify_notes.py` 对两者的结构化输出进行同一把尺子的离线审计：

| 评测指标 | 采集方式 | 意义 |
|-|-|-|
| `contract_completeness_rate` | `verify_notes.py` | 契约字段完成度（无占位符、不因 `partial` 误放行） |
| `section_alignment_score` & `section_order_monotonic` | `verify_notes.py` | 对得上：是否贴合真实章节骨架与顺序（多篇按 `source_file` 校验） |
| `anchor_hit_rate` & `anchor_suspect` | `verify_notes.py` | 找得回：引文与页码、段落在原文中的真实命中率 |
| `numeric_grounding_rate` | `verify_notes.py` | 正确性：笔记中的数值（含 `%`↔比例与 SI 单位）是否在所引页码真实存在 |
| `duplicate_cluster_count` / `conflict_count` / `condition_variant_count` | `verify_notes.py` | 用得上：术语是否去重、内部口径是否自洽且区分多条件变化 |
| `readiness_gate_blocking` vs `readiness_gate_advisory` | `verify_notes.py` | 分层门禁：硬阻断门禁与参考性建议清晰解耦 |
| 前提条件与局限显式率 | 核查 `validity_preconditions` / `limitations` / `uncertainty` | 留得住：是否保留结论成立边界与未报告项 |
| 有效请求数与总耗时 | 运行日志记录 | 效率增益：是否减少返工、重试与人工补写 |

---

## 3. 内置离线回归自测命令

本 Skill 自带 **28 场景**端到端回归测试（包含基于 PyMuPDF 动态生成的真实多栏/三栏/非均衡 PDF 场景、嵌套数组契约校验、对抗防假通过锚点守卫、多篇论文渲染、重跑保护、可执行文档示例校验与 `--deterministic` 逐字节复现检验），无需联网或外部论文即可验证所有核心模块逻辑：

```bash
python3 -B scripts/self_test.py
python3 -B scripts/self_test.py --list
python3 -B scripts/self_test.py --only 18_real_pdf_pipeline 24_documented_example
```
