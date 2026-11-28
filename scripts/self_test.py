#!/usr/bin/env python3
"""Offline 10-scenario self-verification suite for literature-structured-notes (v1.1).

Runs completely inside tempfile.TemporaryDirectory() using `python -B` so zero
artifacts or __pycache__ files are written into the Skill directory.
"""

import csv
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path


SCRIPTS_DIR = Path(__file__).resolve().parent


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

    # Confirm --annotate-result stamped verified_status and paragraph_id safely
    annotated = json.loads((out / "result.json").read_text(encoding="utf-8"))
    first_anc = annotated["section_summaries"][0]["anchors"][0]
    assert first_anc["verified_status"] == "verified_exact"
    assert first_anc.get("paragraph_id", "").startswith("P1.")

    p4 = run_script("render_notes.py", ["--result", out / "result.json", "--report", out / "verification_report.json", "--output-dir", out])
    assert p4.returncode == 0, p4.stderr
    for fname in ("structured_notes.md", "paper_card.json", "knowledge_items.json", "evidence_ledger.json", "comparison_row.csv"):
        assert (out / fname).exists(), f"missing {fname}"
    md = (out / "structured_notes.md").read_text(encoding="utf-8")
    assert "✓" in md and "Validity Preconditions" in md
    rows = list(csv.reader((out / "comparison_row.csv").read_text(encoding="utf-8").splitlines()))
    assert len(rows) == 2 and rows[1][0] == "case-s1"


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
    assert len(wrong_page) == 1 and wrong_page[0]["suggested_page"] == 2
    assert len(unverified) == 1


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
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")

    run_script("verify_notes.py", ["--index", work / "doc_index.json", "--result", out / "result.json", "--report", out / "report.json"])
    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert rep["summary"]["duplicate_cluster_count"] == 1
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

    chk = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert "custom_mandatory_table" in chk

    res = build_valid_result("case-s6")
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    p = run_script("verify_notes.py", ["--index", work / "doc_index.json", "--result", out / "result.json", "--case", inp / "case.json", "--report", out / "report.json", "--strict"])
    assert p.returncode == 2
    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert "custom_mandatory_table" in rep["summary"]["missing_contract_fields"]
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
    # Swap Section 2 and Section 3 out of order
    res["section_summaries"][1], res["section_summaries"][2] = res["section_summaries"][2], res["section_summaries"][1]
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")

    run_script("verify_notes.py", ["--index", work / "doc_index.json", "--result", out / "result.json", "--report", out / "report.json"])
    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert rep["summary"]["section_order_monotonic"] is False
    assert rep["summary"]["section_order_inversions"] >= 1


def test_scenario_9_misleading_domain_label_audit(tmp: Path) -> None:
    inp, work, out = tmp / "s9_in", tmp / "s9_work", tmp / "s9_out"
    inp.mkdir()
    # Paper is clearly materials/membrane science, but case.json falsely declares domain="biology"
    (inp / "paper.md").write_text(SAMPLE_PAPER + "\nExtra materials note: porous alloy membrane conductivity.\n", encoding="utf-8")
    (inp / "case.json").write_text(json.dumps({"case_id": "case-s9", "domain": "biology"}), encoding="utf-8")

    run_script("ingest_paper.py", ["--input-dir", inp, "--work-dir", work])
    p_plan = run_script("plan_contract.py", ["--input-dir", inp, "--work-dir", work, "--output-dir", out])
    plan_summary = json.loads(p_plan.stdout)
    assert plan_summary["label_mismatch_suspected"] is True

    chk = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert any(c.get("topic") == "metadata_domain_label" for c in chk["uncertainty"]["conflicts"])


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
    cleaned, removed = mod.strip_running_headers_footers(raw_pages, {"running_header_footer_min_pages": 3, "running_header_footer_min_ratio": 0.4})
    assert len(removed) >= 2
    assert all("Preprint Under Review" not in p["text"] for p in cleaned)
    assert all("Body paragraph on page" in p["text"] for p in cleaned)

    # 10b: Zone-aware two-column reordering with mid-page full-width figure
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
    ordered_text, is_two_col = mod.reorder_bbox_blocks(blocks, 600.0, {"two_column_min_blocks_per_side": 3})
    assert is_two_col is True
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

    # Rename sec_2, split sec_3 at its second paragraph, then merge back, then scope to sec_2 & sec_3 only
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

    # Verify a result containing ONLY sec_2 and sec_3 achieves section_alignment_score == 1.0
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


def main() -> int:
    tests = [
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
    ]
    with tempfile.TemporaryDirectory(prefix="lsn_selftest_") as td:
        tmp = Path(td)
        for name, fn in tests:
            fn(tmp)
            print(f"[PASS] {name}")
    print(f"All {len(tests)}/{len(tests)} self-tests passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
