#!/usr/bin/env python3
"""Programmatic Evidence Anchor Verifier, Deduplicator, Conflict & Contract Auditor (v1.4).

Audits /app/output/result.json against /app/work/doc_index.json and /input/case.json:
  1. Single-source-of-truth output_contract extraction (imported from plan_contract.py)
  2. True contract completeness & section-alignment/order checks (multi-paper aware, phantom section check)
  3. Evidence anchor verification: paragraph_page_mismatch check, enhanced text/LaTeX/CJK/unit normalization,
     autojunk=False longest-match fuzzy scoring, suspect_quote vs unverified_quote, token-prefiltered
     page-scan with monotonic time budget, and threshold-gated repair hints
  4. Single-pass longest-match boundary-safe numeric grounding (ratio & SI unit equivalence)
  5. Condition-aware bilingual (EN + ZH) numeric conflict detection (separates condition_variants)
  6. Ambiguity-safe acronym/synonym deduplication, hyphen-folded expansion guard, cross-script sanity check
  7. Split blocking vs advisory readiness_gate (overall_pass == error_count == 0 and all blocking gates)
  8. Safe atomic write order: writes verification_report.json FIRST, then annotated result.json (schema-clean)
"""

import argparse
import difflib
import importlib.util
import json
import os
import re
import sys
import time
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = SCRIPT_DIR.parent / "config" / "parser_config.json"

VALID_STATUSES = {"completed", "partial", "unverifiable", "refused"}
VALID_REVIEW_MODES = {"machine_verified", "human_confirm_required"}
PLACEHOLDER_RE = re.compile(r"\b(TODO|TBD|FIXME|INSERT_HERE|PLACEHOLDER)\b", re.IGNORECASE)
OPTIONAL_SECTION_RE = re.compile(
    r"^(?:title\s*[:：])|\b(references|bibliography|acknowledg|appendix|front\s*matter)\b|参考文献|致谢|附录",
    re.IGNORECASE,
)

# Common LaTeX symbol replacements before math delimiter stripping
LATEX_SYMBOL_MAP: List[Tuple[str, str]] = [
    (r"\varepsilon", "ε"),
    (r"\epsilon", "ε"),
    (r"\varphi", "φ"),
    (r"\alpha", "α"),
    (r"\beta", "β"),
    (r"\gamma", "γ"),
    (r"\delta", "δ"),
    (r"\theta", "θ"),
    (r"\lambda", "λ"),
    (r"\mu", "μ"),
    (r"\pi", "π"),
    (r"\sigma", "σ"),
    (r"\tau", "τ"),
    (r"\phi", "φ"),
    (r"\omega", "ω"),
    (r"\Delta", "Δ"),
    (r"\Sigma", "Σ"),
    (r"\Omega", "Ω"),
    (r"\times", "×"),
    (r"\pm", "±"),
    (r"\leq", "<="),
    (r"\le", "<="),
    (r"\geq", ">="),
    (r"\ge", ">="),
    (r"\approx", "≈"),
    (r"\neq", "!="),
    (r"\ne", "!="),
    (r"\%", "%"),
]

# Single-pass longest-match numeric token regex
NUM_TOKEN_WITH_UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9.])((?:(?<!\d)-)?(?:"
    r"\d+(?:,\d{3})*(?:\.\d+)?\s*%"
    r"|\d+(?:\.\d+)?[eE][+-]?\d+"
    r"|\d+(?:,\d{3})+\.\d+"
    r"|\d+(?:,\d{3})+"
    r"|\d+\.\d+"
    r"|\d{2,}"
    r"))(?!\d)(?:\s*(kg|mg|ug|μg|g|km|cm|mm|um|μm|nm|m|ml|l|gpa|mpa|kpa|pa|hours|hrs|hr|h|min|ms|s)\b)?",
    re.IGNORECASE,
)

# Canonical SI unit conversion factors: unit -> (dimension, multiplier_to_base)
UNIT_CANONICAL: Dict[str, Tuple[str, float]] = {
    "kg": ("mass", 1000.0),
    "g": ("mass", 1.0),
    "mg": ("mass", 1e-3),
    "ug": ("mass", 1e-6),
    "μg": ("mass", 1e-6),
    "km": ("length", 1000.0),
    "m": ("length", 1.0),
    "cm": ("length", 1e-2),
    "mm": ("length", 1e-3),
    "um": ("length", 1e-6),
    "μm": ("length", 1e-6),
    "nm": ("length", 1e-9),
    "l": ("volume", 1.0),
    "ml": ("volume", 1e-3),
    "gpa": ("pressure", 1e9),
    "mpa": ("pressure", 1e6),
    "kpa": ("pressure", 1e3),
    "pa": ("pressure", 1.0),
    "hours": ("time", 3600.0),
    "hrs": ("time", 3600.0),
    "hr": ("time", 3600.0),
    "h": ("time", 3600.0),
    "小时": ("time", 3600.0),
    "min": ("time", 60.0),
    "s": ("time", 1.0),
    "ms": ("time", 1e-3),
}


def die(detail: str, code: int = 1) -> int:
    print(json.dumps({"status": "error", "stage": "verify_notes", "detail": detail}, ensure_ascii=False))
    return code


def atomic_write_json(path: Path, data: Any) -> None:
    if path.exists() and path.is_dir():
        raise IsADirectoryError(f"Target path is a directory, not a file: {path}")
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


def parse_bool(val: Any, default: bool = True) -> bool:
    if isinstance(val, bool):
        return val
    if val is None:
        return default
    return str(val).strip().lower() in ("1", "true", "yes")


def _load_plan_contract_extractor() -> Optional[Any]:
    pc_path = SCRIPT_DIR / "plan_contract.py"
    if not pc_path.exists():
        return None
    try:
        spec = importlib.util.spec_from_file_location("_lsn_plan_contract", pc_path)
        if spec and spec.loader:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return getattr(mod, "extract_contract_details", None)
    except Exception:
        return None
    return None


_PLAN_EXTRACT_CONTRACT_DETAILS = _load_plan_contract_extractor()


def extract_contract_details_safe(case_data: Dict[str, Any]) -> Dict[str, Any]:
    """Single source of truth delegating to plan_contract.extract_contract_details."""
    if not isinstance(case_data, dict) or not case_data:
        return {"required_top_fields": [], "output_contract_paths": [], "strict_additional_properties": False}
    if _PLAN_EXTRACT_CONTRACT_DETAILS is not None:
        return _PLAN_EXTRACT_CONTRACT_DETAILS(case_data)
    fields: List[str] = []
    paths: List[Dict[str, Any]] = []
    oc = case_data.get("output_contract")
    if isinstance(oc, dict):
        for k in ("required_fields", "required"):
            if isinstance(oc.get(k), list):
                for item in oc[k]:
                    if isinstance(item, str) and item not in fields:
                        fields.append(item)
                        paths.append({"path": [item], "name": item, "required": True, "top_level": True})
    return {"required_top_fields": fields, "output_contract_paths": paths, "strict_additional_properties": False}


def extract_contract_required_fields(case_data: Dict[str, Any]) -> List[str]:
    return list(extract_contract_details_safe(case_data).get("required_top_fields") or [])


def _is_empty_val(val: Any) -> bool:
    return val is None or (isinstance(val, (str, list, dict)) and len(val) == 0)


def validate_nested_contract_paths(
    result: Dict[str, Any],
    contract_paths: List[Dict[str, Any]],
) -> Tuple[int, int, List[str]]:
    """Validate all required top-level AND nested paths (including array items `[]`)."""
    req_entries = [e for e in contract_paths if isinstance(e, dict) and e.get("required") and e.get("path")]
    if not req_entries:
        return 0, 0, []

    total = 0
    present = 0
    missing_paths: List[str] = []

    def check_path(node: Any, segs: List[str], rendered_prefix: str) -> Tuple[int, int, List[str]]:
        if not segs:
            if _is_empty_val(node):
                return 1, 0, [rendered_prefix]
            return 1, 1, []
        head, tail = segs[0], segs[1:]
        if head == "[]":
            if not isinstance(node, list) or len(node) == 0:
                return 1, 0, [f"{rendered_prefix}[]"]
            sub_tot, sub_ok, sub_miss = 0, 0, []
            for idx, elem in enumerate(node):
                t, ok, m = check_path(elem, tail, f"{rendered_prefix}[{idx}]")
                sub_tot += t
                sub_ok += ok
                sub_miss.extend(m)
            return sub_tot, sub_ok, sub_miss
        cur_label = f"{rendered_prefix}.{head}" if rendered_prefix else head
        if not isinstance(node, dict) or head not in node:
            return 1, 0, [cur_label]
        if not tail:
            if _is_empty_val(node.get(head)):
                return 1, 0, [cur_label]
            return 1, 1, []
        return check_path(node.get(head), tail, cur_label)

    # Deduplicate paths while skipping parent containers if child paths exist? No: keep top-level + nested leaf checks
    seen_str: Set[str] = set()
    for entry in req_entries:
        p_segs = [str(x) for x in entry["path"]]
        p_key = "/".join(p_segs)
        if p_key in seen_str:
            continue
        seen_str.add(p_key)
        t, ok, miss = check_path(result, p_segs, "")
        total += t
        present += ok
        for mp in miss:
            if mp not in missing_paths:
                missing_paths.append(mp)

    return total, present, missing_paths


def load_verify_config(config_path: Optional[Path]) -> Tuple[Dict[str, Any], List[List[str]]]:
    v_defaults: Dict[str, Any] = {
        "fuzzy_quote_threshold": 0.85,
        "suspect_quote_threshold": 0.70,
        "min_anchor_hit_rate_for_pass": 0.90,
        "min_section_alignment_warning_threshold": 0.75,
        "page_scan_budget_seconds": 20.0,
        "require_validity_preconditions": True,
        "require_limitations": True,
        "require_section_order_monotonicity": True,
    }
    synonym_groups: List[List[str]] = []
    target = config_path or DEFAULT_CONFIG_PATH
    if target.exists():
        try:
            loaded = json.loads(target.read_text(encoding="utf-8-sig"))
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
    # De-hyphenate across line breaks (both lowercase and uppercase continuations like Struc-\nTure)
    s = re.sub(r"([A-Za-z])[-\u00ad][ \t]*\n[ \t]*([A-Za-z])", r"\1\2", s)
    # Strip remaining soft hyphens
    s = s.replace("\u00ad", "")
    # Normalize common LaTeX symbols & math wrappers before lowercasing
    for pat, repl in LATEX_SYMBOL_MAP:
        if pat in s:
            s = re.sub(re.escape(pat) + r"(?![A-Za-z])", repl, s)
    s = s.replace("$", "")
    s = s.replace("≤", "<=").replace("≥", ">=").replace("≠", "!=")
    s = s.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")
    s = s.replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
    s = re.sub(r"\s+", " ", s).strip().lower()
    # Fold spaces around %, ±, <=, >=
    s = re.sub(r"\s+%", "%", s)
    s = re.sub(r"\s*(±|<=|>=)\s*", r"\1", s)
    # Multi-pass CJK space removal (handles consecutive spaced Chinese characters)
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r"([\u4e00-\u9fff])\s+([\u4e00-\u9fff])", r"\1\2", s)
    # Remove spaces at CJK <-> Latin/digit boundaries (e.g. "TACD 框架" == "TACD框架")
    s = re.sub(r"([\u4e00-\u9fff])\s+([a-z0-9])", r"\1\2", s)
    s = re.sub(r"([a-z0-9])\s+([\u4e00-\u9fff])", r"\1\2", s)
    return s


def _fast_tokens(norm_text: str) -> Set[str]:
    toks: Set[str] = set(re.findall(r"[a-z0-9]{3,}", norm_text))
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", norm_text):
        for i in range(len(run) - 1):
            toks.add(run[i:i + 2])
    return toks


def fuzzy_substring_score(needle: str, haystack: str) -> float:
    if not needle or not haystack:
        return 0.0
    if needle in haystack:
        return 1.0
    n_len = len(needle)
    if len(haystack) <= n_len + 20:
        return round(difflib.SequenceMatcher(None, needle, haystack, autojunk=False).ratio(), 4)

    candidate_positions: List[int] = []

    # 1. Anchor via longest contiguous match (autojunk=False avoids >200-char heuristic drops)
    sm_long = difflib.SequenceMatcher(None, needle, haystack, autojunk=False)
    lm = sm_long.find_longest_match(0, n_len, 0, len(haystack))
    if lm.size >= 4:
        est_start = max(0, lm.b - lm.a)
        candidate_positions.append(est_start)
        if est_start > 8:
            candidate_positions.append(est_start - 8)

    # 2. Token anchors (Latin words >= 3 chars AND CJK 2-grams for Chinese quotes)
    tokens = sorted(
        [t for t in re.split(r"[\s,.;:()\[\]]+", needle) if len(t) >= 3 and re.search(r"[a-z0-9]", t)],
        key=len,
        reverse=True,
    )
    cjk_runs = re.findall(r"[\u4e00-\u9fff]{2,}", needle)
    for run in cjk_runs[:4]:
        tokens.append(run[: min(4, len(run))])

    seen_pos: Set[int] = set(candidate_positions)
    for tok in tokens[:6]:
        start = 0
        hits = 0
        while hits < 3:
            pos = haystack.find(tok, start)
            if pos == -1:
                break
            cpos = max(0, pos - n_len // 2)
            bucket = cpos // 8
            if bucket not in seen_pos:
                seen_pos.add(bucket)
                candidate_positions.append(cpos)
            start = pos + len(tok)
            hits += 1

    if not candidate_positions:
        step = max(20, n_len // 3)
        candidate_positions = list(range(0, max(1, len(haystack) - n_len + 1), step))[:24]

    best = 0.0
    win = int(n_len * 1.2) + 12
    for pos in candidate_positions[:24]:
        sub = haystack[pos:pos + win]
        score = difflib.SequenceMatcher(None, needle, sub, autojunk=False).ratio()
        if score > best:
            best = score
            if best >= 0.96:
                break
        # Also evaluate exact-length window aligned at pos
        if len(sub) > n_len + 4:
            sub_tight = haystack[pos:pos + n_len + 2]
            score_t = difflib.SequenceMatcher(None, needle, sub_tight, autojunk=False).ratio()
            if score_t > best:
                best = score_t
                if best >= 0.96:
                    break
    return round(best, 4)


def _clean_for_numbers(text: str) -> str:
    norm = unicodedata.normalize("NFKC", text)
    cleaned = re.sub(r"\[[^\]]*\]", " ", norm)
    cleaned = re.sub(r"\b(?:KI|sec|P)[-_]?\d+(?:\.\d+)*\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b(?:Section|Sec\.?|Fig\.?|Figure|Table|Tab\.?|Eq\.?|Equation|Page|p\.)\s*\d+(?:\.\d+)*", " ", cleaned, flags=re.IGNORECASE)
    return cleaned


def extract_significant_numbers_with_units(text: str) -> List[Tuple[str, str]]:
    """Single-pass longest-match extraction of significant numeric tokens + optional unit."""
    if not text:
        return []
    cleaned = _clean_for_numbers(text)
    found: List[Tuple[str, str]] = []
    seen: Set[Tuple[str, str]] = set()
    for m in NUM_TOKEN_WITH_UNIT_RE.finditer(cleaned):
        tok = m.group(1).replace(",", "").replace(" ", "")
        unit = (m.group(2) or "").lower()
        if re.fullmatch(r"(?:19|20)\d{2}", tok):
            continue
        key = (tok, unit)
        if key not in seen:
            seen.add(key)
            found.append(key)
    return found


def extract_significant_numbers(text: str) -> List[str]:
    """Backward-compatible helper returning deduplicated significant numeric tokens."""
    out: List[str] = []
    for tok, _ in extract_significant_numbers_with_units(text):
        if tok not in out:
            out.append(tok)
    return out


def _has_boundary_number(num_str: str, normalized_page: str) -> bool:
    if not num_str:
        return False
    return bool(re.search(r"(?<![\d.])" + re.escape(num_str.lower()) + r"(?!\d)", normalized_page))


def _format_num_variants(val: float) -> List[str]:
    """Exact non-rounding string variants (never round 0.9912 -> 1 or 99.12 -> 99.1!)."""
    variants: List[str] = []
    compact = f"{val:g}".lower()
    variants.append(compact)
    if val.is_integer():
        iv = int(val)
        if str(iv) not in variants:
            variants.append(str(iv))
        if abs(iv) >= 1000:
            comma_s = f"{iv:,}"
            if comma_s not in variants:
                variants.append(comma_s)
    else:
        exact_dec = f"{val:.8f}".rstrip("0").rstrip(".")
        if exact_dec and exact_dec not in variants:
            variants.append(exact_dec)
    return variants


def number_present_in_text(num_token: str, normalized_page: str, unit: str = "") -> bool:
    if not num_token or not normalized_page:
        return False
    is_pct = num_token.endswith("%")
    raw_num = num_token.rstrip("%")

    if _has_boundary_number(raw_num, normalized_page):
        return True
    try:
        val = float(raw_num)
    except ValueError:
        return False

    for vstr in _format_num_variants(val):
        if _has_boundary_number(vstr, normalized_page):
            return True

    # Ratio <-> Percentage equivalence (e.g. 0.85 <-> 85%, 99.92% <-> 0.9992)
    if is_pct:
        ratio_val = val / 100.0
        for vstr in _format_num_variants(ratio_val):
            if _has_boundary_number(vstr, normalized_page):
                return True
    elif 0.0 < abs(val) < 1.0:
        pct_val = val * 100.0
        for vstr in _format_num_variants(pct_val):
            if _has_boundary_number(vstr + "%", normalized_page):
                return True

    # Metric SI unit equivalence (e.g. 0.5 g <-> 500 mg, 1.5 L <-> 1500 mL)
    if unit and unit.lower() in UNIT_CANONICAL:
        dim, mult = UNIT_CANONICAL[unit.lower()]
        base_val = val * mult
        for other_u, (other_dim, other_mult) in UNIT_CANONICAL.items():
            if other_dim == dim and other_u != unit.lower():
                conv = base_val / other_mult
                for vstr in _format_num_variants(conv):
                    if re.search(r"(?<![\d.])" + re.escape(vstr) + r"\s*" + re.escape(other_u) + r"\b", normalized_page):
                        return True
    return False


def build_index_lookup(doc_index: Dict[str, Any]) -> Dict[str, Any]:
    by_source_exact: Dict[str, Dict[str, Any]] = {}
    by_basename: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    by_source: Dict[str, Dict[str, Any]] = {}
    all_pages: List[Tuple[str, int, str, Set[str]]] = []
    all_sections: List[Dict[str, Any]] = []

    for src in doc_index.get("sources", []):
        sname = src["source_file"]
        bname = src.get("basename", Path(sname).name)
        pages_map: Dict[int, str] = {}
        page_types: Dict[int, str] = {}
        paras_map: Dict[str, str] = {}
        paragraph_page: Dict[str, int] = {}
        paras_by_page: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
        secs_by_id: Dict[str, Dict[str, Any]] = {}

        for p in src.get("pages", []):
            pnum = int(p["page"])
            norm_p = normalize_text(p.get("text", ""))
            pages_map[pnum] = norm_p
            page_types[pnum] = str(p.get("page_type", "physical"))
            all_pages.append((sname, pnum, norm_p, _fast_tokens(norm_p)))
        for para in src.get("paragraphs", []):
            pid = str(para["paragraph_id"])
            ppage = int(para["page"])
            norm_para = normalize_text(para.get("text", ""))
            paras_map[pid] = norm_para
            paragraph_page[pid] = ppage
            paras_by_page[ppage].append({**para, "_norm": norm_para})
        for sec in src.get("sections", []):
            secs_by_id[sec["section_id"]] = sec
            all_sections.append({**sec, "source_file": sname, "basename": bname})

        entry = {
            "source_file": sname,
            "basename": bname,
            "page_count": len(pages_map),
            "pages": pages_map,
            "page_types": page_types,
            "paragraphs": paras_map,
            "paragraph_page": paragraph_page,
            "paragraphs_by_page": paras_by_page,
            "sections_by_id": secs_by_id,
            "sections": src.get("sections", []),
        }
        by_source_exact[sname] = entry
        by_basename[bname].append(entry)
        by_source[sname] = entry

    # Only expose basename shortcut in by_source when unambiguous!
    ambiguous_basenames: Set[str] = set()
    for bname, entries in by_basename.items():
        if len(entries) == 1:
            by_source.setdefault(bname, entries[0])
        else:
            ambiguous_basenames.add(bname)

    return {
        "by_source": by_source,
        "by_source_exact": by_source_exact,
        "by_basename": by_basename,
        "ambiguous_basenames": ambiguous_basenames,
        "source_count": len(by_source_exact),
        "all_pages": all_pages,
        "all_sections": all_sections,
    }


def _resolve_source_entry(src_name: str, lookup: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], str]:
    """Return (entry_or_none, resolution_note: 'exact'|'basename'|'ambiguous'|'inferred'|'not_found').

    P0-3: Non-empty source_file MUST match a real indexed source (never silently accept 'ghost.pdf').
    Only omitted empty source_file falls back to the sole indexed source.
    """
    if not src_name:
        if lookup["source_count"] == 1:
            return next(iter(lookup["by_source_exact"].values())), "inferred"
        return None, "not_found"
    if src_name in lookup["by_source_exact"]:
        return lookup["by_source_exact"][src_name], "exact"
    bname = Path(src_name).name
    if bname:
        if bname in lookup["ambiguous_basenames"]:
            return None, "ambiguous"
        if bname in lookup["by_basename"] and len(lookup["by_basename"][bname]) == 1:
            return lookup["by_basename"][bname][0], "basename"
    return None, "not_found"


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

    def collect_card(card: Any, prefix: str) -> None:
        if not isinstance(card, dict):
            return
        for a_idx, anc in enumerate(card.get("anchors") or []):
            if isinstance(anc, dict):
                contexts.append({"path": f"{prefix}.anchors[{a_idx}]", "claim_text": "", "anchor": anc})
        for f_idx, kf in enumerate(card.get("key_findings") or []):
            if isinstance(kf, dict):
                claim_txt = f"{kf.get('claim', '')} {kf.get('metrics_or_values', '')}"
                for a_idx, anc in enumerate(kf.get("anchors") or []):
                    if isinstance(anc, dict):
                        contexts.append({
                            "path": f"{prefix}.key_findings[{f_idx}].anchors[{a_idx}]",
                            "claim_text": claim_txt,
                            "anchor": anc,
                        })

    collect_card(result.get("paper_card"), "paper_card")
    for c_idx, pcard in enumerate(result.get("paper_cards") or []):
        collect_card(pcard, f"paper_cards[{c_idx}]")

    for idx, ki in enumerate(result.get("knowledge_items") or []):
        if not isinstance(ki, dict):
            continue
        claim_txt = f"{ki.get('canonical_name', '')} {ki.get('definition_or_statement', '')} {ki.get('validity_scope', '')}"
        for a_idx, anc in enumerate(ki.get("anchors") or []):
            if isinstance(anc, dict):
                contexts.append({"path": f"knowledge_items[{idx}].anchors[{a_idx}]", "claim_text": claim_txt, "anchor": anc})

    core_keys = {
        "case_id", "status", "status_reason", "material_hazards", "sources",
        "section_summaries", "paper_card", "paper_cards", "knowledge_items", "uncertainty", "change_records",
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


def _candidate_pages(
    norm_quote: str,
    all_pages: List[Tuple[str, int, str, Set[str]]],
    skip_source: str,
    skip_page: int,
    limit: int = 6,
) -> Tuple[Optional[Tuple[str, int]], List[Tuple[str, int, str]]]:
    """Fast O(N) exact scan first; otherwise rank top `limit` pages by token overlap."""
    q_toks = _fast_tokens(norm_quote)
    scored: List[Tuple[int, int, str, int, str]] = []
    for s_name, p_num, p_txt, p_toks in all_pages:
        if s_name == skip_source and p_num == skip_page:
            continue
        if norm_quote in p_txt:
            return (s_name, p_num), []
        overlap = len(q_toks & p_toks) if q_toks else 0
        # Slight bonus for adjacent pages in same document (common off-by-one)
        adj_bonus = 1 if (s_name == skip_source and abs(p_num - skip_page) <= 1) else 0
        if overlap > 0 or adj_bonus > 0:
            scored.append((overlap, adj_bonus, s_name, p_num, p_txt))
    scored.sort(key=lambda x: (-x[0], -x[1], x[2], x[3]))
    return None, [(s, p, t) for _, _, s, p, t in scored[:limit]]


def verify_single_anchor(
    anc: Dict[str, Any],
    lookup: Dict[str, Any],
    fuzzy_threshold: float = 0.85,
    suspect_threshold: float = 0.70,
    annotate: bool = False,
    scan_deadline: Optional[float] = None,
    budget_state: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    src_name = str(anc.get("source_file") or "").strip()
    page_raw = anc.get("page")
    quote_raw = str(anc.get("quote") or "").strip()
    sec_id = str(anc.get("section_id") or "").strip()
    sec_title = str(anc.get("section_title") or "").strip()
    para_id = str(anc.get("paragraph_id") or "").strip()

    src_entry, res_note = _resolve_source_entry(src_name, lookup)
    if res_note == "ambiguous":
        res = {
            "status": "ambiguous_source",
            "verified": False,
            "score": 0.0,
            "detail": (
                f"Basename '{Path(src_name).name}' matches multiple sources in doc_index.json; "
                "use the full relative source_file path."
            ),
        }
        if annotate:
            anc["verified_status"] = res["status"]
        return res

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

    source_inferred_warning = None
    if res_note == "inferred":
        source_inferred_warning = (
            f"Anchor source_file '{src_name}' did not match '{src_entry['source_file']}'; "
            "fell back to the only available source."
        )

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

    # P0-07 & P0-3: Validate paragraph_id existence AND page match BEFORE accepting any quote match!
    if para_id:
        if para_id not in src_entry["paragraph_page"]:
            res = {
                "status": "paragraph_not_found",
                "verified": False,
                "score": 0.0,
                "source_file": src_entry["source_file"],
                "page": page,
                "detail": f"Paragraph '{para_id}' does not exist in '{src_entry['source_file']}'.",
            }
            if source_inferred_warning:
                res["source_warning"] = source_inferred_warning
            if annotate:
                anc["verified_status"] = res["status"]
            return res
        real_page = src_entry["paragraph_page"][para_id]
        if real_page != page:
            res = {
                "status": "paragraph_page_mismatch",
                "verified": False,
                "score": 0.0,
                "source_file": src_entry["source_file"],
                "page": page,
                "suggested_page": real_page,
                "suggested_source": src_entry["source_file"],
                "repair": "page",
                "detail": f"Paragraph '{para_id}' resides on p.{real_page}, not claimed p.{page}.",
            }
            if source_inferred_warning:
                res["source_warning"] = source_inferred_warning
            if annotate:
                anc["verified_status"] = res["status"]
            return res

    page_text = src_entry["pages"].get(page, "")
    para_text = src_entry["paragraphs"].get(para_id, "") if para_id else ""

    exact_para = bool(para_text and norm_quote in para_text)
    exact_page = (norm_quote in page_text) if not para_id else exact_para

    status = "unverified_quote"
    score = 0.0
    verified = False
    suggested_page: Optional[int] = None
    suggested_source: Optional[str] = None
    repair_field: Optional[str] = None
    nearest_page: Optional[int] = None
    nearest_source: Optional[str] = None
    nearest_score: float = 0.0
    matched_para_obj: Optional[Dict[str, Any]] = None
    mismatch_detail: Optional[str] = None

    if exact_para or exact_page:
        status = "verified_exact"
        score = 1.0
        verified = True
        hits = [p for p in src_entry["paragraphs_by_page"].get(page, []) if norm_quote in p["_norm"]]
        if len(hits) == 1:
            matched_para_obj = hits[0]
    else:
        target_haystack = para_text if para_id else page_text
        score = fuzzy_substring_score(norm_quote, target_haystack)
        if score >= fuzzy_threshold:
            # P0-3: Forbid fuzzy pass if ANY number in the quote is mutated/missing on target text!
            quote_nums = re.findall(r"(?<![a-z0-9.])(?:(?<!\d)-)?\d+(?:\.\d+)?%?", norm_quote)
            missing_q_nums = [qn for qn in quote_nums if not number_present_in_text(qn, target_haystack)]
            # Also check negation polarity mismatch on fuzzy match
            neg_re = re.compile(r"\b(?:not|no|never|without|cannot|failed|neither|nor)\b|未|不|无")
            q_has_neg = bool(neg_re.search(norm_quote))
            if missing_q_nums:
                status = "numeric_mismatch_in_quote"
                verified = False
                mismatch_detail = (
                    f"Fuzzy similarity {round(score, 4)} rejected: numeric token(s) {missing_q_nums} in quote "
                    f"do not match p.{page} text."
                )
            elif q_has_neg and not neg_re.search(target_haystack):
                status = "polarity_mismatch_in_quote"
                verified = False
                mismatch_detail = (
                    f"Fuzzy similarity {round(score, 4)} rejected: quote contains negation not present in target text on p.{page}."
                )
            else:
                status = "verified_fuzzy"
                verified = True
        else:
            # Check if para_id was wrong paragraph on SAME page
            if para_id and norm_quote in page_text:
                other_hits = [p["paragraph_id"] for p in src_entry["paragraphs_by_page"].get(page, []) if norm_quote in p["_norm"]]
                status = "paragraph_quote_mismatch"
                verified = False
                mismatch_detail = (
                    f"Quote not in claimed paragraph '{para_id}' on p.{page}; found in {other_hits or 'another paragraph on same page'}."
                )
            else:
                # Search other pages within monotonic scan budget
                budget_ok = scan_deadline is None or time.monotonic() < scan_deadline
                best_other_score = 0.0
                best_other_page: Optional[int] = None
                best_other_source: Optional[str] = None
                if budget_ok:
                    exact_hit, cands = _candidate_pages(norm_quote, lookup["all_pages"], src_entry["source_file"], page, limit=6)
                    if exact_hit is not None:
                        best_other_source, best_other_page = exact_hit
                        best_other_score = 1.0
                    else:
                        for s_name, p_num, p_txt in cands:
                            if scan_deadline is not None and time.monotonic() >= scan_deadline:
                                if budget_state is not None:
                                    budget_state["exhausted"] = True
                                break
                            sc = fuzzy_substring_score(norm_quote, p_txt)
                            if sc > best_other_score:
                                best_other_score = sc
                                best_other_page = p_num
                                best_other_source = s_name
                elif budget_state is not None:
                    budget_state["exhausted"] = True

                # P1-02: Only emit actionable suggested_page + repair when >= fuzzy_threshold
                if best_other_score >= fuzzy_threshold and best_other_page is not None:
                    status = "wrong_page_found_elsewhere"
                    score = best_other_score
                    verified = False
                    suggested_page = best_other_page
                    suggested_source = best_other_source
                    repair_field = (
                        "source_file"
                        if (best_other_page == page and best_other_source != src_entry["source_file"])
                        else "page"
                    )
                else:
                    if score >= suspect_threshold:
                        status = "suspect_quote"
                    else:
                        status = "unverified_quote"
                    if best_other_page is not None and best_other_score > 0.0:
                        nearest_page = best_other_page
                        nearest_source = best_other_source
                        nearest_score = round(best_other_score, 4)

    # P1-01: Only stamp schema-declared anchor_spec.md keys onto result.json anchors (no undeclared match_score)
    if annotate:
        anc["verified_status"] = status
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
        "score": round(score, 4),
        "source_file": src_entry["source_file"],
        "page": page,
    }
    if mismatch_detail:
        out["detail"] = mismatch_detail
    elif suggested_page is not None:
        out["suggested_page"] = suggested_page
        out["suggested_source"] = suggested_source
        if repair_field:
            out["repair"] = repair_field
        out["detail"] = (
            f"Quote not on p.{page}; found on p.{suggested_page} ({suggested_source}) "
            f"with score {round(score, 4)} (repair: {repair_field})."
        )
    elif status == "suspect_quote":
        out["detail"] = (
            f"Quote on p.{page} scored {round(score, 4)} (between suspect {suspect_threshold} and fuzzy {fuzzy_threshold}); "
            "verify OCR drift or copy exact verbatim snippet."
        )
        if nearest_page is not None:
            out["nearest_page"] = nearest_page
            out["nearest_source"] = nearest_source
            out["nearest_score"] = nearest_score
    elif not verified:
        msg = f"Quote not matched on p.{page} (best score {round(score, 4)}) and not found above threshold on any other page."
        if nearest_page is not None:
            out["nearest_page"] = nearest_page
            out["nearest_source"] = nearest_source
            out["nearest_score"] = nearest_score
            msg += f" Nearest weak match p.{nearest_page} (score {nearest_score}). Do not move the page on this hint."
        out["detail"] = msg
    if section_warning:
        out["section_warning"] = section_warning
    if source_inferred_warning:
        out["source_warning"] = source_inferred_warning
    return out


def initials_of(term: str) -> str:
    words = [w for w in re.split(r"[\s\-_/]+", term.strip()) if w and w[0].isalnum()]
    if len(words) < 2:
        return ""
    return "".join(w[0].lower() for w in words)


def detect_knowledge_duplicates(
    items: List[Dict[str, Any]],
    synonym_groups: Optional[List[List[str]]] = None,
) -> List[Dict[str, Any]]:
    """Detect acronym, alias, canonical, and unambiguous bilingual synonym duplicates (P1-08)."""
    clusters: List[Dict[str, Any]] = []
    explicit_to_items: Dict[str, Set[int]] = defaultdict(set)
    derived_ini_to_items: Dict[str, Set[int]] = defaultdict(set)
    explicit_short_tokens: Set[str] = set()

    # Build unambiguous synonym map: drop any token that collides across >1 synonym group
    syn_counts: Dict[str, Set[int]] = defaultdict(set)
    for g_idx, grp in enumerate(synonym_groups or []):
        for term in grp:
            nt = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", normalize_text(term))
            if nt:
                syn_counts[nt].add(g_idx)
    syn_map: Dict[str, str] = {
        nt: f"syn_grp_{next(iter(gids))}"
        for nt, gids in syn_counts.items()
        if len(gids) == 1
    }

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
                explicit_to_items[norm].add(idx)
                if 2 <= len(norm) <= 8 and re.fullmatch(r"[a-z0-9]+", norm) and " " not in surf.strip():
                    explicit_short_tokens.add(norm)
                if norm in syn_map:
                    explicit_to_items[syn_map[norm]].add(idx)
            ini = initials_of(surf)
            if len(ini) >= 2:
                derived_ini_to_items[ini].add(idx)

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

    def link_set(idxs: Set[int], reason: str) -> None:
        if len(idxs) > 1:
            sorted_i = sorted(idxs)
            for j in range(1, len(sorted_i)):
                union(sorted_i[0], sorted_i[j])
                reasons[(sorted_i[0], sorted_i[j])] = reason

    for tok, idxs in explicit_to_items.items():
        link_set(idxs, tok)

    # Only link via derived initials when at least one item explicitly declares that short acronym
    for ini, d_idxs in derived_ini_to_items.items():
        if ini in explicit_short_tokens and ini in explicit_to_items:
            combined = explicit_to_items[ini] | d_idxs
            link_set(combined, f"acronym:{ini}")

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


def _extract_condition_sig(sentence: str) -> str:
    """Extract normalized experimental/operating condition qualifier from a sentence if present."""
    # Look for explicit English condition clauses: "at 150 g/L", "under 350 K", "on Dataset B"
    m_en = re.search(
        r"\b(?:at|under|when|on|for|in)\s+([0-9][0-9.\-]*\s*(?:g/l|mg/l|%|°?c|k|bar|mpa|kpa|hz|rpm|h|hr|hours|min|nm|um|mm)"
        r"|(?:dataset|benchmark|cohort|condition|temperature|salinity|pressure|ph)\s*[=:]?\s*[a-z0-9.\-/]+)",
        sentence,
        re.IGNORECASE,
    )
    if m_en:
        return re.sub(r"\s+", "", m_en.group(1).lower())
    m_zh = re.search(
        r"(?:在|当|于)\s*([0-9][0-9.\-]*\s*(?:g/l|mg/l|%|°?c|k|bar|mpa|小时|分钟|h|min)[^，。；：,\s]{0,8})",
        sentence,
        re.IGNORECASE,
    )
    if m_zh:
        return re.sub(r"\s+", "", m_zh.group(1).lower())
    return ""


def _parse_value_canonical(val_str: str) -> Tuple[Optional[Tuple[float, float]], str, str]:
    """Parse point or range value into ((lo, hi), canonical_dimension_or_unit, raw_unit)."""
    s = val_str.strip().lower()
    m_rng = re.match(r"^(\d+(?:\.\d+)?)\s*[-–~]\s*(\d+(?:\.\d+)?)\s*([a-z%°μ\u4e00-\u9fff]*)$", s)
    if m_rng:
        lo, hi, u = float(m_rng.group(1)), float(m_rng.group(2)), m_rng.group(3)
        if lo > hi:
            lo, hi = hi, lo
        if u in UNIT_CANONICAL:
            dim, mult = UNIT_CANONICAL[u]
            return (lo * mult, hi * mult), dim, u
        return (lo, hi), u, u
    m_pt = re.match(r"^(\d+(?:\.\d+)?)\s*([a-z%°μ\u4e00-\u9fff]*)$", s)
    if m_pt:
        v, u = float(m_pt.group(1)), m_pt.group(2)
        if u in UNIT_CANONICAL:
            dim, mult = UNIT_CANONICAL[u]
            return (v * mult, v * mult), dim, u
        return (v, v), u, u
    return None, "", ""


def _values_compatible(obs_a: str, obs_b: str) -> bool:
    """True if two numeric observations are unit-equivalent or one point lies within the other's range."""
    ra, da, _ = _parse_value_canonical(obs_a)
    rb, db, _ = _parse_value_canonical(obs_b)
    if ra is None or rb is None:
        return obs_a == obs_b
    if da != db:
        return False
    a0, a1 = ra
    b0, b1 = rb
    # Point equivalence within 1e-6 relative tolerance
    if a0 == a1 and b0 == b1:
        return abs(a0 - b0) <= 1e-6 * max(1.0, abs(a0), abs(b0))
    # Range containment / overlap: point inside range
    if a0 == a1 and b0 <= a0 <= b1:
        return True
    if b0 == b1 and a0 <= b0 <= a1:
        return True
    return False


def detect_internal_numeric_conflicts(result: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Condition-aware EN & ZH numeric conflict detector. Returns (detected_conflicts, condition_variants)."""
    en_pat = re.compile(
        r"\b([A-Za-z][A-Za-z0-9_\-\s]{1,28}?)\s*(?:=|:|is|of|was|achieved|reached)\s*"
        r"(\d+(?:\.\d+)?(?:\s*[-–~]\s*\d+(?:\.\d+)?)?\s*(?:%|kg|g|mg|ug|um|nm|mm|cm|m|ml|l|s|ms|min|h|hr|hours|K|C|°C|GPa|MPa|kPa|Pa|Hz|dB|eV|mol|M)?)\b",
        re.IGNORECASE,
    )
    zh_pat = re.compile(
        r"([\u4e00-\u9fff]{2,10})\s*(?:为|是|达|达到|约|约为|=|:|：)\s*"
        r"(\d+(?:\.\d+)?(?:\s*[-–~]\s*\d+(?:\.\d+)?)?\s*(?:%|kg|g|mg|ug|um|nm|mm|cm|m|ml|l|s|ms|min|h|小时|K|°C|C|MPa|kPa|Hz|eV)?)",
    )
    # mkey -> list of (val, loc, cond_sig)
    records: Dict[str, List[Tuple[str, str, str]]] = defaultdict(list)

    stop_en_keys = {
        "it", "this", "that", "value", "number", "total", "range", "group", "set",
        "model", "version", "page", "table", "figure", "section",
    }
    drop_en_words = {
        "the", "a", "an", "of", "at", "in", "for", "with", "our", "mean", "average",
        "run", "trial", "batch", "sample", "exp",
    }
    unit_words = {"mg", "g", "kg", "ml", "l", "mm", "cm", "m", "nm", "um", "k", "c", "h", "hr", "hours", "min", "s", "mpa", "kpa", "pa"}

    def scan(text: str, loc: str) -> None:
        # Never split on decimal points inside numbers (e.g. 0.5, 14.8, 99.92)
        for sent in re.split(r"(?:(?<!\d)\.(?!\d)|[;。；\n])+", text):
            sent = sent.strip()
            if not sent:
                continue
            cond_sig = _extract_condition_sig(sent)
            for m in en_pat.finditer(sent):
                raw_key = normalize_text(m.group(1))
                # Strip batch prefixes like "run 1", "trial 2"
                raw_key = re.sub(r"\b(?:run|trial|exp|batch|sample)\s*\d+\b", "", raw_key).strip()
                if raw_key in stop_en_keys:
                    continue
                val = re.sub(r"\s+", "", m.group(2)).lower()
                if not re.search(r"\d", val):
                    continue
                words = [w for w in raw_key.split() if w not in drop_en_words and not re.fullmatch(r"\d+", w)]
                while words and words[-1] in unit_words:
                    words.pop()
                if not words:
                    continue
                mkey = " ".join(words[-2:])
                records[mkey].append((val, loc, cond_sig))

            for m in zh_pat.finditer(sent):
                zh_key = m.group(1).strip()
                zh_key = re.sub(r"^[其该在并和与及则且的]+", "", zh_key)
                if len(zh_key) < 2 or zh_key in {"本文", "实验", "结果", "数据", "样本", "数量", "范围", "总共", "时间"}:
                    continue
                val = re.sub(r"\s+", "", m.group(2)).lower()
                if re.search(r"\d", val):
                    records[zh_key].append((val, loc, cond_sig))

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
    condition_variants: List[Dict[str, Any]] = []

    for mkey, obs in records.items():
        # Pairwise check for genuine incompatible observations
        has_conflict = False
        has_cond_variant = False
        for i in range(len(obs)):
            for j in range(i + 1, len(obs)):
                vi, _, ci = obs[i]
                vj, _, cj = obs[j]
                if _values_compatible(vi, vj):
                    continue
                # Distinct non-empty experimental conditions -> condition_variant (not false conflict)
                if ci and cj and ci != cj:
                    has_cond_variant = True
                else:
                    has_conflict = True
        distinct_vals = sorted({v for v, _, _ in obs})
        if has_conflict:
            conflicts.append({
                "metric_key": mkey,
                "observed_values": [{"value": v, "location": loc, "condition": c or None} for v, loc, c in obs],
                "detail": f"Metric '{mkey}' has differing numeric values {distinct_vals} under matching/unqualified conditions.",
            })
        elif has_cond_variant:
            condition_variants.append({
                "metric_key": mkey,
                "observed_values": [{"value": v, "location": loc, "condition": c} for v, loc, c in obs],
                "detail": f"Metric '{mkey}' varies across distinct operating conditions ({sorted({c for _, _, c in obs if c})}).",
            })

    return conflicts, condition_variants


STOPWORDS_EN = {
    "the", "and", "for", "with", "that", "this", "from", "were", "was", "are", "have",
    "has", "had", "not", "but", "into", "over", "under", "within", "across", "using",
    "used", "based", "between", "through", "their", "these", "those", "which", "when",
    "where", "while", "only", "also", "more", "most", "such", "than", "then", "report",
    "reported", "study", "paper", "section", "results", "method", "methods", "data",
}


def content_tokens(text: str) -> Set[str]:
    norm = normalize_text(text)
    en_toks = {t for t in re.findall(r"[a-z0-9]{3,}", norm) if t not in STOPWORDS_EN}
    cjk_runs = re.findall(r"[\u4e00-\u9fff]{2,}", norm)
    cjk_bigrams: Set[str] = set()
    for run in cjk_runs:
        for i in range(len(run) - 1):
            cjk_bigrams.add(run[i:i + 2])
    return en_toks | cjk_bigrams


def cross_script_identifiers(text: str) -> Set[str]:
    """Numbers, acronyms, and Latin identifiers for cross-script (ZH claim + EN quote) sanity check."""
    norm = normalize_text(text)
    toks = {t for t in re.findall(r"[a-z]{3,}", norm) if t not in STOPWORDS_EN}
    acrs = {a.lower() for a in re.findall(r"\b[A-Z][A-Z0-9]{1,8}\b", text)}
    nums = {n.rstrip("%") for n in extract_significant_numbers(text)}
    return toks | acrs | nums


def same_primary_script(a: str, b: str) -> bool:
    cjk_a = sum(1 for ch in a if "\u4e00" <= ch <= "\u9fff")
    cjk_b = sum(1 for ch in b if "\u4e00" <= ch <= "\u9fff")
    lat_a = sum(1 for ch in a if "a" <= ch.lower() <= "z")
    lat_b = sum(1 for ch in b if "a" <= ch.lower() <= "z")
    return (cjk_a > lat_a) == (cjk_b > lat_b)


def _section_matches(rsec: Dict[str, Any], rep: Dict[str, Any], multi_source: bool, lookup: Dict[str, Any]) -> bool:
    r_src = rsec["source_file"]
    if multi_source:
        rep_src = str(rep.get("source_file") or "").strip()
        if not rep_src:
            ancs = rep.get("anchors") or []
            if ancs and isinstance(ancs[0], dict):
                rep_src = str(ancs[0].get("source_file") or "").strip()
        if not rep_src:
            return False
        resolved, note = _resolve_source_entry(rep_src, lookup)
        if resolved is None or note == "ambiguous" or resolved["source_file"] != r_src:
            return False

    if rep.get("section_id") == rsec["section_id"]:
        return True
    r_norm = normalize_text(rsec.get("section_title", ""))
    s_norm = normalize_text(str(rep.get("section_title", "")))
    return bool(r_norm and s_norm and (r_norm in s_norm or s_norm in r_norm))


def audit_result(
    doc_index: Dict[str, Any],
    result: Dict[str, Any],
    case_data: Optional[Dict[str, Any]] = None,
    config_path: Optional[Path] = None,
    annotate: bool = False,
    deterministic: bool = False,
) -> Dict[str, Any]:
    vcfg, syn_groups = load_verify_config(config_path)
    fuzzy_th = float(vcfg.get("fuzzy_quote_threshold", 0.85))
    suspect_th = float(vcfg.get("suspect_quote_threshold", 0.70))
    min_hit_pass = float(vcfg.get("min_anchor_hit_rate_for_pass", 0.90))
    min_sec_warn = float(vcfg.get("min_section_alignment_warning_threshold", 0.75))
    scan_budget = float(vcfg.get("page_scan_budget_seconds", 20.0))

    lookup = build_index_lookup(doc_index)
    multi_source = lookup["source_count"] > 1
    issues: List[Dict[str, Any]] = []
    human_checklist: List[str] = []

    # 1. Contract & envelope audit (P0-03: always enforce contract completeness honestly)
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

    cdetails = extract_contract_details_safe(case_data or {})
    contract_paths = list(cdetails.get("output_contract_paths") or [])
    c_total, c_present, missing_contract_fields = validate_nested_contract_paths(result, contract_paths)
    for mpath in missing_contract_fields:
        issues.append({
            "severity": "error" if status in ("completed", "partial") else "warning",
            "category": "output_contract",
            "detail": f"Required output_contract path '{mpath}' is missing or empty (status={status}).",
        })
    contract_completeness_rate = round(c_present / c_total, 4) if c_total else 1.0

    if status == "completed":
        raw_str = json.dumps(result, ensure_ascii=False)
        ph = PLACEHOLDER_RE.findall(raw_str)
        if ph:
            issues.append({
                "severity": "warning",
                "category": "placeholder",
                "detail": f"Detected placeholder tokens {sorted(set(ph))} while status is 'completed'.",
            })

    # 2. Section alignment coverage, order monotonicity (per source_file) & phantom section check
    real_core_sections: List[Dict[str, Any]] = []
    by_src_sections: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for s in lookup["all_sections"]:
        if parse_bool(s.get("in_scope", True), default=True) and not OPTIONAL_SECTION_RE.search(s.get("section_title", "")):
            by_src_sections[s["source_file"]].append(s)

    for sname, slist in by_src_sections.items():
        top_levels = sorted({s.get("level", 1) for s in slist})
        if top_levels:
            chosen = top_levels[0]
            at_chosen = [s for s in slist if s.get("level", 1) == chosen]
            if len(at_chosen) == 1 and len(top_levels) > 1:
                at_next = [s for s in slist if s.get("level", 1) == top_levels[1]]
                if len(at_next) >= 2:
                    chosen = top_levels[1]
            real_core_sections.extend(s for s in slist if s.get("level", 1) == chosen)

    reported_sections = [s for s in (result.get("section_summaries") or []) if isinstance(s, dict)]
    matched_real = 0
    matched_order_by_src: Dict[str, List[int]] = defaultdict(list)
    for rsec in real_core_sections:
        found_pos = None
        for rep_idx, rep in enumerate(reported_sections):
            if _section_matches(rsec, rep, multi_source, lookup):
                found_pos = rep_idx
                break
        if found_pos is not None:
            matched_real += 1
            matched_order_by_src[rsec["source_file"]].append(found_pos)

    # Reverse phantom section check
    phantom_sections: List[str] = []
    if lookup["all_sections"]:
        for rep_idx, rep in enumerate(reported_sections):
            if not any(_section_matches(asec, rep, multi_source, lookup) for asec in lookup["all_sections"]):
                label = str(rep.get("section_id") or rep.get("section_title") or f"idx_{rep_idx}")
                phantom_sections.append(label)
                issues.append({
                    "severity": "warning",
                    "category": "phantom_section",
                    "path": f"section_summaries[{rep_idx}]",
                    "detail": f"Reported section '{label}' does not match any section in doc_index.json.",
                })

    section_alignment_score = round(matched_real / len(real_core_sections), 4) if real_core_sections else 1.0
    inversions = 0
    for pos_list in matched_order_by_src.values():
        for i in range(len(pos_list) - 1):
            if pos_list[i] > pos_list[i + 1]:
                inversions += 1
    section_order_monotonic = inversions == 0

    if real_core_sections and section_alignment_score < min_sec_warn and status in ("completed", "partial"):
        issues.append({
            "severity": "error" if status == "completed" else "warning",
            "category": "section_alignment",
            "detail": f"Only {matched_real}/{len(real_core_sections)} core sections from doc_index.json are covered in section_summaries.",
        })
    if vcfg.get("require_section_order_monotonicity", True) and not section_order_monotonic and status == "completed":
        issues.append({
            "severity": "warning",
            "category": "section_order",
            "detail": f"section_summaries order deviates from the paper's true section order ({inversions} order inversion(s)).",
        })

    # Multi-source paper_cards coverage check
    if multi_source and status == "completed":
        cards = [c for c in (result.get("paper_cards") or []) if isinstance(c, dict)]
        covered_srcs = set()
        for c in cards:
            cs = str(c.get("source_file") or "").strip()
            resolved, _ = _resolve_source_entry(cs, lookup)
            if resolved:
                covered_srcs.add(resolved["source_file"])
        missing_cards = [s for s in lookup["by_source_exact"].keys() if s not in covered_srcs]
        if missing_cards:
            issues.append({
                "severity": "warning",
                "category": "multi_paper_coverage",
                "detail": f"Multi-source input missing paper_cards entries for: {missing_cards}.",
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

    # 3. Anchor & numeric grounding audit (with monotonic cross-page scan budget)
    anchor_contexts = collect_anchor_contexts(result)
    anchor_results: List[Dict[str, Any]] = []
    verified_count = 0
    suspect_count = 0
    claim_groups: Dict[str, Dict[str, Any]] = {}
    scan_deadline = time.monotonic() + max(1.0, scan_budget)
    budget_state: Dict[str, Any] = {"exhausted": False}

    for ctx in anchor_contexts:
        res = verify_single_anchor(
            ctx["anchor"],
            lookup,
            fuzzy_threshold=fuzzy_th,
            suspect_threshold=suspect_th,
            annotate=annotate,
            scan_deadline=scan_deadline,
            budget_state=budget_state,
        )
        entry = {"path": ctx["path"], **res}
        anchor_results.append(entry)

        if res.get("source_warning"):
            issues.append({
                "severity": "warning",
                "category": "source_file_inferred",
                "path": ctx["path"],
                "detail": res["source_warning"],
            })

        if res["verified"]:
            verified_count += 1
            claim_t = ctx.get("claim_text", "").strip()
            quote_t = str(ctx["anchor"].get("quote") or "").strip()
            if len(claim_t) >= 24 and len(quote_t) >= 24:
                if same_primary_script(claim_t, quote_t):
                    ct = content_tokens(claim_t)
                    qt = content_tokens(quote_t)
                    if len(ct) >= 3 and len(qt) >= 3 and len(ct & qt) == 0:
                        issues.append({
                            "severity": "warning",
                            "category": "low_claim_quote_overlap",
                            "path": ctx["path"],
                            "detail": "Anchor quote matched the page verbatim but shares zero content tokens with the claim; verify semantic entailment.",
                        })
                else:
                    # Cross-script check (e.g. ZH claim + EN quote): check shared numbers/acronyms/Latin identifiers
                    ci = cross_script_identifiers(claim_t)
                    qi = cross_script_identifiers(quote_t)
                    if len(ci) >= 2 and len(qi) >= 2 and len(ci & qi) == 0:
                        issues.append({
                            "severity": "warning",
                            "category": "low_claim_quote_overlap",
                            "path": ctx["path"],
                            "detail": "Cross-script claim and quote share zero numeric/acronym/Latin identifiers; verify semantic entailment.",
                        })
        else:
            if res["status"] == "suspect_quote":
                suspect_count += 1
                sev = "warning"
            else:
                sev = "error"
            iss: Dict[str, Any] = {
                "severity": sev,
                "category": "anchor_verification",
                "path": ctx["path"],
                "status": res["status"],
                "detail": res.get("detail", "Anchor failed verification."),
            }
            if "suggested_page" in res:
                iss["suggested_page"] = res["suggested_page"]
            if "repair" in res:
                iss["repair"] = res["repair"]
            issues.append(iss)

        if res.get("section_warning"):
            issues.append({
                "severity": "warning",
                "category": "anchor_section_mismatch",
                "path": ctx["path"],
                "detail": res["section_warning"],
            })

        # P0-2: Only VERIFIED anchors supply page text for numeric grounding!
        parent_path = re.sub(r"\.anchors\[\d+\]$", "", ctx["path"])
        grp = claim_groups.setdefault(parent_path, {"claim_text": ctx["claim_text"], "pages": []})
        if res.get("verified") and res.get("source_file") and isinstance(res.get("page"), int):
            src_e = lookup["by_source_exact"].get(res["source_file"])
            if src_e and res["page"] in src_e["pages"]:
                grp["pages"].append(src_e["pages"][res["page"]])

    if budget_state["exhausted"]:
        issues.append({
            "severity": "warning",
            "category": "page_scan_budget_exhausted",
            "detail": f"Cross-page rescue scan hit the {scan_budget}s budget; some unverified quotes skipped fallback search.",
        })

    anchor_total = len(anchor_contexts)
    anchor_hit_rate = round(verified_count / anchor_total, 4) if anchor_total else (0.0 if status in ("completed", "partial") else 1.0)
    if anchor_total == 0 and status == "completed":
        issues.append({"severity": "error", "category": "anchor_verification", "detail": "Zero evidence anchors provided for a completed result."})

    num_total = 0
    num_grounded = 0
    numeric_issues: List[Dict[str, Any]] = []
    for ppath, grp in claim_groups.items():
        nums_units = extract_significant_numbers_with_units(grp["claim_text"])
        combined_pages = " ".join(grp["pages"])
        for num, unit in nums_units:
            num_total += 1
            if number_present_in_text(num, combined_pages, unit=unit):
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

    # Unexpanded acronym guard with hyphen/slash folding (P1-08)
    full_corpus_folded = re.sub(r"[-/]+", " ", " ".join(p_txt for _, _, p_txt, _ in lookup["all_pages"]))
    full_corpus_folded = re.sub(r"\s+", " ", full_corpus_folded)
    for idx, ki in enumerate(ki_list):
        cname = str(ki.get("canonical_name") or "").strip()
        aliases = [str(a).strip() for a in (ki.get("aliases") or []) if str(a).strip()]
        ini = initials_of(cname)
        if len(ini) >= 2 and any(a.lower().replace("-", "") == ini for a in aliases):
            norm_cn = re.sub(r"\s+", " ", re.sub(r"[-/]+", " ", normalize_text(cname))).strip()
            if norm_cn and norm_cn not in full_corpus_folded:
                issues.append({
                    "severity": "warning",
                    "category": "ungrounded_acronym_expansion",
                    "path": f"knowledge_items[{idx}]",
                    "detail": (
                        f"Full expansion '{cname}' does not appear in source text; if the paper only uses the acronym "
                        f"{aliases}, do not fabricate an expansion as source fact."
                    ),
                })

    # 5. Field completeness summary (P1-10: advisory warnings, never hard errors)
    card = result.get("paper_card") if isinstance(result.get("paper_card"), dict) else {}
    sec_core_ok = sum(
        1 for s in reported_sections
        if str(s.get("purpose") or "").strip()
        and any(str(s.get(k) or "").strip() not in ("", "not_reported") for k in ("methods_or_arguments", "key_results", "conclusions"))
    )
    sec_core_rate = round(sec_core_ok / len(reported_sections), 4) if reported_sections else (0.0 if real_core_sections else 1.0)
    card_core_keys = ("title", "research_question", "methodology", "conclusions")
    card_core_ok = sum(1 for k in card_core_keys if str(card.get(k) or "").strip() not in ("", "not_reported"))
    card_core_rate = round(card_core_ok / len(card_core_keys), 4) if card else 0.0
    ki_core_ok = sum(1 for ki in ki_list if str(ki.get("canonical_name") or "").strip() and str(ki.get("definition_or_statement") or "").strip())
    ki_core_rate = round(ki_core_ok / len(ki_list), 4) if ki_list else 1.0
    field_completeness = {
        "section_summaries_core_rate": sec_core_rate,
        "paper_card_core_rate": card_core_rate,
        "knowledge_items_core_rate": ki_core_rate,
    }
    if status == "completed":
        for idx, s in enumerate(reported_sections):
            if not str(s.get("purpose") or "").strip() and not str(s.get("conclusions") or "").strip():
                issues.append({
                    "severity": "warning",
                    "category": "field_completeness",
                    "path": f"section_summaries[{idx}]",
                    "detail": f"Section '{s.get('section_title', idx)}' has empty purpose and conclusions.",
                })
        for idx, ki in enumerate(ki_list):
            if not str(ki.get("definition_or_statement") or "").strip():
                issues.append({
                    "severity": "warning",
                    "category": "field_completeness",
                    "path": f"knowledge_items[{idx}]",
                    "detail": f"Knowledge item '{ki.get('canonical_name', idx)}' is missing definition_or_statement.",
                })

    # 6. Preconditions, limitations & condition-aware internal conflict audit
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

    detected_conflicts, condition_variants = detect_internal_numeric_conflicts(result)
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

    # 7. Split blocking vs advisory readiness_gate (P0-06 single source of truth)
    error_count = sum(1 for i in issues if i["severity"] == "error")
    warning_count = sum(1 for i in issues if i["severity"] == "warning")

    blocking_gates = {
        "contract_ok": contract_completeness_rate == 1.0,
        "anchors_ok": (anchor_hit_rate >= min_hit_pass) if anchor_total else (status not in ("completed", "partial")),
        "numbers_ok": numeric_grounding_rate >= 0.95,
        "alignment_ok": (section_alignment_score >= min_sec_warn) if real_core_sections else True,
        "order_ok": section_order_monotonic,
        "no_placeholders_ok": not any(i.get("category") == "placeholder" for i in issues),
    }
    advisory_gates = {
        "dedup_ok": len(duplicate_clusters) == 0,
        "epistemic_ok": not any(
            i.get("category") in ("epistemic_boundary", "ungrounded_acronym_expansion", "low_claim_quote_overlap")
            for i in issues
        ),
    }
    readiness_gate = {**blocking_gates, **advisory_gates}
    overall_pass = (error_count == 0) and all(blocking_gates.values())

    ts = "1970-01-01T00:00:00Z" if deterministic else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    return {
        "schema_version": "1.4",
        "generated_at_utc": ts,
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
            "phantom_section_count": len(phantom_sections),
            "anchor_total": anchor_total,
            "anchor_verified": verified_count,
            "anchor_suspect": suspect_count,
            "anchor_hit_rate": anchor_hit_rate,
            "numeric_total": num_total,
            "numeric_grounded": num_grounded,
            "numeric_grounding_rate": numeric_grounding_rate,
            "duplicate_cluster_count": len(duplicate_clusters),
            "conflict_count": len(detected_conflicts),
            "condition_variant_count": len(condition_variants),
            "page_scan_budget_exhausted": budget_state["exhausted"],
            "field_completeness": field_completeness,
            "readiness_gate": readiness_gate,
            "readiness_gate_blocking": blocking_gates,
            "readiness_gate_advisory": advisory_gates,
        },
        "anchor_results": anchor_results,
        "numeric_issues": numeric_issues,
        "duplicate_clusters": duplicate_clusters,
        "detected_conflicts": detected_conflicts,
        "condition_variants": condition_variants,
        "issues": issues,
        "human_review_checklist": human_checklist,
    }


def _load_json_dict(path: Path, label: str) -> Dict[str, Any]:
    if not path.exists() or path.is_dir():
        raise FileNotFoundError(f"{label} file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"{label} root must be a JSON object.")
    return data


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
        help="Conservatively stamp verified_status and unique exact paragraph/section metadata back onto result.json (never alters claims).",
    )
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if overall_pass is false.")
    parser.add_argument("--deterministic", action="store_true", help="Fixed UTC timestamp for byte-identical reproducible output.")
    args = parser.parse_args()

    try:
        doc_index = _load_json_dict(Path(args.index), "doc_index")
        result_path = Path(args.result)
        result = _load_json_dict(result_path, "result")
        case_data = _load_json_dict(Path(args.case), "case") if args.case and Path(args.case).exists() else None
        report_path = Path(args.report)
        if report_path.exists() and report_path.is_dir():
            return die(f"--report path is a directory, not a file: {report_path}")

        report = audit_result(
            doc_index,
            result,
            case_data,
            config_path=Path(args.config) if args.config else None,
            annotate=args.annotate_result,
            deterministic=args.deterministic,
        )

        # P1-01: Write verification_report.json atomically FIRST; only mutate result.json after report succeeds
        atomic_write_json(report_path, report)
        if args.annotate_result:
            atomic_write_json(result_path, result)

        print(json.dumps(report["summary"], ensure_ascii=False))
        if args.strict and not report["summary"]["overall_pass"]:
            return 2
        return 0
    except Exception as exc:
        return die(f"{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    sys.exit(main())
