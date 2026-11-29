#!/usr/bin/env python3
"""Offline 28-scenario self-verification suite for literature-structured-notes (v1.4.1).

Runs completely inside tempfile.TemporaryDirectory() using `python -B` so zero
artifacts or __pycache__ files are written into the Skill directory.
Includes real PyMuPDF-synthesized multi-column/3-column/unbalanced PDF tests
when PyMuPDF is available in the runtime.
"""

import argparse
import contextlib
import csv
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple

sys.dont_write_bytecode = True

SCRIPTS_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPTS_DIR.parent


def _import_pymupdf_silent() -> Optional[Any]:
    with contextlib.redirect_stdout(sys.stderr):
        try:
            import pymupdf  # type: ignore

            return pymupdf
        except ImportError:
            try:
                import fitz  # type: ignore

                return fitz
            except ImportError:
                return None


def run_script(script_name: str, args: list) -> subprocess.CompletedProcess:
    cmd = [sys.executable, "-B", str(SCRIPTS_DIR / script_name)] + [str(a) for a in args]
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")


SAMPLE_PAPER = """--- Page 1 ---
# Title: Adaptive Thermal Desalination via PVDF Hollow-Fiber Membranes

## 1. Introduction
Membrane distillation (MD) is a thermally driven separation process suited for hypersaline brines.
Prior studies rarely report long-term stability boundaries under varying feed salinity (see Fig. 1).

## 2. Materials and Methods
We fabricated hydrophobic polyvinylidene fluoride (PVDF) hollow-fiber membranes with nominal pore size 0.22 um and porosity 75%.
All experiments ran at feed temperature 60 C and permeate temperature 20 C for 48 hours using NaCl feed concentration 100 g/L (Table 1).
Retrieval-Augmented Generation (RAG) was used solely to index experimental laboratory logs in our automated QA pipeline.

--- Page 2 ---
## 3. Results and Discussion
The PVDF membrane achieved a stable permeate flux of 14.8 kg/(m^2*h) and NaCl rejection of 99.92% across n = 12 repeated modules (Eq. (1)).
At 150 g/L salinity, flux declined by 11.4% due to vapor-pressure depression, while rejection stayed above 99.85%.

## 4. Limitations and Conclusions
Conclusions hold strictly within the 48-hour test window, feed temperature 60 C, and salinity <= 150 g/L.
Long-term organic fouling beyond 48 hours and industrial multicomponent brines were not tested.
"""


def build_valid_result(case_id: str) -> dict:
    return {
        "case_id": case_id,
        "status": "completed",
        "status_reason": "All sections aligned, contract fields populated, and anchors verified.",
        "summary_zh": "本文研究疏水PVDF中空纤维膜在高盐度卤水膜蒸馏中的分离性能，在60 C进料与20 C渗透侧条件下获得14.8 kg/(m^2*h)通量与99.92%截留率。",
        "key_parameters": [
            {
                "name": "PVDF pore size",
                "value": "0.22 um",
                "anchors": [
                    {
                        "source_file": "paper.md",
                        "page": 1,
                        "section_id": "sec_2",
                        "section_title": "2. Materials and Methods",
                        "quote": "hydrophobic polyvinylidene fluoride (PVDF) hollow-fiber membranes with nominal pore size 0.22 um and porosity 75%",
                    }
                ],
            }
        ],
        "material_hazards": [],
        "sources": [{"source_file": "paper.md", "file_type": "md", "pages": 2}],
        "section_summaries": [
            {
                "source_file": "paper.md",
                "section_id": "sec_1",
                "section_title": "1. Introduction",
                "level": 2,
                "page_range": [1, 1],
                "connects_from": None,
                "leads_to": "2. Materials and Methods",
                "purpose": "Motivate boundary-aware stability reporting for membrane distillation (MD).",
                "methods_or_arguments": "Literature gap analysis referencing Fig. 1.",
                "key_results": "not_reported",
                "conclusions": "Long-term stability boundaries under varying salinity need explicit reporting.",
                "limitations_noted": "Prior studies omit long-term stability boundaries.",
                "anchors": [
                    {
                        "source_file": "paper.md",
                        "page": 1,
                        "section_id": "sec_1",
                        "section_title": "1. Introduction",
                        "quote": "Prior studies rarely report long-term stability boundaries under varying feed salinity",
                    }
                ],
            },
            {
                "source_file": "paper.md",
                "section_id": "sec_2",
                "section_title": "2. Materials and Methods",
                "level": 2,
                "page_range": [1, 1],
                "connects_from": "1. Introduction",
                "leads_to": "3. Results and Discussion",
                "purpose": "Specify membrane fabrication and operating conditions.",
                "methods_or_arguments": "PVDF membrane (0.22 um pore size, 75% porosity), 60 C feed, 20 C permeate, 48 hours, 100 g/L NaCl.",
                "key_results": "not_reported",
                "conclusions": "Defines controlled operating regime in Table 1.",
                "limitations_noted": "not_reported",
                "anchors": [
                    {
                        "source_file": "paper.md",
                        "page": 1,
                        "section_id": "sec_2",
                        "section_title": "2. Materials and Methods",
                        "object_ref": "Table 1",
                        "quote": "All experiments ran at feed temperature 60 C and permeate temperature 20 C for 48 hours using NaCl feed concentration 100 g/L",
                    }
                ],
            },
            {
                "source_file": "paper.md",
                "section_id": "sec_3",
                "section_title": "3. Results and Discussion",
                "level": 2,
                "page_range": [2, 2],
                "connects_from": "2. Materials and Methods",
                "leads_to": "4. Limitations and Conclusions",
                "purpose": "Report flux and salt rejection across 12 modules.",
                "methods_or_arguments": "12 repeated modules evaluated via Eq. (1).",
                "key_results": "Permeate flux = 14.8 kg/(m^2*h), NaCl rejection = 99.92%; at 150 g/L flux declined by 11.4%.",
                "conclusions": "High rejection (>99.85%) persisted up to 150 g/L despite 11.4% flux drop.",
                "limitations_noted": "Vapor-pressure depression lowers flux at 150 g/L.",
                "anchors": [
                    {
                        "source_file": "paper.md",
                        "page": 2,
                        "section_id": "sec_3",
                        "section_title": "3. Results and Discussion",
                        "object_ref": "Eq. (1)",
                        "quote": "stable permeate flux of 14.8 kg/(m^2*h) and NaCl rejection of 99.92% across n = 12 repeated modules",
                    },
                    {
                        "source_file": "paper.md",
                        "page": 2,
                        "section_id": "sec_3",
                        "section_title": "3. Results and Discussion",
                        "quote": "At 150 g/L salinity, flux declined by 11.4% due to vapor-pressure depression, while rejection stayed above 99.85%.",
                    },
                ],
            },
            {
                "source_file": "paper.md",
                "section_id": "sec_4",
                "section_title": "4. Limitations and Conclusions",
                "level": 2,
                "page_range": [2, 2],
                "connects_from": "3. Results and Discussion",
                "leads_to": None,
                "purpose": "Bound conclusions by operational preconditions and untested regimes.",
                "methods_or_arguments": "Explicit validity boundaries.",
                "key_results": "not_reported",
                "conclusions": "Performance holds strictly within 48 hours, 60 C, and <= 150 g/L.",
                "limitations_noted": "Organic fouling >48 h and multicomponent brines not tested.",
                "anchors": [
                    {
                        "source_file": "paper.md",
                        "page": 2,
                        "section_id": "sec_4",
                        "section_title": "4. Limitations and Conclusions",
                        "quote": "Long-term organic fouling beyond 48 hours and industrial multicomponent brines were not tested.",
                    }
                ],
            },
        ],
        "paper_card": {
            "title": "Adaptive Thermal Desalination via PVDF Hollow-Fiber Membranes",
            "authors": "not_reported",
            "venue_or_year": "not_reported",
            "domain_tags": ["membrane distillation", "desalination", "PVDF"],
            "research_question": "What separation performance and stability boundaries does a 0.22 um PVDF hollow-fiber membrane achieve on hypersaline NaCl brines?",
            "data_and_materials": "PVDF hollow-fiber membrane (pore size 0.22 um, porosity 75%), n = 12 repeated modules, 100–150 g/L NaCl feed.",
            "methodology": "Thermally driven membrane distillation evaluated over 48 hours.",
            "experimental_or_method_conditions": "Feed temperature 60 C, permeate temperature 20 C, duration 48 hours.",
            "validity_preconditions": [
                "48-hour test window at 60 C feed and 20 C permeate",
                "Single-salt NaCl feed salinity <= 150 g/L",
            ],
            "key_findings": [
                {
                    "claim": "Achieved high permeate flux and salt rejection across 12 modules",
                    "metrics_or_values": "permeate flux = 14.8 kg/(m^2*h), NaCl rejection = 99.92%",
                    "anchors": [
                        {
                            "source_file": "paper.md",
                            "page": 2,
                            "section_id": "sec_3",
                            "section_title": "3. Results and Discussion",
                            "quote": "stable permeate flux of 14.8 kg/(m^2*h) and NaCl rejection of 99.92% across n = 12 repeated modules",
                        }
                    ],
                }
            ],
            "conclusions": "PVDF membranes sustain >99.85% NaCl rejection up to 150 g/L within the 48-hour laboratory regime.",
            "limitations": [
                "Long-term organic fouling beyond 48 hours not tested",
                "Industrial multicomponent brines not tested",
            ],
            "anchors": [
                {
                    "source_file": "paper.md",
                    "page": 2,
                    "section_id": "sec_4",
                    "section_title": "4. Limitations and Conclusions",
                    "quote": "Conclusions hold strictly within the 48-hour test window, feed temperature 60 C, and salinity <= 150 g/L.",
                }
            ],
        },
        "knowledge_items": [
            {
                "item_id": "KI-001",
                "category": "concept",
                "canonical_name": "Membrane Distillation",
                "aliases": ["MD", "膜蒸馏"],
                "definition_or_statement": "Thermally driven separation process suited for hypersaline brines.",
                "validity_scope": "Hypersaline brines",
                "anchors": [
                    {
                        "source_file": "paper.md",
                        "page": 1,
                        "section_id": "sec_1",
                        "section_title": "1. Introduction",
                        "quote": "Membrane distillation (MD) is a thermally driven separation process suited for hypersaline brines.",
                    }
                ],
                "review_mode": "machine_verified",
                "review_reason": "",
            },
            {
                "item_id": "KI-002",
                "category": "method",
                "canonical_name": "Retrieval-Augmented Generation",
                "aliases": ["RAG"],
                "definition_or_statement": "Used solely to index experimental laboratory logs in the automated QA pipeline.",
                "validity_scope": "Lab log indexing",
                "anchors": [
                    {
                        "source_file": "paper.md",
                        "page": 1,
                        "section_id": "sec_2",
                        "section_title": "2. Materials and Methods",
                        "quote": "Retrieval-Augmented Generation (RAG) was used solely to index experimental laboratory logs",
                    }
                ],
                "review_mode": "machine_verified",
                "review_reason": "",
            },
        ],
        "task_answers": {},
        "uncertainty": {
            "not_reported": [{"field_or_question": "Feed flow rate", "checked_scope": "paper.md p.1-2", "note": "Not reported."}],
            "unverifiable": [],
            "conflicts": [],
            "assumptions_made": [],
        },
        "change_records": [
            {"timestamp_utc": "2026-11-28T00:00:00Z", "stage": "synthesis", "summary": "Completed structured synthesis."}
        ],
    }


def test_scenario_1_happy_path_and_annotate(tmp: Path) -> None:
    inp, work, out = tmp / "s1_in", tmp / "s1_work", tmp / "s1_out"
    inp.mkdir()
    (inp / "paper.md").write_text(SAMPLE_PAPER, encoding="utf-8")
    (inp / "case.json").write_text(
        json.dumps({"case_id": "case-s1", "output_contract": {"required_fields": ["summary_zh", "key_parameters"]}}),
        encoding="utf-8",
    )
    (inp / "task.md").write_text("请总结论文并输出 summary_zh 和 key_parameters。", encoding="utf-8")

    p1 = run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work])
    assert p1.returncode == 0, p1.stderr

    p2 = run_script("plan_contract.py", ["--input-dir", inp, "--work-dir", work, "--output-dir", out])
    assert p2.returncode == 0, p2.stderr
    checkpoint = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert checkpoint["case_id"] == "case-s1" and checkpoint["status"] == "partial"

    (out / "result.json").write_text(json.dumps(build_valid_result("case-s1"), ensure_ascii=False, indent=2), encoding="utf-8")
    p3 = run_script(
        "verify_notes.py",
        [
            "--index", work / "doc_index.json",
            "--result", out / "result.json",
            "--case", inp / "case.json",
            "--report", out / "verification_report.json",
            "--annotate-result",
            "--strict",
        ],
    )
    assert p3.returncode == 0, f"verify failed: {p3.stdout} {p3.stderr}"
    rep = json.loads((out / "verification_report.json").read_text(encoding="utf-8"))
    assert rep["summary"]["overall_pass"] is True
    assert rep["summary"]["anchor_hit_rate"] == 1.0
    assert rep["summary"]["section_alignment_score"] == 1.0
    assert rep["summary"]["section_order_monotonic"] is True

    # Confirm --annotate-result stamped anchor_spec keys only (NO undeclared match_score)
    annotated = json.loads((out / "result.json").read_text(encoding="utf-8"))
    first_anc = annotated["section_summaries"][0]["anchors"][0]
    assert first_anc["verified_status"] == "verified_exact"
    assert first_anc.get("paragraph_id", "").startswith("P1.")
    assert "match_score" not in first_anc

    p4 = run_script("render_notes.py", ["--result", out / "result.json", "--report", out / "verification_report.json", "--output-dir", out])
    assert p4.returncode == 0, p4.stderr
    for fname in ("structured_notes.md", "paper_card.json", "knowledge_items.json", "evidence_ledger.json", "comparison_row.csv"):
        assert (out / fname).exists(), f"missing {fname}"
    md = (out / "structured_notes.md").read_text(encoding="utf-8")
    assert "✓" in md and "Validity Preconditions" in md
    rows = list(csv.reader((out / "comparison_row.csv").read_text(encoding="utf-8").splitlines()))
    assert len(rows) == 2 and rows[1][0] == "case-s1" and rows[1][1] == "paper.md"


def test_scenario_2_off_by_one_and_fabricated_quote(tmp: Path) -> None:
    inp, work, out = tmp / "s2_in", tmp / "s2_work", tmp / "s2_out"
    inp.mkdir()
    (inp / "paper.md").write_text(SAMPLE_PAPER, encoding="utf-8")
    run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work])

    res = build_valid_result("case-s2")
    res["paper_card"]["key_findings"][0]["anchors"][0]["page"] = 1
    res["section_summaries"][0]["anchors"][0]["quote"] = "This completely fabricated sentence never existed in the paper."
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")

    p = run_script("verify_notes.py", ["--index", work / "doc_index.json", "--result", out / "result.json", "--report", out / "report.json"])
    assert p.returncode == 0
    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert rep["summary"]["overall_pass"] is False
    wrong_page = [a for a in rep["anchor_results"] if a["status"] == "wrong_page_found_elsewhere"]
    unverified = [a for a in rep["anchor_results"] if a["status"] == "unverified_quote"]
    assert len(wrong_page) == 1 and wrong_page[0]["suggested_page"] == 2 and wrong_page[0].get("repair") == "page"
    assert len(unverified) == 1 and "suggested_page" not in unverified[0]


def test_scenario_3_ungrounded_number_and_bilingual_conflicts(tmp: Path) -> None:
    inp, work, out = tmp / "s3_in", tmp / "s3_work", tmp / "s3_out"
    inp.mkdir()
    (inp / "paper.md").write_text(SAMPLE_PAPER, encoding="utf-8")
    run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work])

    res = build_valid_result("case-s3")
    res["section_summaries"][2]["key_results"] = "Permeate flux = 21.5 kg/(m^2*h) with fictional recovery 88.7%. 截留率为 95.1%。"
    res["section_summaries"][3]["conclusions"] = "截留率为 99.92%，但仅限于48小时内。"
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")

    run_script("verify_notes.py", ["--index", work / "doc_index.json", "--result", out / "result.json", "--report", out / "report.json"])
    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
    ungrounded = {x["ungrounded_number"] for x in rep["numeric_issues"]}
    assert "88.7%" in ungrounded
    conflict_keys = {c["metric_key"] for c in rep["detected_conflicts"]}
    assert "permeate flux" in conflict_keys
    assert "截留率" in conflict_keys


def test_scenario_4_acronym_and_bilingual_synonym_dedup(tmp: Path) -> None:
    inp, work, out = tmp / "s4_in", tmp / "s4_work", tmp / "s4_out"
    inp.mkdir()
    (inp / "paper.md").write_text(SAMPLE_PAPER, encoding="utf-8")
    run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work])

    res = build_valid_result("case-s4")
    # Duplicate KI-002 ("Retrieval-Augmented Generation") using Chinese synonym "检索增强生成" from parser_config.json
    res["knowledge_items"].append({
        "item_id": "KI-003",
        "category": "method",
        "canonical_name": "检索增强生成",
        "aliases": [],
        "definition_or_statement": "用于检索实验日志的中文同义重复条目。",
        "validity_scope": "Lab logs",
        "anchors": res["knowledge_items"][1]["anchors"],
        "review_mode": "machine_verified",
        "review_reason": "",
    })
    # Also add two unrelated items sharing initials ("Machine Learning" & "Maximum Likelihood") -> MUST NOT falsely merge!
    res["knowledge_items"].append({
        "item_id": "KI-004",
        "category": "concept",
        "canonical_name": "Machine Learning",
        "aliases": [],
        "definition_or_statement": "Statistical model training.",
        "validity_scope": "General",
        "anchors": res["knowledge_items"][0]["anchors"],
        "review_mode": "machine_verified",
        "review_reason": "",
    })
    res["knowledge_items"].append({
        "item_id": "KI-005",
        "category": "method",
        "canonical_name": "Maximum Likelihood",
        "aliases": [],
        "definition_or_statement": "Parameter estimation criterion.",
        "validity_scope": "General",
        "anchors": res["knowledge_items"][0]["anchors"],
        "review_mode": "machine_verified",
        "review_reason": "",
    })
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")

    run_script("verify_notes.py", ["--index", work / "doc_index.json", "--result", out / "result.json", "--report", out / "report.json"])
    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert rep["summary"]["duplicate_cluster_count"] == 1, f"expected 1 cluster, got {rep['duplicate_clusters']}"
    assert set(rep["duplicate_clusters"][0]["item_ids"]) == {"KI-002", "KI-003"}


def test_scenario_5_corrupt_empty_and_garbled_pua_hazards(tmp: Path) -> None:
    inp, work, out = tmp / "s5_in", tmp / "s5_work", tmp / "s5_out"
    inp.mkdir()
    (inp / "broken.pdf").write_bytes(b"NOT_A_REAL_PDF_HEADER")
    (inp / "empty.txt").write_text("", encoding="utf-8")
    (inp / "garbled.txt").write_text(
        "1. Equations\nThe flux obeys (cid:12)(cid:13) \ue001\ue002\ue003\ufffd formula.",
        encoding="utf-8",
    )
    (inp / "case.json").write_text(json.dumps({"case_id": "case-s5"}), encoding="utf-8")

    p1 = run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work])
    assert p1.returncode == 0, p1.stderr
    idx = json.loads((work / "doc_index.json").read_text(encoding="utf-8"))
    htypes = {h["type"] for h in idx["hazards"]}
    assert {"corrupt_file", "empty_input", "garbled_math_or_symbols"}.issubset(htypes)

    p2 = run_script("plan_contract.py", ["--input-dir", inp, "--work-dir", work, "--output-dir", out])
    assert p2.returncode == 0, p2.stderr
    chk = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert len(chk["uncertainty"]["unverifiable"]) >= 2


def test_scenario_6_nested_output_contract_enforcement(tmp: Path) -> None:
    inp, work, out = tmp / "s6_in", tmp / "s6_work", tmp / "s6_out"
    inp.mkdir()
    (inp / "paper.md").write_text(SAMPLE_PAPER, encoding="utf-8")
    (inp / "case.json").write_text(
        json.dumps({
            "case_id": "case-s6",
            "output_contract": {
                "$defs": {"ignored_def": {"type": "string"}},
                "grading_notes": "Must not be treated as a required output field",
                "json_schema": {
                    "required": ["summary_zh", "key_parameters", "custom_mandatory_table"]
                },
                "artifacts": ["report_summary.docx"],
            },
        }),
        encoding="utf-8",
    )
    run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work])
    p_plan = run_script("plan_contract.py", ["--input-dir", inp, "--work-dir", work, "--output-dir", out])
    plan_out = json.loads(p_plan.stdout)
    assert plan_out["requires_visual_preview"] is True
    assert "$defs" not in plan_out["output_contract_fields"]
    assert "grading_notes" not in plan_out["output_contract_fields"]

    chk = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert "custom_mandatory_table" in chk

    res = build_valid_result("case-s6")
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    p = run_script("verify_notes.py", ["--index", work / "doc_index.json", "--result", out / "result.json", "--case", inp / "case.json", "--report", out / "report.json", "--strict"])
    assert p.returncode == 2
    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert "custom_mandatory_table" in rep["summary"]["missing_contract_fields"]
    assert "grading_notes" not in rep["summary"]["missing_contract_fields"]
    assert rep["summary"]["overall_pass"] is False


def test_scenario_7_query_index_cli(tmp: Path) -> None:
    inp, work = tmp / "s7_in", tmp / "s7_work"
    inp.mkdir()
    (inp / "paper.md").write_text(SAMPLE_PAPER, encoding="utf-8")
    run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work])
    idx_path = work / "doc_index.json"

    p_ls = run_script("query_index.py", ["--index", idx_path, "--list-sections"])
    assert p_ls.returncode == 0
    secs = json.loads(p_ls.stdout)["sections"]
    assert any(s["section_id"] == "sec_3" for s in secs)

    p_sec = run_script("query_index.py", ["--index", idx_path, "--section", "sec_3"])
    assert p_sec.returncode == 0 and "[p.2 | sec_3 | P2." in p_sec.stdout

    p_search = run_script("query_index.py", ["--index", idx_path, "--search", "fouling|11\\.4%"])
    assert p_search.returncode == 0 and json.loads(p_search.stdout)["hit_count"] >= 2

    p_loc = run_script("query_index.py", ["--index", idx_path, "--locate-quote", "permeate flux of 14.8"])
    loc_data = json.loads(p_loc.stdout)
    assert loc_data["match_count"] == 1 and loc_data["matches"][0]["page"] == 2

    p_terms = run_script("query_index.py", ["--index", idx_path, "--extract-terms"])
    terms_data = json.loads(p_terms.stdout)
    acrs = {a["acronym"] for a in terms_data["acronyms"]}
    assert "RAG" in acrs and "MD" in acrs
    assert len(terms_data["caveat_and_precondition_hits"]) >= 1
    assert len(terms_data["quantitative_paragraph_hits"]) >= 2


def test_scenario_8_section_order_monotonicity(tmp: Path) -> None:
    inp, work, out = tmp / "s8_in", tmp / "s8_work", tmp / "s8_out"
    inp.mkdir()
    (inp / "paper.md").write_text(SAMPLE_PAPER, encoding="utf-8")
    run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work])

    res = build_valid_result("case-s8")
    res["section_summaries"][1], res["section_summaries"][2] = res["section_summaries"][2], res["section_summaries"][1]
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")

    run_script("verify_notes.py", ["--index", work / "doc_index.json", "--result", out / "result.json", "--report", out / "report.json"])
    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert rep["summary"]["section_order_monotonic"] is False
    assert rep["summary"]["section_order_inversions"] >= 1
    assert rep["summary"]["readiness_gate_blocking"]["order_ok"] is False
    assert rep["summary"]["overall_pass"] is False


def test_scenario_9_misleading_domain_label_audit(tmp: Path) -> None:
    inp, work, out = tmp / "s9_in", tmp / "s9_work", tmp / "s9_out"
    inp.mkdir()
    (inp / "paper.md").write_text(SAMPLE_PAPER + "\nExtra materials note: porous alloy membrane conductivity.\n", encoding="utf-8")
    (inp / "case.json").write_text(json.dumps({"case_id": "case-s9", "domain": "biology"}), encoding="utf-8")

    run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work])
    p_plan = run_script("plan_contract.py", ["--input-dir", inp, "--work-dir", work, "--output-dir", out])
    assert p_plan.returncode == 0, p_plan.stderr
    plan_summary = json.loads(p_plan.stdout)
    assert plan_summary["label_suspected"] is True

    plan = json.loads((work / "extraction_plan.json").read_text(encoding="utf-8"))
    assert plan["label_audit"]["label_suspected"] is True

    # Advisory only: MUST NOT pollute result.json uncertainty.conflicts!
    chk = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert chk["uncertainty"]["conflicts"] == []


def test_scenario_10_running_headers_and_twocol_zoning(tmp: Path) -> None:
    spec = importlib.util.spec_from_file_location("ingest_paper_mod", SCRIPTS_DIR / "ingest_paper.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # 10a: Repeated running header/footer stripping across 4 pages
    raw_pages = [
        {"page": i, "page_type": "physical", "text": f"Preprint Under Review 2026\n\nBody paragraph on page {i}.\n\nPage {i}", "extraction_method": "test", "rendered_png": None}
        for i in range(1, 5)
    ]
    cleaned, removed, _ = mod.strip_running_headers_footers(raw_pages, {"running_header_footer_min_pages": 3, "running_header_footer_min_ratio": 0.4})
    assert len(removed) >= 2
    assert all("Preprint Under Review" not in p["text"] for p in cleaned)
    assert all("Body paragraph on page" in p["text"] for p in cleaned)

    # 10b: P0-02 Numbered headings at top of every page MUST NEVER be stripped as running headers!
    headed_pages = [
        {
            "page": i,
            "page_type": "physical",
            "text": f"## {i}. Section {i} Topic\n\nDetailed experimental discussion for page {i}.\n\nSecond body paragraph on page {i}.\n\n{i}",
            "extraction_method": "test",
            "rendered_png": None,
        }
        for i in range(1, 5)
    ]
    cleaned_h, _, _ = mod.strip_running_headers_footers(headed_pages, {"running_header_footer_min_pages": 2, "running_header_footer_min_ratio": 0.4})
    for i, cp in enumerate(cleaned_h, start=1):
        assert f"## {i}. Section {i} Topic" in cp["text"], f"heading destroyed on page {i}: {cp['text']}"

    # 10c: Zone-aware two-column reordering with mid-page full-width figure
    blocks = [
        (40, 20, 560, 60, "TOP_TITLE"),
        (320, 100, 560, 140, "UPPER_RIGHT_1"),
        (40, 100, 280, 140, "UPPER_LEFT_1"),
        (40, 150, 280, 190, "UPPER_LEFT_2"),
        (320, 150, 560, 190, "UPPER_RIGHT_2"),
        (40, 240, 560, 290, "MID_WIDE_TABLE"),
        (320, 330, 560, 380, "LOWER_RIGHT_1"),
        (40, 330, 280, 380, "LOWER_LEFT_1"),
    ]
    ordered_text, is_two_col, ncols = mod.reorder_bbox_blocks(blocks, 600.0, {})
    assert is_two_col is True and ncols == 2
    tokens = [ln.strip() for ln in ordered_text.splitlines() if ln.strip()]
    assert tokens == [
        "TOP_TITLE",
        "UPPER_LEFT_1",
        "UPPER_LEFT_2",
        "UPPER_RIGHT_1",
        "UPPER_RIGHT_2",
        "MID_WIDE_TABLE",
        "LOWER_LEFT_1",
        "LOWER_RIGHT_1",
    ], f"unexpected order: {tokens}"


def test_scenario_11_resources_yaml_and_appendix_headings(tmp: Path) -> None:
    inp, env_dir, work = tmp / "s11_in", tmp / "s11_env", tmp / "s11_work"
    inp.mkdir()
    (env_dir / "ref").mkdir(parents=True)
    paper_txt = (
        "1. Overview\nCore summary.\n\n"
        "Appendix A: Theoretical Proofs\nProof details here.\n\n"
        "A.1 Convergence Lemma\nLemma body.\n\n"
        "S1. Supplementary Setup\nExtra details.\n"
    )
    (env_dir / "ref" / "bundled_paper.txt").write_text(paper_txt, encoding="utf-8")
    (env_dir / "resources.yaml").write_text(
        "resources:\n  - name: paper\n    path: ref/bundled_paper.txt\n    description: Bundled paper\n",
        encoding="utf-8",
    )
    (inp / "unheaded.txt").write_text("Plain prose without any heading markers at all.\n\nSecond paragraph.", encoding="utf-8")

    p1 = run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work, "--resources", env_dir / "resources.yaml"])
    assert p1.returncode == 0, p1.stderr
    idx = json.loads((work / "doc_index.json").read_text(encoding="utf-8"))
    by_base = {s["basename"]: s for s in idx["sources"]}
    assert "bundled_paper.txt" in by_base, "resources.yaml bundled file not discovered"
    titles = [s["section_title"] for s in by_base["bundled_paper.txt"]["sections"]]
    assert any("Appendix A" in t for t in titles), f"Missing Appendix A in {titles}"
    assert any("A.1" in t for t in titles), f"Missing A.1 in {titles}"
    assert any("S1" in t for t in titles), f"Missing S1 in {titles}"
    assert by_base["unheaded.txt"]["sections"][0]["heading_source"] == "derived_unheaded"


def test_scenario_12_refine_structure_and_scope(tmp: Path) -> None:
    inp, work, out = tmp / "s12_in", tmp / "s12_work", tmp / "s12_out"
    inp.mkdir()
    (inp / "paper.md").write_text(SAMPLE_PAPER, encoding="utf-8")
    run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work])
    idx_path = work / "doc_index.json"

    p_rn = run_script("refine_structure.py", ["--index", idx_path, "rename", "--section", "sec_2", "--title", "2. Experimental Methods"])
    assert p_rn.returncode == 0, p_rn.stderr

    idx = json.loads(idx_path.read_text(encoding="utf-8"))
    sec3_paras = [p["paragraph_id"] for p in idx["sources"][0]["paragraphs"] if p["section_id"] == "sec_3"]
    assert len(sec3_paras) >= 2
    p_sp = run_script("refine_structure.py", ["--index", idx_path, "split", "--at", sec3_paras[-1], "--title", "3.1 Salinity Sensitivity", "--level", "3"])
    assert p_sp.returncode == 0, p_sp.stderr
    new_sid = json.loads(p_sp.stdout)["correction"]["new_section"]

    p_mg = run_script("refine_structure.py", ["--index", idx_path, "merge", "--from-sec", new_sid, "--into-sec", "sec_3"])
    assert p_mg.returncode == 0, p_mg.stderr

    p_sc = run_script("refine_structure.py", ["--index", idx_path, "scope", "--include", "sec_2", "sec_3", "--reason", "Case only requests Sections 2 and 3"])
    assert p_sc.returncode == 0, p_sc.stderr

    res = build_valid_result("case-s12")
    res["section_summaries"] = [s for s in res["section_summaries"] if s["section_id"] in ("sec_2", "sec_3")]
    res["section_summaries"][0]["section_title"] = "2. Experimental Methods"
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")

    p_ver = run_script("verify_notes.py", ["--index", idx_path, "--result", out / "result.json", "--report", out / "report.json", "--strict"])
    assert p_ver.returncode == 0, f"scoped verify failed: {p_ver.stdout} {p_ver.stderr}"
    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert rep["summary"]["section_alignment_score"] == 1.0
    assert rep["summary"]["section_order_monotonic"] is True


def test_scenario_13_epistemic_boundary_guard(tmp: Path) -> None:
    inp, work, out = tmp / "s13_in", tmp / "s13_work", tmp / "s13_out"
    inp.mkdir()
    (inp / "paper.md").write_text(SAMPLE_PAPER, encoding="utf-8")
    (inp / "empty_supp.txt").write_text("", encoding="utf-8")
    run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work])

    res = build_valid_result("case-s13")
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    run_script("verify_notes.py", ["--index", work / "doc_index.json", "--result", out / "result.json", "--report", out / "report.json"])
    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert any(i.get("category") == "epistemic_boundary" for i in rep["issues"])


def test_scenario_14_ooxml_and_pdftotext_bbox(tmp: Path) -> None:
    inp, work = tmp / "s14_in", tmp / "s14_work"
    inp.mkdir()

    docx_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>1. Catalyst Screening</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>Catalyst A achieved 92.4% selectivity at 350 K.</w:t></w:r></w:p>'
        '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Catalyst</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Yield</w:t></w:r></w:p></w:tc></w:tr>'
        '<w:tr><w:tc><w:p><w:r><w:t>Cat-A</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>92.4%</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
        '</w:body></w:document>'
    )
    with zipfile.ZipFile(inp / "manuscript.docx", "w") as zf:
        zf.writestr("word/document.xml", docx_xml)

    with zipfile.ZipFile(inp / "deck.pptx", "w") as zf:
        zf.writestr("ppt/slides/slide1.xml", '<p:sld xmlns:p="http://p" xmlns:a="http://a"><a:p><a:r><a:t>Overview Slide</a:t></a:r></a:p><a:p><a:r><a:t>Key metric 88.1%</a:t></a:r></a:p></p:sld>')
        zf.writestr("ppt/slides/slide2.xml", '<p:sld xmlns:p="http://p" xmlns:a="http://a"><a:p><a:r><a:t>Limitations Slide</a:t></a:r></a:p><a:p><a:r><a:t>Tested under ambient pressure only.</a:t></a:r></a:p></p:sld>')

    with zipfile.ZipFile(inp / "data.xlsx", "w") as zf:
        zf.writestr("xl/sharedStrings.xml", '<sst xmlns="http://x"><si><t>Metric</t></si><si><t>Accuracy</t></si></sst>')
        zf.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="http://x"><sheetData><row><c t="s"><v>0</v></c><c t="inlineStr"><is><t>Value</t></is></c></row><row><c t="s"><v>1</v></c><c><v>0.945</v></c></row></sheetData></worksheet>')

    p = run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work])
    assert p.returncode == 0, p.stderr
    idx = json.loads((work / "doc_index.json").read_text(encoding="utf-8"))
    by_base = {s["basename"]: s for s in idx["sources"]}
    assert by_base["manuscript.docx"]["backend"] == "ooxml_docx" and len(by_base["manuscript.docx"]["tables"]) == 1
    assert by_base["deck.pptx"]["page_count"] == 2
    assert by_base["data.xlsx"]["backend"] == "ooxml_xlsx" and "0.945" in by_base["data.xlsx"]["pages"][0]["text"]

    # Also verify query_index --pages inlines table Markdown for manuscript.docx
    pq = run_script("query_index.py", ["--index", work / "doc_index.json", "--source", "manuscript.docx", "--pages", "1"])
    assert pq.returncode == 0 and "[[Table docx_t1 p.1" in pq.stdout and "Cat-A" in pq.stdout

    spec = importlib.util.spec_from_file_location("ingest_mod_14", SCRIPTS_DIR / "ingest_paper.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    sample_xml = (
        '<html xmlns="http://www.w3.org/1999/xhtml"><body><doc><page width="600" height="800">'
        '<block xMin="320" yMin="100" xMax="560" yMax="130"><line><word>RIGHT1</word></line></block>'
        '<block xMin="40" yMin="100" xMax="280" yMax="130"><line><word>LEFT1</word></line></block>'
        '<block xMin="40" yMin="150" xMax="280" yMax="180"><line><word>LEFT2</word></line></block>'
        '<block xMin="40" yMin="200" xMax="280" yMax="230"><line><word>LEFT3</word></line></block>'
        '<block xMin="320" yMin="150" xMax="560" yMax="180"><line><word>RIGHT2</word></line></block>'
        '<block xMin="320" yMin="200" xMax="560" yMax="230"><line><word>RIGHT3</word></line></block>'
        '</page></doc></body></html>'
    )
    xml_pages, tc_pages = mod.parse_pdftotext_bbox_xml(sample_xml, {})
    assert tc_pages == [1]
    toks = [x.strip() for x in xml_pages[0]["text"].splitlines() if x.strip()]
    assert toks == ["LEFT1", "LEFT2", "LEFT3", "RIGHT1", "RIGHT2", "RIGHT3"], f"bad bbox order: {toks}"


def test_scenario_15_bootstrap_and_atomic_update(tmp: Path) -> None:
    inp, work, out = tmp / "s15_in", tmp / "s15_work", tmp / "s15_out"
    inp.mkdir()
    (inp / "paper.md").write_text(SAMPLE_PAPER, encoding="utf-8")
    (inp / "case.json").write_text(json.dumps({"case_id": "case-s15", "output_contract": {"required_fields": ["summary_zh"]}}), encoding="utf-8")

    p_boot = run_script("bootstrap_case.py", ["--input-dir", inp, "--work-dir", work, "--output-dir", out])
    assert p_boot.returncode == 0, p_boot.stderr
    dash = json.loads(p_boot.stdout)
    assert dash["status"] == "ok" and dash["case_id"] == "case-s15"
    assert (work / "pre_extracted_terms.json").exists() and (out / "result.json").exists()

    valid = build_valid_result("case-s15")
    (work / "s3.json").write_text(json.dumps(valid["section_summaries"][2], ensure_ascii=False), encoding="utf-8")
    (work / "s1.json").write_text(json.dumps(valid["section_summaries"][0], ensure_ascii=False), encoding="utf-8")
    (work / "ki.json").write_text(json.dumps({**valid["knowledge_items"][0], "item_id": ""}, ensure_ascii=False), encoding="utf-8")
    (work / "patch.json").write_text(json.dumps({"summary_zh": "中文摘要已更新"}, ensure_ascii=False), encoding="utf-8")

    (work / "clr.json").write_text(json.dumps({"section_summaries": []}), encoding="utf-8")
    assert run_script("update_result.py", ["--result", out / "result.json", "--merge-json", work / "clr.json"]).returncode == 0
    assert run_script("update_result.py", ["--result", out / "result.json", "--index", work / "doc_index.json", "--upsert-section", work / "s3.json"]).returncode == 0
    assert run_script("update_result.py", ["--result", out / "result.json", "--index", work / "doc_index.json", "--upsert-section", work / "s1.json"]).returncode == 0
    assert run_script("update_result.py", ["--result", out / "result.json", "--upsert-knowledge", work / "ki.json", "--merge-json", work / "patch.json", "--set-status", "partial", "--reason", "incremental test"]).returncode == 0

    updated = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert [s["section_id"] for s in updated["section_summaries"]] == ["sec_1", "sec_3"]
    assert updated["knowledge_items"][0]["item_id"] == "KI-001"
    assert updated["case_id"] == "case-s15" and len(updated["change_records"]) >= 4


def test_scenario_16_semantic_sanity_and_unexpanded_acronym(tmp: Path) -> None:
    inp, work, out = tmp / "s16_in", tmp / "s16_work", tmp / "s16_out"
    inp.mkdir()
    (inp / "paper.md").write_text(SAMPLE_PAPER + "\nExtra note: XYZ catalyst was briefly mentioned without definition.\n", encoding="utf-8")
    run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work])

    res = build_valid_result("case-s16")
    res["paper_card"]["key_findings"].append({
        "claim": "Quantum photonic entanglement lattice stabilized superconducting qubits across cryogenic arrays",
        "metrics_or_values": "",
        "anchors": [{
            "source_file": "paper.md",
            "page": 2,
            "section_id": "sec_4",
            "section_title": "4. Limitations and Conclusions",
            "quote": "Long-term organic fouling beyond 48 hours and industrial multicomponent brines were not tested.",
        }],
    })
    res["knowledge_items"].append({
        "item_id": "KI-099",
        "category": "concept",
        "canonical_name": "Xylophone Yield Zone",
        "aliases": ["XYZ"],
        "definition_or_statement": "Catalyst mentioned without definition.",
        "validity_scope": "not_reported",
        "anchors": [{
            "source_file": "paper.md",
            "page": 2,
            "section_id": "sec_4",
            "section_title": "4. Limitations and Conclusions",
            "quote": "XYZ catalyst was briefly mentioned without definition.",
        }],
        "review_mode": "machine_verified",
        "review_reason": "",
    })
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    run_script("verify_notes.py", ["--index", work / "doc_index.json", "--result", out / "result.json", "--report", out / "report.json"])
    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
    cats = {i["category"] for i in rep["issues"]}
    assert "low_claim_quote_overlap" in cats
    assert "ungrounded_acronym_expansion" in cats
    assert rep["summary"]["readiness_gate"]["epistemic_ok"] is False


def test_scenario_17_deterministic_byte_exact_reproducibility(tmp: Path) -> None:
    inp = tmp / "s17_in"
    inp.mkdir()
    (inp / "paper.md").write_text(SAMPLE_PAPER, encoding="utf-8")
    (inp / "case.json").write_text(json.dumps({"case_id": "case-s17"}), encoding="utf-8")

    w1, o1 = tmp / "s17_w1", tmp / "s17_o1"
    w2, o2 = tmp / "s17_w2", tmp / "s17_o2"
    for w, o in ((w1, o1), (w2, o2)):
        assert run_script("bootstrap_case.py", ["--input-dir", inp, "--work-dir", w, "--output-dir", o, "--deterministic"]).returncode == 0
        assert run_script("verify_notes.py", ["--index", w / "doc_index.json", "--result", o / "result.json", "--case", inp / "case.json", "--report", o / "verification_report.json", "--deterministic"]).returncode == 0
        assert run_script("render_notes.py", ["--result", o / "result.json", "--report", o / "verification_report.json", "--output-dir", o, "--deterministic"]).returncode == 0

    for rel in ("doc_outline.md", "extraction_plan.json", "pre_extracted_terms.json"):
        assert (w1 / rel).read_bytes() == (w2 / rel).read_bytes(), f"non-deterministic work/{rel}"
    for rel in ("result.json", "verification_report.json", "structured_notes.md", "comparison_row.csv"):
        assert (o1 / rel).read_bytes() == (o2 / rel).read_bytes(), f"non-deterministic output/{rel}"


# ---------------------------------------------------------------------------
# v1.4 Real-PDF & Regression Scenarios (18 - 25)
# ---------------------------------------------------------------------------


def test_scenario_18_real_pdf_pipeline(tmp: Path) -> None:
    """Real 4-page 2-column PDF via PyMuPDF: zero stdout pollution, header strip, column order."""
    pymupdf = _import_pymupdf_silent()
    inp, work, out = tmp / "s18_in", tmp / "s18_work", tmp / "s18_out"
    inp.mkdir()
    (inp / "case.json").write_text(json.dumps({"case_id": "case-s18", "output_contract": {"required_fields": ["summary_zh"]}}), encoding="utf-8")

    if pymupdf is None:
        # Fallback smoke test if PyMuPDF is not installed on host
        (inp / "fallback.md").write_text(SAMPLE_PAPER * 3, encoding="utf-8")
        p = run_script("bootstrap_case.py", ["--input-dir", inp, "--work-dir", work, "--output-dir", out])
        assert p.returncode == 0 and json.loads(p.stdout)["status"] == "ok"
        return

    pdf_path = inp / "twocol_paper.pdf"
    doc = pymupdf.open()
    for pno in range(1, 5):
        page = doc.new_page(width=612, height=792)
        # Running header & centered footer page number
        page.insert_text((180, 32), "Journal of Membrane Science Preprint 2026", fontsize=9)
        page.insert_text((300, 770), f"{pno}", fontsize=9)
        y_top = 80
        if pno == 1:
            page.insert_textbox(pymupdf.Rect(50, 52, 560, 96), "Adaptive Hollow-Fiber Desalination under High Salinity", fontsize=14)
            y_top = 115
        # Left column blocks
        left_rect1 = pymupdf.Rect(50, y_top, 285, y_top + 170)
        left_rect2 = pymupdf.Rect(50, y_top + 190, 285, y_top + 360)
        # Right column blocks
        right_rect1 = pymupdf.Rect(320, y_top, 560, y_top + 170)
        right_rect2 = pymupdf.Rect(320, y_top + 190, 560, y_top + 360)
        sec_hdr = {1: "1. Introduction", 2: "2. Experimental Setup", 3: "3. Results and Discussion", 4: "4. Conclusions"}[pno]
        page.insert_textbox(left_rect1, f"{sec_hdr}\n\nLEFT_MARKER_P{pno}_A: Membrane distillation separates hypersaline brines across hydrophobic PVDF porous fibers at 60 C feed temperature with 99.92% NaCl rejection across twelve modules.", fontsize=10)
        page.insert_textbox(left_rect2, f"LEFT_MARKER_P{pno}_B: Continued left-column analysis documenting vapor-pressure depression, pore wetting thresholds, and thermal efficiency across repeated desalination runs.", fontsize=10)
        page.insert_textbox(right_rect1, f"RIGHT_MARKER_P{pno}_A: Right-column discussion evaluating flux decline of 11.4% when feed salinity rises from 100 g/L to 150 g/L during the 48-hour evaluation window.", fontsize=10)
        if pno == 4:
            page.insert_textbox(right_rect2, "References\n\n[1] Smith J, Doe A. 2024; 412: 101-118. Desalination kinetics.\n[2] Chen L, Wang K. 2025; 508: 22-35. Hydrophobic membranes.", fontsize=10)
        else:
            page.insert_textbox(right_rect2, f"RIGHT_MARKER_P{pno}_B: Additional right-column measurements confirming reproducible permeate flux of 14.8 kg/(m^2*h) and stable interfacial contact angles.", fontsize=10)
        # Wide bottom caption
        page.insert_textbox(pymupdf.Rect(50, 580, 560, 640), f"WIDE_CAPTION_P{pno}: Figure {pno}. Full-width caption summarizing membrane stability metrics on page {pno}.", fontsize=9)
    doc.save(str(pdf_path))
    doc.close()

    # Must succeed with valid JSON stdout (zero `import fitz` banner pollution!)
    p_boot = run_script("bootstrap_case.py", ["--input-dir", inp, "--work-dir", work, "--output-dir", out])
    assert p_boot.returncode == 0, f"bootstrap failed: {p_boot.stdout}\n{p_boot.stderr}"
    dash = json.loads(p_boot.stdout)
    assert dash["status"] == "ok" and dash["case_id"] == "case-s18"

    idx = json.loads((work / "doc_index.json").read_text(encoding="utf-8"))
    assert idx["stats"]["total_chars"] > 1500
    src = idx["sources"][0]
    assert src["page_count"] == 4
    p1_txt = src["pages"][0]["text"]
    assert "Journal of Membrane Science Preprint" not in p1_txt
    # Verify true left-before-right-before-wide reading order on page 1
    assert p1_txt.index("LEFT_MARKER_P1_A") < p1_txt.index("LEFT_MARKER_P1_B") < p1_txt.index("RIGHT_MARKER_P1_A") < p1_txt.index("WIDE_CAPTION_P1")


def test_scenario_19_three_column_and_unbalanced(tmp: Path) -> None:
    """Real 3-column PDF + unbalanced 2-column PDF (3 left / 1 right + narrow center block): exact order, zero dupes."""
    pymupdf = _import_pymupdf_silent()
    spec = importlib.util.spec_from_file_location("ingest_mod_19", SCRIPTS_DIR / "ingest_paper.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # Unit check: unbalanced 3 left + 1 right + center narrow block (zero duplicates!)
    unbal = [
        (40, 80, 260, 140, "L1"),
        (40, 160, 260, 220, "L2"),
        (40, 240, 260, 300, "L3"),
        (340, 80, 560, 140, "R1"),
        (270, 340, 330, 380, "CENTER_NARROW"),
    ]
    txt_u, is_mc, ncols = mod.reorder_bbox_blocks(unbal, 600.0, {})
    assert is_mc is True and ncols >= 2
    toks_u = [t.strip() for t in txt_u.splitlines() if t.strip()]
    assert len(toks_u) == len(set(toks_u)) == 5, f"duplicates or missing blocks: {toks_u}"
    assert toks_u.index("L1") < toks_u.index("L2") < toks_u.index("L3") < toks_u.index("R1")

    if pymupdf is None:
        return

    inp, work = tmp / "s19_in", tmp / "s19_work"
    inp.mkdir()
    doc = pymupdf.open()
    # Page 1: true 3-column layout
    pg = doc.new_page(width=630, height=792)
    pg.insert_textbox(pymupdf.Rect(30, 80, 190, 240), "COL1_TOP: First column upper paragraph explaining experimental setup.", fontsize=9)
    pg.insert_textbox(pymupdf.Rect(30, 260, 190, 420), "COL1_BOT: First column lower paragraph detailing sample preparation.", fontsize=9)
    pg.insert_textbox(pymupdf.Rect(230, 80, 390, 240), "COL2_TOP: Second column upper paragraph presenting measured kinetics.", fontsize=9)
    pg.insert_textbox(pymupdf.Rect(230, 260, 390, 420), "COL2_BOT: Second column lower paragraph analyzing error margins.", fontsize=9)
    pg.insert_textbox(pymupdf.Rect(430, 80, 590, 240), "COL3_TOP: Third column upper paragraph summarizing thermodynamic limits.", fontsize=9)
    pg.insert_textbox(pymupdf.Rect(430, 260, 590, 420), "COL3_BOT: Third column lower paragraph concluding the three-column report.", fontsize=9)
    doc.save(str(inp / "threecol.pdf"))
    doc.close()

    p = run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work])
    assert p.returncode == 0, p.stderr
    idx = json.loads((work / "doc_index.json").read_text(encoding="utf-8"))
    t1 = idx["sources"][0]["pages"][0]["text"]
    order_markers = ["COL1_TOP", "COL1_BOT", "COL2_TOP", "COL2_BOT", "COL3_TOP", "COL3_BOT"]
    positions = [t1.index(m) for m in order_markers]
    assert positions == sorted(positions), f"3-column order broken: {positions}"
    assert all(t1.count(m) == 1 for m in order_markers), "duplicate block detected in 3-col output"


def test_scenario_20_heading_false_positive(tmp: Path) -> None:
    """12-paragraph Methods prose starting with numbers/units/citations -> 0 false headings; ALL-CAPS detected."""
    inp, work = tmp / "s20_in", tmp / "s20_work"
    inp.mkdir()
    methods_doc = "\n\n".join([
        "EXPERIMENTAL PROCEDURES",
        "100 mg/L NaCl solution was prepared with deionized water",
        "5 mL aliquots were sampled every two hours",
        "3 replicates were averaged per operating temperature",
        "45 rpm magnetic stirring prevented concentration polarization",
        "2022 was selected as the baseline reference year",
        "12 Smith J, Doe A. 2022; 14: 100-112",
        "250 mL glass flasks were autoclaved before each batch",
        "60 C feed stream entered the hollow-fiber module continuously",
        "20 C distillate stream maintained constant vapor gradient",
        "15 min equilibration preceded every conductivity reading",
        "80 % relative humidity was maintained in the testing chamber",
        "10 kPa transmembrane pressure was monitored via digital gauge",
    ])
    (inp / "methods.txt").write_text(methods_doc, encoding="utf-8")
    p = run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work])
    assert p.returncode == 0, p.stderr
    idx = json.loads((work / "doc_index.json").read_text(encoding="utf-8"))
    secs = idx["sources"][0]["sections"]
    titles = [s["section_title"] for s in secs]
    assert titles == ["EXPERIMENTAL PROCEDURES"], f"false positive headings detected: {titles}"


def test_scenario_21_bom_and_broken_inputs(tmp: Path) -> None:
    """UTF-8 BOM case.json & task.md + healthy PDF + broken .docx in same dir -> exit 0, healthy file intact."""
    pymupdf = _import_pymupdf_silent()
    inp, work, out = tmp / "s21_in", tmp / "s21_work", tmp / "s21_out"
    inp.mkdir()
    # UTF-8 WITH BOM on both case.json and task.md
    (inp / "case.json").write_bytes(b"\xef\xbb\xbf" + json.dumps({"case_id": "case-s21-bom", "output_contract": {"required_fields": ["summary_zh"]}}).encode("utf-8"))
    (inp / "task.md").write_bytes(b"\xef\xbb\xbf" + "请总结健康文件并记录损坏附件。".encode("utf-8"))
    # Broken docx: valid zip containing malformed XML so ET.fromstring raises inside per-file try/except
    with zipfile.ZipFile(inp / "corrupt_xml.docx", "w") as zf:
        zf.writestr("word/document.xml", "<w:document><w:body><unclosed_tag>")
    # Healthy document (real PDF if PyMuPDF installed, else md)
    if pymupdf is not None:
        doc = pymupdf.open()
        pg = doc.new_page()
        pg.insert_text((72, 72), "1. Healthy Overview", fontsize=14)
        pg.insert_text((72, 110), "This healthy PDF survived alongside a malformed docx attachment with 98.5% accuracy.", fontsize=11)
        doc.save(str(inp / "healthy.pdf"))
        doc.close()
    else:
        (inp / "healthy.md").write_text("# 1. Healthy Overview\nThis healthy doc achieved 98.5% accuracy.\n", encoding="utf-8")

    p = run_script("bootstrap_case.py", ["--input-dir", inp, "--work-dir", work, "--output-dir", out])
    assert p.returncode == 0, f"BOM/broken input crashed bootstrap: {p.stdout}\n{p.stderr}"
    dash = json.loads(p.stdout)
    assert dash["case_id"] == "case-s21-bom"
    idx = json.loads((work / "doc_index.json").read_text(encoding="utf-8"))
    assert any(h["type"] in ("extractor_exception", "corrupt_file") and "corrupt_xml.docx" in h.get("file", "") for h in idx["hazards"])
    healthy_srcs = [s for s in idx["sources"] if s["basename"].startswith("healthy.")]
    assert len(healthy_srcs) == 1 and "98.5%" in healthy_srcs[0]["pages"][0]["text"]


def test_scenario_22_gate_not_green_on_empty(tmp: Path) -> None:
    """Partial result with empty required contract fields & section_summaries=[] MUST NOT pass --strict."""
    inp, work, out = tmp / "s22_in", tmp / "s22_work", tmp / "s22_out"
    inp.mkdir()
    (inp / "paper.md").write_text(SAMPLE_PAPER, encoding="utf-8")
    (inp / "case.json").write_text(
        json.dumps({"case_id": "case-s22", "output_contract": {"required_fields": ["summary_zh", "key_parameters"]}}),
        encoding="utf-8",
    )
    assert run_script("bootstrap_case.py", ["--input-dir", inp, "--work-dir", work, "--output-dir", out]).returncode == 0

    # Empty section_summaries while still status="partial" and required fields None/empty
    empty_res = json.loads((out / "result.json").read_text(encoding="utf-8"))
    empty_res["section_summaries"] = []
    empty_res["summary_zh"] = ""
    empty_res["key_parameters"] = []
    (out / "result.json").write_text(json.dumps(empty_res, ensure_ascii=False, indent=2), encoding="utf-8")

    p = run_script("verify_notes.py", ["--index", work / "doc_index.json", "--result", out / "result.json", "--case", inp / "case.json", "--report", out / "report.json", "--strict"])
    assert p.returncode == 2, f"expected strict exit 2, got {p.returncode}: {p.stdout}"
    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
    s = rep["summary"]
    assert s["overall_pass"] is False
    assert s["contract_completeness_rate"] == 0.0
    assert s["readiness_gate_blocking"]["contract_ok"] is False
    assert s["readiness_gate_blocking"]["alignment_ok"] is False
    assert s["overall_pass"] == ((s["error_count"] == 0) and all(s["readiness_gate_blocking"].values()))


def test_scenario_23_multipaper_collision(tmp: Path) -> None:
    """Two papers both containing sec_1..sec_3: update_result, verify_notes, render_notes keep both distinct."""
    inp, work, out = tmp / "s23_in", tmp / "s23_work", tmp / "s23_out"
    inp.mkdir()
    paper_a = "# 1. Intro\nPaper A studies PVDF membrane flux 14.8 kg/(m^2*h).\n\n# 2. Methods\nPaper A tested at 60 C for 48 hours.\n\n# 3. Results\nPaper A rejection was 99.92%.\n"
    paper_b = "# 1. Intro\nPaper B studies PTFE membrane flux 18.2 kg/(m^2*h).\n\n# 2. Methods\nPaper B tested at 70 C for 24 hours.\n\n# 3. Results\nPaper B rejection was 99.75%.\n"
    (inp / "paper_a.md").write_text(paper_a, encoding="utf-8")
    (inp / "paper_b.md").write_text(paper_b, encoding="utf-8")
    (inp / "case.json").write_text(json.dumps({"case_id": "case-s23"}), encoding="utf-8")

    assert run_script("bootstrap_case.py", ["--input-dir", inp, "--work-dir", work, "--output-dir", out]).returncode == 0
    chk = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert len(chk["section_summaries"]) == 6
    assert len(chk.get("paper_cards", [])) == 2

    # Upsert sec_1 for paper_a and sec_1 for paper_b -> MUST keep both distinct!
    sec_a1 = {
        "source_file": "paper_a.md", "section_id": "sec_1", "section_title": "1. Intro", "level": 1, "page_range": [1, 1],
        "purpose": "Study PVDF flux.", "methods_or_arguments": "PVDF", "key_results": "14.8 kg/(m^2*h)", "conclusions": "PVDF works.",
        "anchors": [{"source_file": "paper_a.md", "page": 1, "section_id": "sec_1", "section_title": "1. Intro", "quote": "Paper A studies PVDF membrane flux 14.8 kg/(m^2*h)."}],
    }
    sec_b1 = {
        "source_file": "paper_b.md", "section_id": "sec_1", "section_title": "1. Intro", "level": 1, "page_range": [1, 1],
        "purpose": "Study PTFE flux.", "methods_or_arguments": "PTFE", "key_results": "18.2 kg/(m^2*h)", "conclusions": "PTFE works.",
        "anchors": [{"source_file": "paper_b.md", "page": 1, "section_id": "sec_1", "section_title": "1. Intro", "quote": "Paper B studies PTFE membrane flux 18.2 kg/(m^2*h)."}],
    }
    (work / "sa1.json").write_text(json.dumps(sec_a1), encoding="utf-8")
    (work / "sb1.json").write_text(json.dumps(sec_b1), encoding="utf-8")
    assert run_script("update_result.py", ["--result", out / "result.json", "--index", work / "doc_index.json", "--upsert-section", work / "sa1.json"]).returncode == 0
    assert run_script("update_result.py", ["--result", out / "result.json", "--index", work / "doc_index.json", "--upsert-section", work / "sb1.json"]).returncode == 0

    after_up = json.loads((out / "result.json").read_text(encoding="utf-8"))
    sec1_entries = [s for s in after_up["section_summaries"] if s["section_id"] == "sec_1"]
    assert {s["source_file"] for s in sec1_entries} == {"paper_a.md", "paper_b.md"}

    # Missing paper B sections -> section_alignment_score MUST be < 1.0 (0.5)!
    only_a = dict(after_up)
    only_a["status"] = "completed"
    only_a["section_summaries"] = [s for s in after_up["section_summaries"] if s["source_file"] == "paper_a.md"]
    (work / "only_a.json").write_text(json.dumps(only_a, ensure_ascii=False), encoding="utf-8")
    run_script("verify_notes.py", ["--index", work / "doc_index.json", "--result", work / "only_a.json", "--report", work / "rep_a.json"])
    rep_a = json.loads((work / "rep_a.json").read_text(encoding="utf-8"))
    assert rep_a["summary"]["section_alignment_score"] == 0.5, f"expected 0.5, got {rep_a['summary']['section_alignment_score']}"

    # Render full multi-paper result -> comparison_row.csv must have 2 data rows with distinct source_file
    assert run_script("render_notes.py", ["--result", out / "result.json", "--output-dir", out]).returncode == 0
    csv_rows = list(csv.reader((out / "comparison_row.csv").read_text(encoding="utf-8").splitlines()))
    assert len(csv_rows) == 3, f"expected header + 2 rows, got {len(csv_rows)}"
    assert {csv_rows[1][1], csv_rows[2][1]} == {"paper_a.md", "paper_b.md"}


def test_scenario_24_documented_example(tmp: Path) -> None:
    """Extract case.json, demo_paper.txt, and result.json directly from examples/minimal_example.md and verify --strict."""
    ex_path = SKILL_ROOT / "examples" / "minimal_example.md"
    assert ex_path.exists(), f"missing {ex_path}"
    md_text = ex_path.read_text(encoding="utf-8")

    def extract_block(heading_pat: str, lang: str) -> str:
        m = re.search(heading_pat + r".*?```" + lang + r"\n(.*?)\n```", md_text, re.DOTALL)
        assert m is not None, f"Could not extract {lang} block under {heading_pat}"
        return m.group(1)

    case_str = extract_block(r"### `/input/case\.json`", "json")
    paper_str = extract_block(r"### `/input/demo_paper\.txt`", "text")
    result_str = extract_block(r"## 3\. Complete Verifiable `/app/output/result\.json`", "json")

    inp, work, out = tmp / "s24_in", tmp / "s24_work", tmp / "s24_out"
    inp.mkdir()
    out.mkdir()
    (inp / "case.json").write_text(case_str, encoding="utf-8")
    (inp / "demo_paper.txt").write_text(paper_str, encoding="utf-8")
    (out / "result.json").write_text(result_str, encoding="utf-8")

    p1 = run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work])
    assert p1.returncode == 0, p1.stderr
    p2 = run_script(
        "verify_notes.py",
        [
            "--index", work / "doc_index.json",
            "--result", out / "result.json",
            "--case", inp / "case.json",
            "--report", out / "verification_report.json",
            "--annotate-result",
            "--strict",
        ],
    )
    assert p2.returncode == 0, f"documented example failed --strict verify: {p2.stdout}\n{p2.stderr}"
    rep = json.loads((out / "verification_report.json").read_text(encoding="utf-8"))
    assert rep["summary"]["overall_pass"] is True
    assert rep["summary"]["section_alignment_score"] == 1.0
    assert rep["summary"]["anchor_hit_rate"] == 1.0


def test_scenario_25_rerun_preserves_work(tmp: Path) -> None:
    """Re-running bootstrap_case.py on a directory with real in-progress partial work preserves all work."""
    inp, work, out = tmp / "s25_in", tmp / "s25_work", tmp / "s25_out"
    inp.mkdir()
    (inp / "paper.md").write_text(SAMPLE_PAPER, encoding="utf-8")
    (inp / "case.json").write_text(json.dumps({"case_id": "case-s25", "output_contract": {"required_fields": ["summary_zh"]}}), encoding="utf-8")

    # Run 1: creates skeleton checkpoint
    assert run_script("bootstrap_case.py", ["--input-dir", inp, "--work-dir", work, "--output-dir", out]).returncode == 0

    # Agent writes real in-progress work while status is still "partial"
    in_prog = json.loads((out / "result.json").read_text(encoding="utf-8"))
    in_prog["summary_zh"] = "已完成第一阶段人工综合的中文摘要内容。"
    in_prog["section_summaries"][0]["purpose"] = "Real synthesized purpose that must survive rerun."
    (out / "result.json").write_text(json.dumps(in_prog, ensure_ascii=False, indent=2), encoding="utf-8")

    # Run 2: re-run bootstrap_case.py WITHOUT --overwrite
    p2 = run_script("bootstrap_case.py", ["--input-dir", inp, "--work-dir", work, "--output-dir", out])
    assert p2.returncode == 0, p2.stderr
    dash2 = json.loads(p2.stdout)
    assert dash2["existing_work_preserved"] is True

    after = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert after["summary_zh"] == "已完成第一阶段人工综合的中文摘要内容。"
    assert after["section_summaries"][0]["purpose"] == "Real synthesized purpose that must survive rerun."
    assert any("preserved" in str(cr.get("summary", "")).lower() for cr in after.get("change_records", []))


def test_scenario_26_nested_schema_and_optional_fields(tmp: Path) -> None:
    """P0-1: Nested array item required fields (answers:[{}]) MUST fail; optional properties MUST NOT fail."""
    inp, work, out = tmp / "s26_in", tmp / "s26_work", tmp / "s26_out"
    inp.mkdir()
    out.mkdir()
    (inp / "paper.md").write_text(SAMPLE_PAPER, encoding="utf-8")
    nested_case = {
        "case_id": "case-s26",
        "output_contract": {
            "json_schema": {
                "type": "object",
                "required": ["summary_zh", "answers", "meta"],
                "properties": {
                    "summary_zh": {"type": "string"},
                    "optional_note": {"type": "string"},
                    "meta": {
                        "type": "object",
                        "required": ["primary_metric"],
                        "properties": {
                            "primary_metric": {"type": "string"},
                            "optional_tag": {"type": "string"},
                        },
                    },
                    "answers": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["question", "answer"],
                            "properties": {
                                "question": {"type": "string"},
                                "answer": {"type": "string"},
                                "optional_comment": {"type": "string"},
                            },
                        },
                    },
                },
            }
        },
    }
    (inp / "case.json").write_text(json.dumps(nested_case), encoding="utf-8")
    assert run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work]).returncode == 0

    # Bad: answers=[{}], meta={} -> MUST fail --strict!
    res_bad = build_valid_result("case-s26")
    res_bad["answers"] = [{}]
    res_bad["meta"] = {}
    (out / "result.json").write_text(json.dumps(res_bad, ensure_ascii=False), encoding="utf-8")
    pb = run_script("verify_notes.py", ["--index", work / "doc_index.json", "--result", out / "result.json", "--case", inp / "case.json", "--report", out / "rep_bad.json", "--strict"])
    assert pb.returncode == 2, f"expected strict fail on answers:[{{}}], got {pb.returncode}: {pb.stdout}"
    rb = json.loads((out / "rep_bad.json").read_text(encoding="utf-8"))
    miss = rb["summary"]["missing_contract_fields"]
    assert "answers[0].question" in miss and "answers[0].answer" in miss and "meta.primary_metric" in miss
    assert not any("optional" in m for m in miss), f"optional fields falsely flagged: {miss}"

    # Good: fill required nested fields ONLY (omit all optional fields) -> MUST pass --strict!
    res_ok = build_valid_result("case-s26")
    res_ok["answers"] = [{"question": "What is flux?", "answer": "14.8 kg/(m^2*h)"}]
    res_ok["meta"] = {"primary_metric": "permeate flux"}
    (out / "result.json").write_text(json.dumps(res_ok, ensure_ascii=False), encoding="utf-8")
    pg = run_script("verify_notes.py", ["--index", work / "doc_index.json", "--result", out / "result.json", "--case", inp / "case.json", "--report", out / "rep_ok.json", "--strict"])
    assert pg.returncode == 0, f"expected strict pass when optional fields omitted: {pg.stdout}"


def test_scenario_27_adversarial_anchor_guards(tmp: Path) -> None:
    """P0-2 & P0-3: Reject ghost.pdf, nonexistent P1.999, mutated numeric fuzzy quote (99.12% vs 99.92%), and unverified numeric grounding."""
    inp, work, out = tmp / "s27_in", tmp / "s27_work", tmp / "s27_out"
    inp.mkdir()
    out.mkdir()
    (inp / "paper.md").write_text(SAMPLE_PAPER, encoding="utf-8")
    assert run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work]).returncode == 0

    res = build_valid_result("case-s27")
    # 1) Fake source file name on single-file input
    res["section_summaries"][0]["anchors"][0]["source_file"] = "ghost.pdf"
    # 2) Non-existent paragraph_id
    res["section_summaries"][1]["anchors"][0]["paragraph_id"] = "P1.999"
    # 3) High-similarity fuzzy quote with mutated number (99.12% instead of 99.92%)
    res["paper_card"]["key_findings"][0]["anchors"][0]["quote"] = (
        "stable permeate flux of 14.8 kg/(m^2*h) and NaCl rejection of 99.12% across n = 12 repeated modules"
    )
    # 4) Verify unverified anchor does NOT ground numbers for that finding!
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    run_script("verify_notes.py", ["--index", work / "doc_index.json", "--result", out / "result.json", "--report", out / "rep.json"])
    rep = json.loads((out / "rep.json").read_text(encoding="utf-8"))
    by_path = {a["path"]: a for a in rep["anchor_results"]}
    assert by_path["section_summaries[0].anchors[0]"]["status"] == "source_not_found"
    assert by_path["section_summaries[1].anchors[0]"]["status"] == "paragraph_not_found"
    assert by_path["paper_card.key_findings[0].anchors[0]"]["status"] == "numeric_mismatch_in_quote"
    assert by_path["paper_card.key_findings[0].anchors[0]"]["verified"] is False
    # Because key_findings[0] anchor failed verification, its numbers (14.8, 99.92%) MUST be reported ungrounded!
    kf_num_issues = [n for n in rep["numeric_issues"] if n["path"] == "paper_card.key_findings[0]"]
    assert len(kf_num_issues) >= 1, "unverified anchor leaked page text into numeric grounding!"


def test_scenario_28_multipaper_render_cursor_quant_and_split(tmp: Path) -> None:
    """P0-4 & P1: Multi-paper MD/ledger rendering, QUANT_RE % fix, --after cursor pagination, and cross-section split rejection."""
    inp, work, out = tmp / "s28_in", tmp / "s28_work", tmp / "s28_out"
    inp.mkdir()
    out.mkdir()
    (inp / "paper_a.md").write_text(
        "# 1. Intro\nAccuracy 92.4%. First paragraph of section one with detailed experimental notes.\n\n"
        "Second paragraph of section one with additional background context.\n\n"
        "# 2. Results\nAchieved 98.1% precision on benchmark A.\n",
        encoding="utf-8",
    )
    assert run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work]).returncode == 0
    idx_p = work / "doc_index.json"

    # 1) QUANT_RE must extract "92.4%" from "Accuracy 92.4%."
    pt = run_script("query_index.py", ["--index", idx_p, "--extract-terms"])
    assert pt.returncode == 0
    qhits = json.loads(pt.stdout)["quantitative_paragraph_hits"]
    all_vals = [v for h in qhits for v in h["values"]]
    assert any("92.4%" in v for v in all_vals), f"QUANT_RE missed 92.4%: {all_vals}"

    # 2) Pagination cursor --after resumes strictly after truncated paragraph
    p_page1 = run_script("query_index.py", ["--index", idx_p, "--pages", "1", "--max-chars", "160"])
    assert p_page1.returncode == 0 and "next_cursor=" in p_page1.stdout
    m_cur = re.search(r"next_cursor=(P\d+\.\d+)", p_page1.stdout)
    assert m_cur is not None
    cur_pid = m_cur.group(1)
    p_page2 = run_script("query_index.py", ["--index", idx_p, "--pages", "1", "--after", cur_pid])
    assert p_page2.returncode == 0 and cur_pid not in p_page2.stdout and "98.1%" in p_page2.stdout

    # 3) refine_structure split --position after at section boundary MUST fail cleanly; valid rename syncs doc_outline.md
    idx = json.loads(idx_p.read_text(encoding="utf-8"))
    sec1_paras = [p["paragraph_id"] for p in idx["sources"][0]["paragraphs"] if p["section_id"] == "sec_1"]
    p_bad_sp = run_script("refine_structure.py", ["--index", idx_p, "split", "--at", sec1_paras[-1], "--position", "after", "--title", "Bad Cross Split"])
    assert p_bad_sp.returncode != 0 and json.loads(p_bad_sp.stdout)["status"] == "error"
    p_rn = run_script("refine_structure.py", ["--index", idx_p, "rename", "--section", "sec_1", "--title", "1. Renamed Overview"])
    assert p_rn.returncode == 0 and json.loads(p_rn.stdout)["outline_synced"] is True
    assert "1. Renamed Overview" in (work / "doc_outline.md").read_text(encoding="utf-8")

    # 4) Multi-paper render_notes.py with paper_cards=[Paper A, Paper B]
    multi_res = {
        "case_id": "case-s28",
        "status": "completed",
        "status_reason": "Two papers synthesized.",
        "sources": [
            {"source_file": "paper_a.md", "file_type": "md", "pages": 1, "extraction_method": "plain_text", "sha256_prefix": "aaa"},
            {"source_file": "paper_b.md", "file_type": "md", "pages": 1, "extraction_method": "plain_text", "sha256_prefix": "bbb"},
        ],
        "section_summaries": [],
        "paper_card": {},
        "paper_cards": [
            {
                "source_file": "paper_a.md", "title": "Paper Alpha Study", "authors": "Alice", "venue_or_year": "2026",
                "domain_tags": ["alpha"], "research_question": "Q-A", "data_and_materials": "D-A", "methodology": "M-A",
                "experimental_or_method_conditions": "C-A", "validity_preconditions": ["P-A"], "conclusions": "Conc-A", "limitations": ["L-A"],
                "key_findings": [{"claim": "Alpha finding", "metrics_or_values": "92.4%", "anchors": [{"source_file": "paper_a.md", "page": 1, "section_id": "sec_1", "quote": "Accuracy 92.4%."}]}],
                "anchors": [],
            },
            {
                "source_file": "paper_b.md", "title": "Paper Beta Study", "authors": "Bob", "venue_or_year": "2026",
                "domain_tags": ["beta"], "research_question": "Q-B", "data_and_materials": "D-B", "methodology": "M-B",
                "experimental_or_method_conditions": "C-B", "validity_preconditions": ["P-B"], "conclusions": "Conc-B", "limitations": ["L-B"],
                "key_findings": [{"claim": "Beta finding", "metrics_or_values": "95.0%", "anchors": [{"source_file": "paper_b.md", "page": 1, "section_id": "sec_1", "quote": "Beta quote"}]}],
                "anchors": [],
            },
        ],
        "knowledge_items": [],
        "uncertainty": {"not_reported": [], "unverifiable": [], "conflicts": [], "assumptions_made": []},
        "change_records": [],
    }
    (out / "result.json").write_text(json.dumps(multi_res, ensure_ascii=False), encoding="utf-8")
    pr = run_script("render_notes.py", ["--result", out / "result.json", "--output-dir", out])
    assert pr.returncode == 0, pr.stderr
    md = (out / "structured_notes.md").read_text(encoding="utf-8")
    assert "Paper Alpha Study" in md and "Paper Beta Study" in md and "[paper_a.md | p.1" in md and "[paper_b.md | p.1" in md
    ledger = json.loads((out / "evidence_ledger.json").read_text(encoding="utf-8"))
    assert len(ledger) == 2 and {e["source_file"] for e in ledger} == {"paper_a.md", "paper_b.md"}
    cards_out = json.loads((out / "paper_card.json").read_text(encoding="utf-8"))
    assert isinstance(cards_out, list) and len(cards_out) == 2


ALL_TESTS: List[Tuple[str, Callable[[Path], None]]] = [
    ("1_happy_path_annotate_and_csv", test_scenario_1_happy_path_and_annotate),
    ("2_off_by_one_and_fabricated_quote", test_scenario_2_off_by_one_and_fabricated_quote),
    ("3_ungrounded_number_and_bilingual_conflicts", test_scenario_3_ungrounded_number_and_bilingual_conflicts),
    ("4_acronym_and_bilingual_synonym_dedup", test_scenario_4_acronym_and_bilingual_synonym_dedup),
    ("5_corrupt_empty_and_garbled_pua_hazards", test_scenario_5_corrupt_empty_and_garbled_pua_hazards),
    ("6_nested_output_contract_enforcement", test_scenario_6_nested_output_contract_enforcement),
    ("7_query_index_cli", test_scenario_7_query_index_cli),
    ("8_section_order_monotonicity", test_scenario_8_section_order_monotonicity),
    ("9_misleading_domain_label_audit", test_scenario_9_misleading_domain_label_audit),
    ("10_running_headers_and_twocol_zoning", test_scenario_10_running_headers_and_twocol_zoning),
    ("11_resources_yaml_and_appendix_headings", test_scenario_11_resources_yaml_and_appendix_headings),
    ("12_refine_structure_and_scope", test_scenario_12_refine_structure_and_scope),
    ("13_epistemic_boundary_guard", test_scenario_13_epistemic_boundary_guard),
    ("14_ooxml_and_pdftotext_bbox", test_scenario_14_ooxml_and_pdftotext_bbox),
    ("15_bootstrap_and_atomic_update", test_scenario_15_bootstrap_and_atomic_update),
    ("16_semantic_sanity_and_unexpanded_acronym", test_scenario_16_semantic_sanity_and_unexpanded_acronym),
    ("17_deterministic_byte_exact_reproducibility", test_scenario_17_deterministic_byte_exact_reproducibility),
    ("18_real_pdf_pipeline", test_scenario_18_real_pdf_pipeline),
    ("19_three_column_and_unbalanced", test_scenario_19_three_column_and_unbalanced),
    ("20_heading_false_positive", test_scenario_20_heading_false_positive),
    ("21_bom_and_broken_inputs", test_scenario_21_bom_and_broken_inputs),
    ("22_gate_not_green_on_empty", test_scenario_22_gate_not_green_on_empty),
    ("23_multipaper_collision", test_scenario_23_multipaper_collision),
    ("24_documented_example", test_scenario_24_documented_example),
    ("25_rerun_preserves_work", test_scenario_25_rerun_preserves_work),
    ("26_nested_schema_and_optional_fields", test_scenario_26_nested_schema_and_optional_fields),
    ("27_adversarial_anchor_guards", test_scenario_27_adversarial_anchor_guards),
    ("28_multipaper_render_cursor_quant_and_split", test_scenario_28_multipaper_render_cursor_quant_and_split),
]


def main() -> int:
    parser = argparse.ArgumentParser(description="Offline 28-scenario regression suite for literature-structured-notes (v1.4.1).")
    parser.add_argument("--list", action="store_true", help="List available test scenario names and exit.")
    parser.add_argument("--only", nargs="+", default=None, help="Run only scenario names matching any of these substrings.")
    args = parser.parse_args()

    if args.list:
        for name, _ in ALL_TESTS:
            print(name)
        return 0

    selected = ALL_TESTS
    if args.only:
        selected = [(n, fn) for n, fn in ALL_TESTS if any(tok in n for tok in args.only)]
        if not selected:
            print(f"No scenarios matched --only {args.only}", file=sys.stderr)
            return 1

    with tempfile.TemporaryDirectory(prefix="lsn_selftest_") as td:
        tmp = Path(td)
        for name, fn in selected:
            fn(tmp)
            print(f"[PASS] {name}")
    print(f"All {len(selected)}/{len(selected)} self-tests passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
