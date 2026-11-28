# Minimal Illustrative Call Example

> **[ILLUSTRATIVE SYNTHETIC EXAMPLE — NOT A FORMAL TEST CASE OR PRE-GENERATED ANSWER]**
> The input manuscript, metrics, and outputs below are a small synthetic example created solely to demonstrate interfaces, commands, anchor formatting, and verification behavior.

---

## 1. Example Input (`/input/`)

### `/input/case.json`
```json
{
  "case_id": "synthetic-demo-001",
  "title": "Synthesized membrane desalination demo",
  "output_contract": {
    "required_fields": ["summary_zh", "key_parameters", "limitations_and_preconditions"]
  }
}
```

### `/input/task.md`
```markdown
Please read `demo_paper.txt`, summarize each section aligned with the paper's original structure, extract key operating parameters (`key_parameters`) and conditions/limitations (`limitations_and_preconditions`), and provide a Chinese summary (`summary_zh`). Cite page, section, and paragraph for every claim.
```

### `/input/demo_paper.txt` (Excerpt)
```text
1. Introduction
Membrane distillation (MD) is a thermally driven separation process for hypersaline brine.
2. Materials and Methods
We tested a hydrophobic PVDF hollow-fiber membrane (pore size 0.22 um, porosity 75%) at feed temperature 60 C and permeate temperature 20 C over 48 hours.
3. Results and Limitations
The membrane achieved a permeate flux of 14.8 kg/(m^2*h) and NaCl rejection of 99.92%. However, long-term fouling beyond 48 hours and feed salinities above 150 g/L were not tested.
```

---

## 2. Commands Executed

```bash
python3 /skills/weekly-skill/scripts/ingest_paper.py --input-dir /input --work-dir /app/work
python3 /skills/weekly-skill/scripts/plan_contract.py --input-dir /input --work-dir /app/work --output-dir /app/output
# (Agent reads /app/work/doc_outline.md & /app/work/doc_index.json and populates /app/output/result.json)
python3 /skills/weekly-skill/scripts/verify_notes.py --index /app/work/doc_index.json --result /app/output/result.json --case /input/case.json --report /app/output/verification_report.json
python3 /skills/weekly-skill/scripts/render_notes.py --result /app/output/result.json --report /app/output/verification_report.json --output-dir /app/output
```

---

## 3. Illustrative `/app/output/result.json` (Excerpt)

```json
{
  "case_id": "synthetic-demo-001",
  "status": "completed",
  "status_reason": "All required contract fields populated and programmatically verified against demo_paper.txt.",
  "summary_zh": "本文研究疏水PVDF中空纤维膜在高盐卤水膜蒸馏（MD）中的性能。在进料60°C、渗透侧20°C及48小时运行条件下，渗透通量达14.8 kg/(m^2*h)，NaCl截留率为99.92%。",
  "key_parameters": [
    {
      "name": "PVDF membrane pore size",
      "value": "0.22 um",
      "anchors": [{"source_file": "demo_paper.txt", "page": 1, "section_id": "sec_2", "section_title": "2. Materials and Methods", "paragraph_id": "P1.4", "quote": "hydrophobic PVDF hollow-fiber membrane (pore size 0.22 um, porosity 75%)"}]
    }
  ],
  "limitations_and_preconditions": {
    "preconditions": ["Feed temperature 60 C, permeate temperature 20 C, 48-hour test window"],
    "limitations": ["Long-term fouling beyond 48 hours and salinities > 150 g/L not tested"]
  },
  "section_summaries": [
    {
      "section_id": "sec_3",
      "section_title": "3. Results and Limitations",
      "level": 1,
      "page_range": [1, 1],
      "connects_from": "Evaluates the PVDF membrane configured in Section 2.",
      "leads_to": null,
      "purpose": "Report separation flux, salt rejection, and operational boundaries.",
      "methods_or_arguments": "48-hour membrane distillation run.",
      "key_results": "Flux = 14.8 kg/(m^2*h), NaCl rejection = 99.92%.",
      "conclusions": "High rejection holds within tested 48 h and <=150 g/L window.",
      "limitations_noted": "Fouling >48 h and salinity >150 g/L not tested.",
      "anchors": [{"source_file": "demo_paper.txt", "page": 1, "section_id": "sec_3", "section_title": "3. Results and Limitations", "paragraph_id": "P1.6", "quote": "permeate flux of 14.8 kg/(m^2*h) and NaCl rejection of 99.92%"}]
    }
  ],
  "uncertainty": {
    "not_reported": [{"field_or_question": "Feed flow rate", "checked_scope": "demo_paper.txt p.1", "note": "Not stated in manuscript."}],
    "unverifiable": [],
    "conflicts": [],
    "assumptions_made": []
  }
}
```

---

## 4. Illustrative `/app/output/verification_report.json` (Excerpt)

```json
{
  "summary": {
    "overall_pass": true,
    "contract_completeness_rate": 1.0,
    "section_alignment_score": 1.0,
    "anchor_total": 2,
    "anchor_verified": 2,
    "anchor_hit_rate": 1.0,
    "numeric_grounding_rate": 1.0,
    "duplicate_cluster_count": 0,
    "conflict_count": 0
  }
}
```
