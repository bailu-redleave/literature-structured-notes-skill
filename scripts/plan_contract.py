#!/usr/bin/env python3
"""Parse case.json/task.md output_contract, cross-check domain labels, align paper skeleton, and save early checkpoint (v1.1).

Outputs:
  - <work-dir>/extraction_plan.json
  - <output-dir>/result.json (early honest partial checkpoint if not already completed)
"""

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple


EDITABLE_PREVIEW_EXTS = (".docx", ".pptx", ".xlsx", ".html", ".htm", ".svg")

# Lightweight domain keyword fingerprints used solely to flag blatant metadata-vs-paper mismatches.
DOMAIN_FINGERPRINTS: Dict[str, List[str]] = {
    "biology": ["gene", "protein", "cell", "rna", "dna", "species", "genome", "clinical", "patient", "基因", "蛋白", "细胞"],
    "medicine": ["patient", "clinical", "tumor", "therapy", "diagnosis", "cohort", "placebo", "病患", "临床", "肿瘤"],
    "chemistry": ["catalyst", "reaction", "molecule", "synthesis", "polymer", "solvent", "yield", "催化", "分子", "合成"],
    "materials": ["membrane", "alloy", "crystal", "nanoparticle", "porous", "tensile", "conductivity", "膜", "合金", "晶体", "材料"],
    "physics": ["quantum", "photon", "hamiltonian", "relativity", "plasma", "magnetic", "lattice", "量子", "光子", "磁场"],
    "computer_science": ["neural", "transformer", "algorithm", "benchmark", "latency", "throughput", "gpu", "算法", "神经网络", "模型"],
    "economics": ["gdp", "inflation", "monetary", "household", "firm", "elasticity", "tariff", "经济", "通胀", "货币"],
}

DOMAIN_ALIASES: Dict[str, str] = {
    "bio": "biology",
    "biology": "biology",
    "life science": "biology",
    "生命科学": "biology",
    "生物": "biology",
    "med": "medicine",
    "medicine": "medicine",
    "clinical": "medicine",
    "医学": "medicine",
    "chem": "chemistry",
    "chemistry": "chemistry",
    "化学": "chemistry",
    "materials": "materials",
    "materials science": "materials",
    "材料": "materials",
    "材料科学": "materials",
    "phys": "physics",
    "physics": "physics",
    "物理": "physics",
    "cs": "computer_science",
    "computer science": "computer_science",
    "ai": "computer_science",
    "计算机": "computer_science",
    "人工智能": "computer_science",
    "econ": "economics",
    "economics": "economics",
    "经济学": "economics",
}


def load_json_safe(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def extract_contract_fields(case_data: Dict[str, Any], task_md: str) -> Tuple[List[str], List[str], List[str]]:
    """Return (required_json_fields, required_artifact_files, task_questions)."""
    fields: List[str] = []
    artifacts: List[str] = []
    questions: List[str] = []

    def add_field(name: str) -> None:
        clean = name.strip()
        if clean and clean not in fields:
            fields.append(clean)

    def add_artifact(name: str) -> None:
        clean = name.strip()
        if clean and clean not in artifacts:
            artifacts.append(clean)

    def harvest_contract_obj(oc: Any) -> None:
        if isinstance(oc, list):
            for item in oc:
                if isinstance(item, str):
                    add_field(item)
                elif isinstance(item, dict) and isinstance(item.get("name"), str):
                    add_field(item["name"])
            return
        if not isinstance(oc, dict):
            return

        # Nested containers (e.g. json_schema, result_json, schema)
        for nested_k in ("json_schema", "result_json", "schema", "output_schema"):
            if isinstance(oc.get(nested_k), (dict, list)):
                harvest_contract_obj(oc[nested_k])

        for k in ("required_fields", "fields", "keys", "required"):
            val = oc.get(k)
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, str):
                        add_field(item)
                    elif isinstance(item, dict) and isinstance(item.get("name"), str):
                        add_field(item["name"])
            elif isinstance(val, dict):
                for fk in val.keys():
                    add_field(str(fk))

        if isinstance(oc.get("properties"), dict):
            for fk in oc["properties"].keys():
                add_field(str(fk))

        for ak in ("artifacts", "files", "required_files", "deliverables", "output_files"):
            val = oc.get(ak)
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, str):
                        add_artifact(item)
                    elif isinstance(item, dict):
                        p = item.get("path") or item.get("file") or item.get("filename")
                        if isinstance(p, str):
                            add_artifact(p)

        meta_keys = {
            "required_fields", "fields", "keys", "required", "properties",
            "artifacts", "files", "required_files", "deliverables", "output_files",
            "json_schema", "result_json", "schema", "output_schema",
            "format", "type", "description", "title", "additionalProperties", "$schema",
        }
        for k in oc.keys():
            if k not in meta_keys and isinstance(k, str):
                add_field(k)

    for ck in ("output_contract", "output_schema", "required_outputs"):
        if ck in case_data:
            harvest_contract_obj(case_data.get(ck))

    for k in ("expected_artifacts", "required_files", "output_files", "deliverables"):
        val = case_data.get(k)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, str):
                    add_artifact(item)
                elif isinstance(item, dict) and isinstance(item.get("path"), str):
                    add_artifact(item["path"])

    # Capture explicit questions from case.json if provided
    qval = case_data.get("questions") or case_data.get("tasks")
    if isinstance(qval, list):
        for q in qval:
            if isinstance(q, str) and q.strip():
                questions.append(q.strip())
            elif isinstance(q, dict):
                txt = q.get("question") or q.get("prompt") or q.get("text")
                if isinstance(txt, str) and txt.strip():
                    questions.append(txt.strip())

    # Scan task.md for explicit /app/output/<file> mentions
    for m in re.finditer(r"/app/output/([A-Za-z0-9_.\-/]+)", task_md):
        add_artifact(m.group(1))

    return fields, artifacts, questions


def audit_metadata_labels(case_data: Dict[str, Any], doc_index: Dict[str, Any]) -> Dict[str, Any]:
    """Cross-check domain/discipline metadata labels against actual paper body text.

    Guards against Harbor's anti-fabrication rule: never invent domain content from wrong labels.
    """
    declared_labels: List[str] = []
    for k in ("domain", "discipline", "subject", "field", "category"):
        v = case_data.get(k)
        if isinstance(v, str) and v.strip():
            declared_labels.append(v.strip())
        elif isinstance(v, list):
            declared_labels.extend(str(x).strip() for x in v if str(x).strip())

    if not declared_labels:
        return {"declared_labels": [], "status": "no_label_declared", "mismatch_suspected": False}

    corpus_parts: List[str] = []
    for src in doc_index.get("sources", []):
        for p in src.get("pages", [])[:6]:
            corpus_parts.append(p.get("text", "")[:4000])
    corpus = "\n".join(corpus_parts).lower()
    if not corpus.strip():
        return {"declared_labels": declared_labels, "status": "no_body_text", "mismatch_suspected": False}

    # Score all known domains against actual body text
    domain_scores: Dict[str, int] = {}
    for dom, kws in DOMAIN_FINGERPRINTS.items():
        score = 0
        for kw in kws:
            if re.search(r"[a-z]", kw):
                score += len(re.findall(r"\b" + re.escape(kw) + r"\b", corpus))
            else:
                score += corpus.count(kw)
        domain_scores[dom] = score

    top_dom = max(domain_scores, key=lambda d: domain_scores[d])
    top_score = domain_scores[top_dom]

    mismatches: List[Dict[str, Any]] = []
    for lbl in declared_labels:
        canonical = DOMAIN_ALIASES.get(lbl.lower())
        if canonical and canonical in domain_scores:
            lbl_score = domain_scores[canonical]
            if lbl_score == 0 and top_score >= 3 and top_dom != canonical:
                mismatches.append({
                    "declared_label": lbl,
                    "declared_domain": canonical,
                    "declared_keyword_hits": lbl_score,
                    "inferred_body_domain": top_dom,
                    "inferred_keyword_hits": top_score,
                    "warning": (
                        f"Metadata label '{lbl}' ({canonical}) has 0 keyword hits in actual paper body, "
                        f"while '{top_dom}' has {top_score} hits. Trust actual files, NEVER fabricate data from label."
                    ),
                })

    return {
        "declared_labels": declared_labels,
        "domain_keyword_scores": domain_scores,
        "mismatch_suspected": bool(mismatches),
        "mismatches": mismatches,
        "status": "mismatch_suspected" if mismatches else "consistent_or_unconstrained",
    }


def infer_target_language(case_data: Dict[str, Any], task_md: str) -> str:
    combined = task_md + "\n" + json.dumps(case_data, ensure_ascii=False)
    cjk = sum(1 for ch in combined if "\u4e00" <= ch <= "\u9fff")
    latin = sum(1 for ch in combined if ("A" <= ch <= "Z") or ("a" <= ch <= "z"))
    if cjk >= 25 and latin >= 25:
        return "zh_bilingual"
    if cjk >= 25:
        return "zh"
    return "en"


def build_section_queue(doc_index: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    queue: List[Dict[str, Any]] = []
    for src in doc_index.get("sources", []):
        src_name = src["source_file"]
        for sec in src.get("sections", []):
            queue.append({
                "source_file": src_name,
                "section_id": sec["section_id"],
                "section_title": sec["section_title"],
                "level": sec["level"],
                "page_range": [sec["start_page"], sec["end_page"]],
                "paragraph_count": sec.get("paragraph_count", 0),
                "heading_source": sec.get("heading_source", "native"),
                "in_scope": sec.get("in_scope", True),
                "priority": (
                    "out_of_scope"
                    if not sec.get("in_scope", True)
                    else (
                        "low_appendix_or_refs"
                        if re.search(r"\b(references|bibliography|acknowledg|appendix)\b|参考文献|致谢|附录", sec["section_title"], re.IGNORECASE)
                        else "core"
                    )
                ),
            })

    chunks: List[Dict[str, Any]] = []
    cur: List[Dict[str, Any]] = []
    cur_pages = 0
    for item in queue:
        span = max(1, item["page_range"][1] - item["page_range"][0] + 1)
        if cur and (len(cur) >= 5 or cur_pages + span > 8):
            chunks.append({
                "chunk_id": f"chunk_{len(chunks) + 1}",
                "section_ids": [x["section_id"] for x in cur],
                "approx_pages": cur_pages,
            })
            cur = [item]
            cur_pages = span
        else:
            cur.append(item)
            cur_pages += span
    if cur:
        chunks.append({
            "chunk_id": f"chunk_{len(chunks) + 1}",
            "section_ids": [x["section_id"] for x in cur],
            "approx_pages": cur_pages,
        })
    return queue, chunks


def create_plan_and_checkpoint(
    input_dir: Path,
    work_dir: Path,
    output_dir: Path,
    overwrite: bool = False,
) -> Dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    case_data = load_json_safe(input_dir / "case.json")
    task_md_path = input_dir / "task.md"
    task_md = task_md_path.read_text(encoding="utf-8") if task_md_path.exists() else ""
    doc_index = load_json_safe(work_dir / "doc_index.json")

    case_id = str(case_data.get("case_id") or case_data.get("id") or input_dir.name or "unknown-case")
    contract_fields, contract_artifacts, task_questions = extract_contract_fields(case_data, task_md)
    target_lang = infer_target_language(case_data, task_md)
    section_queue, chunks = build_section_queue(doc_index)
    hazards = list(doc_index.get("hazards", []))
    label_audit = audit_metadata_labels(case_data, doc_index)
    if label_audit.get("mismatch_suspected"):
        for mm in label_audit.get("mismatches", []):
            hazards.append({
                "type": "metadata_label_mismatch",
                "file": "case.json",
                "detail": mm["warning"],
            })

    is_ultra_long = any(h.get("type") == "ultra_long_document" for h in hazards)
    requires_visual_preview = any(
        any(art.lower().endswith(ext) for ext in EDITABLE_PREVIEW_EXTS)
        for art in contract_artifacts
    )

    plan = {
        "schema_version": "1.2",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "case_id": case_id,
        "task_instruction": str(case_data.get("task_instruction") or case_data.get("instruction") or "").strip(),
        "target_language": target_lang,
        "output_contract_fields": contract_fields,
        "required_artifacts": contract_artifacts,
        "requires_visual_preview": requires_visual_preview,
        "task_questions": task_questions,
        "resources_manifest_entries": doc_index.get("resources_manifest_entries", []),
        "reading_strategy": "hierarchical_map_reduce" if is_ultra_long else "full_section_aligned",
        "label_audit": label_audit,
        "hazards": hazards,
        "section_queue": section_queue,
        "reading_chunks": chunks,
    }
    (work_dir / "extraction_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    fatal_hazards = [h for h in hazards if h.get("type") in ("encrypted_pdf", "empty_input", "pdf_backend_unavailable")]
    has_readable_text = doc_index.get("stats", {}).get("total_chars", 0) > 0
    if not has_readable_text and fatal_hazards:
        init_status = "refused" if any(h["type"] == "encrypted_pdf" for h in fatal_hazards) else "unverifiable"
        init_reason = f"Primary material unreadable due to hazards: {[h['type'] for h in fatal_hazards]}."
    else:
        init_status = "partial"
        init_reason = "Early contract-aligned checkpoint created; awaiting full section synthesis and verification."

    sec_skeleton: List[Dict[str, Any]] = []
    for idx, sec in enumerate(section_queue):
        prev_title = section_queue[idx - 1]["section_title"] if idx > 0 else None
        next_title = section_queue[idx + 1]["section_title"] if idx + 1 < len(section_queue) else None
        sec_skeleton.append({
            "section_id": sec["section_id"],
            "section_title": sec["section_title"],
            "level": sec["level"],
            "page_range": sec["page_range"],
            "connects_from": f"Follows {prev_title}" if prev_title else None,
            "leads_to": f"Leads into {next_title}" if next_title else None,
            "purpose": "",
            "methods_or_arguments": "",
            "key_results": "not_reported",
            "conclusions": "",
            "limitations_noted": "not_reported",
            "anchors": [],
        })

    sources_inventory = [
        {
            "source_file": s["source_file"],
            "file_type": s["file_type"],
            "pages": s["page_count"],
            "extraction_method": s["backend"],
            "sha256_prefix": s["sha256_prefix"],
        }
        for s in doc_index.get("sources", [])
    ]

    conflicts_init: List[Dict[str, Any]] = []
    for mm in label_audit.get("mismatches", []):
        conflicts_init.append({
            "topic": "metadata_domain_label",
            "source_a": f"case.json declared label: {mm['declared_label']}",
            "source_b": f"Actual source body inferred domain: {mm['inferred_body_domain']} ({mm['inferred_keyword_hits']} keyword hits)",
            "conflict_detail": mm["warning"],
            "resolution_status": "resolved_by_actual_source_file",
        })

    checkpoint: Dict[str, Any] = {
        "case_id": case_id,
        "status": init_status,
        "status_reason": init_reason,
        "material_hazards": hazards,
        "sources": sources_inventory,
        "section_summaries": sec_skeleton,
        "paper_card": {
            "title": "not_reported",
            "authors": "not_reported",
            "venue_or_year": "not_reported",
            "domain_tags": [],
            "research_question": "",
            "data_and_materials": "",
            "methodology": "",
            "experimental_or_method_conditions": "",
            "validity_preconditions": [],
            "key_findings": [],
            "conclusions": "",
            "limitations": [],
            "anchors": [],
        },
        "knowledge_items": [],
        "task_answers": {},
        "uncertainty": {
            "not_reported": [],
            "unverifiable": [
                {
                    "field_or_question": h.get("file", "input"),
                    "reason": h.get("detail", h.get("type", "hazard")),
                    "anchor_or_page": str(h.get("pages", "all")),
                    "human_takeover_hint": "Inspect source file or supply readable/unencrypted version.",
                }
                for h in hazards
                if h.get("type") in ("encrypted_pdf", "corrupt_file", "scanned_pdf", "pdf_backend_unavailable", "empty_input")
            ],
            "conflicts": conflicts_init,
            "assumptions_made": [],
        },
        "change_records": [
            {
                "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "stage": "plan_contract",
                "summary": (
                    f"Aligned {len(section_queue)} real sections and {len(contract_fields)} original "
                    f"output_contract fields into initial checkpoint (status={init_status}, "
                    f"label_mismatch={label_audit.get('mismatch_suspected', False)})."
                ),
            }
        ],
    }

    for fk in contract_fields:
        if fk not in checkpoint:
            checkpoint[fk] = None

    result_path = output_dir / "result.json"
    should_write = overwrite or not result_path.exists()
    if not should_write:
        existing = load_json_safe(result_path)
        if existing.get("status") != "completed":
            should_write = True

    if should_write:
        result_path.write_text(json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "plan_path": str(work_dir / "extraction_plan.json"),
        "result_path": str(result_path),
        "checkpoint_written": should_write,
        "case_id": case_id,
        "output_contract_fields": contract_fields,
        "required_artifacts": contract_artifacts,
        "requires_visual_preview": requires_visual_preview,
        "label_mismatch_suspected": label_audit.get("mismatch_suspected", False),
        "section_count": len(section_queue),
        "status": init_status,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract case contract, audit metadata labels, align sections, and save early checkpoint.")
    parser.add_argument("--input-dir", required=True, help="Input directory containing case.json and task.md.")
    parser.add_argument("--work-dir", required=True, help="Working directory containing doc_index.json.")
    parser.add_argument("--output-dir", required=True, help="Output directory where result.json checkpoint is written.")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite result.json even if status is completed.")
    args = parser.parse_args()

    summary = create_plan_and_checkpoint(
        Path(args.input_dir),
        Path(args.work_dir),
        Path(args.output_dir),
        overwrite=args.overwrite,
    )
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
