# Field Dictionary & Verification Governance

This specification defines every field in `/app/output/result.json` and downstream files, along with whether each field is **machine-verifiable** or requires **human confirmation**.

---

## 1. Top-Level `/app/output/result.json`

| Field | Type | Required | Description | Review Mode |
|-|-|-|-|-|
| `case_id` | `string` | Yes | Exact case identifier copied from `/input/case.json` (`case_id` or `id`). | `machine_verified` |
| `status` | `string` | Yes | One of: `"completed"`, `"partial"`, `"unverifiable"`, `"refused"`. | `machine_verified` |
| `status_reason` | `string` | Yes | Concise factual explanation of status (especially if non-`completed`). | `human_confirm_required` (if non-completed) |
| `material_hazards` | `array[object]` | Yes | Hazards detected by `ingest_paper.py` (e.g. `scanned_pdf`, `two_column_layout`, `garbled_math_or_symbols`). | `machine_verified` |
| `sources` | `array[object]` | Yes | Inventory of actual input files inspected (`path`, `file_type`, `pages`, `extraction_method`, `sha256_prefix`). | `machine_verified` |
| `section_summaries` | `array[object]` | Yes | Summaries aligned strictly to the paper's true section order and headings. | Hybrid |
| `paper_card` | `object` | Yes | Standardized cross-paper comparison card including preconditions & limitations. | Hybrid |
| `knowledge_items` | `array[object]` | Yes | Deduplicated, searchable atomic knowledge entries. | Per-item `review_mode` |
| `task_answers` | `object \| array \| null` | Conditional | Direct structured answers to specific questions/translations in `/input/task.md` (if not already covered by `output_contract` top-level keys). | Hybrid |
| `uncertainty` | `object` | Yes | Structured ledger of `not_reported`, `unverifiable`, `conflicts`, `assumptions_made`. | `human_confirm_required` |
| `change_records` | `array[object]` | Yes | Chronological log of checkpoints, repairs, and conflict resolutions during the run. | `machine_verified` |
| `<original_output_contract_keys>` | `any` | Yes | **Every** key named in `/input/case.json`'s `output_contract` MUST appear at top level with exact spelling. | Per contract |

---

## 2. `section_summaries[]`

Each entry mirrors a real section in `/app/work/doc_index.json`:

| Field | Type | Required | Description |
|-|-|-|-|
| `section_id` | `string` | Yes | Matches `section_id` in `doc_index.json` (e.g. `"sec_3_2"`). |
| `section_title` | `string` | Yes | Exact heading text from the paper (do NOT rename to generic templates). |
| `level` | `integer` | Yes | Heading depth (`1` = top-level section, `2` = subsection, etc.). |
| `page_range` | `array[int, int]` | Yes | `[start_page, end_page]` inclusive. |
| `connects_from` | `string \| null` | Yes | Logical bridge from the preceding section (or `null` for first section). |
| `leads_to` | `string \| null` | Yes | Logical bridge to the next section (or `null` for final section). |
| `purpose` | `string` | Yes | What problem/goal this section addresses. |
| `methods_or_arguments` | `string` | Yes | Procedures, derivations, datasets, or arguments presented in this section. |
| `key_results` | `string` | Yes | Observed outcomes, numbers, or theorems in this section (or `"not_reported"`). |
| `conclusions` | `string` | Yes | Section takeaway (preserving qualifiers/conditions). |
| `limitations_noted` | `string` | Yes | Caveats/limits stated in this section, or `"not_reported"`. |
| `anchors` | `array[Anchor]` | Yes | At least 1 verified anchor pointing into `[start_page, end_page]`. |

---

## 3. `paper_card`

| Field | Type | Required | Description |
|-|-|-|-|
| `title` | `string` | Yes | Exact paper title from source (`"not_reported"` if absent). |
| `authors` | `array[string] \| string` | Yes | Authors as stated, or `"not_reported"`. |
| `venue_or_year` | `string` | Yes | Publication venue/year/arXiv ID if present, else `"not_reported"`. |
| `domain_tags` | `array[string]` | Yes | Derived from actual paper content (never blindly copied from wrong input labels). |
| `research_question` | `string` | Yes | Core problem or hypothesis investigated. |
| `data_and_materials` | `string` | Yes | Datasets, corpora, specimens, or simulation setups with sizes/versions. |
| `methodology` | `string` | Yes | Models, equations, experimental protocols, or baselines. |
| `experimental_or_method_conditions` | `string` | Yes | Key hyperparameters, hardware, temperature/pressure, sample splits, or boundary settings. |
| `validity_preconditions` | `array[string]` | Yes | **Explicit premises/assumptions required for the paper's conclusions to hold.** |
| `key_findings` | `array[object]` | Yes | List of `{claim, metrics_or_values, anchors}` covering quantitative and qualitative findings. |
| `conclusions` | `string` | Yes | Main conclusions bounded by the stated preconditions. |
| `limitations` | `array[string]` | Yes | Author-acknowledged limitations + structural gaps observed during verification. |
| `anchors` | `array[Anchor]` | Yes | Core anchors supporting the card fields. |

---

## 4. `knowledge_items[]`

| Field | Type | Required | Description |
|-|-|-|-|
| `item_id` | `string` | Yes | Stable ID, e.g. `"KI-001"`. |
| `category` | `string` | Yes | `"concept"` \| `"variable"` \| `"method"` \| `"finding"` \| `"assumption"` \| `"limitation"`. |
| `canonical_name` | `string` | Yes | Normalized primary name (e.g. `"Retrieval-Augmented Generation"`). |
| `aliases` | `array[string]` | Yes | Abbreviations, symbols, and bilingual equivalents (e.g. `["RAG", "检索增强生成"]`). |
| `definition_or_statement` | `string` | Yes | Concise, self-contained statement or variable definition (with units if variable). |
| `validity_scope` | `string` | Yes | Conditions/domain where this item holds (or `"not_reported"`). |
| `anchors` | `array[Anchor]` | Yes | >= 1 source anchor. |
| `review_mode` | `string` | Yes | `"machine_verified"` or `"human_confirm_required"`. |
| `review_reason` | `string` | Conditional | Required if `review_mode == "human_confirm_required"` (e.g. `"OCR table"`, `"interpretive synthesis"`). |

---

## 5. `uncertainty` Object & Null Semantics

Never write `"not_reported"` facts as positive assertions, and never leave missing values unexplained.

| Key | Type | Meaning |
|-|-|-|
| `not_reported` | `array[object]` | `{field_or_question, checked_scope, note}` — searched paper and confirmed absent. |
| `unverifiable` | `array[object]` | `{field_or_question, reason, anchor_or_page, human_takeover_hint}` — e.g. blurred figure, garbled formula, scanned page without OCR. |
| `conflicts` | `array[object]` | `{topic, source_a, source_b, conflict_detail, resolution_status}` — internal contradictions or metadata-vs-paper mismatch. |
| `assumptions_made` | `array[string]` | Explicit methodological notes (never fabricated data). |

---

## 6. Machine-Verifiable vs. Human-Confirmation Matrix

| Verification Class | Examples | Automated Check (`verify_notes.py`) | Human Confirmation Trigger |
|-|-|-|-|
| **Machine-Verified** | `case_id`, `output_contract` key presence, `page` bounds, `section_id` match, verbatim/normalized `quote` match, surface presence of cited numbers, acronym duplicate detection | Exact schema + substring/fuzzy match + regex numeric check | None needed if all checks pass without hazard flags |
| **Human-Confirm Required** | Complex mathematical equivalence across garbled PDF glyphs, values read from plots without data tables, scanned pages without OCR, causal interpretation of `conflicts`, final `refused`/`partial` sign-off | Flagged automatically in `verification_report.json` under `human_review_checklist` | Reviewer inspects cited page/PNG preview and confirms |
