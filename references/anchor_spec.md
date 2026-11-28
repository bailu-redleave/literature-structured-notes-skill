# Anchor Specification & Verification Rules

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
  "verified_status": "unverified"
}
```

### Field Rules
- `source_file` (required): basename or relative path matching `doc_index.json` `sources`.
- `page` (required, integer >= 1): physical page number for PDFs, or virtual page number recorded in `doc_index.json` for `.md`/`.txt`/`.tex`/`.html`.
- `page_type` (optional, default `"physical"`): `"physical"` or `"virtual"`.
- `section_id` (recommended): ID from `doc_index.json` (e.g. `"sec_3_2"`).
- `section_title` (required): exact heading text under which the evidence appears.
- `paragraph_id` (recommended): canonical block ID from `doc_index.json` (e.g. `"P4.3"` = Page 4, Paragraph 3).
- `object_ref` (optional): specific non-prose object, e.g. `"Table 2"`, `"Fig. 3"`, `"Eq. (4)"`, `"表 1"`, `"图 2"`, `"Algorithm 1"`.
- `quote` (required): short verbatim snippet (15–220 characters recommended) copied in the **original language of the document** from the cited page/paragraph.
  - **Do NOT translate `quote`** into another language! Bilingual notes must keep `quote` verbatim in the source language so `verify_notes.py` can match it deterministically.

---

## 2. Human-Readable Inline Citation Format (for `structured_notes.md`)

`render_notes.py` formats anchors consistently using compact bracket notation:

- Prose paragraph: `[p.4 | Sec 3.2 | P4.3]`
- Table/Figure/Equation: `[p.6 | Sec 4.1 | Table 2 | P6.2]` or `[p.5 | Fig. 3]`
- Virtual-paginated non-PDF source: `[vp.2 | Sec 2.1 | P2.4]`

---

## 3. Text Normalization Rules (for Programmatic Verification)

PDF extraction routinely introduces line-wrap hyphens, ligatures, irregular whitespace, and curly quotes. `verify_notes.py` applies identical deterministic normalization to both `doc_index.json` pages and `quote` strings before matching:

1. **Unicode NFKC normalization** (folds full-width punctuation, ligatures like `ﬁ` -> `fi`, compatibility math symbols).
2. **De-hyphenation**: joins `([A-Za-z])-\s*\n\s*([a-z])` -> `\1\2` (only when followed by lowercase continuation).
3. **Quote & dash folding**: maps `“ ” ‘ ’` -> `"`/`'`, `– — −` -> `-`.
4. **Whitespace collapse**: converts runs of `\s+` (newlines, tabs, multiple spaces) into single spaces (and strips spaces between CJK characters if PDF extraction injected spurious spaces).
5. **Case-insensitive substring check** first, followed by fuzzy sliding-window `difflib.SequenceMatcher` ratio (passing threshold: `>= 0.85`).

---

## 4. Verification Outcomes & Off-by-One Rescue

`verify_notes.py` classifies every anchor into one of:

| Status | Meaning | Action |
|-|-|-|
| `verified_exact` | Normalized `quote` appears verbatim on `page` (and in `paragraph_id` if given). | Pass |
| `verified_fuzzy` | Similarity `>= 0.85` on `page` (minor OCR/ligature drift). | Pass (note minor drift) |
| `wrong_page_found_elsewhere` | `quote` not on `page`, but found on `suggested_page` in `doc_index.json`. | Auto-repair `page` in Stage 4 after confirming context |
| `page_out_of_range` | `page < 1` or `page > total_pages`. | Must fix or remove |
| `section_mismatch` | `section_title`/`section_id` does not match the section covering `page`/`paragraph_id`. | Fix section metadata |
| `unverified_quote` | `quote` not found anywhere in `doc_index.json`. | Re-check source text; remove or mark `unverifiable` — NEVER keep ungrounded quotes |

---

## 5. Numeric Grounding Rules

When a `key_findings` entry, `section_summaries` result, or `knowledge_items` statement cites specific numbers (decimals like `0.842`, percentages like `12.5%`, `p < 0.01`, sample sizes `n = 120`, temperatures `300 K`, etc.):
- `verify_notes.py` extracts significant numbers (excluding trivial single-digit section/list ordinals unless attached to units or `%`) and checks whether those values appear on the union of pages cited by that item's `anchors`.
- If a number is computed by the agent (e.g. a ratio or delta not written explicitly in the text), state `[derived from ...]` and ensure the operand numbers appear on the cited page(s), or mark `review_mode: "human_confirm_required"`.
