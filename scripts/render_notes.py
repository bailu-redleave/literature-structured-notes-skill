#!/usr/bin/env python3
"""Render verified result.json into reusable human- and machine-consumable deliverables (v1.1).

Outputs under --output-dir:
  - structured_notes.md     (YAML-indexed Markdown note with Paper Card, section tree, knowledge table & audit footer)
  - paper_card.json         (Standalone cross-paper comparison card)
  - knowledge_items.json    (Standalone searchable/deduplicated knowledge items)
  - evidence_ledger.json    (Flat auditable claim -> anchor -> verification ledger)
  - comparison_row.csv      (Spreadsheet-ready comparison row(s) for side-by-side multi-paper synthesis)
"""

import argparse
import csv
import io
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


def format_anchor_inline(anc: Dict[str, Any], verified_map: Optional[Dict[str, bool]] = None, path_key: Optional[str] = None) -> str:
    page = anc.get("page", "?")
    prefix = "vp." if anc.get("page_type") == "virtual" else "p."
    parts = [f"{prefix}{page}"]
    if anc.get("section_id"):
        parts.append(str(anc["section_id"]))
    elif anc.get("section_title"):
        parts.append(str(anc["section_title"])[:32])
    if anc.get("object_ref"):
        parts.append(str(anc["object_ref"]))
    if anc.get("paragraph_id"):
        parts.append(str(anc["paragraph_id"]))
    badge = ""
    if verified_map is not None and path_key in verified_map:
        badge = " ✓" if verified_map[path_key] else " ⚠"
    elif anc.get("verified_status") in ("verified_exact", "verified_fuzzy"):
        badge = " ✓"
    return "[" + " | ".join(parts) + "]" + badge


def format_anchor_list(
    anchors: Any,
    verified_map: Optional[Dict[str, bool]] = None,
    base_path: Optional[str] = None,
) -> str:
    if not isinstance(anchors, list) or not anchors:
        return "*(no anchor)*"
    out = []
    for idx, a in enumerate(anchors):
        if isinstance(a, dict):
            pk = f"{base_path}.anchors[{idx}]" if base_path else None
            out.append(format_anchor_inline(a, verified_map=verified_map, path_key=pk))
    return " ".join(out) if out else "*(no anchor)*"


def yaml_escape(val: Any) -> str:
    s = str(val).replace('"', '\\"').replace("\n", " ")
    return f'"{s}"'


def build_evidence_ledger(result: Dict[str, Any], report: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    status_by_path: Dict[str, Dict[str, Any]] = {}
    if report and isinstance(report.get("anchor_results"), list):
        for ar in report["anchor_results"]:
            if isinstance(ar, dict) and ar.get("path"):
                status_by_path[ar["path"]] = ar

    ledger: List[Dict[str, Any]] = []

    def add_entry(path: str, claim_summary: str, anc: Dict[str, Any]) -> None:
        v = status_by_path.get(path, {})
        ledger.append({
            "path": path,
            "claim_summary": claim_summary[:240],
            "source_file": anc.get("source_file"),
            "page": anc.get("page"),
            "section_id": anc.get("section_id"),
            "section_title": anc.get("section_title"),
            "paragraph_id": anc.get("paragraph_id"),
            "object_ref": anc.get("object_ref"),
            "quote": anc.get("quote"),
            "inline_citation": format_anchor_inline(anc),
            "verification_status": v.get("status", anc.get("verified_status", "unchecked")),
            "verified": v.get("verified", None),
        })

    for idx, sec in enumerate(result.get("section_summaries") or []):
        if isinstance(sec, dict):
            summary = f"{sec.get('section_title', '')}: {sec.get('conclusions') or sec.get('purpose', '')}"
            for a_idx, anc in enumerate(sec.get("anchors") or []):
                if isinstance(anc, dict):
                    add_entry(f"section_summaries[{idx}].anchors[{a_idx}]", summary, anc)

    card = result.get("paper_card") or {}
    if isinstance(card, dict):
        for a_idx, anc in enumerate(card.get("anchors") or []):
            if isinstance(anc, dict):
                add_entry(f"paper_card.anchors[{a_idx}]", str(card.get("title", "Paper Card")), anc)
        for f_idx, kf in enumerate(card.get("key_findings") or []):
            if isinstance(kf, dict):
                summary = f"{kf.get('claim', '')} ({kf.get('metrics_or_values', '')})"
                for a_idx, anc in enumerate(kf.get("anchors") or []):
                    if isinstance(anc, dict):
                        add_entry(f"paper_card.key_findings[{f_idx}].anchors[{a_idx}]", summary, anc)

    for idx, ki in enumerate(result.get("knowledge_items") or []):
        if isinstance(ki, dict):
            summary = f"{ki.get('canonical_name', '')}: {ki.get('definition_or_statement', '')}"
            for a_idx, anc in enumerate(ki.get("anchors") or []):
                if isinstance(anc, dict):
                    add_entry(f"knowledge_items[{idx}].anchors[{a_idx}]", summary, anc)

    return ledger


def build_comparison_csv(result: Dict[str, Any]) -> str:
    cards: List[Dict[str, Any]] = []
    if isinstance(result.get("paper_cards"), list) and result["paper_cards"]:
        cards = [c for c in result["paper_cards"] if isinstance(c, dict)]
    elif isinstance(result.get("paper_card"), dict):
        cards = [result["paper_card"]]

    headers = [
        "case_id",
        "title",
        "authors",
        "venue_or_year",
        "domain_tags",
        "research_question",
        "data_and_materials",
        "methodology",
        "experimental_or_method_conditions",
        "validity_preconditions",
        "key_findings_summary",
        "conclusions",
        "limitations",
        "status",
    ]
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(headers)
    for card in cards:
        authors = card.get("authors", "not_reported")
        if isinstance(authors, list):
            authors = "; ".join(str(a) for a in authors)
        tags = "; ".join(str(t) for t in (card.get("domain_tags") or []))
        preconds = "; ".join(str(p) for p in (card.get("validity_preconditions") or []))
        lims = "; ".join(str(lm) for lm in (card.get("limitations") or []))
        findings = "; ".join(
            f"{kf.get('claim', '')} ({kf.get('metrics_or_values', '')})"
            for kf in (card.get("key_findings") or [])
            if isinstance(kf, dict)
        )
        writer.writerow([
            result.get("case_id", ""),
            card.get("title", "not_reported"),
            authors,
            card.get("venue_or_year", "not_reported"),
            tags,
            card.get("research_question", ""),
            card.get("data_and_materials", ""),
            card.get("methodology", ""),
            card.get("experimental_or_method_conditions", ""),
            preconds,
            findings,
            card.get("conclusions", ""),
            lims,
            result.get("status", ""),
        ])
    return buf.getvalue()


def render_markdown(result: Dict[str, Any], report: Optional[Dict[str, Any]]) -> str:
    card = result.get("paper_card") if isinstance(result.get("paper_card"), dict) else {}
    summary = (report or {}).get("summary", {}) if isinstance(report, dict) else {}
    tags = card.get("domain_tags") if isinstance(card.get("domain_tags"), list) else []

    verified_map: Dict[str, bool] = {}
    if report and isinstance(report.get("anchor_results"), list):
        for ar in report["anchor_results"]:
            if isinstance(ar, dict) and ar.get("path") and isinstance(ar.get("verified"), bool):
                verified_map[ar["path"]] = ar["verified"]

    lines: List[str] = [
        "---",
        f"case_id: {yaml_escape(result.get('case_id', ''))}",
        f"title: {yaml_escape(card.get('title', 'not_reported'))}",
        f"status: {yaml_escape(result.get('status', 'partial'))}",
        f"tags: [{', '.join(yaml_escape(t) for t in tags)}]",
        f"anchor_hit_rate: {summary.get('anchor_hit_rate', 'null')}",
        f"section_alignment_score: {summary.get('section_alignment_score', 'null')}",
        f"generated_at_utc: {yaml_escape(datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))}",
        "---",
        "",
        f"# {card.get('title') or result.get('case_id') or 'Structured Literature Notes'}",
        "",
        f"> **Status:** `{result.get('status', 'partial')}` — {result.get('status_reason', '')}",
        "",
        "## 1. Paper Card (Standardized Comparison Profile)",
        "",
        "| Field | Content |",
        "|-|-|",
    ]
    authors = card.get("authors", "not_reported")
    if isinstance(authors, list):
        authors = ", ".join(str(a) for a in authors) or "not_reported"
    card_rows = [
        ("Authors", authors),
        ("Venue / Year", card.get("venue_or_year", "not_reported")),
        ("Research Question", card.get("research_question", "not_reported")),
        ("Data & Materials", card.get("data_and_materials", "not_reported")),
        ("Methodology", card.get("methodology", "not_reported")),
        ("Method / Experimental Conditions", card.get("experimental_or_method_conditions", "not_reported")),
        ("Conclusions", card.get("conclusions", "not_reported")),
        ("Core Anchors", format_anchor_list(card.get("anchors"), verified_map, "paper_card")),
    ]
    for k, v in card_rows:
        clean_v = str(v).replace("\n", " ").replace("|", "\\|")
        lines.append(f"| **{k}** | {clean_v} |")
    lines.append("")

    lines.append("### Validity Preconditions (Conclusions Hold Under)")
    lines.append("")
    preconds = card.get("validity_preconditions") or []
    if preconds:
        for p in preconds:
            lines.append(f"- {p}")
    else:
        lines.append("- *not_reported*")
    lines.append("")

    lines.append("### Key Findings")
    lines.append("")
    kfindings = card.get("key_findings") or []
    if kfindings:
        for f_idx, kf in enumerate(kfindings):
            if isinstance(kf, dict):
                mv = f" — `{kf['metrics_or_values']}`" if kf.get("metrics_or_values") else ""
                anc_str = format_anchor_list(kf.get("anchors"), verified_map, f"paper_card.key_findings[{f_idx}]")
                lines.append(f"- {kf.get('claim', '')}{mv} {anc_str}")
    else:
        lines.append("- *not_reported*")
    lines.append("")

    lines.append("### Limitations & Threats to Validity")
    lines.append("")
    lims = card.get("limitations") or []
    if lims:
        for lm in lims:
            lines.append(f"- {lm}")
    else:
        lines.append("- *not_reported*")
    lines.append("")

    lines.append("## 2. Section-Aligned Notes (Paper Skeleton & Logical Flow)")
    lines.append("")
    for idx, sec in enumerate(result.get("section_summaries") or []):
        if not isinstance(sec, dict):
            continue
        pr = sec.get("page_range") or ["?", "?"]
        pr_str = f"p.{pr[0]}–{pr[1]}" if isinstance(pr, list) and len(pr) == 2 else str(pr)
        lines.append(f"### `{sec.get('section_id', '')}` {sec.get('section_title', '')} ({pr_str})")
        lines.append("")
        if sec.get("connects_from") or sec.get("leads_to"):
            lines.append(f"- **Logical Flow:** `{sec.get('connects_from') or 'Start'}` -> `{sec.get('leads_to') or 'End'}`")
        lines.append(f"- **Purpose:** {sec.get('purpose') or 'not_reported'}")
        lines.append(f"- **Methods / Arguments:** {sec.get('methods_or_arguments') or 'not_reported'}")
        lines.append(f"- **Key Results:** {sec.get('key_results') or 'not_reported'}")
        lines.append(f"- **Conclusions:** {sec.get('conclusions') or 'not_reported'}")
        lines.append(f"- **Limitations Noted:** {sec.get('limitations_noted') or 'not_reported'}")
        lines.append(f"- **Anchors:** {format_anchor_list(sec.get('anchors'), verified_map, f'section_summaries[{idx}]')}")
        lines.append("")

    lines.append("## 3. Atomic Knowledge Items (Searchable & Deduplicated)")
    lines.append("")
    ki_list = [x for x in (result.get("knowledge_items") or []) if isinstance(x, dict)]
    if ki_list:
        lines.append("| ID | Category | Canonical Name | Aliases | Definition / Statement | Validity Scope | Anchors | Review Mode |")
        lines.append("|-|-|-|-|-|-|-|-|")
        for idx, ki in enumerate(ki_list):
            aliases = ", ".join(str(a) for a in (ki.get("aliases") or [])) or "-"
            row = [
                ki.get("item_id", ""),
                ki.get("category", ""),
                ki.get("canonical_name", ""),
                aliases,
                ki.get("definition_or_statement", ""),
                ki.get("validity_scope", "not_reported"),
                format_anchor_list(ki.get("anchors"), verified_map, f"knowledge_items[{idx}]"),
                f"`{ki.get('review_mode', 'human_confirm_required')}`",
            ]
            lines.append("| " + " | ".join(str(c).replace("\n", " ").replace("|", "\\|") for c in row) + " |")
    else:
        lines.append("- *No atomic knowledge items recorded.*")
    lines.append("")

    lines.append("## 4. Uncertainty, Unreported Items & Material Conflicts")
    lines.append("")
    unc = result.get("uncertainty") if isinstance(result.get("uncertainty"), dict) else {}
    for bucket, label in (
        ("not_reported", "Not Reported in Source"),
        ("unverifiable", "Unverifiable / Degraded Source"),
        ("conflicts", "Material Conflicts"),
    ):
        lines.append(f"### {label}")
        items = unc.get(bucket) or []
        if not items:
            lines.append("- None.")
        else:
            for item in items:
                if isinstance(item, dict):
                    lines.append("- " + "; ".join(f"**{k}**: {v}" for k, v in item.items()))
                else:
                    lines.append(f"- {item}")
        lines.append("")

    lines.append("## 5. Programmatic Verification & Human-Review Checklist")
    lines.append("")
    if summary:
        lines.append(f"- **Overall Pass:** `{summary.get('overall_pass')}`")
        lines.append(f"- **Contract Completeness:** `{summary.get('contract_completeness_rate')}`")
        lines.append(
            f"- **Section Alignment Score:** `{summary.get('section_alignment_score')}` "
            f"(order monotonic: `{summary.get('section_order_monotonic')}`)"
        )
        lines.append(f"- **Anchor Hit Rate:** `{summary.get('anchor_verified')}/{summary.get('anchor_total')}` (`{summary.get('anchor_hit_rate')}`)")
        lines.append(f"- **Numeric Grounding Rate:** `{summary.get('numeric_grounded')}/{summary.get('numeric_total')}` (`{summary.get('numeric_grounding_rate')}`)")
        lines.append(f"- **Duplicate Clusters:** `{summary.get('duplicate_cluster_count')}` | **Detected Conflicts:** `{summary.get('conflict_count')}`")
    else:
        lines.append("- *No verification_report.json supplied.*")
    lines.append("")

    checklist = (report or {}).get("human_review_checklist") or []
    lines.append("### Human Takeover / Confirmation Checklist")
    if checklist:
        for item in checklist:
            lines.append(f"- [ ] {item}")
    else:
        lines.append("- [x] No mandatory human takeover items flagged.")
    lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_all(result_path: Path, report_path: Optional[Path], output_dir: Path) -> Dict[str, str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    result = json.loads(result_path.read_text(encoding="utf-8"))
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path and report_path.exists() else None

    md_text = render_markdown(result, report)
    md_path = output_dir / "structured_notes.md"
    md_path.write_text(md_text, encoding="utf-8")

    card_path = output_dir / "paper_card.json"
    card_path.write_text(json.dumps(result.get("paper_card", {}), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    ki_path = output_dir / "knowledge_items.json"
    ki_path.write_text(json.dumps(result.get("knowledge_items", []), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    ledger = build_evidence_ledger(result, report)
    ledger_path = output_dir / "evidence_ledger.json"
    ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    csv_text = build_comparison_csv(result)
    csv_path = output_dir / "comparison_row.csv"
    csv_path.write_text(csv_text, encoding="utf-8")

    return {
        "structured_notes_md": str(md_path),
        "paper_card_json": str(card_path),
        "knowledge_items_json": str(ki_path),
        "evidence_ledger_json": str(ledger_path),
        "comparison_row_csv": str(csv_path),
        "ledger_entries": str(len(ledger)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Render verified structured notes into Markdown, JSON, and CSV files.")
    parser.add_argument("--result", required=True, help="Path to verified result.json")
    parser.add_argument("--report", default=None, help="Optional path to verification_report.json")
    parser.add_argument("--output-dir", required=True, help="Directory for rendered outputs")
    args = parser.parse_args()

    out = render_all(Path(args.result), Path(args.report) if args.report else None, Path(args.output_dir))
    print(json.dumps({"status": "ok", **out}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
