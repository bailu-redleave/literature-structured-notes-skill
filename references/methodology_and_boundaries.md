# Methodology, Design Rationale & Evaluation Boundaries

## 1. Addressing the Four Core Literature-Reading Failures

| Dimension | Common Base-Agent Failure | This Skill's Mechanism | Verifiable Improvement |
|-|-|-|-|
| **对得上 (Structural Alignment)** | Collapses a multi-stage or theoretical paper into a generic 4-bullet summary, losing section order and logical transitions. | `ingest_paper.py` extracts the paper's true section tree; `plan_contract.py` creates a section-by-section queue; `verify_notes.py` computes `section_alignment_score` against `doc_index.json`. | `section_summaries` matches actual paper headings/order and captures `connects_from` -> `leads_to` bridges. |
| **留得住 (Preconditions & Limits)** | Copies headline accuracy numbers while omitting sample size, temperature/hyperparameters, assumptions, and threats to validity. | `paper_card` mandates separate `experimental_or_method_conditions`, `validity_preconditions`, and `limitations` fields; `verify_notes.py` audits presence of preconditions and flags empty/placeholder entries. | Downstream readers see *when* and *why* a finding holds, not just the headline claim. |
| **找得回 (Granular Back-Linking)** | Cites `"Section 3"` or invents page numbers/quotes that do not exist on the claimed page. | `doc_index.json` assigns canonical paragraph IDs (`P{page}.{idx}`) and object refs; `verify_notes.py` verifies every `quote` and numeric token against normalized page text and provides `suggested_page` rescue. | Every surviving anchor has machine-auditable `anchor_hit_rate` and `numeric_grounding_rate`. |
| **用得上 (Reusability & Dedup)** | Outputs monolithic prose with duplicated acronyms (`RAG` vs `Retrieval-Augmented Generation`) and mixes verified facts with guesses. | `render_notes.py` outputs YAML-frontmattered `structured_notes.md`, `paper_card.json`, `knowledge_items.json`, and `evidence_ledger.json`; `verify_notes.py` flags alias duplicates and marks `machine_verified` vs `human_confirm_required`. | Ready for multi-paper comparison tables, RAG/KB ingestion, and follow-up writing. |

---

## 2. Explicit Scope Boundaries

This Skill **DOES**:
- Parse actual files in `/input`, preserve `case_id` and all `output_contract` fields, and save early honest checkpoints.
- Verify quotes, page numbers, section boundaries, surface numbers, and acronym duplicates programmatically.
- Render human-readable Markdown and machine-readable JSON ledgers.

This Skill **DOES NOT**:
- Fabricate missing experimental parameters, citations, or domain facts from memory or misleading metadata labels.
- Bypass PDF encryption/DRM or invent text on unreadable scanned pages when OCR tools are absent.
- Replace domain peer review for semantic validity of equations rendered as broken vector graphics or plots lacking data tables (those are explicitly routed to `human_confirm_required`).
- Claim or invent benchmark scores outside genuine runtime outputs.

---

## 3. Fair Comparison Protocol (Base Agent vs. Skill Agent)

When evaluating improvements over a base Agent:
1. Both conditions receive identical `/input` files, `case.json`, `task.md`, PDF parser environment, and model request/token budget.
2. Metrics measured objectively from `/app/output/result.json` + `verification_report.json`:
   - `contract_completeness_rate`: fraction of required `output_contract` fields populated without placeholders.
   - `section_alignment_score`: fraction of actual major paper sections covered in order.
   - `anchor_hit_rate`: fraction of cited anchors verified on their claimed page/section against the raw PDF/text.
   - `numeric_grounding_rate`: fraction of cited numeric values grounded on their anchor pages.
   - Precondition & uncertainty explicitness: presence of non-empty `validity_preconditions`, `limitations`, and honest `not_reported`/`unverifiable`/`conflicts` entries.
