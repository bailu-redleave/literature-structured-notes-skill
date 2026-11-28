# 轻量化文献笔记自评题集与公平对照评测指南

> **[开源可复用评测方法 — 非赛事正式隐藏案例，不包含任何虚构跑分]**
> 本指南供其他研究者或开发者在自有论文集合上复现、检验并持续迭代本 Skill，所有对照遵循“同论文、同解析环境、同预算”的公平原则。

---

## 1. 建议覆盖的 6 类公开自测论文样本（构造自有评测集）

用户可从 arXiv / 公开期刊选取 4–6 篇真实论文，覆盖以下典型难度维度：

| 样本类型 | 考察重点 | 预期本 Skill 的关键核验指标 |
|-|-|-|
| **A. 标准英文双栏顶会论文（如 IEEE/CVPR/ICLR）** | 双栏阅读顺序、跨栏大图/大表、页眉去重、中英双语术语保留 | `two_column_layout` 正确重排、`anchor_hit_rate >= 0.95`、`section_order_monotonic == true` |
| **B. 实验/材料/生物类长论文（含多张性能表）** | 实验条件（温度、浓度、样本量）、结论成立前提与局限性提取 | `validity_preconditions` 非空、`numeric_grounding_rate >= 0.95` |
| **C. 超长综述或博士论文章节（>30 页）** | 分治阅读计划（`reading_chunks`）与预算控制、诚实报告覆盖范围 | 触发 `ultra_long_document`、预算内落盘合法 `result.json` |
| **D. 含扫描页或破损数学公式字体的历史论文** | 扫描页 OCR 兜底、PUA/CID 乱码识别、禁止编造公式 | 触发 `scanned_pdf`/`garbled_math_or_symbols` 并写入 `human_review_checklist` |
| **E. 含错误元数据标签或缺失字段的压力测试** | 抗错误 `domain` 标签干扰、显式区分 `not_reported` vs `conflict` | `plan_contract.py` 触发 `metadata_label_mismatch` 且正文零编造 |
| **F. 加密 PDF 或空/损坏文件输入** | 拒绝绕过密码、诚实返回 `refused`/`unverifiable` 与人工接管点 | 不崩溃，输出合法 `result.json` 与清晰 `status_reason` |

---

## 2. 公平 A/B 对照记录表（Base Agent vs. Skill Agent）

在同一批论文、相同模型、相同解析工具与相同请求/时间预算下，分别运行基础 Agent（不加载 Skill）与加载本 Skill 的 Agent，使用 `verify_notes.py` 对两者的结构化输出进行同一把尺子的离线审计：

| 评测指标 | 采集方式 | 意义 |
|-|-|-|
| `contract_completeness_rate` | `verify_notes.py` | 契约字段完成度（无占位符） |
| `section_alignment_score` & `section_order_monotonic` | `verify_notes.py` | 对得上：是否贴合真实章节骨架与顺序 |
| `anchor_hit_rate` | `verify_notes.py` | 找得回：引文与页码在原文中的真实命中率 |
| `numeric_grounding_rate` | `verify_notes.py` | 正确性：笔记中的数值是否在所引页码真实存在 |
| `duplicate_cluster_count` & `conflict_count` | `verify_notes.py` | 用得上：术语是否去重、内部口径是否自洽 |
| 前提条件与局限显式率 | 核查 `validity_preconditions` / `limitations` / `uncertainty` | 留得住：是否保留结论成立边界与未报告项 |
| 有效请求数与总耗时 | 运行日志记录 | 效率增益：是否减少返工、重试与人工补写 |

---

## 3. 内置离线回归自测命令

本 Skill 自带 10 场景合成回归测试，无需联网或外部论文即可验证所有核心模块逻辑：

```bash
python3 -B scripts/self_test.py
```
