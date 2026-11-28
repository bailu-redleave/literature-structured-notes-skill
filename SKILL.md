---
name: literature-structured-notes
description: Section-aligned scientific literature summarization, standardized paper cards, deduplicated knowledge-item extraction, deterministic query indexing, and programmatically verified source back-linking for reproducible research notes.
---

# Literature Structured Notes（文献总结与结构化笔记）

将真实科研论文与多格式阅读材料转化为**对得上（章节对齐）、留得住（前提与局限完整）、找得回（程序化核验锚点）、用得上（可检索与跨篇比较）**的结构化笔记与契约结果。

---

## 核心铁律（不可违背）

1. **原文事实唯一（Anti-Fabrication）**：
   - `/input` 下的实际输入文件（PDF/MD/TXT/TeX/HTML/JSON、`/input/case.json`、`/input/task.md`）是唯一事实依据。
   - **严禁依据错误的领域标签（`domain`/`discipline`）、文件名或先验记忆补造任何数据、公式或实验条件。** 若 `extraction_plan.json` 提示 `metadata_label_mismatch`，以原文内容为准并将标签冲突写入 `uncertainty.conflicts`。
   - 严格区分三类边界，不得混写为确定事实：
     - `not_reported`：原文确实未报告；
     - `unverifiable`：受扫描模糊、公式乱码、加密或图表缺失限制而无法确认；
     - `conflict`：论文内部（如摘要 vs 表格）或元数据与正文存在冲突。
2. **契约优先（Output Contract First）**：
   - 必须原样保留并完整填充 `/input/case.json` 中 `output_contract` 要求的**所有字段**及 `case_id`，同时完整满足 `/input/task.md` 指定的解析、翻译、问答、提取、核验或结构化要求。
3. **对得上（章节骨架与顺序一致）**：
   - `section_summaries` 必须严格沿用论文真实章节标题与顺序（通过 `section_order_monotonic` 核验），并显式记录章节间承接关系（`connects_from` -> `leads_to`），禁止套用脱离原文结构的通用摘要模板。
4. **留得住（结论成立的前提条件与局限）**：
   - `paper_card` 必须记录研究问题、数据/材料、方法、实验/方法条件、**让结论成立的前提条件（`validity_preconditions`）**、量化/定性主要发现以及局限性（`limitations`）。
5. **找得回（细粒度原语种锚点）**：
   - 每条关键结论、数值发现与知识点均须附带可核验锚点（`source_file`, `page`, `section_id`, `section_title`, `paragraph_id`, 可选 `object_ref`, 以及**原文语种**的逐字短引文 `quote`）。
   - 翻译为中文笔记时，`quote` 字段仍必须保留原文语种以支持程序化精确回链！

---

## 四阶段确定性执行流程（适配 DeepSeek Harness）

默认假设 Skill 安装于 `/skills/weekly-skill`（若在其他路径运行，以本 `SKILL.md` 所在目录为准）。工作临时文件放 `/app/work`，最终交付物放 `/app/output`。

### 阶段 1 — 文档入库、去噪与风险诊断（第 1–4 次请求）

```bash
python3 /skills/weekly-skill/scripts/ingest_paper.py --input-dir /input --work-dir /app/work
```

- 自动完成：多格式解析、PyMuPDF/pdfplumber 双栏分区重排、页眉页脚去重、表格结构化提取、扫描页 OCR 兜底（`pdftoppm` + `tesseract`）、乱码/PUA 数学符号检测、真实章节树切分与规范段落编号 `P{page}.{idx}`。
- 立即阅读 `/input/task.md`、`/input/case.json` 与 `/app/work/doc_outline.md`。
- 若检测到 `scanned_pdf`（且未完成 OCR）或 `garbled_math_or_symbols`，可追加 `--render-problem-pages` 导出问题页 PNG 到 `/app/work/pages/`；无法可靠识别的公式/图表标记为 `unverifiable` + `human_confirm_required`，绝不猜测数值。

### 阶段 2 — 契约对齐、标签核查与早落盘检查点（第 5–8 次请求）

```bash
python3 /skills/weekly-skill/scripts/plan_contract.py --input-dir /input --work-dir /app/work --output-dir /app/output
```

- 输出 `/app/work/extraction_plan.json`：列出 `case_id`、全部 `output_contract` 必需字段、必需文件列表、目标语种、`label_audit`（元数据领域标签与正文交叉核查结果）、真实章节队列与超长文分块计划。
- 同时写入诚实的 `partial` 初始检查点到 `/app/output/result.json`（遇加密/空输入等致命异常则设为 `refused`/`unverifiable`），确保在时间或请求预算紧张时不会产出空文件或非法 JSON。

### 阶段 3 — 基于确定性索引的精准阅读与结构化综合（第 9–40 次请求）

**不要直接 `cat` 庞大的 `doc_index.json`！** 使用 `query_index.py` 按需精准切片，所有输出段落均自带 `[p.X | sec_Y | P{X}.{Z}]` 标签，可直接复制精确页码与原文引文：

```bash
# 1) 查看章节字数与页码分布
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --list-sections

# 2) 确定性预提取：全文缩写 Full Term (ACR)、前提/局限候选句、带单位定量指标
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --extract-terms

# 3) 查看所有检测到的图表公式及结构化表格
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --objects

# 4) 逐章（或按页段）读取带精确段落编号的原文
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --section sec_1
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --pages 1-4

# 5) 针对 task.md 特定问题或关键限制条件进行正则检索 / 精准定位引文
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --search "limitation|ablation|dataset|hyperparameter"
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --locate-quote "permeate flux of 14.8"
```

根据 `references/field_dictionary.md` 和 `templates/result_contract.template.json`，逐步填充并增量保存 `/app/output/result.json`：
1. **优先完成全部原始 `output_contract` 字段与 `task.md` 指定任务**（问答/翻译/抽取/核验/对比），并确保每项关键结论均附带原文锚点。
2. **填充 `section_summaries`**：按论文真实章节顺序逐章提炼目的、方法/论证、主要结果、结论、局限及 `connects_from` -> `leads_to` 承接关系。
3. **填充 `paper_card`**：记录统一对比字段，重点写清 `experimental_or_method_conditions`、`validity_preconditions`（结论成立的前提条件）与 `limitations`。
4. **填充 `knowledge_items`**：将关键概念、变量、方法、发现、假设与局限拆分为可检索条目；借助 `--extract-terms` 合并术语、缩写与中英同义词到 `aliases`；逐条标注 `review_mode`（`machine_verified` 或 `human_confirm_required` + 非空 `review_reason`）。
5. **如实填写 `uncertainty`、`sources`、`change_records` 与 `status`**（`completed` / `partial` / `unverifiable` / `refused`）。

### 阶段 4 — 程序化核验、定向修复与多视图渲染（第 41–58 次请求）

运行程序化核验器（推荐附带 `--annotate-result`，仅在唯一精确匹配时安全回填 `verified_status` 和缺失的 `paragraph_id`/`section_id`，绝不篡改论断）：

```bash
python3 /skills/weekly-skill/scripts/verify_notes.py \
  --index /app/work/doc_index.json \
  --result /app/output/result.json \
  --case /input/case.json \
  --report /app/output/verification_report.json \
  --annotate-result
```

检查 `/app/output/verification_report.json` 并执行**最多 2 轮定向修复**：
- **跨页错位（`wrong_page_found_elsewhere`）**：用 `query_index.py --pages <suggested_page>` 复核上下文后修正 `page`。
- **引文未命中（`unverified_quote`）或无依据数值（`numeric_issues`）**：使用 `--locate-quote` / `--search` 核查原文；若原文确实无此表述，删除臆测内容或转记入 `uncertainty.unverifiable`，严禁编造。
- **重复知识点（`duplicate_clusters`）**：合并至单一规范条目，将缩写/中英别名移入 `aliases`。
- **内部数值冲突（`detected_conflicts`）或章节逆序（`section_order_monotonic: false`）**：核对原文表格与正文，属笔记笔误则修正，属原论文自身矛盾则写入 `uncertainty.conflicts` 并标 `human_confirm_required`。
- 修复后重跑 `verify_notes.py` 确认 `overall_pass: true`（或所有未解决边界均已诚实披露）。

渲染可复用交付物：

```bash
python3 /skills/weekly-skill/scripts/render_notes.py \
  --result /app/output/result.json \
  --report /app/output/verification_report.json \
  --output-dir /app/output
```

生成文件清单：
- `/app/output/result.json`（含 `case_id`、全部原始 `output_contract` 字段及结构化主结果）
- `/app/output/structured_notes.md`（含 YAML frontmatter、论文卡片、章节笔记、知识点表、不确定性与人工复核清单）
- `/app/output/paper_card.json`（标准单篇/多篇对比卡片）
- `/app/output/knowledge_items.json`（去重知识点条目库）
- `/app/output/evidence_ledger.json`（扁平化可审计证据台账）
- `/app/output/comparison_row.csv`（可直接拼接进行多篇并排对比的表格行）
- `/app/output/verification_report.json`（程序化质量审计报告）

> **可编辑 Office / 幻灯片 / 图表预览约定**：若 `extraction_plan.json` 提示 `requires_visual_preview: true`（任务要求输出 `.docx`/`.pptx`/`.xlsx`/`.html`/`.svg` 等可编辑文件），务必用 `libreoffice --headless --convert-to pdf` + `pdftoppm -png` 生成真实 PDF/PNG 预览至 `/app/output/previews/` 并核验。

---

## 异常处理速查（详见 `references/exception_playbook.md`）

- **扫描件 PDF**：自动调用 `pdftoppm` + `tesseract`（预算内）；OCR 不可用则如实记入 `uncertainty.unverifiable` 与页码，返回 `partial`/`unverifiable`。
- **加密/损坏文件**：绝不绕过密码；诚实返回 `refused`/`partial`，写明文件名与人工接管点。
- **双栏错序**：PyMuPDF 分区重排（兼容跨栏大图/大表）与 pdfplumber 左右裁切；无 bbox 兜底时标注风险。
- **图表/公式乱码**：检测 `\ufffd`、`(cid:N)` 及 Unicode PUA 数学私用区字符；导出页面 PNG，标记 `human_confirm_required`。
- **超长论文（>30 页或 >15 万字）**：按 `extraction_plan.json` 的 `reading_chunks` 分治阅读，优先覆盖核心章节并诚实记录覆盖页码范围。
- **非中文/双语论文**：正文中采用 `中文术语 (Original Term, ACR)` 形式，**`anchor.quote` 始终保持原文语种**。
- **元数据错误标签 / 原文冲突**：以实际文件为唯一准绳，将冲突写入 `uncertainty.conflicts`。

---

## 预算与收尾护栏（64 请求 / 900 秒）

- **请求 1–8**：入库 + 契约检查点落盘。
- **请求 9–40**：`query_index.py` 分章阅读与结构化综合（每完成 2–3 章保存一次 `result.json`）。
- **请求 41–55**：`verify_notes.py --annotate-result` + 最多 2 轮修复 + `render_notes.py`。
- **请求 ≥ 56 或耗时 ≥ 750s**：停止扩展，确保 `result.json` 为合法 JSON 且 `status`/`uncertainty`/`change_records` 诚实完整，执行最终渲染后结束。

## 配套资源索引

- 可定制解析与同义词配置：`config/parser_config.json`
- 字段字典与机器/人工审核边界：`references/field_dictionary.md`
- 锚点规范与归一化细则：`references/anchor_spec.md`
- 7 类异常处置手册：`references/exception_playbook.md`
- 方法论、边界与对照准则：`references/methodology_and_boundaries.md`
- 基础 Agent 常见失败模式与改进经验：`references/failure_modes_and_lessons.md`
- 可复用模板：`templates/paper_card.schema.json`、`templates/result_contract.template.json`、`templates/structured_note.template.md`、`templates/multi_paper_comparison.template.md`
- 示意示例与自测基准指南：`examples/minimal_example.md`、`examples/benchmark_and_self_eval_guide.md`
