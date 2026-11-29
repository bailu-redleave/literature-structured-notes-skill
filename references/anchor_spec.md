# Anchor Specification & Verification Rules (v1.4)

Every key conclusion, numeric finding, paper card claim, and knowledge item MUST trace back to an exact location in the source material ("找得回"), not a vague citation like `"Section 3"` or `"throughout the paper"`.

---

## 1. JSON Anchor Schema

```json
{
  "source_file": "paper.pdf",
  "page": 4,
  "page_type": "physical",
  "section_id": "sec_3_2",
  "section_title": "3.2 Experimental Setup",
  "paragraph_id": "P4.3",
  "object_ref": "Table 2",
  "quote": "We train all baselines for 50 epochs with AdamW (lr=3e-4) on 4x A100 GPUs.",
  "verified_status": "verified_exact"
}
```

### Field Rules
- `source_file` (required): full relative path (or unambiguous basename) matching `doc_index.json` `sources`. When multiple files share the same basename across subdirectories, the full `source_file` path is required (otherwise `ambiguous_source` is reported).
- `page` (required, integer >= 1): physical page number for PDFs, or virtual page number recorded in `doc_index.json` for `.md`/`.txt`/`.tex`/`.html`.
- `page_type` (optional, default `"physical"`): `"physical"` or `"virtual"`.
- `section_id` (recommended): ID from `doc_index.json` (e.g. `"sec_3_2"`).
- `section_title` (required): exact heading text under which the evidence appears.
- `paragraph_id` (recommended): canonical block ID from `doc_index.json` (e.g. `"P4.3"` = Page 4, Paragraph 3). Must reside on `page` (mismatch triggers `paragraph_page_mismatch`).
- `object_ref` (optional): specific non-prose object, e.g. `"Table 2"`, `"Fig. 3"`, `"Eq. (4)"`, `"表 1"`, `"图 2"`, `"Algorithm 1"`.
- `quote` (required): short verbatim snippet (15–220 characters recommended) copied in the **original language of the document** from the cited page/paragraph. Never copy from paragraphs marked `[GARBLED - DO NOT QUOTE]`.
  - **Do NOT translate `quote`** into another language! Bilingual notes must keep `quote` verbatim in the source language so `verify_notes.py` can match it deterministically.
- `verified_status` (populated by `verify_notes.py --annotate-result`): `--annotate-result` only stamps keys declared in this schema (`verified_status`, `page_type`, `paragraph_id`, `section_id`, `section_title`) and keeps numeric match scores inside `verification_report.json`.

---

## 2. Human-Readable Inline Citation Format (for `structured_notes.md`)

`render_notes.py` formats anchors consistently using compact bracket notation:

- Prose paragraph: `[p.4 | sec_3_2 | P4.3]`
- Table/Figure/Equation: `[p.6 | sec_4_1 | Table 2 | P6.2]` or `[p.5 | Fig. 3]`
- Virtual-paginated non-PDF source: `[vp.2 | sec_2_1 | P2.4]`

---

## 3. Text Normalization Rules (for Programmatic Verification)

PDF extraction routinely introduces line-wrap hyphens, soft hyphens, ligatures, LaTeX math drift, and spurious CJK whitespace. `verify_notes.py` applies identical deterministic normalization to both `doc_index.json` pages and `quote` strings before matching:

1. **Unicode NFKC normalization** (folds full-width punctuation, ligatures like `ﬁ` -> `fi`, compatibility math symbols).
2. **De-hyphenation & soft-hyphen removal**: joins `([A-Za-z])[-\u00ad][ \t]*\n[ \t]*([A-Za-z])` -> `\1\2` and strips remaining `\u00ad` soft hyphens.
3. **Common LaTeX & math symbol folding**: maps `\alpha`->`α`, `\beta`->`β`, `\pm`->`±`, `\times`->`×`, `\leq`/`≤`->`<=`, `\geq`/`≥`->`>=`, strips `$` delimiters, and folds spacing around `%`, `±`, `<=`, `>=`.
4. **Quote & dash folding**: maps `“ ” ‘ ’` -> `"`/`'`, `– — −` -> `-`.
5. **Whitespace & CJK boundary collapse**: converts `\s+` into single spaces, removes spaces between CJK characters (multi-pass), and removes spaces at CJK↔Latin/digit boundaries (`TACD 框架` == `TACD框架`).
6. **Exact + longest-match fuzzy check**: case-insensitive exact substring check first, followed by `difflib.SequenceMatcher(..., autojunk=False)` anchored on `find_longest_match()` + word/CJK-bigram windows (passing threshold: `>= 0.85`; suspect warning band: `[0.70, 0.85)`). Cross-page rescue pre-filters top candidate pages by token overlap within a configurable monotonic time budget (`page_scan_budget_seconds: 20.0`).

---

## 4. Verification Outcomes & Actionable Repair Hints

`verify_notes.py` classifies every anchor into one of the following `verified_status` values:

| Status | Verified? | Severity | Meaning & Action |
|-|-|-|-|
| `verified_exact` | Yes | Pass | Normalized `quote` appears verbatim on `page` (and in `paragraph_id` if given). |
| `verified_fuzzy` | Yes | Pass | Similarity `>= 0.85` on `page` (minor OCR/ligature drift) **AND** all numeric values & negation polarity in `quote` match target text. |
| `numeric_mismatch_in_quote` / `polarity_mismatch_in_quote` | No | Error | High string similarity (`>= 0.85`), but a number (e.g. `91.2%` vs `91.8%`) or negation polarity in `quote` disagrees with source text; fuzzy pass is strictly forbidden. |
| `suspect_quote` | No | Warning | Similarity in `[0.70, 0.85)` on `page` and not found `>= 0.85` elsewhere. Check OCR drift or copy verbatim snippet. |
| `paragraph_not_found` | No | Error | Claimed `paragraph_id` does not exist in the cited source. |
| `paragraph_quote_mismatch` | No | Error | Claimed `paragraph_id` exists on `page`, but `quote` belongs to a different paragraph on the same page. |
| `paragraph_page_mismatch` | No | Error | `paragraph_id` exists in `doc_index.json` on a different page than `page`. Emits `suggested_page` + `repair: "page"`. |
| `wrong_page_found_elsewhere` | No | Error | `quote` not on `page`, but matched `>= 0.85` on `suggested_page` (`suggested_source`). Emits `repair: "page"` or `"source_file"`. |
| `page_out_of_range` | No | Error | `page < 1`, non-integer, or `page > total_pages`. Must fix or remove. |
| `ambiguous_source` | No | Error | Basename matches multiple sources; specify full relative `source_file` path. |
| `source_not_found` | No | Error | `source_file` does not exist in `doc_index.json`. |
| `missing_quote` | No | Error | Empty `quote` string. |
| `unverified_quote` | No | Error | Score `< 0.70` on `page` and `< 0.85` on all other pages. Never emits `suggested_page`; any weak match is reported only as `nearest_page` with explicit instruction not to move the page. |

> **Section-page consistency warning**: When a verified anchor's `section_id` or `section_title` does not span the claimed `page`, `verify_notes.py` keeps the verified status and attaches a non-blocking `section_warning` (logged under issue category `anchor_section_mismatch`).

---

## 5. Numeric Grounding & Conflict Rules

When a `key_findings` entry, `section_summaries` result, or `knowledge_items` statement cites specific numbers:
- `verify_notes.py` uses a **single-pass longest-match** extractor capturing percentages (`99.92%`), scientific notation (`1.2e-4`), comma-grouped numbers (`12,500`), negative/decimal values (`-3.5`, `0.22`), and integers `>= 10` (skipping years `1900–2099` and bracket/object ordinals like `Fig. 1`, `P4.3`, `KI-001`).
- Grounding checks are **digit-boundary safe** (`(?<![\d.])...(?![\d])`, so `12` does not falsely match `120`) and accept **ratio↔percentage equivalence** (`0.85` ↔ `85%`) and **SI metric unit conversions** (`0.5 g` ↔ `500 mg`, `1.5 L` ↔ `1500 mL`).
- Cross-location numeric conflict detection (`detect_internal_numeric_conflicts`) is **condition-aware**: values tied to explicitly different operating conditions (e.g., `at 60 C` vs `at 80 C`) are separated into `condition_variants` (informational), while unit-equivalent values and point-in-range values (`15%` inside `10-20%`) are treated as compatible.
- If a number is derived by the agent (e.g. a computed delta not written in the text), state `[derived from ...]` and ensure the operand numbers appear on the cited page(s), or mark `review_mode: "human_confirm_required"`.
