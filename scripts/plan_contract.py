#!/usr/bin/env python3
"""Parse case.json/task.md output_contract, audit domain labels, align skeleton, and save safe early checkpoint (v1.4).

Key v1.4 guarantees:
  - BOM-safe reads (utf-8-sig) across case.json, task.md, doc_index.json
  - Recursive cycle-safe JSON Schema & list-of-dicts output_contract walker (excludes $defs/grading_notes/etc.)
  - Rerun protection (_is_skeleton): re-running plan_contract / bootstrap NEVER wipes in-progress work
  - Multi-paper first-class support: section_summaries carry source_file; paper_cards[] created for >1 source
  - Advisory label_audit: stays in extraction_plan.json (never pollutes result.json uncertainty.conflicts)
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

sys.dont_write_bytecode = True

EDITABLE_PREVIEW_EXTS = (".docx", ".pptx", ".xlsx", ".html", ".htm", ".svg")

META_KEYS = {
    "required_fields", "fields", "keys", "required", "properties",
    "artifacts", "files", "required_files", "deliverables", "output_files",
    "json_schema", "result_json", "schema", "output_schema",
    "format", "type", "description", "title", "additionalProperties", "$schema",
    "$defs", "definitions", "oneOf", "anyOf", "allOf", "not", "items",
    "patternProperties", "propertyNames", "examples", "default", "enum", "const",
    "$ref", "$id", "$comment", "deprecated", "readOnly", "writeOnly",
    "minimum", "maximum", "minItems", "maxItems", "uniqueItems",
    "minLength", "maxLength", "pattern",
    "grading", "grading_notes", "rubric", "scoring", "notes", "comment",
    "instructions", "weight", "points",
}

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
    "bio": "biology", "biology": "biology", "life science": "biology", "生命科学": "biology", "生物": "biology",
    "med": "medicine", "medicine": "medicine", "clinical": "medicine", "医学": "medicine",
    "chem": "chemistry", "chemistry": "chemistry", "化学": "chemistry",
    "materials": "materials", "materials science": "materials", "材料": "materials", "材料科学": "materials",
    "phys": "physics", "physics": "physics", "物理": "physics",
    "cs": "computer_science", "computer science": "computer_science", "ai": "computer_science", "计算机": "computer_science", "人工智能": "computer_science",
    "econ": "economics", "economics": "economics", "经济学": "economics",
}


def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def load_json_safe(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def read_text_safe(path: Path) -> str:
    if not path.exists():
        return ""
    try:
        return path.read_text(encoding="utf-8-sig")
    except Exception:
        try:
            return path.read_bytes().decode("utf-8", errors="replace")
        except Exception:
            return ""


def _resolve_local_ref(root: Any, ref: str) -> Optional[Any]:
    if not isinstance(root, dict) or not ref.startswith("#/"):
        return None
    cur: Any = root
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def walk_contract_schema(
    node: Any,
    root: Any = None,
    path: Tuple[str, ...] = (),
    out: Optional[List[Dict[str, Any]]] = None,
    seen_refs: Optional[Set[str]] = None,
) -> List[Dict[str, Any]]:
    """Recursively harvest top-level and nested output_contract field descriptors."""
    if out is None:
        out = []
    if root is None:
        root = node
    if seen_refs is None:
        seen_refs = set()

    def record(p: Tuple[str, ...], name: str, required: bool) -> None:
        clean = name.strip()
        if not clean or clean in META_KEYS:
            return
        for existing in out:
            if existing["path"] == list(p):
                existing["required"] = existing["required"] or required
                return
        out.append({"path": list(p), "name": clean, "required": required, "top_level": len(p) == 1})

    if isinstance(node, list):
        for item in node:
            if isinstance(item, str):
                record(path + (item,), item, True)
            elif isinstance(item, dict):
                if isinstance(item.get("name"), str):
                    nm = item["name"].strip()
                    req = bool(item.get("required", True))
                    record(path + (nm,), nm, req)
                    for subk in ("properties", "fields", "required_fields", "items", "schema"):
                        if subk in item:
                            walk_contract_schema(item[subk], root, path + (nm,), out, seen_refs)
                else:
                    walk_contract_schema(item, root, path, out, seen_refs)
        return out

    if not isinstance(node, dict):
        return out

    ref = node.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/") and ref not in seen_refs:
        seen_refs.add(ref)
        target = _resolve_local_ref(root, ref)
        if target is not None:
            walk_contract_schema(target, root, path, out, seen_refs)

    for container in ("json_schema", "result_json", "schema", "output_schema"):
        if isinstance(node.get(container), (dict, list)):
            sub_root = node[container] if isinstance(node[container], dict) and ("$defs" in node[container] or "definitions" in node[container]) else root
            walk_contract_schema(node[container], sub_root, path, out, seen_refs)

    for comb in ("oneOf", "anyOf", "allOf"):
        if isinstance(node.get(comb), list):
            for sub in node[comb]:
                walk_contract_schema(sub, root, path, out, seen_refs)

    if isinstance(node.get("items"), (dict, list)):
        walk_contract_schema(node["items"], root, path + ("[]",), out, seen_refs)

    has_req_key = "required" in node and isinstance(node.get("required"), list)
    req_list = [str(r) for r in (node.get("required") or []) if isinstance(r, str)]
    props = node.get("properties")
    if isinstance(props, dict):
        for name, sub in props.items():
            nm = str(name)
            is_req = (nm in req_list) if has_req_key else True
            record(path + (nm,), nm, is_req)
            walk_contract_schema(sub, root, path + (nm,), out, seen_refs)

    for rname in req_list:
        record(path + (rname,), rname, True)

    for k in ("required_fields", "fields", "keys"):
        val = node.get(k)
        if isinstance(val, list):
            walk_contract_schema(val, root, path, out, seen_refs)
        elif isinstance(val, dict):
            for fk, fv in val.items():
                nm = str(fk)
                record(path + (nm,), nm, True)
                if isinstance(fv, (dict, list)):
                    walk_contract_schema(fv, root, path + (nm,), out, seen_refs)

    # Plain flat dict contract at root (e.g. {"summary_zh": "Chinese summary"}) — ignore container values & META_KEYS
    if not path and not props and not req_list and not any(k in node for k in ("json_schema", "result_json", "schema", "output_schema", "required_fields", "fields", "keys")):
        for k, v in node.items():
            if str(k) in META_KEYS or isinstance(v, (dict, list)):
                continue
            record((str(k),), str(k), True)

    return out


def detect_strict_additional_properties(case_data: Dict[str, Any]) -> bool:
    for ck in ("output_contract", "output_schema", "required_outputs"):
        oc = case_data.get(ck)
        if isinstance(oc, dict):
            if oc.get("additionalProperties") is False:
                return True
            for nk in ("json_schema", "result_json", "schema", "output_schema"):
                sub = oc.get(nk)
                if isinstance(sub, dict) and sub.get("additionalProperties") is False:
                    return True
    return False


def extract_contract_details(case_data: Dict[str, Any], task_md: str = "") -> Dict[str, Any]:
    """Single source of truth used by both plan_contract.py and verify_notes.py."""
    all_paths: List[Dict[str, Any]] = []
    artifacts: List[str] = []
    questions: List[str] = []

    def add_artifact(name: str) -> None:
        clean = name.strip()
        if clean and clean not in artifacts:
            artifacts.append(clean)

    for ck in ("output_contract", "output_schema", "required_outputs"):
        if ck in case_data and case_data.get(ck) is not None:
            oc = case_data[ck]
            walk_contract_schema(oc, root=oc, path=(), out=all_paths)
            if isinstance(oc, dict):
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

    for k in ("expected_artifacts", "required_files", "output_files", "deliverables"):
        val = case_data.get(k)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, str):
                    add_artifact(item)
                elif isinstance(item, dict) and isinstance(item.get("path"), str):
                    add_artifact(item["path"])

    qval = case_data.get("questions") or case_data.get("tasks")
    if isinstance(qval, list):
        for q in qval:
            if isinstance(q, str) and q.strip():
                questions.append(q.strip())
            elif isinstance(q, dict):
                txt = q.get("question") or q.get("prompt") or q.get("text")
                if isinstance(txt, str) and txt.strip():
                    questions.append(txt.strip())

    for m in re.finditer(r"/app/output/([A-Za-z0-9_.\-/]+)", task_md):
        add_artifact(m.group(1))

    top_required: List[str] = []
    for entry in all_paths:
        if entry["top_level"] and entry["required"] and entry["name"] not in top_required:
            top_required.append(entry["name"])

    has_explicit_contract = any(
        ck in case_data and case_data.get(ck) is not None
        for ck in ("output_contract", "output_schema", "required_outputs")
    )
    return {
        "required_top_fields": top_required,
        "output_contract_paths": all_paths,
        "required_artifacts": artifacts,
        "task_questions": questions,
        "strict_additional_properties": detect_strict_additional_properties(case_data),
        "contract_source": "case_json_contract" if has_explicit_contract else ("task_md_only" if task_md.strip() else "unspecified"),
    }


def audit_metadata_labels(case_data: Dict[str, Any], doc_index: Dict[str, Any]) -> Dict[str, Any]:
    """Conservative advisory check on title+abstract vs declared domain (never pollutes result.json conflicts)."""
    declared_labels: List[str] = []
    for k in ("domain", "discipline", "subject", "field", "category"):
        v = case_data.get(k)
        if isinstance(v, str) and v.strip():
            declared_labels.append(v.strip())
        elif isinstance(v, list):
            declared_labels.extend(str(x).strip() for x in v if str(x).strip())

    if not declared_labels:
        return {"declared_labels": [], "status": "no_label_declared", "label_suspected": False}

    corpus_parts: List[str] = []
    for src in doc_index.get("sources", []):
        for p in src.get("pages", [])[:3]:
            corpus_parts.append(p.get("text", "")[:5000])
    corpus = "\n".join(corpus_parts).lower()
    if not corpus.strip():
        return {"declared_labels": declared_labels, "status": "no_body_text", "label_suspected": False}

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
                    "inferred_body_domain": top_dom,
                    "inferred_keyword_hits": top_score,
                    "advisory": (
                        f"Declared label '{lbl}' had 0 keyword hits in pages 1-3 while '{top_dom}' had {top_score}. "
                        "Advisory only: trust actual file body and never fabricate domain content from labels."
                    ),
                })

    return {
        "declared_labels": declared_labels,
        "domain_keyword_scores": domain_scores,
        "label_suspected": bool(mismatches),
        "mismatches": mismatches,
        "status": "label_suspected" if mismatches else "consistent_or_unconstrained",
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
            in_sc = sec.get("in_scope", True)
            in_sc_bool = in_sc if isinstance(in_sc, bool) else str(in_sc).lower() in ("1", "true", "yes")
            queue.append({
                "source_file": src_name,
                "section_id": sec["section_id"],
                "section_title": sec["section_title"],
                "level": sec["level"],
                "page_range": [sec["start_page"], sec["end_page"]],
                "paragraph_count": sec.get("paragraph_count", 0),
                "heading_source": sec.get("heading_source", "native"),
                "in_scope": in_sc_bool,
                "priority": (
                    "out_of_scope"
                    if not in_sc_bool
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
                "sections": [{"source_file": x["source_file"], "section_id": x["section_id"]} for x in cur],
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
            "sections": [{"source_file": x["source_file"], "section_id": x["section_id"]} for x in cur],
            "approx_pages": cur_pages,
        })
    return queue, chunks


def _is_skeleton(res: Dict[str, Any]) -> bool:
    """True only if result.json still looks like an untouched empty checkpoint skeleton."""
    if not res:
        return True
    if res.get("status") == "completed":
        return False
    for sec in res.get("section_summaries") or []:
        if not isinstance(sec, dict):
            continue
        if any(str(sec.get(k) or "").strip() for k in ("purpose", "methods_or_arguments", "conclusions")):
            return False
        if sec.get("key_results") not in (None, "", "not_reported"):
            return False
        if sec.get("anchors"):
            return False
    card = res.get("paper_card")
    if isinstance(card, dict):
        if any(str(card.get(k) or "").strip() for k in ("research_question", "data_and_materials", "methodology", "conclusions")):
            return False
        if card.get("key_findings") or card.get("validity_preconditions") or card.get("limitations"):
            return False
    if res.get("knowledge_items"):
        return False
    if isinstance(res.get("task_answers"), dict) and any(v not in (None, "", [], {}) for v in res["task_answers"].values()):
        return False
    core_keys = {
        "case_id", "status", "status_reason", "material_hazards", "sources",
        "section_summaries", "paper_card", "paper_cards", "knowledge_items",
        "task_answers", "uncertainty", "change_records",
    }
    for k, v in res.items():
        if k not in core_keys and v not in (None, "", [], {}):
            return False
    return True


def _blank_paper_card(source_file: Optional[str] = None) -> Dict[str, Any]:
    card: Dict[str, Any] = {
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
    }
    if source_file:
        card["source_file"] = source_file
    return card


def create_plan_and_checkpoint(
    input_dir: Path,
    work_dir: Path,
    output_dir: Path,
    overwrite: bool = False,
    deterministic: bool = False,
) -> Dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    ts = "1970-01-01T00:00:00Z" if deterministic else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    case_data = load_json_safe(input_dir / "case.json")
    task_md = read_text_safe(input_dir / "task.md")
    doc_index = load_json_safe(work_dir / "doc_index.json")

    case_id = str(case_data.get("case_id") or case_data.get("id") or input_dir.name or "unknown-case")
    cdetails = extract_contract_details(case_data, task_md)
    contract_fields = cdetails["required_top_fields"]
    contract_artifacts = cdetails["required_artifacts"]
    task_questions = cdetails["task_questions"]
    target_lang = infer_target_language(case_data, task_md)
    section_queue, chunks = build_section_queue(doc_index)
    hazards = list(doc_index.get("hazards", []))
    label_audit = audit_metadata_labels(case_data, doc_index)

    is_ultra_long = any(h.get("type") == "ultra_long_document" for h in hazards)
    requires_visual_preview = any(
        any(art.lower().endswith(ext) for ext in EDITABLE_PREVIEW_EXTS)
        for art in contract_artifacts
    )

    plan = {
        "schema_version": "1.4",
        "generated_at_utc": ts,
        "case_id": case_id,
        "task_instruction": str(case_data.get("task_instruction") or case_data.get("instruction") or "").strip(),
        "target_language": target_lang,
        "output_contract_fields": contract_fields,
        "output_contract_paths": cdetails["output_contract_paths"],
        "contract_source": cdetails.get("contract_source", "unspecified"),
        "strict_additional_properties": cdetails["strict_additional_properties"],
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
    atomic_write_json(work_dir / "extraction_plan.json", plan)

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
        prev_title = section_queue[idx - 1]["section_title"] if idx > 0 and section_queue[idx - 1]["source_file"] == sec["source_file"] else None
        next_title = section_queue[idx + 1]["section_title"] if idx + 1 < len(section_queue) and section_queue[idx + 1]["source_file"] == sec["source_file"] else None
        sec_skeleton.append({
            "source_file": sec["source_file"],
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

    sources_list = doc_index.get("sources", [])
    sources_inventory = [
        {
            "source_file": s["source_file"],
            "file_type": s["file_type"],
            "pages": s["page_count"],
            "extraction_method": s["backend"],
            "sha256_prefix": s["sha256_prefix"],
        }
        for s in sources_list
    ]

    checkpoint: Dict[str, Any] = {
        "case_id": case_id,
        "status": init_status,
        "status_reason": init_reason,
        "material_hazards": hazards,
        "sources": sources_inventory,
        "section_summaries": sec_skeleton,
        "paper_card": _blank_paper_card(sources_list[0]["source_file"] if len(sources_list) == 1 else None),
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
                if h.get("type") in ("encrypted_pdf", "corrupt_file", "scanned_pdf", "pdf_backend_unavailable", "empty_input", "extractor_exception")
            ],
            "conflicts": [],
            "assumptions_made": [],
        },
        "change_records": [
            {
                "timestamp_utc": ts,
                "stage": "plan_contract",
                "summary": (
                    f"Aligned {len(section_queue)} real sections and {len(contract_fields)} required "
                    f"output_contract fields into initial checkpoint (status={init_status})."
                ),
            }
        ],
    }

    if len(sources_list) > 1:
        checkpoint["paper_cards"] = [_blank_paper_card(s["source_file"]) for s in sources_list]

    for fk in contract_fields:
        if fk not in checkpoint:
            checkpoint[fk] = None

    result_path = output_dir / "result.json"
    existing_preserved = False
    should_write = overwrite or not result_path.exists()
    if not should_write:
        existing = load_json_safe(result_path)
        if _is_skeleton(existing):
            should_write = True
        else:
            existing_preserved = True
            # Preserve all agent work; ensure missing required contract keys exist and append audit record
            for fk in contract_fields:
                if fk not in existing:
                    existing[fk] = None
            existing.setdefault("change_records", []).append({
                "timestamp_utc": ts,
                "stage": "plan_contract",
                "summary": "Re-ran plan_contract; existing result.json work preserved.",
            })
            atomic_write_json(result_path, existing)

    if should_write:
        atomic_write_json(result_path, checkpoint)

    return {
        "plan_path": str(work_dir / "extraction_plan.json"),
        "result_path": str(result_path),
        "checkpoint_written": should_write,
        "existing_work_preserved": existing_preserved,
        "case_id": case_id,
        "output_contract_fields": contract_fields,
        "required_artifacts": contract_artifacts,
        "requires_visual_preview": requires_visual_preview,
        "label_suspected": label_audit.get("label_suspected", False),
        "section_count": len(section_queue),
        "status": init_status,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract case contract, audit metadata labels, align sections, and save early checkpoint.")
    parser.add_argument("--input-dir", required=True, help="Input directory containing case.json and task.md.")
    parser.add_argument("--work-dir", required=True, help="Working directory containing doc_index.json.")
    parser.add_argument("--output-dir", required=True, help="Output directory where result.json checkpoint is written.")
    parser.add_argument("--overwrite", action="store_true", help="Force overwrite result.json even if it contains synthesized work.")
    parser.add_argument("--deterministic", action="store_true", help="Fixed UTC timestamp for byte-identical reproducible output.")
    args = parser.parse_args()

    try:
        summary = create_plan_and_checkpoint(
            Path(args.input_dir),
            Path(args.work_dir),
            Path(args.output_dir),
            overwrite=args.overwrite,
            deterministic=args.deterministic,
        )
        print(json.dumps(summary, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({"status": "error", "stage": "plan_contract", "detail": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
