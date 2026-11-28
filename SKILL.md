---
name: literature-structured-notes
description: "用于科研论文的文献总结、章节对齐笔记、标准论文卡片、知识点提取、证据锚点回链与多篇对比任务（支持中英文/双语论文与案例 output_contract 适配）。不要用于脱离原文材料的自由写作、无源文献综述代写，或仅需 PDF 版面克隆而无需结构化笔记的任务。"
license: MIT
metadata:
  version: "1.2.0"
  compatibility: "Python 3.9+ stdlib core; optional preinstalled PDF/OCR/Office tools. Strictly offline at execution time (no network fetches, pip installs, or model calls inside scripts)."
---

# Literature Structured Notes（文献总结与结构化笔记 v1.2）

将真实科研论文与多格式阅读材料转化为**对得上（章节对齐与顺序单调）、留得住（前提条件与局限分离）、找得回（程序化核验原语种锚点）、用得上（可检索与跨篇比较）**的结构化笔记与契约交付物。

> **离线与分工边界**：本 Skill 的 Python 脚本仅使用标准库与容器预装工具，**不联网、不装包、不调用大模型 API**；脚本负责确定性解析、章节微调、锚点核验与多视图渲染，**由执行 Agent 本身完成真实阅读、语义综合与逻辑蕴涵复核**。

---

## 核心铁律（不可违背）

1. **契约优先（Output Contract First）**：
   - 先读 `/input/case.json`、`/input/task.md` 与 `environment/resources.yaml`（若存在，相对路径按该清单所在目录解析）。
   - `section_summaries` 与 `paper_card` 是结构化组织层，**绝不能替代 `/input/case.json` 中原始 `output_contract` 要求的最终字段**；必须原样保留 `case_id` 及全部 `output_contract` 字段（不同题型适配见 `references/task_types.md`）。
2. **原文事实唯一与认知纪律（Anti-Fabrication & Epistemic Discipline）**：
   - 实际输入文件是唯一事实依据；**严禁依据错误的领域标签（`domain`/`discipline`）、文件名或先验记忆补造任何数据、公式或实验条件**。
   - **严禁补写原文未给出的缩写全称**：若论文只写 `PVDF` 未给出全称，不得凭常识补写成原文事实。
   - **严禁把未读/截断/不可读页面误记为 `not_reported`**：只有检索可读正文确认缺失才写入 `uncertainty.not_reported`；扫描未识别、加密、乱码或预算截断页面必须写入 `uncertainty.unverifiable` 并标明页码范围。
   - **区分“作者报告的局限”与“本次处理的缺口”**；区分 `observed_in_source` 与 `derived_inference`（推断必须说明依据）。
   - **机器引文命中 ≠ 逻辑蕴涵成立**：`verify_notes.py` 证明 `quote` 真实存在于所引页码，Agent 仍须人工/语义核验论断是否真正由该引文推出，并核对单位、分母、对照基线与置信区间。
3. **对得上（真实章节骨架与顺序）**：
   - 沿用论文真实章节（含 `Appendix A` / `A.1` / `S1.` 等附录标题）与原始论证顺序（`section_order_monotonic`）；若原文确实无标题，诚实保留 `heading_source: "derived_unheaded"`，绝不假装存在原文章节；若启发式切分有误，用 `refine_structure.py` 确定性修正并记录日志。
4. **找得回（原语种细粒度锚点）**：
   - 每条关键结论、数值发现与知识点均须附带 `source_file`、`page`、`section_id`、`section_title`、`paragraph_id`、可选 `object_ref` 及**原文语种**逐字短引 `quote`（翻译为中文笔记时，`quote` 仍保持原文语种以支持程序化回链）。

---

## 四阶段确定性执行流程（适配 DeepSeek Harness）

由本 `SKILL.md` 所在目录解析脚本绝对路径（平台评测时通常为 `/skills/weekly-skill`）。工作中间文件写 `/app/work`，最终交付物写 `/app/output`。

### 阶段 1 — 文档入库、资源清单解析与风险诊断（第 1–4 次请求）

```bash
python3 /skills/weekly-skill/scripts/ingest_paper.py --input-dir /input --work-dir /app/work
# 若 case 指定了独立 resources.yaml 路径，可显式追加：--resources /path/to/resources.yaml
```

- 自动完成：扫描 `/input` 与 `environment/resources.yaml` 声明的本地材料、PyMuPDF/pdfplumber 双栏分区重排、高频页眉页脚剥离、结构化表格抽取、扫描页 OCR 兜底、CID/PUA 数学乱码检测、含附录字母标题的章节树切分与 `P{page}.{idx}` 编号。
- 立即阅读 `/input/task.md`、`/input/case.json` 与 `/app/work/doc_outline.md`。
- **章节树纠偏与范围标定（按需调用 `refine_structure.py`）**：
  ```bash
  # 漏检标题处切分 / 合并误切假标题 / 修正乱码标题 / 按案例要求标定章节范围（保留全树，范围外标 in_scope=false）
  python3 /skills/weekly-skill/scripts/refine_structure.py --index /app/work/doc_index.json split --at P4.3 --title "3.2 Ablation" --level 2
  python3 /skills/weekly-skill/scripts/refine_structure.py --index /app/work/doc_index.json merge --from-sec sec_bad --into-sec sec_3
  python3 /skills/weekly-skill/scripts/refine_structure.py --index /app/work/doc_index.json rename --section sec_2 --title "2. Methods"
  python3 /skills/weekly-skill/scripts/refine_structure.py --index /app/work/doc_index.json scope --include sec_2 sec_3 --reason "task.md requests Sections 2-3 only"
  ```

### 阶段 2 — 契约对齐、标签交叉核查与早落盘检查点（第 5–8 次请求）

```bash
python3 /skills/weekly-skill/scripts/plan_contract.py --input-dir /input --work-dir /app/work --output-dir /app/output
```

- 输出 `/app/work/extraction_plan.json`：包含 `case_id`、`task_instruction`、全部 `output_contract` 字段与文件、`requires_visual_preview`、`label_audit`（元数据领域标签与正文交叉核查）、章节队列与超长文分块。
- 立即写出合法的早期检查点 `/app/output/result.json`（常规 `partial`，遇加密/空输入等致命异常写 `refused`/`unverifiable`），保证绝不出现空输出或非法 JSON。

### 阶段 3 — 基于确定性索引的分章精准阅读与综合（第 9–40 次请求）

**不要直接整份 `cat /app/work/doc_index.json`！** 用 `query_index.py` 按需切片，所有段落自带 `[p.X | sec_Y | P{X}.{Z}]` 精确标签：

```bash
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --list-sections
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --extract-terms
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --objects
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --section sec_1
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --pages 1-4
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --search "limitation|assumption|precondition|ablation"
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --locate-quote "exact short phrase"
```

按 `references/field_dictionary.md` 与 `references/task_types.md` 逐步写入并增量保存 `/app/output/result.json`：
1. **先完整填充全部原始 `output_contract` 字段与 `task.md` 指定问题**（附精确锚点）。
2. **填充 `section_summaries`**：按真实章节顺序逐节总结目的、方法/论证、主要结果、结论、局限及 `connects_from` -> `leads_to` 承接关系。
3. **填充 `paper_card`**：记录统一对比字段，突出 `experimental_or_method_conditions`、`validity_preconditions`（结论成立的前提条件）与作者原文 `limitations`。
4. **填充 `knowledge_items`**：拆分概念、变量、方法、发现、假设、局限；合并缩写与中英同义词至 `aliases`；每条标注 `review_mode`（`machine_verified` 或 `human_confirm_required` + `review_reason`）。
5. **诚实填写 `uncertainty`（区分 `not_reported` / `unverifiable` / `conflicts`）、`sources`、`change_records` 与最终 `status`**。

### 阶段 4 — 程序化核验、语义复核与多视图渲染（第 41–58 次请求）

```bash
python3 /skills/weekly-skill/scripts/verify_notes.py \
  --index /app/work/doc_index.json \
  --result /app/output/result.json \
  --case /input/case.json \
  --report /app/output/verification_report.json \
  --annotate-result
```

检查 `/app/output/verification_report.json` 并执行**最多 2 轮定向修复**：
- 修正 `wrong_page_found_elsewhere`（利用 `suggested_page` 复核后更新）、`unverified_quote`、`numeric_issues`、`duplicate_clusters`、`section_order_inversions`、`epistemic_boundary` 及 `detected_conflicts`。
- 修复后重跑 `verify_notes.py` 确认 `overall_pass: true`（或所有未解决边界均已诚实披露），同时由 Agent 完成最终语义蕴涵复核。

渲染下游可复用文件：

```bash
python3 /skills/weekly-skill/scripts/render_notes.py \
  --result /app/output/result.json \
  --report /app/output/verification_report.json \
  --output-dir /app/output
```

产出 `/app/output/structured_notes.md`、`paper_card.json`、`knowledge_items.json`、`evidence_ledger.json`、`comparison_row.csv`、`verification_report.json` 与 `result.json`。若 `extraction_plan.json` 提示 `requires_visual_preview: true`（任务要求 `.docx`/`.pptx`/`.xlsx`/`.html`/`.svg`），必须用 `libreoffice --headless --convert-to pdf` + `pdftoppm -png` 渲染真实预览至 `/app/output/previews/` 并目视核验。

---

## 预算与收尾护栏（64 请求 / 900 秒）

- **请求 1–8**：入库、按需章节微调、契约早落盘。
- **请求 9–40**：`query_index.py` 分章读取与结构化综合（每完成 2–3 节保存一次 `result.json`）。
- **请求 41–55**：`verify_notes.py --annotate-result` + 最多 2 轮修复 + `render_notes.py`。
- **请求 ≥ 56 或耗时 ≥ 750s**：停止新增扩展，确认 `result.json` 为合法 JSON 且 `status`/`uncertainty`/`change_records` 诚实反映已完成与未覆盖页码范围，运行最终渲染后收尾。

## 配套资源索引

- 可定制解析与词表配置：`config/parser_config.json`
- 字段字典与机器/人工审核边界：`references/field_dictionary.md`
- 任务类型适配与认知纪律：`references/task_types.md`
- 锚点规范与归一化细则：`references/anchor_spec.md`
- 7 类异常处置手册：`references/exception_playbook.md`
- 方法论、边界与对照准则：`references/methodology_and_boundaries.md`
- 基础 Agent 常见失败模式与改进经验：`references/failure_modes_and_lessons.md`
- 可复用模板：`templates/paper_card.schema.json`、`templates/result_contract.template.json`、`templates/structured_note.template.md`、`templates/multi_paper_comparison.template.md`
- 示意示例与自测基准指南：`examples/minimal_example.md`、`examples/benchmark_and_self_eval_guide.md`
- 开源许可：`LICENSE.txt`（MIT）
