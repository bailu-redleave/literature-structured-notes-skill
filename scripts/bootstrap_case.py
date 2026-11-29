#!/usr/bin/env python3
"""Single-call Stage 1+2+Pre-extraction bootstrap for DeepSeek Harness budget efficiency (v1.4.1).

Key guarantees:
  - Immediately writes a minimal honest startup result.json if none exists (timeout-safe)
  - Never overwrites non-skeleton existing result.json work
  - Monotonic global deadline (--deadline-seconds) bounds every child process
  - Resilient to noisy third-party stdout banners (last_json_object) & BOM (utf-8-sig)
  - Returns non-zero exit code on child failure/timeout while guaranteeing valid result.json on disk
"""

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.dont_write_bytecode = True
SCRIPT_DIR = Path(__file__).resolve().parent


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


def run_child(script: str, args: List[str], timeout_sec: Optional[float] = None) -> subprocess.CompletedProcess:
    cmd = [sys.executable, "-B", str(SCRIPT_DIR / script)] + args
    return subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=max(1.0, timeout_sec) if timeout_sec is not None else None,
    )


def last_json_object(text: str) -> Dict[str, Any]:
    """Parse the last JSON object from stdout even if a dependency printed a warning banner above it."""
    stripped = text.strip()
    if not stripped:
        return {}
    try:
        parsed = json.loads(stripped)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    for line in reversed(stripped.splitlines()):
        ln = line.strip()
        if ln.startswith("{") and ln.endswith("}"):
            try:
                parsed = json.loads(ln)
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                continue
    return {}


def _read_case_id(input_dir: Path) -> str:
    case_id = input_dir.name or "unknown-case"
    case_path = input_dir / "case.json"
    if case_path.exists():
        try:
            cd = json.loads(case_path.read_text(encoding="utf-8-sig"))
            if isinstance(cd, dict):
                case_id = str(cd.get("case_id") or cd.get("id") or case_id)
        except Exception:
            pass
    return case_id


def write_startup_checkpoint_if_missing(output_dir: Path, input_dir: Path, deterministic: bool) -> None:
    """Guarantee a minimal valid result.json exists immediately before long PDF/OCR work starts."""
    res_path = output_dir / "result.json"
    if res_path.exists():
        return
    case_id = _read_case_id(input_dir)
    ts = "1970-01-01T00:00:00Z" if deterministic else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    skeleton = {
        "case_id": case_id,
        "status": "partial",
        "status_reason": "Bootstrap ingestion in progress; awaiting section skeleton and synthesis.",
        "material_hazards": [],
        "sources": [],
        "section_summaries": [],
        "paper_card": {},
        "knowledge_items": [],
        "task_answers": {},
        "uncertainty": {"not_reported": [], "unverifiable": [], "conflicts": [], "assumptions_made": []},
        "change_records": [{"timestamp_utc": ts, "stage": "bootstrap_startup", "summary": "Initialized startup checkpoint."}],
    }
    atomic_write_json(res_path, skeleton)


def write_emergency_result(output_dir: Path, input_dir: Path, error_msg: str, deterministic: bool) -> None:
    res_path = output_dir / "result.json"
    case_id = _read_case_id(input_dir)
    ts = "1970-01-01T00:00:00Z" if deterministic else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    # Preserve existing non-skeleton work if already present
    if res_path.exists():
        try:
            existing = json.loads(res_path.read_text(encoding="utf-8-sig"))
            if isinstance(existing, dict) and existing.get("status_reason") != "Bootstrap ingestion in progress; awaiting section skeleton and synthesis.":
                existing.setdefault("change_records", []).append({
                    "timestamp_utc": ts,
                    "stage": "bootstrap_error_preserved",
                    "summary": f"Bootstrap error ({error_msg[:200]}); existing work preserved.",
                })
                atomic_write_json(res_path, existing)
                return
        except Exception:
            pass

    fallback = {
        "case_id": case_id,
        "status": "unverifiable",
        "status_reason": f"Bootstrap failed before synthesis: {error_msg}",
        "material_hazards": [{"type": "bootstrap_error", "file": str(input_dir), "detail": error_msg}],
        "sources": [],
        "section_summaries": [],
        "paper_card": {},
        "knowledge_items": [],
        "uncertainty": {
            "not_reported": [],
            "unverifiable": [{"field_or_question": "bootstrap", "reason": error_msg, "anchor_or_page": "all", "human_takeover_hint": "Inspect input files and stderr."}],
            "conflicts": [],
            "assumptions_made": [],
        },
        "change_records": [{"timestamp_utc": ts, "stage": "bootstrap_emergency", "summary": error_msg}],
    }
    atomic_write_json(res_path, fallback)


def main() -> int:
    parser = argparse.ArgumentParser(description="One-call Stage 1+2+pre-extraction bootstrap.")
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--work-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--resources", default=None)
    parser.add_argument("--config", default=None)
    parser.add_argument("--render-problem-pages", action="store_true")
    parser.add_argument("--deterministic", action="store_true")
    parser.add_argument("--deadline-seconds", type=float, default=240.0, help="Global monotonic wall-clock deadline across bootstrap stages.")
    args = parser.parse_args()

    inp, work, out = Path(args.input_dir), Path(args.work_dir), Path(args.output_dir)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + max(5.0, float(args.deadline_seconds))

    # P0-6: Immediately write minimal honest checkpoint so timeout never leaves zero result.json
    write_startup_checkpoint_if_missing(out, inp, args.deterministic)

    # 1. Ingest
    ing_args = ["--input-dir", str(inp), "--work-dir", str(work)]
    if args.resources:
        ing_args += ["--resources", args.resources]
    if args.config:
        ing_args += ["--config", args.config]
    if args.render_problem_pages:
        ing_args.append("--render-problem-pages")
    if args.deterministic:
        ing_args.append("--deterministic")

    try:
        p1 = run_child("ingest_paper.py", ing_args, timeout_sec=max(5.0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        msg = f"ingest_paper.py exceeded deadline ({args.deadline_seconds}s)"
        write_emergency_result(out, inp, msg, args.deterministic)
        print(json.dumps({"status": "error", "stage": "ingest_timeout", "detail": msg}, ensure_ascii=False))
        return 1

    if p1.returncode != 0:
        err_msg = (p1.stderr.strip() or p1.stdout.strip() or f"exit {p1.returncode}")[:400]
        write_emergency_result(out, inp, err_msg, args.deterministic)
        print(json.dumps({"status": "error", "stage": "ingest", "detail": err_msg}, ensure_ascii=False))
        return 1

    # 2. Plan & early checkpoint (preserves non-skeleton existing result.json!)
    pl_args = ["--input-dir", str(inp), "--work-dir", str(work), "--output-dir", str(out)]
    if args.deterministic:
        pl_args.append("--deterministic")
    try:
        p2 = run_child("plan_contract.py", pl_args, timeout_sec=max(5.0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        msg = f"plan_contract.py exceeded deadline ({args.deadline_seconds}s)"
        write_emergency_result(out, inp, msg, args.deterministic)
        print(json.dumps({"status": "error", "stage": "plan_timeout", "detail": msg}, ensure_ascii=False))
        return 1

    if p2.returncode != 0:
        err_msg = (p2.stderr.strip() or p2.stdout.strip() or f"exit {p2.returncode}")[:400]
        write_emergency_result(out, inp, err_msg, args.deterministic)
        print(json.dumps({"status": "error", "stage": "plan_contract", "detail": err_msg}, ensure_ascii=False))
        return 1

    # 3. Pre-extract acronyms, caveat sentences & quantitative hits (best-effort within remaining budget)
    idx_path = work / "doc_index.json"
    terms_summary: Dict[str, Any] = {}
    rem = deadline - time.monotonic()
    if rem >= 3.0:
        try:
            p3 = run_child("query_index.py", ["--index", str(idx_path), "--extract-terms", "--limit", "50"], timeout_sec=min(45.0, rem))
            if p3.returncode == 0 and p3.stdout.strip():
                terms_data = last_json_object(p3.stdout)
                if terms_data:
                    atomic_write_json(work / "pre_extracted_terms.json", terms_data)
                    terms_summary = {
                        "acronym_count": terms_data.get("acronym_count", 0),
                        "caveat_hits": len(terms_data.get("caveat_and_precondition_hits", [])),
                        "quantitative_hits": len(terms_data.get("quantitative_paragraph_hits", [])),
                    }
        except subprocess.TimeoutExpired:
            terms_summary = {"skipped": "deadline_near"}

    plan_summary = last_json_object(p2.stdout)
    ingest_summary = last_json_object(p1.stdout)
    dashboard = {
        "status": "ok",
        "case_id": plan_summary.get("case_id"),
        "initial_result_status": plan_summary.get("status"),
        "checkpoint_written": plan_summary.get("checkpoint_written"),
        "existing_work_preserved": plan_summary.get("existing_work_preserved", False),
        "sources": ingest_summary.get("sources"),
        "total_pages": ingest_summary.get("total_pages"),
        "section_count": plan_summary.get("section_count"),
        "output_contract_fields": plan_summary.get("output_contract_fields", []),
        "required_artifacts": plan_summary.get("required_artifacts", []),
        "requires_visual_preview": plan_summary.get("requires_visual_preview", False),
        "label_suspected": plan_summary.get("label_suspected", False),
        "hazards": ingest_summary.get("hazards", []),
        "pre_extracted": terms_summary,
        "next_files_to_read": [
            str(work / "doc_outline.md"),
            str(work / "extraction_plan.json"),
            str(work / "pre_extracted_terms.json"),
        ],
    }
    print(json.dumps(dashboard, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
