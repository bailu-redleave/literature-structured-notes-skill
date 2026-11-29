# Minimal Illustrative Call Example

> **[ILLUSTRATIVE SYNTHETIC EXAMPLE — NOT A FORMAL TEST CASE OR PRE-GENERATED ANSWER]**
> The input manuscript, metrics, and outputs below are a small synthetic example created solely to demonstrate interfaces, commands, anchor formatting, and verification behavior. Scenario 24 in `scripts/self_test.py` extracts this file directly and verifies it with `verify_notes.py --strict`.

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

### `/input/demo_paper.txt`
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
python3 /skills/weekly-skill/scripts/bootstrap_case.py --input-dir /input --work-dir /app/work --output-dir /app/output
# (Agent slices /app/work/doc_index.json via query_index.py and populates /app/output/result.json)
python3 /skills/weekly-skill/scripts/verify_notes.py --index /app/work/doc_index.json --result /app/output/result.json --case /input/case.json --report /app/output/verification_report.json --annotate-result --strict
python3 /skills/weekly-skill/scripts/render_notes.py --result /app/output/result.json --report /app/output/verification_report.json --output-dir /app/output
```

---

## 3. Complete Verifiable `/app/output/result.json`

```json
{
  "case_id": "synthetic-demo-001",
  "status": "completed",
  "status_reason": "All required contract fields, all 3 paper sections, paper_card, and knowledge items populated and programmatically verified against demo_paper.txt.",
  "summary_zh": "本文研究疏水PVDF中空纤维膜在高盐卤水膜蒸馏（MD）中的性能。在进料60°C、渗透侧20°C及48小时运行条件下，渗透通量达14.8 kg/(m^2*h)，NaCl截留率为99.92%。",
  "key_parameters": [
    {
      "name": "PVDF membrane pore size",
      "value": "0.22 um",
      "anchors": [
        {
          "source_file": "demo_paper.txt",
          "page": 1,
          "section_id": "sec_2",
          "section_title": "2. Materials and Methods",
          "quote": "hydrophobic PVDF hollow-fiber membrane (pore size 0.22 um, porosity 75%)"
        }
      ]
    }
  ],
  "limitations_and_preconditions": {
    "preconditions": [
      "Feed temperature 60 C, permeate temperature 20 C, 48-hour test window"
    ],
    "limitations": [
      "Long-term fouling beyond 48 hours and feed salinities above 150 g/L were not tested"
    ]
  },
  "material_hazards": [],
  "sources": [
    {
      "source_file": "demo_paper.txt",
      "file_type": "txt",
      "pages": 1,
      "extraction_method": "plain_text"
    }
  ],
  "section_summaries": [
    {
      "source_file": "demo_paper.txt",
      "section_id": "sec_1",
      "section_title": "1. Introduction",
      "level": 1,
      "page_range": [1, 1],
      "connects_from": null,
      "leads_to": "2. Materials and Methods",
      "purpose": "Introduce membrane distillation (MD) for hypersaline brine separation.",
      "methods_or_arguments": "Defines MD as a thermally driven separation process.",
      "key_results": "not_reported",
      "conclusions": "Positions MD for hypersaline brine treatment.",
      "limitations_noted": "not_reported",
      "anchors": [
        {
          "source_file": "demo_paper.txt",
          "page": 1,
          "section_id": "sec_1",
          "section_title": "1. Introduction",
          "quote": "Membrane distillation (MD) is a thermally driven separation process for hypersaline brine."
        }
      ]
    },
    {
      "source_file": "demo_paper.txt",
      "section_id": "sec_2",
      "section_title": "2. Materials and Methods",
      "level": 1,
      "page_range": [1, 1],
      "connects_from": "1. Introduction",
      "leads_to": "3. Results and Limitations",
      "purpose": "Specify membrane morphology and operating conditions.",
      "methods_or_arguments": "Hydrophobic PVDF hollow-fiber membrane (0.22 um pore size, 75% porosity), 60 C feed, 20 C permeate, 48 hours.",
      "key_results": "not_reported",
      "conclusions": "Establishes the controlled thermal desalination test regime.",
      "limitations_noted": "not_reported",
      "anchors": [
        {
          "source_file": "demo_paper.txt",
          "page": 1,
          "section_id": "sec_2",
          "section_title": "2. Materials and Methods",
          "quote": "We tested a hydrophobic PVDF hollow-fiber membrane (pore size 0.22 um, porosity 75%) at feed temperature 60 C and permeate temperature 20 C over 48 hours."
        }
      ]
    },
    {
      "source_file": "demo_paper.txt",
      "section_id": "sec_3",
      "section_title": "3. Results and Limitations",
      "level": 1,
      "page_range": [1, 1],
      "connects_from": "2. Materials and Methods",
      "leads_to": null,
      "purpose": "Report separation flux, salt rejection, and untested boundaries.",
      "methods_or_arguments": "48-hour membrane distillation run.",
      "key_results": "Permeate flux = 14.8 kg/(m^2*h), NaCl rejection = 99.92%.",
      "conclusions": "High rejection holds within tested 48 hours and <=150 g/L salinity window.",
      "limitations_noted": "Long-term fouling beyond 48 hours and feed salinities above 150 g/L were not tested.",
      "anchors": [
        {
          "source_file": "demo_paper.txt",
          "page": 1,
          "section_id": "sec_3",
          "section_title": "3. Results and Limitations",
          "quote": "The membrane achieved a permeate flux of 14.8 kg/(m^2*h) and NaCl rejection of 99.92%. However, long-term fouling beyond 48 hours and feed salinities above 150 g/L were not tested."
        }
      ]
    }
  ],
  "paper_card": {
    "title": "Synthesized membrane desalination demo",
    "authors": "not_reported",
    "venue_or_year": "not_reported",
    "domain_tags": ["membrane distillation", "PVDF", "desalination"],
    "research_question": "What flux and NaCl rejection does a 0.22 um PVDF hollow-fiber membrane achieve under 60 C / 20 C membrane distillation?",
    "data_and_materials": "Hydrophobic PVDF hollow-fiber membrane (pore size 0.22 um, porosity 75%).",
    "methodology": "48-hour thermally driven membrane distillation test.",
    "experimental_or_method_conditions": "Feed temperature 60 C, permeate temperature 20 C, duration 48 hours.",
    "validity_preconditions": [
      "48-hour duration at 60 C feed and 20 C permeate",
      "Feed salinity <= 150 g/L"
    ],
    "key_findings": [
      {
        "claim": "Achieved stable flux and salt rejection",
        "metrics_or_values": "permeate flux = 14.8 kg/(m^2*h), NaCl rejection = 99.92%",
        "anchors": [
          {
            "source_file": "demo_paper.txt",
            "page": 1,
            "section_id": "sec_3",
            "section_title": "3. Results and Limitations",
            "quote": "The membrane achieved a permeate flux of 14.8 kg/(m^2*h) and NaCl rejection of 99.92%."
          }
        ]
      }
    ],
    "conclusions": "PVDF hollow-fiber membrane achieves 14.8 kg/(m^2*h) flux and 99.92% NaCl rejection within 48 hours.",
    "limitations": [
      "Long-term fouling beyond 48 hours not tested",
      "Feed salinities above 150 g/L not tested"
    ],
    "anchors": [
      {
        "source_file": "demo_paper.txt",
        "page": 1,
        "section_id": "sec_3",
        "section_title": "3. Results and Limitations",
        "quote": "However, long-term fouling beyond 48 hours and feed salinities above 150 g/L were not tested."
      }
    ]
  },
  "knowledge_items": [
    {
      "item_id": "KI-001",
      "category": "concept",
      "canonical_name": "Membrane Distillation",
      "aliases": ["MD", "膜蒸馏"],
      "definition_or_statement": "Thermally driven separation process for hypersaline brine.",
      "validity_scope": "Hypersaline brine separation",
      "anchors": [
        {
          "source_file": "demo_paper.txt",
          "page": 1,
          "section_id": "sec_1",
          "section_title": "1. Introduction",
          "quote": "Membrane distillation (MD) is a thermally driven separation process for hypersaline brine."
        }
      ],
      "review_mode": "machine_verified",
      "review_reason": ""
    }
  ],
  "uncertainty": {
    "not_reported": [
      {
        "field_or_question": "Feed flow rate",
        "checked_scope": "demo_paper.txt p.1",
        "note": "Not stated in manuscript."
      }
    ],
    "unverifiable": [],
    "conflicts": [],
    "assumptions_made": []
  },
  "change_records": [
    {
      "timestamp_utc": "2026-11-28T00:00:00Z",
      "stage": "synthesis",
      "summary": "Populated all required contract fields, 3 sections, paper_card, and KI-001."
    }
  ]
}
```

---

## 4. Expected `/app/output/verification_report.json` Summary

```json
{
  "summary": {
    "overall_pass": true,
    "error_count": 0,
    "contract_completeness_rate": 1.0,
    "section_alignment_score": 1.0,
    "section_order_monotonic": true,
    "anchor_total": 7,
    "anchor_verified": 7,
    "anchor_hit_rate": 1.0,
    "numeric_grounding_rate": 1.0,
    "duplicate_cluster_count": 0,
    "conflict_count": 0
  }
}
```
