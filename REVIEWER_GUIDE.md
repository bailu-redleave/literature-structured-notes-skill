# Reviewer Quick-Start Guide (5-Minute Audit)

This 1-page guide lets any reviewer, evaluator, or maintainer verify `literature-structured-notes` (v1.4.1) completely offline in under 5 minutes without modifying any file inside the Skill directory.

---

## 1. Run the 28-Scenario Offline Regression Suite (< 20s)

All tests execute inside `tempfile.TemporaryDirectory()` with `python -B` (zero `__pycache__` or workspace side effects):

```bash
python3 -B scripts/self_test.py
```

- **Expected output**: `All 28/28 self-tests passed.` (exit code `0`).
- **Real PDF coverage**: When `pymupdf` is installed in the environment, Scenarios 18–21 dynamically synthesize real multi-page, 2-column, 3-column, and unbalanced PDFs on the fly and run the full pipeline (`bootstrap_case.py` -> `verify_notes.py` -> `render_notes.py`).
- **Selective execution**:
  ```bash
  python3 -B scripts/self_test.py --list
  python3 -B scripts/self_test.py --only 18_real_pdf_pipeline 24_documented_example
  ```

---

## 2. Minimal End-to-End Pipeline Walkthrough

Given any input directory containing a paper (`*.pdf` / `*.md` / `*.docx` / ...) plus optional `case.json` and `task.md`:

```bash
# Stage 1 & 2: Ingest + align output_contract + pre-extract acronyms/caveats + safe early checkpoint
python3 -B scripts/bootstrap_case.py --input-dir /input --work-dir /app/work --output-dir /app/output

# Stage 3: Inspect outline & slice sections with inline Markdown tables (never dump raw doc_index.json)
python3 -B scripts/query_index.py --index /app/work/doc_index.json --list-sections
python3 -B scripts/query_index.py --index /app/work/doc_index.json --section sec_1

# Stage 3b: Atomically merge agent synthesis while preserving native section order
python3 -B scripts/update_result.py --result /app/output/result.json --index /app/work/doc_index.json --upsert-section /app/work/sec_1.json

# Stage 4: Programmatic verification (report written first; --annotate-result stamps anchor_spec fields only)
python3 -B scripts/verify_notes.py \
  --index /app/work/doc_index.json \
  --result /app/output/result.json \
  --case /input/case.json \
  --report /app/output/verification_report.json \
  --annotate-result \
  --strict

# Stage 4b: Render 5 downstream deliverables atomically
python3 -B scripts/render_notes.py \
  --result /app/output/result.json \
  --report /app/output/verification_report.json \
  --output-dir /app/output
```

---

## 3. Key Audit Fields to Inspect in `verification_report.json`

| Field (`summary.*`) | Meaning | Passing Standard |
|-|-|-|
| `overall_pass` | Single source of truth: `(error_count == 0) and all(readiness_gate_blocking.values())` | `true` |
| `readiness_gate_blocking` | 6 hard gates: `contract_ok`, `anchors_ok`, `numbers_ok`, `alignment_ok`, `order_ok`, `no_placeholders_ok` | All `true` |
| `readiness_gate_advisory` | 2 advisory gates: `dedup_ok`, `epistemic_ok` (surface warnings without blocking valid runs) | Review if `false` |
| `anchor_hit_rate` / `anchor_suspect` | Fraction of verbatim/fuzzy (`>=0.85`) verified anchors; `suspect_quote` flags `[0.70, 0.85)` drift | `>= 0.90` |
| `section_alignment_score` & `section_order_monotonic` | Coverage and order fidelity against real `doc_index.json` sections (per `source_file`) | `>= 0.75` & `true` |
| `numeric_grounding_rate` | Ratio of claim numbers grounded on cited anchor pages (supports `%`↔ratio & SI unit conversion) | `>= 0.95` |
| `conflict_count` vs `condition_variant_count` | True same-condition numeric contradictions vs legitimate multi-condition variations (`at 60 C` vs `at 80 C`) | `conflict_count == 0` |
| `field_completeness` | Core subfield completion ratios across `section_summaries`, `paper_card`, `knowledge_items` | Inspect warnings |

---

## 4. Packaging & Offline Compliance Guarantees

- **Zero network / zero LLM calls / zero `pip install`** inside all scripts.
- **Byte-exact determinism**: Pass `--deterministic` to `bootstrap_case.py`, `verify_notes.py`, and `render_notes.py` (verified in Scenario 17).
- **Rerun safety**: Re-running `bootstrap_case.py` or `plan_contract.py` preserves non-skeleton `result.json` work unless `--overwrite` is explicitly passed (verified in Scenario 25).
- **Executable documentation**: `examples/minimal_example.md` is extracted and verified with `--strict` in Scenario 24.
