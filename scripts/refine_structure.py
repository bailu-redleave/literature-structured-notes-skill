#!/usr/bin/env python3
"""Deterministic structure refinement CLI over /app/work/doc_index.json (v1.4).

BOM-safe (utf-8-sig), atomic write, and clean JSON error output (no raw tracebacks).
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.dont_write_bytecode = True


def die(detail: str, code: int = 1) -> int:
    print(json.dumps({"status": "error", "stage": "refine_structure", "detail": detail}, ensure_ascii=False))
    return code


def atomic_write_json(path: Path, data: Any) -> None:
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


def slugify_id(title: str, existing: set) -> str:
    m = re.match(r"^(?:Section|Sec\.?|Appendix)?\s*([A-Za-z]?\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)\b", title.strip(), re.IGNORECASE)
    if m:
        base = "sec_" + m.group(1).lower().replace(".", "_")
    else:
        clean = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff]+", "_", title.strip().lower()).strip("_")
        base = f"sec_{clean[:28]}" if clean else "sec_refined"
    cand = base
    n = 2
    while cand in existing:
        cand = f"{base}_{n}"
        n += 1
    return cand


def find_source(doc_index: Dict[str, Any], source_filter: Optional[str]) -> Dict[str, Any]:
    sources = doc_index.get("sources", [])
    if not isinstance(sources, list) or not sources:
        raise ValueError("doc_index.json has no sources.")
    if not source_filter:
        return sources[0]
    for s in sources:
        if isinstance(s, dict) and source_filter in (s.get("source_file"), s.get("basename")):
            return s
    raise ValueError(f"Source '{source_filter}' not found in doc_index.json.")


def recompute_section_bounds(src: Dict[str, Any]) -> None:
    stats: Dict[str, Dict[str, int]] = {}
    for p in src.get("paragraphs", []):
        sid = p["section_id"]
        pg = int(p["page"])
        if sid not in stats:
            stats[sid] = {"start": pg, "end": pg, "count": 1}
        else:
            stats[sid]["start"] = min(stats[sid]["start"], pg)
            stats[sid]["end"] = max(stats[sid]["end"], pg)
            stats[sid]["count"] += 1
    for sec in src.get("sections", []):
        st = stats.get(sec["section_id"])
        if st:
            sec["start_page"] = st["start"]
            sec["end_page"] = st["end"]
            sec["paragraph_count"] = st["count"]
        else:
            sec["paragraph_count"] = 0


def op_split(doc_index: Dict[str, Any], src: Dict[str, Any], at_para: str, title: str, level: int, position: str, reason: str) -> Dict[str, Any]:
    paras = src.get("paragraphs", [])
    idx = next((i for i, p in enumerate(paras) if p["paragraph_id"] == at_para), None)
    if idx is None:
        raise ValueError(f"Paragraph '{at_para}' not found in source '{src['source_file']}'.")
    split_idx = idx if position == "before" else idx + 1
    if split_idx >= len(paras):
        raise ValueError(f"Cannot split '{position}' the last paragraph '{at_para}'.")
    if position == "after" and paras[split_idx]["section_id"] != paras[idx]["section_id"]:
        raise ValueError(
            f"Cannot split 'after' paragraph '{at_para}': it is already the last paragraph of "
            f"section '{paras[idx]['section_id']}' (would cross into '{paras[split_idx]['section_id']}')."
        )

    old_sec_id = paras[split_idx]["section_id"]
    existing_ids = {s["section_id"] for s in src.get("sections", [])}
    new_sec_id = slugify_id(title, existing_ids)

    reassigned = 0
    for j in range(split_idx, len(paras)):
        if paras[j]["section_id"] != old_sec_id:
            break
        paras[j]["section_id"] = new_sec_id
        paras[j]["section_title"] = title
        reassigned += 1

    reassigned_pids = {paras[j]["paragraph_id"] for j in range(split_idx, split_idx + reassigned)}
    for obj in src.get("objects", []):
        if obj.get("paragraph_id") in reassigned_pids:
            obj["section_id"] = new_sec_id

    secs = src.get("sections", [])
    old_pos = next((i for i, s in enumerate(secs) if s["section_id"] == old_sec_id), len(secs) - 1)
    new_sec = {
        "section_id": new_sec_id,
        "section_title": title,
        "level": level,
        "start_page": int(paras[split_idx]["page"]),
        "end_page": int(paras[split_idx + reassigned - 1]["page"]),
        "parent_id": old_sec_id if level > secs[old_pos].get("level", 1) else secs[old_pos].get("parent_id"),
        "paragraph_count": reassigned,
        "heading_source": "agent_refined",
        "in_scope": secs[old_pos].get("in_scope", True),
    }
    secs.insert(old_pos + 1, new_sec)
    recompute_section_bounds(src)

    rec = {
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "operation": "split",
        "source_file": src["source_file"],
        "from_section": old_sec_id,
        "new_section": new_sec_id,
        "at_paragraph": at_para,
        "position": position,
        "title": title,
        "reassigned_paragraphs": reassigned,
        "reason": reason,
    }
    doc_index.setdefault("structure_corrections", []).append(rec)
    return rec


def op_merge(doc_index: Dict[str, Any], src: Dict[str, Any], from_sec: str, into_sec: str, reason: str) -> Dict[str, Any]:
    secs = src.get("sections", [])
    target = next((s for s in secs if s["section_id"] == into_sec), None)
    victim = next((s for s in secs if s["section_id"] == from_sec), None)
    if target is None or victim is None:
        raise ValueError(f"Both '{from_sec}' and '{into_sec}' must exist in source '{src['source_file']}'.")
    if from_sec == into_sec:
        raise ValueError("from_sec and into_sec cannot be identical.")

    moved = 0
    for p in src.get("paragraphs", []):
        if p["section_id"] == from_sec:
            p["section_id"] = into_sec
            p["section_title"] = target["section_title"]
            moved += 1
    for obj in src.get("objects", []):
        if obj.get("section_id") == from_sec:
            obj["section_id"] = into_sec

    src["sections"] = [s for s in secs if s["section_id"] != from_sec]
    recompute_section_bounds(src)

    rec = {
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "operation": "merge",
        "source_file": src["source_file"],
        "merged_section": from_sec,
        "into_section": into_sec,
        "moved_paragraphs": moved,
        "reason": reason,
    }
    doc_index.setdefault("structure_corrections", []).append(rec)
    return rec


def op_rename(doc_index: Dict[str, Any], src: Dict[str, Any], sec_id: str, new_title: str, reason: str) -> Dict[str, Any]:
    target = next((s for s in src.get("sections", []) if s["section_id"] == sec_id), None)
    if target is None:
        raise ValueError(f"Section '{sec_id}' not found in '{src['source_file']}'.")
    old_title = target["section_title"]
    target["section_title"] = new_title
    target["title_correction"] = {"original": old_title, "corrected": new_title, "reason": reason}
    for p in src.get("paragraphs", []):
        if p["section_id"] == sec_id:
            p["section_title"] = new_title

    rec = {
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "operation": "rename",
        "source_file": src["source_file"],
        "section_id": sec_id,
        "old_title": old_title,
        "new_title": new_title,
        "reason": reason,
    }
    doc_index.setdefault("structure_corrections", []).append(rec)
    return rec


def op_scope(doc_index: Dict[str, Any], src: Dict[str, Any], include_ids: List[str], reason: str) -> Dict[str, Any]:
    inc_set = set(include_ids)
    in_list: List[str] = []
    out_list: List[str] = []
    for s in src.get("sections", []):
        if s["section_id"] in inc_set:
            s["in_scope"] = True
            in_list.append(s["section_id"])
        else:
            s["in_scope"] = False
            out_list.append(s["section_id"])

    rec = {
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "operation": "scope",
        "source_file": src["source_file"],
        "in_scope_sections": in_list,
        "out_of_scope_sections": out_list,
        "reason": reason,
    }
    doc_index.setdefault("structure_corrections", []).append(rec)
    return rec


def sync_outline_if_present(idx_path: Path, doc_index: Dict[str, Any]) -> bool:
    outline_path = idx_path.parent / "doc_outline.md"
    if not outline_path.exists():
        return False
    lines: List[str] = [
        "# Document Structure & Provenance Outline (Synced after refine_structure)",
        "",
    ]
    for src in doc_index.get("sources", []):
        lines.append(f"## Source: `{src.get('source_file', '')}` ({src.get('page_count', 0)} pages)")
        lines.append("")
        for sec in src.get("sections", []):
            indent = "  " * max(0, int(sec.get("level", 1)) - 1)
            scope_tag = "" if sec.get("in_scope", True) else " `[OUT_OF_SCOPE]`"
            lines.append(
                f"{indent}- `{sec['section_id']}` **{sec['section_title']}** "
                f"(p.{sec.get('start_page', '?')}–{sec.get('end_page', '?')}, {sec.get('paragraph_count', 0)} paras){scope_tag}"
            )
        lines.append("")
    tmp = outline_path.with_name(outline_path.name + ".tmp")
    try:
        tmp.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        os.replace(tmp, outline_path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Deterministically refine section tree in doc_index.json.")
    parser.add_argument("--index", required=True, help="Path to /app/work/doc_index.json")
    parser.add_argument("--source", default=None, help="Optional source filename filter")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_sp = sub.add_parser("split", help="Split a section at an exact paragraph_id")
    p_sp.add_argument("--at", required=True, help="Paragraph ID (e.g. P4.3)")
    p_sp.add_argument("--title", required=True, help="Heading title for new section")
    p_sp.add_argument("--level", type=int, default=2, help="Heading depth (default 2)")
    p_sp.add_argument("--position", choices=["before", "after"], default="before", help="Split before or after --at")
    p_sp.add_argument("--reason", default="Missed heading split during heuristic ingestion")

    p_mg = sub.add_parser("merge", help="Merge a false heading into another section")
    p_mg.add_argument("--from-sec", required=True, help="Section ID to remove and merge")
    p_mg.add_argument("--into-sec", required=True, help="Target section ID to keep")
    p_mg.add_argument("--reason", default="Merged false/duplicate heading")

    p_rn = sub.add_parser("rename", help="Fix a garbled section heading title")
    p_rn.add_argument("--section", required=True, help="Section ID to rename")
    p_rn.add_argument("--title", required=True, help="Corrected section heading")
    p_rn.add_argument("--reason", default="Corrected PDF/OCR heading text")

    p_sc = sub.add_parser("scope", help="Mark requested sections in_scope while preserving native tree")
    p_sc.add_argument("--include", nargs="+", required=True, help="Section IDs requested by case")
    p_sc.add_argument("--reason", required=True, help="Explicit reason from task.md / case.json")

    args = parser.parse_args()
    idx_path = Path(args.index)
    if not idx_path.exists() or idx_path.is_dir():
        return die(f"Index file not found: {idx_path}")

    try:
        doc_index = json.loads(idx_path.read_text(encoding="utf-8-sig"))
        if not isinstance(doc_index, dict):
            return die("doc_index.json root must be a JSON object.")
        src = find_source(doc_index, args.source)
        if args.cmd == "split":
            rec = op_split(doc_index, src, args.at, args.title, args.level, args.position, args.reason)
        elif args.cmd == "merge":
            rec = op_merge(doc_index, src, args.from_sec, args.into_sec, args.reason)
        elif args.cmd == "rename":
            rec = op_rename(doc_index, src, args.section, args.title, args.reason)
        elif args.cmd == "scope":
            rec = op_scope(doc_index, src, args.include, args.reason)
        else:
            return die(f"Unknown command: {args.cmd}")
        atomic_write_json(idx_path, doc_index)
        outline_synced = sync_outline_if_present(idx_path, doc_index)
        print(json.dumps({"status": "ok", "outline_synced": outline_synced, "correction": rec}, ensure_ascii=False))
        return 0
    except Exception as exc:
        return die(f"{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    sys.exit(main())
