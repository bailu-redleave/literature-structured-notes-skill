#!/usr/bin/env python3
"""Programmatic Evidence Anchor Verifier, Deduplicator, Conflict & Contract Auditor (v1.1).

Audits /app/output/result.json against /app/work/doc_index.json and /input/case.json:
  1. Output contract completeness & honest status/placeholder checks
  2. Section-skeleton coverage AND section-order monotonicity against real paper sections
  3. Evidence anchor verification (configurable fuzzy threshold, exact/fuzzy quote match,
     off-by-one page rescue hints, section-page consistency, surface numeric grounding)
  4. Knowledge-item acronym/synonym/bilingual deduplication (using parser_config.json) & review_mode audit
  5. Preconditions/limitations check & bilingual (EN + ZH) cross-item numeric conflict detection
  6. Optional conservative --annotate-result mode (stamps verified_status & fills unique exact metadata only)
"""

import argparse
import difflib
import json
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = SCRIPT_DIR.parent / "config" / "parser_config.json"

VALID_STATUSES = {"completed", "partial", "unverifiable", "refused"}
VALID_REVIEW_MODES = {"machine_verified", "human_confirm_required"}
PLACEHOLDER_RE = re.compile(r"\b(TODO|TBD|FIXME|INSERT_HERE|PLACEHOLDER)\b", re.IGNORECASE)
OPTIONAL_SECTION_RE = re.compile(
    r"^(?:title\s*[:：])|\b(references|bibliography|acknowledg|appendix|front\s*matter)\b|参考文献|致谢|附录",
    re.IGNORECASE,
)


def load_verify_config(config_path: Optional[Path]) -> Tuple[Dict[str, Any], List[List[str]]]:
    v_defaults: Dict[str, Any] = {
        "fuzzy_quote_threshold": 0.85,
        "min_anchor_hit_rate_for_pass": 0.90,
        "min_section_alignment_warning_threshold": 0.75,
        "require_validity_preconditions": True,
        "require_limitations": True,
        "require_section_order_monotonicity": True,
    }
    synonym_groups: List[List[str]] = []
    target = config_path or DEFAULT_CONFIG_PATH
    if target.exists():
        try:
            loaded = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                if isinstance(loaded.get("verification"), dict):
                    v_defaults.update(loaded["verification"])
                norm_sec = loaded.get("normalization")
                if isinstance(norm_sec, dict) and isinstance(norm_sec.get("custom_synonym_groups"), list):
                    synonym_groups = [
                        [str(x) for x in grp]
                        for grp in norm_sec["custom_synonym_groups"]
                        if isinstance(grp, list) and len(grp) >= 2
                    ]
        except Exception:
            pass
    return v_defaults, synonym_groups


def normalize_text(text: str) -> str:
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", text)
    s = re.sub(r"([A-Za-z])-\s*\n\s*([a-z])", r"\1\2", s)
    s = s.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")
    s = s.replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
    s = re.sub(r"\s+", " ", s).strip().lower()
    s = re.sub(r"([\u4e00-\u9fff])\s+([\u4e00-\u9fff])", r"\1\2", s)
    return s


def fuzzy_substring_score(needle: str, haystack: str) -> float:
    if not needle or not haystack:
        return 0.0
    if needle in haystack:
        return 1.0
    n_len = len(needle)
    if len(haystack) <= n_len + 20:
        return difflib.SequenceMatcher(None, needle, haystack).ratio()

    tokens = [t for t in re.split(r"[\s,.;:()\[\]]+", needle) if len(t) >= 3]
    candidate_positions: List[int] = []
    for tok in tokens[:6]:
        start = 0
        hits = 0
        while hits < 4:
            pos = haystack.find(tok, start)
            if pos == -1:
                break
            candidate_positions.append(max(0, pos - n_len // 2))
            start = pos + len(tok)
            hits += 1

    if not candidate_positions:
        step = max(20, n_len // 3)
        candidate_positions = list(range(0, max(1, len(haystack) - n_len + 1), step))

    best = 0.0
    win = int(n_len * 1.25) + 12
    for pos in candidate_positions[:40]:
        sub = haystack[pos:pos + win]
        score = difflib.SequenceMatcher(None, needle, sub).ratio()
        if score > best:
            best = score
            if best >= 0.96:
                break
    return round(best, 4)


def extract_significant_numbers(text: str) -> List[str]:
    if not text:
        return []
    norm = unicodedata.normalize("NFKC", text)
    cleaned = re.sub(r"\[[^\]]*\]", " ", norm)
    cleaned = re.sub(r"\b(?:KI|sec|P)\d+(?:\.\d+)*\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b(?:Section|Sec\.?|Fig\.?|Figure|Table|Eq\.?|Page|p\.)\s*\d+(?:\.\d+)*", " ", cleaned, flags=re.IGNORECASE)

    found: List[str] = []
    patterns = [
        r"\b\d+(?:\.\d+)?\s*%",
        r"\b\d+\.\d+(?:[eE][+-]?\d+)?\b",
        r"\b\d+(?:,\d{3})+(?:\.\d+)?\b",
        r"\b\d+[eE][+-]?\d+\b",
        r"\b\d{2,}\b",
    ]
    for pat in patterns:
        for m in re.finditer(pat, cleaned):
            tok = m.group(0).replace(",", "").replace(" ", "")
            if re.fullmatch(r"(?:19|20)\d{2}", tok):
                continue
            if tok not in found:
                found.append(tok)
    return found


def number_present_in_text(num_token: str, normalized_page: str) -> bool:
    raw_num = num_token.rstrip("%")
    if raw_num in normalized_page:
        return True
    try:
        val = float(raw_num)
        if val.is_integer() and int(val) >= 1000:
            if f"{int(val):,}" in normalized_page:
                return True
        compact = f"{val:g}".lower()
        if compact in normalized_page:
            return True
    except ValueError:
        pass
    return False


def build_index_lookup(doc_index: Dict[str, Any]) -> Dict[str, Any]:
    by_source: Dict[str, Dict[str, Any]] = {}
    all_pages: List[Tuple[str, int, str]] = []
    all_sections: List[Dict[str, Any]] = []

    for src in doc_index.get("sources", []):
        sname = src["source_file"]
        bname = src.get("basename", Path(sname).name)
        pages_map: Dict[int, str] = {}
        page_types: Dict[int, str] = {}
        paras_map: Dict[str, str] = {}
        paras_by_page: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
        secs_by_id: Dict[str, Dict[str, Any]] = {}

        for p in src.get("pages", []):
            pnum = int(p["page"])
            norm_p = normalize_text(p.get("text", ""))
            pages_map[pnum] = norm_p
            page_types[pnum] = str(p.get("page_type", "physical"))
            all_pages.append((sname, pnum, norm_p))
        for para in src.get("paragraphs", []):
            norm_para = normalize_text(para.get("text", ""))
            paras_map[para["paragraph_id"]] = norm_para
            paras_by_page[int(para["page"])].append({**para, "_norm": norm_para})
        for sec in src.get("sections", []):
            secs_by_id[sec["section_id"]] = sec
            all_sections.append({**sec, "source_file": sname})

        entry = {
            "source_file": sname,
            "basename": bname,
            "page_count": len(pages_map),
            "pages": pages_map,
            "page_types": page_types,
            "paragraphs": paras_map,
            "paragraphs_by_page": paras_by_page,
            "sections_by_id": secs_by_id,
            "sections": src.get("sections", []),
        }
        by_source[sname] = entry
        by_source[bname] = entry

    return {"by_source": by_source, "all_pages": all_pages, "all_sections": all_sections}


def collect_anchor_contexts(result: Dict[str, Any]) -> List[Dict[str, Any]]:
    contexts: List[Dict[str, Any]] = []

    for idx, sec in enumerate(result.get("section_summaries") or []):
        if not isinstance(sec, dict):
            continue
        claim_txt = " ".join(
            str(sec.get(k, "")) for k in ("purpose", "methods_or_arguments", "key_results", "conclusions")
        )
        for a_idx, anc in enumerate(sec.get("anchors") or []):
            if isinstance(anc, dict):
                contexts.append({"path": f"section_summaries[{idx}].anchors[{a_idx}]", "claim_text": claim_txt, "anchor": anc})

    card = result.get("paper_card")
    if isinstance(card, dict):
        for a_idx, anc in enumerate(card.get("anchors") or []):
            if isinstance(anc, dict):
                contexts.append({"path": f"paper_card.anchors[{a_idx}]", "claim_text": "", "anchor": anc})
        for f_idx, kf in enumerate(card.get("key_findings") or []):
            if isinstance(kf, dict):
                claim_txt = f"{kf.get('claim', '')} {kf.get('metrics_or_values', '')}"
                for a_idx, anc in enumerate(kf.get("anchors") or []):
                    if isinstance(anc, dict):
                        contexts.append({
                            "path": f"paper_card.key_findings[{f_idx}].anchors[{a_idx}]",
                            "claim_text": claim_txt,
                            "anchor": anc,
                        })

    for idx, ki in enumerate(result.get("knowledge_items") or []):
        if not isinstance(ki, dict):
            continue
        claim_txt = f"{ki.get('canonical_name', '')} {ki.get('definition_or_statement', '')} {ki.get('validity_scope', '')}"
        for a_idx, anc in enumerate(ki.get("anchors") or []):
            if isinstance(anc, dict):
                contexts.append({"path": f"knowledge_items[{idx}].anchors[{a_idx}]", "claim_text": claim_txt, "anchor": anc})

    core_keys = {
        "case_id", "status", "status_reason", "material_hazards", "sources",
        "section_summaries", "paper_card", "knowledge_items", "uncertainty", "change_records",
    }

    def walk_custom(obj: Any, prefix: str) -> None:
        if isinstance(obj, dict):
            if isinstance(obj.get("anchors"), list):
                claim_parts = [str(v) for k, v in obj.items() if k != "anchors" and isinstance(v, (str, int, float))]
                claim_txt = " ".join(claim_parts)
                for a_idx, anc in enumerate(obj["anchors"]):
                    if isinstance(anc, dict):
                        contexts.append({"path": f"{prefix}.anchors[{a_idx}]", "claim_text": claim_txt, "anchor": anc})
            for k, v in obj.items():
                if k != "anchors":
                    walk_custom(v, f"{prefix}.{k}")
        elif isinstance(obj, list):
            for i, item in enumerate(obj):
                walk_custom(item, f"{prefix}[{i}]")

    for k, v in result.items():
        if k not in core_keys:
            walk_custom(v, k)

    return contexts


def verify_single_anchor(
    anc: Dict[str, Any],
    lookup: Dict[str, Any],
    fuzzy_threshold: float = 0.85,
    annotate: bool = False,
) -> Dict[str, Any]:
    src_name = str(anc.get("source_file") or "")
    page_raw = anc.get("page")
    quote_raw = str(anc.get("quote") or "").strip()
    sec_id = str(anc.get("section_id") or "").strip()
    sec_title = str(anc.get("section_title") or "").strip()
    para_id = str(anc.get("paragraph_id") or "").strip()

    src_entry = lookup["by_source"].get(src_name) or lookup["by_source"].get(Path(src_name).name)
    if src_entry is None and len({e["source_file"] for e in lookup["by_source"].values()}) == 1:
        src_entry = next(iter(lookup["by_source"].values()))

    if src_entry is None:
        res = {
            "status": "source_not_found",
            "verified": False,
            "score": 0.0,
            "detail": f"Source file '{src_name}' not found in doc_index.json.",
        }
        if annotate:
            anc["verified_status"] = res["status"]
        return res

    try:
        page = int(page_raw)
    except (TypeError, ValueError):
        res = {
            "status": "page_out_of_range",
            "verified": False,
            "score": 0.0,
            "detail": f"Invalid non-integer page '{page_raw}'.",
        }
        if annotate:
            anc["verified_status"] = res["status"]
        return res

    if page < 1 or page > src_entry["page_count"]:
        res = {
            "status": "page_out_of_range",
            "verified": False,
            "score": 0.0,
            "detail": f"Page {page} outside valid range [1, {src_entry['page_count']}].",
        }
        if annotate:
            anc["verified_status"] = res["status"]
        return res

    norm_quote = normalize_text(quote_raw)
    if not norm_quote:
        res = {
            "status": "missing_quote",
            "verified": False,
            "score": 0.0,
            "detail": "Anchor has empty quote string.",
        }
        if annotate:
            anc["verified_status"] = res["status"]
        return res

    page_text = src_entry["pages"].get(page, "")
    para_text = src_entry["paragraphs"].get(para_id, "") if para_id else ""

    exact_para = bool(para_text and norm_quote in para_text)
    exact_page = norm_quote in page_text

    status = "unverified_quote"
    score = 0.0
    verified = False
    suggested_page: Optional[int] = None
    suggested_source: Optional[str] = None
    matched_para_obj: Optional[Dict[str, Any]] = None

    if exact_para or exact_page:
        status = "verified_exact"
        score = 1.0
        verified = True
        # Check unique exact paragraph match on claimed page for safe annotation
        hits = [p for p in src_entry["paragraphs_by_page"].get(page, []) if norm_quote in p["_norm"]]
        if len(hits) == 1:
            matched_para_obj = hits[0]
    else:
        score = fuzzy_substring_score(norm_quote, para_text or page_text)
        if para_text and score < fuzzy_threshold:
            score = max(score, fuzzy_substring_score(norm_quote, page_text))
        if score >= fuzzy_threshold:
            status = "verified_fuzzy"
            verified = True
        else:
            best_other_score = 0.0
            for s_name, p_num, p_txt in lookup["all_pages"]:
                if s_name == src_entry["source_file"] and p_num == page:
                    continue
                if norm_quote in p_txt:
                    best_other_score = 1.0
                    suggested_page = p_num
                    suggested_source = s_name
                    break
                sc = fuzzy_substring_score(norm_quote, p_txt)
                if sc > best_other_score:
                    best_other_score = sc
                    suggested_page = p_num
                    suggested_source = s_name
            if best_other_score >= fuzzy_threshold and suggested_page is not None:
                status = "wrong_page_found_elsewhere"
                score = best_other_score
                verified = False

    if annotate:
        anc["verified_status"] = status
        anc["match_score"] = score
        if not anc.get("page_type"):
            anc["page_type"] = src_entry["page_types"].get(page, "physical")
        if matched_para_obj is not None:
            if not anc.get("paragraph_id"):
                anc["paragraph_id"] = matched_para_obj["paragraph_id"]
            if not anc.get("section_id"):
                anc["section_id"] = matched_para_obj["section_id"]
            if not anc.get("section_title"):
                anc["section_title"] = matched_para_obj["section_title"]

    section_warning = None
    if verified and (sec_id or sec_title):
        sec_obj = src_entry["sections_by_id"].get(sec_id) if sec_id else None
        if sec_obj is not None:
            if not (sec_obj["start_page"] <= page <= sec_obj["end_page"]):
                section_warning = (
                    f"Section '{sec_id}' spans p.{sec_obj['start_page']}–{sec_obj['end_page']}, "
                    f"which does not include claimed p.{page}."
                )
        elif sec_title:
            norm_st = normalize_text(sec_title)
            matched_sec = any(
                (norm_st in normalize_text(s["section_title"]) or normalize_text(s["section_title"]) in norm_st)
                and s["start_page"] <= page <= s["end_page"]
                for s in src_entry["sections"]
            )
            if not matched_sec and src_entry["sections"]:
                section_warning = f"Section title '{sec_title}' did not match sections covering p.{page}."

    out: Dict[str, Any] = {
        "status": status,
        "verified": verified,
        "score": score,
        "source_file": src_entry["source_file"],
        "page": page,
    }
    if suggested_page is not None:
        out["suggested_page"] = suggested_page
        out["suggested_source"] = suggested_source
        out["detail"] = f"Quote not on p.{page}; found on p.{suggested_page} ({suggested_source}) with score {score}."
    elif not verified:
        out["detail"] = f"Quote not matched on p.{page} (best score {score}) and not found on any other page."
    if section_warning:
        out["section_warning"] = section_warning
    return out


def extract_contract_required_fields(case_data: Dict[str, Any]) -> List[str]:
    fields: List[str] = []

    def harvest(oc: Any) -> None:
        if isinstance(oc, list):
            for item in oc:
                if isinstance(item, str) and item not in fields:
                    fields.append(item)
            return
        if not isinstance(oc, dict):
            return
        for nested_k in ("json_schema", "result_json", "schema", "output_schema"):
            if isinstance(oc.get(nested_k), (dict, list)):
                harvest(oc[nested_k])
        for k in ("required_fields", "fields", "keys", "required"):
            val = oc.get(k)
            if isinstance(val, list):
                for item in val:
                    name = item if isinstance(item, str) else (item.get("name") if isinstance(item, dict) else None)
                    if isinstance(name, str) and name not in fields:
                        fields.append(name)
            elif isinstance(val, dict):
                for fk in val.keys():
                    if str(fk) not in fields:
                        fields.append(str(fk))
        if isinstance(oc.get("properties"), dict):
            for fk in oc["properties"].keys():
                if str(fk) not in fields:
                    fields.append(str(fk))
        meta_keys = {
            "required_fields", "fields", "keys", "required", "properties",
            "artifacts", "files", "required_files", "deliverables", "output_files",
            "json_schema", "result_json", "schema", "output_schema",
            "format", "type", "description", "title", "additionalProperties", "$schema",
        }
        for k in oc.keys():
            if k not in meta_keys and str(k) not in fields:
                fields.append(str(k))

    for ck in ("output_contract", "output_schema", "required_outputs"):
        if ck in case_data:
            harvest(case_data.get(ck))
    return fields


def initials_of(term: str) -> str:
    words = [w for w in re.split(r"[\s\-_/]+", term.strip()) if w and w[0].isalnum()]
    if len(words) < 2:
        return ""
    return "".join(w[0].lower() for w in words)


def detect_knowledge_duplicates(
    items: List[Dict[str, Any]],
    synonym_groups: Optional[List[List[str]]] = None,
) -> List[Dict[str, Any]]:
    """Detect acronym, alias, canonical, and configured bilingual synonym duplicates."""
    clusters: List[Dict[str, Any]] = []
    token_to_items: Dict[str, Set[int]] = defaultdict(set)

    # Build lookup from normalized term -> synonym group id
    syn_map: Dict[str, str] = {}
    for g_idx, grp in enumerate(synonym_groups or []):
        gid = f"syn_grp_{g_idx}"
        for term in grp:
            nt = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", normalize_text(term))
            if nt:
                syn_map[nt] = gid

    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        cname = str(item.get("canonical_name") or "").strip()
        surfaces = [cname] + [str(a).strip() for a in (item.get("aliases") or []) if str(a).strip()]

        def_str = str(item.get("definition_or_statement") or "")
        for m in re.finditer(r"([A-Z][A-Za-z\- ]{3,60})\s*\(([A-Z][A-Z0-9\-]{1,10})\)", f"{cname} {def_str}"):
            if initials_of(m.group(1)) == m.group(2).lower():
                surfaces.extend([m.group(1).strip(), m.group(2).strip()])

        for surf in surfaces:
            norm = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", normalize_text(surf))
            if norm:
                token_to_items[norm].add(idx)
                if norm in syn_map:
                    token_to_items[syn_map[norm]].add(idx)
            ini = initials_of(surf)
            if len(ini) >= 2:
                token_to_items[ini].add(idx)

    parent = {i: i for i in range(len(items))}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    reasons: Dict[Tuple[int, int], str] = {}
    for tok, idxs in token_to_items.items():
        if len(idxs) > 1:
            sorted_i = sorted(idxs)
            for j in range(1, len(sorted_i)):
                union(sorted_i[0], sorted_i[j])
                reasons[(sorted_i[0], sorted_i[j])] = tok

    groups: Dict[int, List[int]] = defaultdict(list)
    for i in range(len(items)):
        groups[find(i)].append(i)

    for grp in groups.values():
        if len(grp) > 1:
            matched_keys = sorted({reasons.get((grp[0], g), "alias/acronym") for g in grp[1:]})
            clusters.append({
                "item_ids": [items[i].get("item_id", f"idx_{i}") for i in grp],
                "canonical_names": [items[i].get("canonical_name", "") for i in grp],
                "matched_on": matched_keys,
                "suggestion": "Merge into a single canonical knowledge item and move variants into aliases.",
            })
    return clusters


def detect_internal_numeric_conflicts(result: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Detect contradictory numeric values attached to the same metric label (English & Chinese)."""
    en_pat = re.compile(
        r"\b([A-Za-z][A-Za-z0-9_\-\s]{1,28}?)\s*(?:=|:|is|of|was|achieved|reached)\s*(\d+(?:\.\d+)?\s*(?:%|kg|g|mg|um|nm|mm|cm|m|s|ms|h|hr|hours|K|C|°C|MPa|kPa|Hz|dB|eV|mol|M)?)\b",
        re.IGNORECASE,
    )
    zh_pat = re.compile(
        r"([\u4e00-\u9fff]{2,10})\s*(?:为|是|达|达到|约|约为|=|:|：)\s*(\d+(?:\.\d+)?\s*(?:%|kg|g|mg|um|nm|mm|cm|m|s|ms|h|小时|K|°C|C|MPa|kPa|Hz|eV)?)",
    )
    records: Dict[str, List[Tuple[str, str]]] = defaultdict(list)

    def scan(text: str, loc: str) -> None:
        for m in en_pat.finditer(text):
            raw_key = normalize_text(m.group(1))
            if raw_key in {"it", "this", "that", "value", "number", "total", "range", "group", "set", "model", "version", "page", "table", "figure", "section"}:
                continue
            val = re.sub(r"\s+", "", m.group(2)).lower()
            if not re.search(r"\d", val):
                continue
            words = [w for w in raw_key.split() if w not in {"the", "a", "an", "of", "at", "in", "for", "with", "our", "mean", "average"}]
            if not words:
                continue
            mkey = " ".join(words[-2:])
            records[mkey].append((val, loc))

        for m in zh_pat.finditer(text):
            zh_key = m.group(1).strip()
            # Trim common leading Chinese glue words ("的", "其", "该", "在", "总")
            zh_key = re.sub(r"^[其该在并和与及则且的]+", "", zh_key)
            if len(zh_key) < 2 or zh_key in {"本文", "实验", "结果", "数据", "样本", "数量", "范围", "总共", "时间"}:
                continue
            val = re.sub(r"\s+", "", m.group(2)).lower()
            if re.search(r"\d", val):
                records[zh_key].append((val, loc))

    for idx, sec in enumerate(result.get("section_summaries") or []):
        if isinstance(sec, dict):
            scan(str(sec.get("key_results", "")), f"section_summaries[{idx}]")
            scan(str(sec.get("conclusions", "")), f"section_summaries[{idx}]")

    card = result.get("paper_card") or {}
    if isinstance(card, dict):
        for idx, kf in enumerate(card.get("key_findings") or []):
            if isinstance(kf, dict):
                scan(f"{kf.get('claim', '')} {kf.get('metrics_or_values', '')}", f"paper_card.key_findings[{idx}]")

    for idx, ki in enumerate(result.get("knowledge_items") or []):
        if isinstance(ki, dict):
            scan(f"{ki.get('canonical_name', '')}: {ki.get('definition_or_statement', '')}", f"knowledge_items[{idx}]")

    conflicts: List[Dict[str, Any]] = []
    for mkey, obs in records.items():
        distinct_vals = sorted({v for v, _ in obs})
        if len(distinct_vals) > 1:
            nums = set()
            for v in distinct_vals:
                m_n = re.match(r"(\d+(?:\.\d+)?)(.*)", v)
                if m_n:
                    nums.add((float(m_n.group(1)), m_n.group(2)))
            if len(nums) > 1:
                conflicts.append({
                    "metric_key": mkey,
                    "observed_values": [{"value": v, "location": loc} for v, loc in obs],
                    "detail": f"Metric '{mkey}' has differing numeric values {distinct_vals} across note locations.",
                })
    return conflicts


def audit_result(
    doc_index: Dict[str, Any],
    result: Dict[str, Any],
    case_data: Optional[Dict[str, Any]] = None,
    config_path: Optional[Path] = None,
    annotate: bool = False,
) -> Dict[str, Any]:
    vcfg, syn_groups = load_verify_config(config_path)
    fuzzy_th = float(vcfg.get("fuzzy_quote_threshold", 0.85))
    min_hit_pass = float(vcfg.get("min_anchor_hit_rate_for_pass", 0.90))
    min_sec_warn = float(vcfg.get("min_section_alignment_warning_threshold", 0.75))

    lookup = build_index_lookup(doc_index)
    issues: List[Dict[str, Any]] = []
    human_checklist: List[str] = []

    # 1. Contract & envelope audit
    status = result.get("status")
    if status not in VALID_STATUSES:
        issues.append({"severity": "error", "category": "contract", "detail": f"Invalid status '{status}'; must be one of {sorted(VALID_STATUSES)}."})

    if not result.get("case_id"):
        issues.append({"severity": "error", "category": "contract", "detail": "Missing non-empty 'case_id'."})
    elif case_data:
        expected_cid = str(case_data.get("case_id") or case_data.get("id") or "")
        if expected_cid and str(result.get("case_id")) != expected_cid:
            issues.append({
                "severity": "error",
                "category": "contract",
                "detail": f"case_id mismatch: got '{result.get('case_id')}', expected '{expected_cid}'.",
            })

    for core_req in ("sources", "uncertainty", "change_records"):
        if core_req not in result:
            issues.append({"severity": "error", "category": "contract", "detail": f"Missing required core key '{core_req}'."})

    contract_fields = extract_contract_required_fields(case_data or {})
    present_contract = 0
    missing_contract_fields: List[str] = []
    for fk in contract_fields:
        val = result.get(fk)
        is_empty = val is None or (isinstance(val, (str, list, dict)) and len(val) == 0)
        if fk not in result or (status == "completed" and is_empty):
            missing_contract_fields.append(fk)
            issues.append({
                "severity": "error",
                "category": "output_contract",
                "detail": f"Required output_contract field '{fk}' is missing or empty.",
            })
        else:
            present_contract += 1
    contract_completeness_rate = round(present_contract / len(contract_fields), 4) if contract_fields else 1.0

    if status == "completed":
        raw_str = json.dumps(result, ensure_ascii=False)
        ph = PLACEHOLDER_RE.findall(raw_str)
        if ph:
            issues.append({
                "severity": "warning",
                "category": "placeholder",
                "detail": f"Detected placeholder tokens {sorted(set(ph))} while status is 'completed'.",
            })

    # 2. Section alignment coverage AND order monotonicity audit (respects in_scope=False)
    real_core_sections = [
        s for s in lookup["all_sections"]
        if s.get("in_scope", True) and not OPTIONAL_SECTION_RE.search(s.get("section_title", ""))
    ]
    top_levels = sorted({s.get("level", 1) for s in real_core_sections})
    if top_levels:
        chosen_level = top_levels[0]
        at_chosen = [s for s in real_core_sections if s.get("level", 1) == chosen_level]
        if len(at_chosen) == 1 and len(top_levels) > 1:
            at_next = [s for s in real_core_sections if s.get("level", 1) == top_levels[1]]
            if len(at_next) >= 2:
                chosen_level = top_levels[1]
        real_core_sections = [s for s in real_core_sections if s.get("level", 1) == chosen_level]

    reported_sections = [s for s in (result.get("section_summaries") or []) if isinstance(s, dict)]
    matched_real = 0
    matched_order_indices: List[int] = []
    for r_idx, rsec in enumerate(real_core_sections):
        r_id = rsec["section_id"]
        r_norm = normalize_text(rsec["section_title"])
        found_pos = None
        for rep_idx, s in enumerate(reported_sections):
            s_norm = normalize_text(str(s.get("section_title", "")))
            if s.get("section_id") == r_id or (r_norm and s_norm and (r_norm in s_norm or s_norm in r_norm)):
                found_pos = rep_idx
                break
        if found_pos is not None:
            matched_real += 1
            matched_order_indices.append(found_pos)

    section_alignment_score = round(matched_real / len(real_core_sections), 4) if real_core_sections else 1.0
    inversions = 0
    for i in range(len(matched_order_indices) - 1):
        if matched_order_indices[i] > matched_order_indices[i + 1]:
            inversions += 1
    section_order_monotonic = inversions == 0
    if real_core_sections and section_alignment_score < min_sec_warn and status == "completed":
        issues.append({
            "severity": "warning",
            "category": "section_alignment",
            "detail": f"Only {matched_real}/{len(real_core_sections)} core sections from doc_index.json are covered in section_summaries.",
        })
    if vcfg.get("require_section_order_monotonicity", True) and not section_order_monotonic and status == "completed":
        issues.append({
            "severity": "warning",
            "category": "section_order",
            "detail": f"section_summaries order deviates from the paper's true section order ({inversions} order inversion(s)).",
        })

    # Ensure sections & findings carry anchors when completed
    if status == "completed":
        for idx, s in enumerate(reported_sections):
            if not (s.get("anchors") or []):
                issues.append({
                    "severity": "warning",
                    "category": "missing_anchor",
                    "path": f"section_summaries[{idx}]",
                    "detail": f"Section summary '{s.get('section_title', idx)}' has no evidence anchor.",
                })
        card_chk = result.get("paper_card") if isinstance(result.get("paper_card"), dict) else {}
        for f_idx, kf in enumerate(card_chk.get("key_findings") or []):
            if isinstance(kf, dict) and not (kf.get("anchors") or []):
                issues.append({
                    "severity": "warning",
                    "category": "missing_anchor",
                    "path": f"paper_card.key_findings[{f_idx}]",
                    "detail": "Key finding has no evidence anchor.",
                })

    # 3. Anchor & numeric grounding audit
    anchor_contexts = collect_anchor_contexts(result)
    anchor_results: List[Dict[str, Any]] = []
    verified_count = 0
    claim_groups: Dict[str, Dict[str, Any]] = {}

    for ctx in anchor_contexts:
        res = verify_single_anchor(ctx["anchor"], lookup, fuzzy_threshold=fuzzy_th, annotate=annotate)
        entry = {"path": ctx["path"], **res}
        anchor_results.append(entry)
        if res["verified"]:
            verified_count += 1
        else:
            issues.append({
                "severity": "error",
                "category": "anchor_verification",
                "path": ctx["path"],
                "status": res["status"],
                "detail": res.get("detail", "Anchor failed verification."),
                **({"suggested_page": res["suggested_page"]} if "suggested_page" in res else {}),
            })
        if res.get("section_warning"):
            issues.append({
                "severity": "warning",
                "category": "anchor_section_mismatch",
                "path": ctx["path"],
                "detail": res["section_warning"],
            })

        parent_path = re.sub(r"\.anchors\[\d+\]$", "", ctx["path"])
        grp = claim_groups.setdefault(parent_path, {"claim_text": ctx["claim_text"], "pages": []})
        if res.get("source_file") and isinstance(res.get("page"), int):
            src_e = lookup["by_source"].get(res["source_file"])
            if src_e and res["page"] in src_e["pages"]:
                grp["pages"].append(src_e["pages"][res["page"]])

    anchor_total = len(anchor_contexts)
    anchor_hit_rate = round(verified_count / anchor_total, 4) if anchor_total else (0.0 if status == "completed" else 1.0)
    if anchor_total == 0 and status == "completed":
        issues.append({"severity": "error", "category": "anchor_verification", "detail": "Zero evidence anchors provided for a completed result."})

    num_total = 0
    num_grounded = 0
    numeric_issues: List[Dict[str, Any]] = []
    for ppath, grp in claim_groups.items():
        nums = extract_significant_numbers(grp["claim_text"])
        combined_pages = " ".join(grp["pages"])
        for num in nums:
            num_total += 1
            if number_present_in_text(num, combined_pages):
                num_grounded += 1
            else:
                numeric_issues.append({
                    "path": ppath,
                    "ungrounded_number": num,
                    "detail": f"Numeric token '{num}' in claim does not appear on its cited anchor page(s).",
                })
                issues.append({
                    "severity": "warning",
                    "category": "numeric_grounding",
                    "path": ppath,
                    "detail": f"Number '{num}' not found on cited page(s); verify or mark derived/human_confirm_required.",
                })
    numeric_grounding_rate = round(num_grounded / num_total, 4) if num_total else 1.0

    # 4. Knowledge items dedup & review_mode audit
    ki_list = [x for x in (result.get("knowledge_items") or []) if isinstance(x, dict)]
    duplicate_clusters = detect_knowledge_duplicates(ki_list, synonym_groups=syn_groups)
    for cl in duplicate_clusters:
        issues.append({
            "severity": "warning",
            "category": "knowledge_dedup",
            "detail": f"Potential duplicate knowledge items {cl['item_ids']} ({cl['canonical_names']}) matched on {cl['matched_on']}.",
        })
    for idx, ki in enumerate(ki_list):
        rm = ki.get("review_mode")
        if rm not in VALID_REVIEW_MODES:
            issues.append({
                "severity": "warning",
                "category": "review_mode",
                "path": f"knowledge_items[{idx}]",
                "detail": f"Invalid or missing review_mode '{rm}'; expected one of {sorted(VALID_REVIEW_MODES)}.",
            })
        elif rm == "human_confirm_required":
            reason = str(ki.get("review_reason") or "").strip()
            if not reason:
                issues.append({
                    "severity": "warning",
                    "category": "review_reason",
                    "path": f"knowledge_items[{idx}]",
                    "detail": "Item marked 'human_confirm_required' should provide a non-empty 'review_reason'.",
                })
            human_checklist.append(
                f"Confirm knowledge item {ki.get('item_id', idx)} ('{ki.get('canonical_name', '')}'): {reason or 'marked for human review'}"
            )
        if status == "completed" and not (ki.get("anchors") or []):
            issues.append({
                "severity": "warning",
                "category": "missing_anchor",
                "path": f"knowledge_items[{idx}]",
                "detail": f"Knowledge item '{ki.get('canonical_name', idx)}' has no evidence anchor.",
            })

    # 5. Preconditions, limitations & internal conflict audit
    card = result.get("paper_card") if isinstance(result.get("paper_card"), dict) else {}
    if status == "completed":
        if vcfg.get("require_validity_preconditions", True) and not card.get("validity_preconditions"):
            issues.append({
                "severity": "warning",
                "category": "preconditions",
                "detail": "paper_card.validity_preconditions is empty; explicitly record premises required for conclusions to hold.",
            })
        if vcfg.get("require_limitations", True) and not card.get("limitations"):
            issues.append({
                "severity": "warning",
                "category": "limitations",
                "detail": "paper_card.limitations is empty; record author-stated limits or explicitly note not_reported.",
            })

    detected_conflicts = detect_internal_numeric_conflicts(result)
    for conf in detected_conflicts:
        issues.append({
            "severity": "warning",
            "category": "internal_conflict",
            "detail": conf["detail"],
        })
        human_checklist.append(f"Resolve numeric conflict on '{conf['metric_key']}': {conf['detail']}")

    unc = result.get("uncertainty") if isinstance(result.get("uncertainty"), dict) else {}
    for u in unc.get("unverifiable") or []:
        if isinstance(u, dict):
            human_checklist.append(
                f"Unverifiable item '{u.get('field_or_question', '')}' ({u.get('anchor_or_page', '')}): {u.get('human_takeover_hint') or u.get('reason', '')}"
            )

    # Guard against falsely labeling unreadable/scanned/encrypted material as 'not_reported'
    unreadable_hazards = [
        h for h in (doc_index.get("hazards") or [])
        if h.get("type") in ("encrypted_pdf", "pdf_backend_unavailable", "empty_input")
        or (h.get("type") == "scanned_pdf" and bool(h.get("ocr_unresolved_pages")))
    ]
    if unreadable_hazards and (unc.get("not_reported") or []):
        issues.append({
            "severity": "warning",
            "category": "epistemic_boundary",
            "detail": (
                "Source has unreadable/unresolved scanned or encrypted material; verify that items in "
                "uncertainty.not_reported were genuinely absent from readable pages rather than unread/unverifiable."
            ),
        })

    error_count = sum(1 for i in issues if i["severity"] == "error")
    warning_count = sum(1 for i in issues if i["severity"] == "warning")
    overall_pass = (error_count == 0) and (contract_completeness_rate == 1.0) and (anchor_hit_rate >= min_hit_pass if anchor_total else status != "completed")

    return {
        "schema_version": "1.1",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "case_id": result.get("case_id"),
        "result_status": status,
        "summary": {
            "overall_pass": overall_pass,
            "error_count": error_count,
            "warning_count": warning_count,
            "contract_completeness_rate": contract_completeness_rate,
            "missing_contract_fields": missing_contract_fields,
            "section_alignment_score": section_alignment_score,
            "section_order_monotonic": section_order_monotonic,
            "section_order_inversions": inversions,
            "anchor_total": anchor_total,
            "anchor_verified": verified_count,
            "anchor_hit_rate": anchor_hit_rate,
            "numeric_total": num_total,
            "numeric_grounded": num_grounded,
            "numeric_grounding_rate": numeric_grounding_rate,
            "duplicate_cluster_count": len(duplicate_clusters),
            "conflict_count": len(detected_conflicts),
        },
        "anchor_results": anchor_results,
        "numeric_issues": numeric_issues,
        "duplicate_clusters": duplicate_clusters,
        "detected_conflicts": detected_conflicts,
        "issues": issues,
        "human_review_checklist": human_checklist,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify structured notes, anchors, numbers, deduplication, and contract compliance.")
    parser.add_argument("--index", required=True, help="Path to doc_index.json")
    parser.add_argument("--result", required=True, help="Path to result.json")
    parser.add_argument("--case", default=None, help="Optional path to case.json")
    parser.add_argument("--config", default=None, help="Optional path to parser_config.json")
    parser.add_argument("--report", required=True, help="Output path for verification_report.json")
    parser.add_argument(
        "--annotate-result",
        action="store_true",
        help="Conservatively stamp verified_status/match_score and unique exact paragraph/section metadata back onto result.json (never alters claims).",
    )
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if overall_pass is false.")
    args = parser.parse_args()

    doc_index = json.loads(Path(args.index).read_text(encoding="utf-8"))
    result_path = Path(args.result)
    result = json.loads(result_path.read_text(encoding="utf-8"))
    case_data = json.loads(Path(args.case).read_text(encoding="utf-8")) if args.case and Path(args.case).exists() else None

    report = audit_result(
        doc_index,
        result,
        case_data,
        config_path=Path(args.config) if args.config else None,
        annotate=args.annotate_result,
    )
    if args.annotate_result:
        result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(report["summary"], ensure_ascii=False))
    if args.strict and not report["summary"]["overall_pass"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
