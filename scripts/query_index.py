#!/usr/bin/env python3
"""Fast deterministic query & pre-extraction CLI over /app/work/doc_index.json (v1.4).

Key v1.4 improvements:
  - Inlines extracted structured tables (`[[Table <id> p.<page>]]`) right inside --section and --pages
  - Caps --objects output with --max-chars and supports --table-index filtering
  - BOM-safe (utf-8-sig) + structured JSON error handling (zero raw tracebacks on bad input)
  - Marks non-quotable garbled paragraphs explicitly so Agent never quotes broken glyphs
"""

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.dont_write_bytecode = True

ACRONYM_RE = re.compile(r"\b([A-Z][A-Za-z0-9\- ]{3,65})\s*\(([A-Z][A-Z0-9\-]{1,10})\)")
CAVEAT_RE = re.compile(
    r"\b(limitation|limitations|assume|assumes|assumption|assumptions|valid only|holds only|"
    r"under the condition|precondition|not tested|did not test|future work|caveat|restricted to|"
    r"threat to validity|threats to validity|fails when|out of scope|not reported)\b|"
    r"(局限|限制|前提条件|假设|仅适用于|未测试|未来工作|不足之处|未报告)",
    re.IGNORECASE,
)
QUANT_RE = re.compile(
    r"(?:\b\d+(?:\.\d+)?\s*%(?!\w)|"
    r"\b\d+(?:\.\d+)?\s*(?:kg|g|mg|ug|um|nm|mm|cm|m|km|s|ms|us|ns|min|h|hr|hours|days|"
    r"K|C|°C|MPa|kPa|Pa|GPa|Hz|kHz|MHz|GHz|dB|eV|meV|keV|mol|mmol|M|mM|g/L|mg/L|W|mW|kW|V|mV|A|mA)\b|"
    r"\b(?:p\s*[<=>]\s*0?\.\d+|n\s*=\s*\d+|R\^?2\s*=\s*0?\.\d+))",
    re.IGNORECASE,
)


def die(detail: str, code: int = 1) -> int:
    print(json.dumps({"status": "error", "stage": "query_index", "detail": detail}, ensure_ascii=False))
    return code


def norm_match(text: str) -> str:
    s = unicodedata.normalize("NFKC", text)
    s = re.sub(r"\s+", " ", s).strip().lower()
    while re.search(r"[\u4e00-\u9fff]\s+[\u4e00-\u9fff]", s):
        s = re.sub(r"([\u4e00-\u9fff])\s+([\u4e00-\u9fff])", r"\1\2", s)
    return s


def initials_match(full_term: str, acr: str) -> bool:
    words = [w for w in re.split(r"[\s\-_/]+", full_term.strip()) if w and w[0].isalnum()]
    if len(words) < 2 or len(words) > len(acr) + 3:
        return False
    ini = "".join(w[0].lower() for w in words)
    a = acr.lower().replace("-", "")
    if ini == a:
        return True
    content_ini = "".join(w[0].lower() for w in words if w.lower() not in {"of", "the", "and", "in", "for", "to", "a", "an", "on"})
    return content_ini == a


def iter_sources(doc_index: Dict[str, Any], source_filter: Optional[str]) -> List[Dict[str, Any]]:
    sources = doc_index.get("sources", [])
    if not isinstance(sources, list):
        return []
    if not source_filter:
        return sources
    return [s for s in sources if isinstance(s, dict) and source_filter in (s.get("source_file"), s.get("basename"))]


def tables_for_page_range(src: Dict[str, Any], p_start: int, p_end: int) -> List[str]:
    blocks: List[str] = []
    for tb in src.get("tables") or []:
        if not isinstance(tb, dict):
            continue
        pg = int(tb.get("page", 0) or 0)
        if p_start <= pg <= p_end and tb.get("markdown"):
            blocks.append(f"[[Table {tb.get('table_index', '?')} p.{pg} ({tb.get('rows', '?')}x{tb.get('cols', '?')})]]\n{tb['markdown']}")
    return blocks


def cmd_list_sections(doc_index: Dict[str, Any], source_filter: Optional[str]) -> Dict[str, Any]:
    out = []
    for src in iter_sources(doc_index, source_filter):
        sec_chars: Dict[str, int] = {}
        for p in src.get("paragraphs", []):
            sid = p.get("section_id", "")
            sec_chars[sid] = sec_chars.get(sid, 0) + len(p.get("text", ""))
        for sec in src.get("sections", []):
            out.append({
                "source_file": src["source_file"],
                "section_id": sec["section_id"],
                "section_title": sec["section_title"],
                "level": sec["level"],
                "page_range": [sec["start_page"], sec["end_page"]],
                "paragraph_count": sec.get("paragraph_count", 0),
                "char_count": sec_chars.get(sec["section_id"], 0),
                "in_scope": sec.get("in_scope", True),
            })
    return {"sections": out}


def _apply_after_cursor(paragraphs: List[Dict[str, Any]], after_pid: Optional[str]) -> List[Dict[str, Any]]:
    if not after_pid:
        return paragraphs
    for i, p in enumerate(paragraphs):
        if p.get("paragraph_id") == after_pid:
            return paragraphs[i + 1:]
    return paragraphs


def cmd_dump_section(
    doc_index: Dict[str, Any],
    section_id: str,
    source_filter: Optional[str],
    max_chars: int,
    after_pid: Optional[str] = None,
) -> str:
    lines: List[str] = []
    total = 0
    for src in iter_sources(doc_index, source_filter):
        matching = [
            p for p in src.get("paragraphs", [])
            if p.get("section_id") == section_id or section_id.lower() in str(p.get("section_title", "")).lower()
        ]
        matching = _apply_after_cursor(matching, after_pid)
        if not matching:
            continue
        p_min = min(int(p["page"]) for p in matching)
        p_max = max(int(p["page"]) for p in matching)
        lines.append(f"=== Source: {src['source_file']} | Section: {section_id} ({len(matching)} paragraphs, p.{p_min}-{p_max}) ===")
        last_pid = ""
        for p in matching:
            q_warn = " [GARBLED - DO NOT QUOTE]" if p.get("quotable") is False else ""
            block = f"[p.{p['page']} | {p['section_id']} | {p['paragraph_id']}]{q_warn} {p['text']}"
            if total + len(block) > max_chars and last_pid:
                lines.append(f"... [TRUNCATED at {max_chars} chars; next_cursor={last_pid}; resume with --after {last_pid}]")
                return "\n\n".join(lines)
            lines.append(block)
            total += len(block)
            last_pid = str(p["paragraph_id"])
        for tblock in tables_for_page_range(src, p_min, p_max):
            if total + len(tblock) > max_chars:
                lines.append("... (tables truncated by --max-chars; use --objects --table-index <id>)")
                break
            lines.append(tblock)
            total += len(tblock)
    return "\n\n".join(lines) if lines else f"No paragraphs found for section '{section_id}'."


def cmd_dump_pages(
    doc_index: Dict[str, Any],
    page_spec: str,
    source_filter: Optional[str],
    max_chars: int,
    after_pid: Optional[str] = None,
) -> str:
    if "-" in page_spec:
        a, b = page_spec.split("-", 1)
        p_start, p_end = int(a.strip()), int(b.strip())
    else:
        p_start = p_end = int(page_spec.strip())
    if p_start < 1 or p_end < p_start:
        raise ValueError(f"Invalid page range '{page_spec}'.")

    lines: List[str] = []
    total = 0
    for src in iter_sources(doc_index, source_filter):
        matching = [p for p in src.get("paragraphs", []) if p_start <= int(p["page"]) <= p_end]
        matching = _apply_after_cursor(matching, after_pid)
        if not matching:
            continue
        lines.append(f"=== Source: {src['source_file']} | Pages: {p_start}-{p_end} ===")
        last_pid = ""
        for p in matching:
            q_warn = " [GARBLED - DO NOT QUOTE]" if p.get("quotable") is False else ""
            block = f"[p.{p['page']} | {p['section_id']} | {p['paragraph_id']}]{q_warn} {p['text']}"
            if total + len(block) > max_chars and last_pid:
                lines.append(f"... [TRUNCATED at {max_chars} chars; next_cursor={last_pid}; resume with --after {last_pid}]")
                return "\n\n".join(lines)
            lines.append(block)
            total += len(block)
            last_pid = str(p["paragraph_id"])
        for tblock in tables_for_page_range(src, p_start, p_end):
            if total + len(tblock) > max_chars:
                lines.append("... (tables truncated by --max-chars; use --objects --table-index <id>)")
                break
            lines.append(tblock)
            total += len(tblock)
    return "\n\n".join(lines) if lines else f"No paragraphs found for pages '{page_spec}'."


def cmd_search(doc_index: Dict[str, Any], pattern: str, source_filter: Optional[str], limit: int) -> Dict[str, Any]:
    rx = re.compile(pattern, re.IGNORECASE)
    hits: List[Dict[str, Any]] = []
    for src in iter_sources(doc_index, source_filter):
        for p in src.get("paragraphs", []):
            txt = p.get("text", "")
            m = rx.search(txt)
            if m:
                start = max(0, m.start() - 80)
                end = min(len(txt), m.end() + 140)
                hits.append({
                    "source_file": src["source_file"],
                    "page": p["page"],
                    "section_id": p["section_id"],
                    "section_title": p["section_title"],
                    "paragraph_id": p["paragraph_id"],
                    "matched": m.group(0),
                    "snippet": txt[start:end],
                })
                if len(hits) >= limit:
                    return {"pattern": pattern, "hit_count": len(hits), "truncated": True, "hits": hits}
    return {"pattern": pattern, "hit_count": len(hits), "truncated": False, "hits": hits}


def cmd_objects(
    doc_index: Dict[str, Any],
    source_filter: Optional[str],
    table_index: Optional[str],
    max_chars: int,
) -> Dict[str, Any]:
    objs = []
    tables = []
    for src in iter_sources(doc_index, source_filter):
        objs.extend(src.get("objects", []))
        for tb in src.get("tables", []):
            if table_index is None or tb.get("table_index") == table_index:
                tables.append(tb)

    payload: Dict[str, Any] = {
        "object_count": len(objs),
        "table_count": len(tables),
        "objects": objs if table_index is None else [],
        "extracted_tables": tables,
    }
    raw = json.dumps(payload, ensure_ascii=False, indent=2)
    if len(raw) <= max_chars:
        return payload

    # Compact summary within max_chars budget
    compact_tables = [
        {
            "table_index": t.get("table_index"),
            "source_file": t.get("source_file"),
            "page": t.get("page"),
            "rows": t.get("rows"),
            "rows_total": t.get("rows_total", t.get("rows")),
            "cols": t.get("cols"),
            "markdown_preview": str(t.get("markdown", ""))[:300],
        }
        for t in tables
    ]
    return {
        "object_count": len(objs),
        "table_count": len(tables),
        "truncated_by_max_chars": True,
        "hint": "Pass --table-index <id> to inspect a single full table.",
        "objects": objs[:25],
        "extracted_tables_summary": compact_tables,
    }


def cmd_locate_quote(doc_index: Dict[str, Any], quote: str, source_filter: Optional[str]) -> Dict[str, Any]:
    nq = norm_match(quote)
    matches: List[Dict[str, Any]] = []
    for src in iter_sources(doc_index, source_filter):
        for p in src.get("paragraphs", []):
            np = norm_match(p.get("text", ""))
            if nq and nq in np:
                matches.append({
                    "source_file": src["source_file"],
                    "page": p["page"],
                    "section_id": p["section_id"],
                    "section_title": p["section_title"],
                    "paragraph_id": p["paragraph_id"],
                    "verbatim_paragraph": p["text"][:400],
                })
    return {"query": quote, "match_count": len(matches), "matches": matches}


def cmd_extract_terms(doc_index: Dict[str, Any], source_filter: Optional[str], limit: int) -> Dict[str, Any]:
    acronyms: Dict[str, Dict[str, Any]] = {}
    caveats: List[Dict[str, Any]] = []
    metrics: List[Dict[str, Any]] = []

    for src in iter_sources(doc_index, source_filter):
        for p in src.get("paragraphs", []):
            if p.get("quotable") is False:
                continue
            txt = p.get("text", "")
            anchor_ref = {
                "source_file": src["source_file"],
                "page": p["page"],
                "section_id": p["section_id"],
                "section_title": p["section_title"],
                "paragraph_id": p["paragraph_id"],
            }
            for m in ACRONYM_RE.finditer(txt):
                full_t, acr = m.group(1).strip(), m.group(2).strip()
                if initials_match(full_t, acr) and acr not in acronyms:
                    acronyms[acr] = {
                        "acronym": acr,
                        "full_term": full_t,
                        "anchor": {**anchor_ref, "quote": m.group(0)},
                    }
            if len(caveats) < limit and CAVEAT_RE.search(txt):
                caveats.append({"anchor": {**anchor_ref, "quote": txt[:200]}})
            qhits = QUANT_RE.findall(txt)
            if qhits and len(metrics) < limit:
                metrics.append({"values": sorted(set(qhits))[:10], "anchor": {**anchor_ref, "quote": txt[:200]}})

    return {
        "acronym_count": len(acronyms),
        "acronyms": list(acronyms.values()),
        "caveat_and_precondition_hits": caveats,
        "quantitative_paragraph_hits": metrics,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Deterministic query and pre-extraction CLI over doc_index.json.")
    parser.add_argument("--index", required=True, help="Path to doc_index.json")
    parser.add_argument("--source", default=None, help="Optional source filename filter")
    parser.add_argument("--table-index", default=None, help="Optional table_index filter for --objects (e.g. p2_t1)")
    parser.add_argument("--after", default=None, help="Resume --section/--pages strictly after this paragraph_id cursor")
    parser.add_argument("--max-chars", type=int, default=18000, help="Max output chars for section/page/objects dump")
    parser.add_argument("--limit", type=int, default=30, help="Max results for search/extract-terms")

    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--list-sections", action="store_true", help="List detected sections with page ranges and char counts")
    group.add_argument("--section", help="Dump P{page}.{idx}-tagged text (and inline tables) for a section_id or heading substring")
    group.add_argument("--pages", help="Dump P{page}.{idx}-tagged text (and inline tables) for a page or range (e.g. 2 or 2-4)")
    group.add_argument("--search", help="Regex search across indexed paragraphs")
    group.add_argument("--objects", action="store_true", help="List detected figures, tables, equations, and structured tables")
    group.add_argument("--locate-quote", help="Locate exact page/section/paragraph anchor for a quote substring")
    group.add_argument("--extract-terms", action="store_true", help="Pre-extract acronyms, caveat/precondition hits, and quantitative hits")

    args = parser.parse_args()
    idx_path = Path(args.index)
    if not idx_path.exists() or idx_path.is_dir():
        return die(f"Index file not found: {idx_path}")

    try:
        doc_index = json.loads(idx_path.read_text(encoding="utf-8-sig"))
        if not isinstance(doc_index, dict):
            return die("doc_index.json root must be a JSON object.")
    except Exception as exc:
        return die(f"Failed to parse {idx_path}: {type(exc).__name__}: {exc}")

    try:
        if args.list_sections:
            print(json.dumps(cmd_list_sections(doc_index, args.source), ensure_ascii=False, indent=2))
        elif args.section:
            print(cmd_dump_section(doc_index, args.section, args.source, args.max_chars, after_pid=args.after))
        elif args.pages:
            print(cmd_dump_pages(doc_index, args.pages, args.source, args.max_chars, after_pid=args.after))
        elif args.search:
            print(json.dumps(cmd_search(doc_index, args.search, args.source, args.limit), ensure_ascii=False, indent=2))
        elif args.objects:
            print(json.dumps(cmd_objects(doc_index, args.source, args.table_index, args.max_chars), ensure_ascii=False, indent=2))
        elif args.locate_quote:
            print(json.dumps(cmd_locate_quote(doc_index, args.locate_quote, args.source), ensure_ascii=False, indent=2))
        elif args.extract_terms:
            print(json.dumps(cmd_extract_terms(doc_index, args.source, args.limit), ensure_ascii=False, indent=2))
    except (ValueError, re.error) as exc:
        return die(f"Invalid query argument: {type(exc).__name__}: {exc}")
    except Exception as exc:
        return die(f"Unexpected error: {type(exc).__name__}: {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
