# Literature Structured Notes（文献总结与结构化笔记 Skill）

- **Skill 名称**：`literature-structured-notes`
- **版本**：`1.2.0`
- **开源许可**：MIT（见 `LICENSE.txt`）
- **适用环境**：Harbor / DeepSeek Harness、本地 Agent CLI、以及任意支持 `SKILL.md` 的科研阅读工作流（运行期完全离线，不联网、不装包、脚本不调用 LLM）
- **核心依赖**：Python 3.9+ 标准库（零强制第三方 Python 依赖），自动探测并复用容器内 PDF/OCR/Office 渲染工具

---

## 1. 设计目标：解决科研文献阅读的四大核心痛点

基础 Agent 在处理真实学术论文时普遍存在四类失效问题，本 Skill 通过确定性脚本 + 结构化协议系统性解决：

1. **对得上（章节对齐）**：不套用通用通读模板；通过 `ingest_paper.py` 提取论文真实章节树，`plan_contract.py` 生成章节队列，`verify_notes.py` 校验章节覆盖度（`section_alignment_score`）与顺序单调性（`section_order_monotonic`），并保留章节间承接关系。
2. **留得住（前提与局限）**：强制区分常规结论与**让结论成立的前提条件（`validity_preconditions`）**、实验条件（`experimental_or_method_conditions`）和局限性（`limitations`）。
3. **找得回（细粒度回链）**：为每页、每段分配规范编号 `P{page}.{idx}`；通过 `query_index.py` 按节/按页带编号读取，避免记忆编造；再由 `verify_notes.py` 对每条引文与数值执行程序化核验，并对错页自动给出 `suggested_page`。
4. **用得上（可检索与复用）**：输出 YAML 索引的 `structured_notes.md`、标准对比卡片 `paper_card.json`、去重知识点表 `knowledge_items.json`、扁平化证据台账 `evidence_ledger.json` 以及可直接并排对比的 `comparison_row.csv`。

---

## 2. 流水线架构

```text
/input (case.json, task.md, PDF/MD/TXT/TeX/HTML/JSON)
   │
   ├──[1] scripts/ingest_paper.py (+ config/parser_config.json)
   │      ├── 双栏分区重排 / 页眉页脚去噪 / 表格结构化提取 / 扫描页 OCR / 乱码检测
   │      └── /app/work/doc_index.json + /app/work/doc_outline.md
   │
   ├──[2] scripts/plan_contract.py
   │      ├── 深度解析 output_contract / 元数据领域标签交叉核查 (label_audit) / 早落盘检查点
   │      └── /app/work/extraction_plan.json + /app/output/result.json (status="partial")
   │
   ├──[3] scripts/query_index.py  <── Agent 分章精准阅读 & 确定性术语/数值/局限预提取
   │      └── 更新 /app/output/result.json (output_contract + 章节笔记 + 论文卡片 + 知识点)
   │
   ├──[4] scripts/verify_notes.py (--annotate-result)
   │      ├── 契约完整度 / 章节顺序单调性 / 引文回链 & 错页提示 / 数值落地 / 中英冲突 / 缩写去重
   │      └── /app/output/verification_report.json
   │
   └──[5] scripts/render_notes.py
          └── structured_notes.md + paper_card.json + knowledge_items.json
              + evidence_ledger.json + comparison_row.csv
```

---

## 3. 文件清单

| 路径 | 类型 | 用途 |
|-|-|-|
| `SKILL.md` | Skill 本体 | YAML frontmatter 与 Agent 四阶段执行协议 |
| `README.md` | 使用说明 | 完整安装、依赖、调用方式、限制与维护说明 |
| `config/parser_config.json` | 可复用解析配置 | 可自定义的扫描页阈值、双栏参数、OCR 语言、模糊匹配阈值与中英同义词词表 |
| `scripts/ingest_paper.py` | 入库解析脚本 | 多格式入库（含 `environment/resources.yaml` 发现）、双栏分区重排、页眉页脚去噪、附录字母标题识别、表格提取、OCR 兜底与风险检测 |
| `scripts/refine_structure.py` | 章节树微调脚本 | 确定性 `split`/`merge`/`rename`/`scope` 修正章节切分并记录 `structure_corrections` 变更日志 |
| `scripts/plan_contract.py` | 契约规划脚本 | 解析 `output_contract`、核查错误领域标签并写入早落盘检查点 |
| `scripts/query_index.py` | 确定性查询脚本 | 按章/按页带段落编号读取、正则检索、图表提取、引文定位与术语/数值预提取 |
| `scripts/verify_notes.py` | 程序化核验脚本 | 契约、章节顺序（兼容 `in_scope`）、引文锚点、数值落地、缩写去重、认知边界与中英数值冲突审计 |
| `scripts/render_notes.py` | 多视图渲染脚本 | 输出 Markdown 笔记、论文卡片 JSON、知识点 JSON、证据台账与对比 CSV |
| `scripts/self_test.py` | 离线自测脚本 | 13 场景端到端回归测试（全程在临时目录运行，零污染） |
| `references/field_dictionary.md` | 字段字典 | 输出 Schema、空值语义及机器核验/人工确认边界 |
| `references/task_types.md` | 任务类型适配 | 五类阅读任务（卡片/QA/局部抽取/核验/对比）与认知纪律规范 |
| `references/anchor_spec.md` | 锚点规范 | 统一锚点格式、文本归一化与核验阈值 |
| `references/exception_playbook.md` | 异常处置手册 | 扫描件、加密、双栏、乱码、超长文、双语与冲突的 7 类处置预案 |
| `references/methodology_and_boundaries.md` | 方法与边界 | 设计原理、适用范围与公平对照评测方法 |
| `references/failure_modes_and_lessons.md` | 经验沉淀 | 基础 Agent 在真实论文上的典型失败模式与实证改进机制 |
| `LICENSE.txt` | 开源许可 | MIT 许可协议（`.txt` 扩展名确保完全通过 Harbor 资源格式预检） |
| `templates/paper_card.schema.json` | JSON Schema | 论文卡片标准 Schema |
| `templates/result_contract.template.json` | JSON 模板 | `result.json` 标准信封模板 |
| `templates/structured_note.template.md` | Markdown 模板 | 供人工或 Agent 复用的单篇结构化笔记模板 |
| `templates/multi_paper_comparison.template.md` | Markdown 模板 | 多篇同领域论文并排比较矩阵模板 |
| `examples/minimal_example.md` | 最小调用示例 | 明确标注为合成示例的完整输入/命令/输出演示 |
| `examples/benchmark_and_self_eval_guide.md` | 自评与基准指南 | 可分享的轻量化文献笔记评测题集构造与 A/B 复核指南 |

---

## 4. 依赖与运行条件

- **必需**：Python 3.9+（仅用标准库：`json`、`re`、`os`、`sys`、`pathlib`、`argparse`、`unicodedata`、`difflib`、`html.parser`、`csv`、`shutil`、`subprocess`、`tempfile`、`hashlib`、`collections`）。
- **可选容器/宿主机增强工具**（脚本自动检测，缺失时降级或诚实上报，不崩溃）：
  - `fitz`（PyMuPDF）：首选 PDF 解析器，支持加密检测、分区双栏重排与 `find_tables()` 表格抽取。
  - `pdfplumber`：次选 PDF 解析器，支持双栏裁切与表格抽取。
  - `pdftotext`（poppler-utils） / `pypdf`：纯文本 PDF 回退解析器。
  - `pdftoppm` + `tesseract`：扫描件 PDF 渲染与 OCR 兜底。
  - `libreoffice`：当任务要求输出 `.docx`/`.pptx`/`.xlsx` 时用于渲染 PDF/PNG 真实预览。

---

## 5. 完整调用步骤与自查方法

### 标准四步调用
```bash
# 1. 入库解析
python3 /skills/weekly-skill/scripts/ingest_paper.py --input-dir /input --work-dir /app/work

# 2. 契约对齐与检查点落盘
python3 /skills/weekly-skill/scripts/plan_contract.py --input-dir /input --work-dir /app/work --output-dir /app/output

# 3. 精准读取与术语预提取（供 Agent 综合写入 /app/output/result.json）
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --list-sections
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --extract-terms
python3 /skills/weekly-skill/scripts/query_index.py --index /app/work/doc_index.json --section sec_1

# 4. 程序化核验与渲染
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
```

---

## 6. 适用场景、已知限制与维护信息

- **适用场景**：中英文科研论文 PDF/预印本、技术报告、Markdown/LaTeX/HTML 文稿、以及要求高可复核性的问答/抽取/翻译/结构化对比任务。
- **已知限制**：
  1. 若运行环境缺少所有 PDF 后端（`fitz`/`pdfplumber`/`pdftotext`/`pypdf`），二进制 PDF 将上报 `pdf_backend_unavailable`，绝不凭空猜写。
  2. 仅以矢量图/无数据表曲线形式呈现的数值，或严重损坏的数学公式字体，需要人工对照渲染 PNG 复核（脚本会自动标入 `human_review_checklist`）。
  3. 程序化数值落地核验检查的是表面数值是否在所引页码出现，复杂跨表推导的语义正确性仍建议由领域专家确认。
- **版本与维护**：
  - `v1.2.0`：新增 `environment/resources.yaml` 自动发现与相对路径解析、附录字母标题（`Appendix A` / `A.1` / `S1.`）识别、`heading_source`（`native` vs `derived_unheaded`）标记、确定性章节微调脚本 `scripts/refine_structure.py`（`split`/`merge`/`rename`/`scope`）、`references/task_types.md` 认知纪律与五类题型适配、`LICENSE.txt`（MIT），以及 13 场景离线回归测试。
  - `v1.1.0`：新增 `config/parser_config.json`、`scripts/query_index.py`、页眉页脚去重、跨栏大图分区重排、PDF 表格抽取、`label_audit` 错误领域标签核查、章节顺序单调性核验、中英双语数值冲突检测、`--annotate-result` 安全标注、`comparison_row.csv`、以及 10 场景自测套件与可复用模板。
  - `v1.0.0`：初始四阶段纯标准库流水线与 6 场景离线自测。
