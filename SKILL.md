---
name: literature-structured-notes
description: "用于科研论文的文献总结、章节对齐笔记、标准论文卡片、知识点提取、证据锚点回链与多篇对比任务（支持中英文/双语论文与案例 output_contract 适配）。不要用于脱离原文材料的自由写作、无源文献综述代写，或仅需 PDF 版面克隆而无需结构化笔记的任务。"
license: MIT
metadata:
  version: "1.4.1"
  compatibility: "Python 3.9+ stdlib core; optional preinstalled PDF/OCR/Office tools (PyMuPDF/pdfplumber/pdftotext/pypdf/pdftoppm/tesseract/libreoffice). Strictly offline at execution time (no network fetches, pip installs, or model calls inside scripts)."
---

# Literature Structured Notes（文献总结与结构化笔记 v1.4）

将真实科研论文与多格式阅读材料转化为**对得上（章节对齐与顺序单调）、留得住（前提条件与局限分离）、找得回（程序化核验原语种锚点）、用得上（可检索与多篇比较）**的结构化笔记与契约交付物。

> **离线与分工边界**：本 Skill 的 Python 脚本仅使用标准库与容器预装工具，**不联网、不装包、不调用大模型 API**；脚本负责确定性解析、章节微调、锚点核验与多视图渲染，**由执行 Agent 本身完成真实阅读、语义综合与逻辑蕴涵复核**。

---

## 核心铁律（不可违背）

1. **契约优先（Output Contract First）**：
   - 先读 `/input/case.json`、`/input/task.md` 与 `environment/resources.yaml`（自动按 5 级顺序发现：`--resources` -> `<input>/environment/resources.yaml` -> `<input>/resources.yaml` -> `<input>/../environment/resources.yaml` -> `/environment/resources.yaml`，相对路径按清单所在目录解析）。
   - `section_summaries` 与 `paper_card` 是结构化组织层，**绝不能替代 `/input/case.json` 中原始 `output_contract` 要求的最终字段**；必须原样保留 `case_id` 及全部 `output_contract` 字段（`plan_contract.py` 与 `verify_notes.py` 共享同一契约提取器；若 `strict_additional_properties: true`，按需遵循案例 Schema 约束）。
2. **原文事实唯一与认知纪律（Anti-Fabrication & Epistemic Discipline）**：
   - 实际输入文件是唯一事实依据；**严禁依据错误的领域标签（`domain`/`discipline`）、文件名或先验记忆补造任何数据、公式或实验条件**（`extraction_plan.json` 的 `label_audit.label_suspected` 仅作参考告警，不会污染 `result.json`）。
   - **严禁补写原文未给出的缩写全称**：若论文只写 `PVDF` 未给出全称，不得凭常识补写成原文事实。
   - **严禁把未读/截断/不可读页面误记为 `not_reported`**：只有检索可读正文确认缺失才写入 `uncertainty.not_reported`；扫描未识别、加密、乱码（标记为 `[GARBLED - DO NOT QUOTE]`）或预算截断页面必须写入 `uncertainty.unverifiable` 并标明页码范围。
   - **区分“作者报告的局限”与“本次处理的缺口”**；区分 `observed_in_source` 与 `derived_inference`（推断必须说明依据）。
   - **机器引文命中 ≠ 逻辑蕴涵成立**：`verify_notes.py` 证明 `quote` 真实存在于所引页码，Agent 仍须核验论断是否真正由该引文推出，并核对单位、分母、对照基线与置信区间。
3. **对得上（真实章节骨架、顺序与多篇隔离）**：
   - 沿用论文真实章节（含 `Appendix A` / `A.1` / `S1.` 与全大写标题如 `EXPERIMENTAL PROCEDURES`）与原始论证顺序（`section_order_monotonic`）；多篇输入时每节携带 `source_file` 并为每篇填写 `paper_cards[]`；若原文确实无标题，诚实保留 `heading_source: "derived_unheaded"`；若启发式切分有误或出现 `structure_suspect_section_count` 告警，用 `refine_structure.py` 确定性修正。
4. **找得回（原语种细粒度锚点）**：
   - 每条关键结论、数值发现与知识点均须附带 `source_file`、`page`、`section_id`、`section_title`、`paragraph_id`、可选 `object_ref` 及**原文语种**逐字短引 `quote`（翻译为中文笔记时，`quote` 仍保持原文语种以支持程序化回链）。

---

## 四阶段确定性执行流程（适配 DeepSeek Harness）

由本 `SKILL.md` 所在目录解析脚本绝对路径（平台评测时通常为 `/skills/weekly-skill`）。工作中间文件写 `/app/work`，最终交付物写 `/app/output`。

### 阶段 1 & 2（推荐一键启动）— 文档入库、契约对齐、预提取与早落盘（第 1–4 次请求）

单条命令即可完成入库（支持 PDF [覆盖投影 1/2/3/4 栏重排、静默 `pymupdf` 导入、`pdftotext -bbox-layout` 回退、三线表 booktabs 提取与 PyMuPDF 渲染 OCR] / MD / TXT / TeX / HTML / JSON / CSV / TSV / 纯标准库 `.docx`+`.pptx`+`.xlsx`）、契约解析、领域标签核查（`label_audit`）、全量缩写/前提句/定量指标预提取，并立即写出合法早期检查点 `/app/output/result.json`（**重跑保护**：若 `result.json` 已有非骨架进展，自动保留不覆盖，除非显式传 `--overwrite`）：

```bash
python3 /skills/weekly-skill/scripts/bootstrap_case.py --input-dir /input --work-dir /app/work --output-dir /app/output
# 若 case 指定了独立 resources.yaml，追加：--resources /path/to/resources.yaml
# 若需逐字节可复现运行，追加：--deterministic
```

- **降级链判据**：若 `bootstrap_case.py` 返回非 0 或异常退出，立即回退按序单独运行 `ingest_paper.py --input-dir /input --work-dir /app/work` 与 `plan_contract.py --input-dir /input --work-dir /app/work --output-dir /app/output`（单文件损坏时 `ingest_paper.py` 会按文件隔离为 `extractor_exception`，不影响同目录健康文档）。
- 立即阅读 `/input/task.md`、`/input/case.json`、`/app/work/doc_outline.md`、`/app/work/extraction_plan.json` 与 `/app/work/pre_extracted_terms.json`。
- **章节树纠偏与范围标定（按需调用 `refine_structure.py`）**：
  ```bash
  python3 /skills/weekly-skill/scripts/refine_structure.py --index /app/work/doc_index.json split --at P4.3 --title "3.2 Ablation" --level 2
  python3 /skills/weekly-skill/scripts/refine_structure.py --index /app/work/doc_index.json merge --from-sec sec_bad --into-sec sec_3
  python3 /skills/weekly-skill/scripts/refine_structure.py --index /app/work/doc_index.json rename --section sec_2 --title "2. Methods"
  python3 /skills/weekly-skill/scripts/refine_structure.py --index /app/work/doc_index.json scope --include sec_2 sec_3 --reason "task.md requests Sections 2-3 only"
  ```

### 阶段 3 — 基于确定性索引的分章精准阅读与原子增量写入（第 5–40 次请求）

**不要直接整份 `cat /app/work/doc_index.json`！** 用 `query_index.py` 按需切片，所有段落自带 `[p.X | sec_Y | P{X}.{Z}]` 精确标签；`--section` 与 `--pages` 会**自动内联对应页面的 `[[Table ...]]` Markdown 表格**，乱码段自动标注 `[GARBLED - DO NOT QUOTE]`：

```bash
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --list-sections
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --objects --max-chars 12000
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --section sec_1
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --pages 1-4
# 若超长章节/页面触发截断，按输出中的 next_cursor 续读：--after P4.8
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --search "limitation|assumption|precondition|ablation"
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --locate-quote "exact short phrase"
```

**推荐使用 `update_result.py` 原子增量更新 `/app/output/result.json`**（按 `(source_file, section_id)` 键合并不跨篇冲突、按 `doc_index.json` 保持原生章节顺序、默认 `--list-mode merge-by-id` 安全合并列表、自动压缩过长 `change_records`、`.tmp -> replace` 防截断损坏）：

```bash
python3 /skills/weekly-skill/scripts/update_result.py --result /app/output/result.json --index /app/work/doc_index.json --upsert-section /app/work/sec_1.json
python3 /skills/weekly-skill/scripts/update_result.py --result /app/output/result.json --upsert-knowledge /app/work/ki_1.json
python3 /skills/weekly-skill/scripts/update_result.py --result /app/output/result.json --merge-json /app/work/contract_and_card.json --set-status completed --reason "All contract fields & sections verified"
```

按 `references/field_dictionary.md` 与 `references/task_types.md` 逐步写入并增量保存 `/app/output/result.json`：
1. **先完整填充全部原始 `output_contract` 字段与 `task.md` 指定问题**（附精确锚点）。
2. **填充 `section_summaries`**：按真实章节顺序逐节总结目的、方法/论证、主要结果、结论、局限及 `connects_from` -> `leads_to` 承接关系（多篇输入必带 `source_file`）。
3. **填充 `paper_card`（多篇时同步填充 `paper_cards[]`）**：突出 `experimental_or_method_conditions`、`validity_preconditions`（结论成立的前提条件）与作者原文 `limitations`。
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

检查 `/app/output/verification_report.json`（先原子落盘报告，再按 `anchor_spec.md` 干净回写 `result.json`）并执行**最多 2 轮定向修复**：
- 修正 `paragraph_page_mismatch`、`wrong_page_found_elsewhere`（仅在阈值以上给出 `suggested_page` + `repair`）、`suspect_quote`、`unverified_quote`、`numeric_issues`、`duplicate_clusters`、`section_order_inversions`、`phantom_section`、`epistemic_boundary` 及 `detected_conflicts`（多条件合法差异自动归入 `condition_variants`，不误报冲突）。
- 修复后重跑 `verify_notes.py` 确认 `overall_pass: true`（`error_count == 0` 且 6 项 `readiness_gate_blocking` 全通过），同时由 Agent 完成最终语义蕴涵复核。

渲染下游可复用文件：

```bash
python3 /skills/weekly-skill/scripts/render_notes.py \
  --result /app/output/result.json \
  --report /app/output/verification_report.json \
  --output-dir /app/output
```

本步原子产出 **5 个下游文件**：`/app/output/structured_notes.md`、`paper_card.json`、`knowledge_items.json`、`evidence_ledger.json` 与 `comparison_row.csv`（多篇自动输出多行带 `source_file`）；`verification_report.json` 由 `verify_notes.py` 写入，`result.json` 由 `plan_contract.py` / `update_result.py` 维护。若 `extraction_plan.json` 提示 `requires_visual_preview: true`（任务要求 `.docx`/`.pptx`/`.xlsx`/`.html`/`.svg`），必须用 `libreoffice --headless --convert-to pdf` + `pdftoppm -png` 渲染真实预览至 `/app/output/previews/` 并目视核验。

---

## 预算、压力与收尾护栏（64 请求 / 900 秒）

- **反压力护栏**：即使剩余请求或时间偏紧，也**绝不跳过阶段 4 的 `verify_notes.py` 核验与最终 `render_notes.py` 渲染**；可优先压缩非核心 `knowledge_items` 数量，但必须保障核心 `output_contract` 字段、章节对齐与锚点核验闭环。
- **请求 1–8**：`bootstrap_case.py` 入库、按需章节微调、契约早落盘。
- **请求 9–40**：`query_index.py` 分章读取与 `update_result.py` 原子增量写入（每完成 2–3 节保存一次）。
- **请求 41–55**：`verify_notes.py --annotate-result` + 最多 2 轮定向修复 + `render_notes.py`。
- **请求 ≥ 56 或耗时 ≥ 750s**：停止新增扩展，运行一次 `verify_notes.py` 与 `render_notes.py`，确认 `result.json` 为合法 JSON 且 `status`/`uncertainty`/`change_records` 诚实反映已完成与未覆盖页码范围后收尾。

## 配套资源索引

- 5 分钟审阅与快速复现手册：`REVIEWER_GUIDE.md`
- 可定制解析与词表配置：`config/parser_config.json`（含 Nature/IEEE/CNKI 调参预设）
- 字段字典与机器/人工审核边界：`references/field_dictionary.md`
- 任务类型适配与认知纪律：`references/task_types.md`
- 锚点规范与归一化细则：`references/anchor_spec.md`
- 7 类异常处置手册：`references/exception_playbook.md`
- 方法论、边界与对照准则：`references/methodology_and_boundaries.md`
- 基础 Agent 常见失败模式与改进经验：`references/failure_modes_and_lessons.md`
- 可复用模板：`templates/paper_card.schema.json`、`templates/result_contract.template.json`、`templates/structured_note.template.md`、`templates/multi_paper_comparison.template.md`
- 可执行最小示例与自测基准指南：`examples/minimal_example.md`、`examples/benchmark_and_self_eval_guide.md`
- 开源许可：`LICENSE.txt`（MIT）
