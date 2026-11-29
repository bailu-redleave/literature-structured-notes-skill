#!/usr/bin/env python3
"""Atomic incremental updater for /app/output/result.json (v1.4).

Key v1.4 improvements:
  - Multi-paper safe: sections keyed by (source_file, section_id); never silently overwrites Paper A with Paper B
  - First-seen ordering in section_order_map (fixes multi-paper sort inversions)
  - --list-mode {merge-by-id,append,replace} (default merge-by-id prevents --merge-json from wiping existing lists)
  - change_records compaction (deduplicates identical stage+summary keeping count & last timestamp)
  - BOM-safe (utf-8-sig) + atomic write (.tmp -> os.replace) + clean JSON error output
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True

VALID_STATUSES = {"completed", "partial", "unverifiable", "refused"}


def die(detail: str, code: int = 1) -> int:
    print(json.dumps({"status": "error", "stage": "update_result", "detail": detail}, ensure_ascii=False))
    return code


def atomic_write_json(path: Path, data: Dict[str, Any]) -> None:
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


def sec_key(src: Any, sid: Any) -> Tuple[str, str]:
    return (str(src or ""), str(sid or ""))


def _merge_list_by_id(base_list: List[Any], patch_list: List[Any], key_name: str) -> List[Any]:
    out = list(base_list)
    for item in patch_list:
        if not isinstance(item, dict):
            out.append(item)
            continue
        if key_name == "section":
            ik = sec_key(item.get("source_file"), item.get("section_id"))
            pos = next(
                (i for i, ex in enumerate(out) if isinstance(ex, dict) and sec_key(ex.get("source_file"), ex.get("section_id")) == ik),
                None,
            )
        else:
            iv = item.get(key_name)
            pos = next((i for i, ex in enumerate(out) if isinstance(ex, dict) and iv and ex.get(key_name) == iv), None)
        if pos is not None:
            out[pos] = {**out[pos], **item}
        else:
            out.append(item)
    return out


def deep_merge(base: Dict[str, Any], patch: Dict[str, Any], list_mode: str = "merge-by-id") -> Dict[str, Any]:
    out = dict(base)
    id_keys = {"section_summaries": "section", "knowledge_items": "item_id", "paper_cards": "source_file"}
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v, list_mode=list_mode)
        elif isinstance(v, list) and isinstance(out.get(k), list) and list_mode != "replace":
            if len(v) == 0:
                out[k] = []
            elif list_mode == "append":
                out[k] = out[k] + v
            elif k in id_keys:
                out[k] = _merge_list_by_id(out[k], v, id_keys[k])
            else:
                out[k] = v
        else:
            out[k] = v
    return out


def section_order_map(index_path: Optional[Path]) -> Tuple[Dict[Tuple[str, str], int], Dict[str, int]]:
    by_pair: Dict[Tuple[str, str], int] = {}
    by_id_first: Dict[str, int] = {}
    if not index_path or not index_path.exists():
        return by_pair, by_id_first
    try:
        idx = json.loads(index_path.read_text(encoding="utf-8-sig"))
        pos = 0
        for src in idx.get("sources", []):
            sname = str(src.get("source_file") or "")
            for sec in src.get("sections", []):
                sid = str(sec["section_id"])
                by_pair.setdefault((sname, sid), pos)
                by_id_first.setdefault(sid, pos)
                pos += 1
    except Exception:
        pass
    return by_pair, by_id_first


def append_change_record(result: Dict[str, Any], ts: str, stage: str, summary: str) -> None:
    recs = result.setdefault("change_records", [])
    if recs and isinstance(recs[-1], dict) and recs[-1].get("stage") == stage and recs[-1].get("summary") == summary:
        recs[-1]["last_timestamp_utc"] = ts
        recs[-1]["repeat_count"] = int(recs[-1].get("repeat_count", 1)) + 1
    else:
        recs.append({"timestamp_utc": ts, "stage": stage, "summary": summary})


def main() -> int:
    parser = argparse.ArgumentParser(description="Atomically update /app/output/result.json without losing contract fields.")
    parser.add_argument("--result", required=True, help="Path to /app/output/result.json")
    parser.add_argument("--index", default=None, help="Optional /app/work/doc_index.json for native section ordering")
    parser.add_argument("--merge-json", default=None, help="JSON file whose keys are deep-merged into result.json")
    parser.add_argument("--list-mode", choices=["merge-by-id", "append", "replace"], default="merge-by-id", help="How --merge-json handles list fields")
    parser.add_argument("--upsert-section", default=None, help="JSON file containing a section_summaries item")
    parser.add_argument("--upsert-knowledge", default=None, help="JSON file containing a knowledge_items item")
    parser.add_argument("--set-status", choices=sorted(VALID_STATUSES), default=None, help="Update top-level status")
    parser.add_argument("--reason", default="", help="Reason/summary recorded in status_reason and change_records")
    parser.add_argument("--deterministic", action="store_true", help="Fixed UTC timestamp for deterministic testing")
    args = parser.parse_args()

    res_path = Path(args.result)
    try:
        if res_path.exists():
            if res_path.is_dir():
                return die(f"--result path is a directory: {res_path}")
            result = json.loads(res_path.read_text(encoding="utf-8-sig"))
            if not isinstance(result, dict):
                return die("result.json root must be a JSON object.")
        else:
            result = {}
    except Exception as exc:
        return die(f"Failed to read {res_path}: {type(exc).__name__}: {exc}")

    orig_case_id = result.get("case_id")
    ts = "1970-01-01T00:00:00Z" if args.deterministic else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    actions: List[str] = []

    try:
        if args.merge_json:
            mp = Path(args.merge_json)
            if not mp.exists() or mp.is_dir():
                return die(f"--merge-json file not found: {mp}")
            patch = json.loads(mp.read_text(encoding="utf-8-sig"))
            if not isinstance(patch, dict):
                return die("--merge-json payload must be a JSON object.")
            result = deep_merge(result, patch, list_mode=args.list_mode)
            if orig_case_id and not result.get("case_id"):
                result["case_id"] = orig_case_id
            actions.append(f"merged keys {sorted(patch.keys())}")

        if args.upsert_section:
            sp = Path(args.upsert_section)
            if not sp.exists() or sp.is_dir():
                return die(f"--upsert-section file not found: {sp}")
            sec_item = json.loads(sp.read_text(encoding="utf-8-sig"))
            if not isinstance(sec_item, dict) or not sec_item.get("section_id"):
                return die("--upsert-section payload must be a JSON object with 'section_id'.")
            # Infer source_file from anchors if omitted
            if not sec_item.get("source_file"):
                ancs = sec_item.get("anchors") or []
                if isinstance(ancs, list) and ancs and isinstance(ancs[0], dict) and ancs[0].get("source_file"):
                    sec_item["source_file"] = ancs[0]["source_file"]

            secs = list(result.get("section_summaries") or [])
            sid = str(sec_item["section_id"])
            s_src = str(sec_item.get("source_file") or "")
            replaced = False
            for i, existing in enumerate(secs):
                if not isinstance(existing, dict):
                    continue
                e_sid = str(existing.get("section_id") or "")
                e_src = str(existing.get("source_file") or "")
                if e_sid == sid:
                    # Multi-paper collision guard: only replace if same source OR neither/one lacks source in single-source mode
                    if e_src and s_src and e_src != s_src:
                        continue
                    secs[i] = {**existing, **sec_item}
                    replaced = True
                    break
            if not replaced:
                secs.append(sec_item)

            by_pair, by_id = section_order_map(Path(args.index) if args.index else None)
            if by_pair:
                def sort_pos(s: Any) -> Tuple[int, str]:
                    if not isinstance(s, dict):
                        return (10**6, "")
                    pk = sec_key(s.get("source_file"), s.get("section_id"))
                    if pk in by_pair:
                        return (by_pair[pk], pk[0])
                    return (by_id.get(pk[1], 10**6), pk[0])
                secs.sort(key=sort_pos)
            result["section_summaries"] = secs
            actions.append(f"{'updated' if replaced else 'added'} section {s_src + ':' if s_src else ''}{sid}")

        if args.upsert_knowledge:
            kp = Path(args.upsert_knowledge)
            if not kp.exists() or kp.is_dir():
                return die(f"--upsert-knowledge file not found: {kp}")
            ki = json.loads(kp.read_text(encoding="utf-8-sig"))
            if not isinstance(ki, dict):
                return die("--upsert-knowledge payload must be a JSON object.")
            items = list(result.get("knowledge_items") or [])
            if not ki.get("item_id"):
                ki["item_id"] = f"KI-{len(items) + 1:03d}"
            kid = ki["item_id"]
            replaced = False
            for i, existing in enumerate(items):
                if isinstance(existing, dict) and existing.get("item_id") == kid:
                    items[i] = {**existing, **ki}
                    replaced = True
                    break
            if not replaced:
                items.append(ki)
            result["knowledge_items"] = items
            actions.append(f"{'updated' if replaced else 'added'} knowledge item {kid}")

        if args.set_status:
            result["status"] = args.set_status
            if args.reason:
                result["status_reason"] = args.reason
            actions.append(f"set status={args.set_status}")

        if actions:
            append_change_record(
                result,
                ts,
                "update_result",
                "; ".join(actions) + (f" ({args.reason})" if args.reason and not args.set_status else ""),
            )

        atomic_write_json(res_path, result)
        print(json.dumps({"status": "ok", "result_path": str(res_path), "actions": actions}, ensure_ascii=False))
        return 0
    except Exception as exc:
        return die(f"{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    sys.exit(main())
