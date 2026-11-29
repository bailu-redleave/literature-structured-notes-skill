# Literature Structured Notes（文献总结与结构化笔记 Skill）

- **Skill 名称**：`literature-structured-notes`
- **版本**：`1.4.1`
- **开源许可**：MIT（见 `LICENSE.txt`）
- **适用环境**：Harbor / DeepSeek Harness、本地 Agent CLI、以及任意支持 `SKILL.md` 的科研阅读工作流（运行期完全离线，不联网、不装包、脚本不调用 LLM）
- **核心依赖**：Python 3.9+ 标准库（覆盖全部控制流、核验、渲染与纯文本/HTML/OOXML 解析）；二进制 PDF 与扫描件 OCR 自动探测并复用容器预装工具（无强制第三方安装）

---

## 1. 设计目标：解决科研文献阅读的四大核心痛点

基础 Agent 在处理真实学术论文时普遍存在四类失效问题，本 Skill 通过确定性脚本 + 结构化协议系统性解决：

1. **对得上（章节对齐与多篇隔离）**：不套用通用通读模板；通过 `ingest_paper.py` 提取论文真实章节树，`plan_contract.py` 生成带 `source_file` 的章节队列，`verify_notes.py` 校验章节覆盖度（`section_alignment_score`）、顺序单调性（`section_order_monotonic`）与幽灵章节（`phantom_section`），并保留章节间承接关系。
2. **留得住（前提与局限）**：强制区分常规结论与**让结论成立的前提条件（`validity_preconditions`）**、实验条件（`experimental_or_method_conditions`）和局限性（`limitations`），并区分同条件真实数值冲突与多条件合理变化（`condition_variants`）。
3. **找得回（细粒度回链）**：为每页、每段分配规范编号 `P{page}.{idx}`；通过 `query_index.py` 按节/按页带编号与内联 Markdown 表格读取；由 `verify_notes.py` 核验段落-页码一致性（`paragraph_page_mismatch`）、原语种引文命中（`verified_exact`/`verified_fuzzy`/`suspect_quote`）、带时间预算的跨页找回及表面数值与 SI 单位/百分比等价落地。
4. **用得上（可检索与跨篇复用）**：原子输出 YAML 索引的 `structured_notes.md`、标准对比卡片 `paper_card.json`、去重知识点表 `knowledge_items.json`、扁平化证据台账 `evidence_ledger.json` 以及支持多篇多行的 `comparison_row.csv`。

---

## 2. 流水线架构

```text
/input (case.json, task.md, PDF/MD/TXT/TeX/HTML/JSON/CSV/DOCX/PPTX/XLSX)
   │
   ├──[0] scripts/bootstrap_case.py (一键串联 [1]+[2]+术语预提取，异常兜底恒写 result.json，重跑保护)
   │
   ├──[1] scripts/ingest_paper.py (+ config/parser_config.json)
   │      ├── 静默 pymupdf 导入 / 覆盖投影 1-4 栏重排 / 安全页眉页脚去噪 / booktabs 表格抽取 / OCR 兜底 / 单文件异常隔离
   │      └── /app/work/doc_index.json + /app/work/doc_outline.md
   │
   ├──[2] scripts/plan_contract.py
   │      ├── 递归契约解析 (含 $ref/JSON Schema) / 参考性领域标签核查 (label_audit) / 多篇 paper_cards 骨架 / 早落盘检查点
   │      └── /app/work/extraction_plan.json + /app/output/result.json (status="partial", 重跑保护)
   │
   ├──[3] scripts/query_index.py + scripts/update_result.py  <── Agent 分章精准阅读(含内联表格) & 原子增量写入
   │      └── 更新 /app/output/result.json (按 source_file+section_id 合并，自动保持原生章节顺序)
   │
   ├──[4] scripts/verify_notes.py (--annotate-result)
   │      ├── 共享契约核验 / 段落-页码一致 / 增强归一化与预算内跨页检索 / 单位与比例数值落地 / 条件感知中英冲突 / 分层门禁
   │      └── 先原子写 /app/output/verification_report.json，再干净回写 result.json
   │
   └──[5] scripts/render_notes.py (原子暂存+回滚写入 5 个下游文件)
          └── structured_notes.md + paper_card.json + knowledge_items.json
              + evidence_ledger.json + comparison_row.csv (多篇多行)
```

---

## 3. 文件清单（共 27 个 UTF-8 LF 纯文本文件）

| 路径 | 类型 | 用途 |
|-|-|-|
| `SKILL.md` | Skill 本体 | YAML frontmatter 与 Agent 四阶段执行协议（含反压力护栏与降级链） |
| `README.md` | 使用说明 | 完整安装、依赖、调用方式、限制与维护说明 |
| `REVIEWER_GUIDE.md` | 审阅指南 | 5 分钟离线复现与核心核验指标速查手册 |
| `GITHUB_URL.txt` | 赛事元数据 | 公开 GitHub 仓库链接与入口文件 `SKILL.md`（遵循赛事规则） |
| `config/parser_config.json` | 可复用解析配置 | 可自定义的阈值、调参指南、Nature/IEEE/CNKI 预设与无冲突中英同义词表 |
| `scripts/bootstrap_case.py` | 一键引导脚本 | 单次请求串联入库 + 契约早落盘 + 术语/局限预提取，防 stdout 污染与异常兜底 |
| `scripts/ingest_paper.py` | 入库解析脚本 | 多格式入库（静默 PyMuPDF、覆盖投影多栏重排、安全页眉去噪、booktabs 表格、OOXML `.docx`/`.pptx`/`.xlsx`、单文件异常隔离） |
| `scripts/refine_structure.py` | 章节树微调脚本 | 确定性 `split`/`merge`/`rename`/`scope` 修正章节切分并记录 `structure_corrections` |
| `scripts/plan_contract.py` | 契约规划脚本 | 递归解析 `output_contract`（唯一契约真源）、参考性 `label_audit` 与重跑保护检查点 |
| `scripts/query_index.py` | 确定性查询脚本 | 按章/按页带段落编号与内联 Markdown 表格读取、乱码标记、正则检索与术语预提取 |
| `scripts/update_result.py` | 原子增量更新脚本 | 原子写入 `result.json`，按 `(source_file, section_id)` 合并，支持 `--list-mode` 与日志压缩 |
| `scripts/verify_notes.py` | 程序化核验脚本 | 段落-页码一致性、增强归一化、`suspect_quote`、预算内跨页找回、SI/比例数值落地、条件感知中英冲突、防误合并去重与分层门禁 |
| `scripts/render_notes.py` | 多视图渲染脚本 | 原子输出 5 个文件：带目录与 SHA-256 溯源表的 Markdown 笔记、论文卡片、知识点、证据台账与多篇对比 CSV |
| `scripts/self_test.py` | 离线自测脚本 | 28 场景端到端回归测试（含真实 PyMuPDF 多栏 PDF、嵌套契约与对抗防假通过校验、`--only`/`--list` 筛选与 `--deterministic` 双跑） |
| `references/field_dictionary.md` | 字段字典 | 输出 Schema、空值语义及机器核验/人工确认边界 |
| `references/task_types.md` | 任务类型适配 | 五类阅读任务（卡片/QA/局部抽取/核验/对比）与认知纪律规范 |
| `references/anchor_spec.md` | 锚点规范 | 统一锚点格式、文本归一化与核验状态说明 |
| `references/exception_playbook.md` | 异常处置手册 | 扫描件、加密、双栏、乱码、超长文、双语与冲突的 7 类处置预案 |
| `references/methodology_and_boundaries.md` | 方法与边界 | 设计原理、适用范围与公平对照评测方法 |
| `references/failure_modes_and_lessons.md` | 经验沉淀 | 基础 Agent 在真实论文上的典型失败模式与实证改进机制 |
| `LICENSE.txt` | 开源许可 | MIT 许可协议（`.txt` 扩展名确保完全通过 Harbor 资源格式预检） |
| `templates/paper_card.schema.json` | JSON Schema | 论文卡片标准 Schema |
| `templates/result_contract.template.json` | JSON 模板 | `result.json` 标准信封模板 |
| `templates/structured_note.template.md` | Markdown 模板 | 供人工或 Agent 复用的单篇结构化笔记模板 |
| `templates/multi_paper_comparison.template.md` | Markdown 模板 | 多篇同领域论文并排比较矩阵模板 |
| `examples/minimal_example.md` | 可执行最小示例 | 合成示例输入/命令/完整输出（Scenario 24 直接解析并用 `--strict` 验证通过） |
| `examples/benchmark_and_self_eval_guide.md` | 自评与基准指南 | 可分享的轻量化文献笔记评测题集构造与 A/B 复核指南 |

---

## 4. 依赖与运行条件

- **必需**：Python 3.9+ 标准库（`json`、`re`、`os`、`sys`、`pathlib`、`argparse`、`unicodedata`、`difflib`、`html.parser`、`csv`、`io`、`shutil`、`subprocess`、`tempfile`、`hashlib`、`collections`、`contextlib`、`time`、`xml.etree.ElementTree`、`zipfile`、`importlib.util`）。纯标准库原生处理 MD/TXT/TeX/HTML/JSON/CSV/TSV 以及 OOXML（`.docx`/`.pptx`/`.xlsx`）。
- **可选容器/宿主机增强工具**（用于二进制 PDF 解析、扫描件 OCR 与可编辑文档预览；脚本自动检测并优雅降级，缺失时诚实上报，不崩溃）：
  - `pymupdf`（PyMuPDF，可选运行期组件，上游许可为 AGPL-3.0；脚本优先静默 `import pymupdf` 并在异常时回退 `fitz` 与下游后端）：首选 PDF 解析器，支持加密检测、覆盖投影多栏重排、booktabs 表格抽取与 `get_pixmap()` 扫描页渲染。
  - `pdfplumber`：次选 PDF 解析器，支持版面块重排与表格抽取。
  - `pdftotext`（poppler-utils） / `pypdf`：回退 PDF 解析器（`pdftotext -bbox-layout` 保留几何坐标）。
  - `pdftoppm` + `tesseract`：扫描件 PDF 渲染与 OCR 兜底（缺失 `pdftoppm` 时自动改用 PyMuPDF 渲染 PNG）。
  - `libreoffice`：当任务要求输出 `.docx`/`.pptx`/`.xlsx` 时用于渲染 PDF/PNG 真实预览。

---

## 5. 完整调用步骤与自查方法

### 一键启动 + 核验与渲染
```bash
# 1 & 2. 一键入库、契约对齐、预提取与安全检查点落盘
python3 /skills/weekly-skill/scripts/bootstrap_case.py --input-dir /input --work-dir /app/work --output-dir /app/output

# 3. 精准读取（自动内联页面表格）与原子增量更新
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --list-sections
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --section sec_1
python3 /skills/weekly-skill/scripts/update_result.py --result /app/output/result.json --index /app/work/doc_index.json --upsert-section /app/work/sec_1.json

# 4. 程序化核验与多视图渲染
python3 /skills/weekly-skill/scripts/verify_notes.py \
  --index /app/work/doc_index.json \
  --result /app/output/result.json \
  --case /input/case.json \
  --report /app/output/verification_report.json \
  --annotate-result

python3 /skills/weekly-skill/scripts/render_notes.py \
  --result /app/output/result.json \
  --report /app/output/verification_report.json \
  --output-dir /app/output
```

### 一键离线自查（建议每次修改后执行）
```bash
python3 -B scripts/self_test.py
# 查看全部 25 个场景或按名称筛选运行：
python3 -B scripts/self_test.py --list
python3 -B scripts/self_test.py --only 18_real_pdf_pipeline 24_documented_example
```

---

## 6. 适用场景、已知限制与维护信息

- **适用场景**：中英文科研论文 PDF/预印本、技术报告、Word/PPT/Excel 科研附件、Markdown/LaTeX/HTML 文稿，以及要求高可复核性的问答/抽取/翻译/多篇结构化对比任务。
- **已知限制**：
  1. 二进制 PDF 解析依赖运行环境预装至少一种 PDF 工具（`pymupdf`/`pdfplumber`/`pdftotext`/`pypdf`）；全部缺失时上报 `pdf_backend_unavailable`，绝不凭空猜写。
  2. 仅以矢量图/无数据表曲线形式呈现的数值，或严重损坏的数学公式字体（标记为 `[GARBLED - DO NOT QUOTE]`），需要人工对照渲染 PNG 复核（脚本会自动标入 `human_review_checklist`）。
  3. 程序化数值落地核验检查的是表面数值（含 `%`↔小数及 SI 单位换算）是否在所引页码出现，复杂跨表推导的语义正确性仍建议由领域专家确认。
- **版本与维护**：
  - `v1.4.1`：闭合第二轮红队复审发现的全部高危假通过缺口：嵌套 JSON Schema 数组/对象路径递归校验（拦截 `answers:[{}]` 且不误判可选字段）；严格锚点守卫（拒绝假 `source_file`、不存在 `paragraph_id`、同页错段及数字/极性篡改的模糊通过，且仅已核验锚点参与数值落地）；多篇 `paper_cards[]` 完整渲染至 Markdown 与 `evidence_ledger.json` 并带来源标签；PDF 按页乱码替代后端救援与 `raw_cells` 完整表格保存；`bootstrap_case.py` 启动即落盘最小诚实检查点 + 全局单调 deadline + 失败非零退出；修复 `query_index.py` `QUANT_RE` 百分比漏匹配并新增 `--after`/`next_cursor` 游标续读；`refine_structure.py` 拦截跨节 `split --position after` 并同步更新 `doc_outline.md`；自测扩展至 **28 场景**。
  - `v1.4.0`：深度可靠性加固（基于全链路实证审计）：静默 `import pymupdf` 修复 PyMuPDF >=1.24 stdout 污染；覆盖投影 1/2/3/4 栏与非均衡页重排；安全页眉页脚去噪（防误删编号章节与正文）；收紧编号标题识别与 ALL-CAPS 标题支持；单文件异常隔离与 BOM 兼容（`utf-8-sig`）；`plan_contract.py` 重跑保护与共享递归 JSON Schema 契约解析；`label_audit` 参考性化；多篇论文 `(source_file, section_id)` 全链路支持与多行 CSV；`query_index.py` 内联 Markdown 表格；`verify_notes.py` 新增 `paragraph_page_mismatch`、增强 LaTeX/CJK/软连字符归一化、`suspect_quote`、20s 预算内词元预筛跨页找回、单遍最长匹配 SI/比例数值核验、条件感知中英冲突分离、防缩写误合并、分层 `readiness_gate_blocking` 与先写报告后标注顺序；新增 `REVIEWER_GUIDE.md`、可执行 `examples/minimal_example.md` 及 25 场景真实 PDF 回归套件。
  - `v1.3.0`：新增 `bootstrap_case.py`、`update_result.py`、纯标准库 `.docx`/`.pptx`/`.xlsx` 解析、`pdftotext -bbox-layout` XML 双栏重排、语义重叠自检、未展开缩写告警、`readiness_gate`、`--deterministic` 与 17 场景自测。
  - `v1.2.0`：新增 `environment/resources.yaml` 发现、附录字母标题、`heading_source`、`refine_structure.py`、`references/task_types.md`、`LICENSE.txt` 与 13 场景自测。
  - `v1.1.0`：新增 `config/parser_config.json`、`query_index.py`、页眉去重、分区重排、表格抽取、`label_audit`、顺序单调性、中英冲突、`--annotate-result`、`comparison_row.csv` 与 10 场景自测。
  - `v1.0.0`：初始四阶段流水线与 6 场景离线自测。
