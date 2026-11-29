#!/usr/bin/env python3
"""Layout-aware multi-format literature ingestion & canonical block indexer (v1.4).

Pure Python 3.9+ standard library core with optional runtime support for
PyMuPDF (pymupdf/fitz), pdfplumber, pdftotext, pypdf, pdftoppm, and tesseract.

Key v1.4 guarantees:
  - Silent PyMuPDF import (prefers `import pymupdf` inside redirect_stdout)
  - Vertical coverage-projection column detection (1/2/3/4 columns, unbalanced pages, zero duplicates)
  - Safe running header/footer stripping (trailing page-number only, heading + middle-line protection)
  - Title-shaped numbered heading filter + ALL-CAPS headings + suspect-section-count hazard
  - Booktabs three-line table extraction fallback (find_tables strategy="text") + PyMuPDF get_pixmap OCR
  - Pure-stdlib OOXML (.docx with SDT/footnotes/tables, .pptx with speaker notes/tables, .xlsx with formulas)
  - Per-file exception isolation + degraded main() fallback + atomic JSON write + utf-8-sig BOM safety
"""

import argparse
import contextlib
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = SCRIPT_DIR.parent / "config" / "parser_config.json"

SKIP_FILENAMES = {"case.json", "task.md", ".ds_store", "thumbs.db"}
TEXT_EXTS = {".md", ".markdown", ".txt", ".text", ".tex", ".rst"}
HTML_EXTS = {".html", ".htm"}
DATA_EXTS = {".json", ".csv", ".tsv"}
OFFICE_EXTS = {".docx", ".pptx", ".xlsx"}
PDF_EXTS = {".pdf"}

STANDARD_HEADINGS = {
    "abstract",
    "introduction",
    "background",
    "related work",
    "literature review",
    "materials and methods",
    "material and methods",
    "experimental procedures",
    "methodology",
    "methods",
    "method",
    "experimental setup",
    "experimental section",
    "experiments",
    "experiment",
    "results",
    "results and discussion",
    "results and limitations",
    "evaluation",
    "analysis",
    "discussion",
    "limitations",
    "threats to validity",
    "conclusion",
    "conclusions",
    "concluding remarks",
    "future work",
    "acknowledgments",
    "acknowledgements",
    "references",
    "bibliography",
    "appendix",
    "supplementary material",
    "摘要",
    "引言",
    "绪论",
    "相关工作",
    "研究背景",
    "材料与方法",
    "研究方法",
    "方法",
    "实验设置",
    "实验",
    "结果",
    "结果与讨论",
    "讨论",
    "局限性",
    "结论",
    "致谢",
    "参考文献",
    "附录",
}

OBJECT_PATTERNS = [
    ("figure", re.compile(r"\b(?:Fig\.?|Figure)\s*([A-Z]?\d+[a-z]?)\b", re.IGNORECASE)),
    ("table", re.compile(r"\b(?:Table|Tab\.?)\s*([A-Z]?\d+[a-z]?)\b", re.IGNORECASE)),
    ("equation", re.compile(r"\b(?:Eq\.?|Equation)\s*\(?([A-Z]?\d+[a-z]?)\)?", re.IGNORECASE)),
    ("algorithm", re.compile(r"\b(?:Algorithm|Alg\.?)\s*([A-Z]?\d+)\b", re.IGNORECASE)),
    ("figure", re.compile(r"(?:图)\s*([A-Z]?\d+(?:[-.]\d+)?[a-z]?)")),
    ("table", re.compile(r"(?:表)\s*([A-Z]?\d+(?:[-.]\d+)?[a-z]?)")),
    ("equation", re.compile(r"(?:公式|式)\s*[（(]?\s*([A-Z]?\d+(?:[-.]\d+)?)\s*[）)]?")),
]

DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")
ARXIV_RE = re.compile(r"\b(arXiv:\s*\d{4}\.\d{4,5}(?:v\d+)?)\b", re.IGNORECASE)

# Words/units that immediately follow a leading number in prose (NOT section headings)
PROSE_AFTER_NUM_RE = re.compile(
    r"^(?:mg|g|kg|ug|ml|mL|l|L|um|nm|mm|cm|m|km|s|ms|min|h|hr|hrs|hours|days|weeks|months|years|"
    r"rpm|hz|khz|mhz|ghz|k|c|°c|pa|kpa|mpa|gpa|ev|mol|mmol|wt|vol|%|percent|percentage|times|fold|"
    r"replicates|samples|patients|participants|subjects|trials|runs|epochs|layers|nodes|in|of|to|was|were|is|are)\b",
    re.IGNORECASE,
)
REF_CITATION_RE = re.compile(r"(?:et al\.|\b(?:19|20)\d{2}\s*[;:,]\s*\d+|\b[A-Z][a-z]+\s+[A-Z]{1,2}\s*,)")

_PAGE_NUM_RE = re.compile(r"(?i)^(?:page\s*|p\.?\s*|第\s*)?\d{1,4}(?:\s*(?:/|of)\s*\d{1,4}|\s*页)?$")
_HEADING_LIKE_RE = re.compile(
    r"^(?:#{1,4}\s+\S"
    r"|\d+(?:\.\d+){0,3}[.)]?\s+[A-Za-z\u4e00-\u9fff]"
    r"|Appendix\s+[A-Z]|[A-Z]\.\d+(?:\.\d+)*"
    r"|[Ss]\d+(?:\.\d+)*[.)]?\s"
    r"|(?:Table|Figure|Fig\.|Tab\.)\s*\d+"
    r"|[一二三四五六七八九十]+、"
    r"|第[一二三四五六七八九十\d]+[章节部分])"
)


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def load_config(config_path: Optional[Path]) -> Dict[str, Any]:
    defaults: Dict[str, Any] = {
        "scanned_page_min_meaningful_chars": 40,
        "ocr_default_max_pages": 15,
        "ocr_dpi": 200,
        "ocr_languages": ["eng+chi_sim", "eng"],
        "virtual_page_max_chars": 6000,
        "ultra_long_page_threshold": 30,
        "ultra_long_char_threshold": 150000,
        "garbled_bad_char_count_threshold": 4,
        "garbled_bad_char_ratio_threshold": 0.015,
        "running_header_footer_min_pages": 2,
        "running_header_footer_min_ratio": 0.4,
        "max_table_rows_markdown": 60,
        "extract_tables": True,
    }
    target = config_path or DEFAULT_CONFIG_PATH
    if target.exists():
        try:
            loaded = json.loads(target.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict) and isinstance(loaded.get("ingestion"), dict):
                defaults.update(loaded["ingestion"])
        except Exception:
            pass
    return defaults


def import_pymupdf_silent() -> Optional[Any]:
    """Import PyMuPDF without ever polluting stdout (fixes PyMuPDF >=1.24 `import fitz` banner)."""
    with contextlib.redirect_stdout(sys.stderr):
        try:
            import pymupdf  # type: ignore

            return pymupdf
        except ImportError:
            try:
                import fitz  # type: ignore

                return fitz
            except ImportError:
                return None


class SimpleHTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._chunks: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript"):
            self._skip_depth += 1
        elif t in ("h1", "h2", "h3", "h4", "p", "div", "section", "article", "li", "tr", "br"):
            self._chunks.append("\n")
            if t in ("h1", "h2", "h3", "h4"):
                self._chunks.append("#" * int(t[1]) + " ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript") and self._skip_depth > 0:
            self._skip_depth -= 1
        elif t in ("h1", "h2", "h3", "h4", "p", "div", "section", "article", "li", "tr"):
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._chunks.append(data)

    def get_text(self) -> str:
        raw = "".join(self._chunks)
        return re.sub(r"\n{3,}", "\n\n", raw).strip()


def sha256_prefix(path: Path, length: int = 16) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()[:length]


def count_meaningful_chars(text: str) -> int:
    return sum(1 for ch in text if ch.isalnum() or ("\u4e00" <= ch <= "\u9fff"))


def dehyphenate(text: str) -> str:
    # Linear-time regex (no catastrophic backtracking on repeated spaces)
    return re.sub(r"([A-Za-z])[-\u00ad][ \t]*\n[ \t]*([A-Za-z])", r"\1\2", text)


def detect_garbled_ratio(text: str) -> Tuple[float, int]:
    if not text:
        return 0.0, 0
    cid_hits = len(re.findall(r"\(cid:\d+\)", text))
    repl_hits = text.count("\ufffd")
    pua_hits = sum(1 for ch in text if 0xE000 <= ord(ch) <= 0xF8FF)
    ctrl_hits = sum(1 for ch in text if ord(ch) < 32 and ch not in ("\n", "\r", "\t", "\f"))
    bad = cid_hits * 4 + repl_hits + pua_hits + ctrl_hits
    return bad / max(len(text), 1), bad


def detect_language_profile(text: str) -> str:
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    latin = sum(1 for ch in text if ("A" <= ch <= "Z") or ("a" <= ch <= "z"))
    total = cjk + latin
    if total == 0:
        return "unknown"
    cjk_ratio = cjk / total
    if cjk_ratio >= 0.7:
        return "zh"
    if cjk_ratio <= 0.1:
        return "en"
    return "bilingual"


def slugify_section(title: str, fallback_idx: int) -> str:
    m_num = re.match(r"^(?:Section|Sec\.?|Appendix)?\s*([A-Z]?\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)\b", title.strip(), re.IGNORECASE)
    if m_num:
        return "sec_" + m_num.group(1).lower().replace(".", "_")
    clean = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff]+", "_", title.strip().lower()).strip("_")
    if not clean:
        return f"sec_{fallback_idx}"
    return f"sec_{clean[:28]}"


def detect_heading(line: str) -> Optional[Tuple[int, str]]:
    s = line.strip()
    if not s or len(s) > 160:
        return None
    if s.endswith((".", "。", ";", "；", ",")) and not re.match(r"^\d+\.$", s):
        if not s.startswith("#") and not s.startswith("\\"):
            return None

    # Markdown headings
    m_md = re.match(r"^(#{1,4})\s+(.+?)\s*#*$", s)
    if m_md:
        return len(m_md.group(1)), m_md.group(2).strip()

    # LaTeX headings
    m_tex = re.match(r"^\\(sub)*section\*?\{(.+?)\}\s*$", s)
    if m_tex:
        subs = s.count("sub")
        return min(subs + 1, 4), m_tex.group(2).strip()

    # Numbered academic headings: reject unit/prose lines and reference citations!
    m_num = re.match(r"^(\d+(?:\.\d+){0,3})([.)])?\s+([A-Za-z\u4e00-\u9fff].{1,120})$", s)
    if m_num:
        num_str, sep, rest = m_num.group(1), m_num.group(2), m_num.group(3).strip()
        if re.match(r"^[\d.%+-]+\s+", rest):
            return None
        # Reject obvious year/large-count prose like "2020 was..." or "100 mg/L..."
        top_num = int(num_str.split(".")[0])
        if top_num >= 1900 and "." not in num_str:
            return None
        if PROSE_AFTER_NUM_RE.match(rest) or REF_CITATION_RE.search(rest):
            return None
        words = rest.split()
        if len(words) > 12:
            return None
        title_shaped = (
            (sep is not None and (rest[:1].isupper() or bool(re.match(r"^[\u4e00-\u9fff]", rest))))
            or rest.isupper()
            or (rest[:1].isupper() and len(words) <= 8)
            or bool(re.match(r"^[\u4e00-\u9fff]", rest))
        )
        if not title_shaped:
            return None
        # Reject single-number lines without separator when top_num > 30 (e.g. "45 rpm..." / "100 participants...")
        if sep is None and "." not in num_str and top_num > 30:
            return None
        level = min(num_str.count(".") + 1, 4)
        return level, f"{num_str} {rest}"

    # Appendix / Supplementary letter headings: "Appendix A: Proofs", "A.1 Setup", "S1. Details"
    m_app = re.match(r"^(Appendix\s+[A-Z](?:\.\d+)*|Supplementary\s+(?:Note|Section|Method|Material)s?\s*[A-Z]?\d*)[.:：]?\s*(.{0,100})$", s, re.IGNORECASE)
    if m_app:
        prefix = m_app.group(1).strip()
        rest = m_app.group(2).strip()
        level = 2 if "." in prefix else 1
        return level, (f"{prefix}: {rest}" if rest else prefix)

    m_let = re.match(r"^([A-Z]\.\d+(?:\.\d+){0,2}|S\d+(?:\.\d+){0,2})[.)]?\s+([A-Za-z\u4e00-\u9fff].{1,120})$", s)
    if m_let:
        code, rest = m_let.group(1), m_let.group(2).strip()
        if not re.match(r"^[\d.%+-]+\s+", rest) and len(rest.split()) <= 12:
            level = min(code.count(".") + 1, 4)
            return level, f"{code} {rest}"

    # Roman numeral headings
    m_rom = re.match(r"^([IVXLCDM]+)\.\s+([A-Z][A-Za-z0-9\s\-:&/]{2,100})$", s)
    if m_rom and len(m_rom.group(1)) <= 5:
        return 1, s

    # Chinese chapter/section headings
    m_zh1 = re.match(r"^([一二三四五六七八九十]+、|第[一二三四五六七八九十\d]+[章节部分])\s*(.{1,80})$", s)
    if m_zh1:
        return 1, s
    m_zh2 = re.match(r"^[（(][一二三四五六七八九十\d]+[）)]\s*(.{1,80})$", s)
    if m_zh2:
        return 2, s

    # Standard unnumbered academic headings
    norm = re.sub(r"[:：\s]+$", "", s).lower()
    if norm in STANDARD_HEADINGS:
        return 1, s.rstrip(":：")

    # ALL-CAPS unnumbered headings (e.g. "EXPERIMENTAL PROCEDURES", "STAR METHODS")
    ws = s.split()
    if (
        2 <= len(ws) <= 9
        and len(s) <= 80
        and s.upper() == s
        and re.search(r"[A-Z]", s)
        and not re.search(r"[.,;:!?=]$", s)
        and not re.match(r"^[\d\s.%+\-]+$", s)
    ):
        return 1, s

    return None


def _column_bounds(blocks: List[Tuple[float, float, float, float, str]], page_width: float) -> List[Tuple[float, float]]:
    """Find column x-bands via vertical height coverage projection (handles 2/3/4 cols & unbalanced pages)."""
    if len(blocks) < 2 or page_width <= 0:
        return []
    W = int(page_width) + 1
    bins = [0.0] * W
    for b in blocks:
        h = max(1.0, b[3] - b[1])
        x0 = max(0, int(b[0]))
        x1 = min(W - 1, int(b[2]))
        for x in range(x0, x1 + 1):
            bins[x] += h

    lo = max(0, int(min(b[0] for b in blocks)))
    hi = min(W - 1, int(max(b[2] for b in blocks)))
    if hi <= lo:
        return []
    peak = max(bins[lo:hi + 1])
    thr = max(2.0, peak * 0.22)

    gaps: List[Tuple[int, int]] = []
    start: Optional[int] = None
    for x in range(lo, hi + 1):
        if bins[x] < thr:
            if start is None:
                start = x
        else:
            if start is not None and (x - start) >= 4:
                gaps.append((start, x))
            start = None

    if not gaps:
        return []

    # Sort gaps by width descending (keep up to 3 strongest gutters -> up to 4 columns), then left-to-right
    gaps_sorted = sorted(sorted(gaps, key=lambda g: -(g[1] - g[0]))[:3], key=lambda g: g[0])
    cuts = [(a + z) / 2.0 for a, z in gaps_sorted]
    bounds = [float("-inf")] + cuts + [float("inf")]
    bands = [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1)]

    # Verify at least 2 bands actually contain >= 1 block
    populated = set()
    for b in blocks:
        cx = (b[0] + b[2]) / 2.0
        for idx, (b0, b1) in enumerate(bands):
            if b0 <= cx <= b1:
                populated.add(idx)
                break
    return bands if len(populated) >= 2 else []


def reorder_bbox_blocks(
    blocks: List[Tuple[float, float, float, float, str]],
    page_width: float,
    cfg: Dict[str, Any],
) -> Tuple[str, bool, int]:
    """Coverage-projection multi-column reading order. Returns (text, is_multi_col, num_cols)."""
    tb = [b for b in blocks if b[4].strip()]
    if not tb or page_width <= 0:
        return "", False, 1

    # Disjoint partition: only genuine wide blocks (>= 55% of page width) act as horizontal zone dividers
    wide_cut = page_width * 0.55
    wide = [b for b in tb if (b[2] - b[0]) >= wide_cut]
    narrow = [b for b in tb if (b[2] - b[0]) < wide_cut]

    bands = _column_bounds(narrow, page_width)
    if len(bands) < 2:
        ordered = sorted(tb, key=lambda b: (round(b[1] / 6.0), b[0]))
        return "\n\n".join(b[4].strip() for b in ordered), False, 1

    def col_of(b: Tuple[float, float, float, float, str]) -> int:
        cx = (b[0] + b[2]) / 2.0
        return min(
            range(len(bands)),
            key=lambda i: 0.0 if bands[i][0] <= cx <= bands[i][1] else min(abs(cx - bands[i][0]), abs(cx - bands[i][1])),
        )

    def sort_zone(zone: List[Tuple[float, float, float, float, str]]) -> List[Tuple[float, float, float, float, str]]:
        return [b for _, b in sorted(((col_of(b), b) for b in zone), key=lambda ib: (ib[0], ib[1][1], ib[1][0]))]

    out: List[Tuple[float, float, float, float, str]] = []
    used: set = set()
    prev_y = -1e9
    for wb in sorted(wide, key=lambda b: (b[1], b[0])):
        wb_mid = (wb[1] + wb[3]) / 2.0
        zone_indices = [
            i for i, b in enumerate(narrow)
            if i not in used and prev_y <= ((b[1] + b[3]) / 2.0) < wb_mid
        ]
        used.update(zone_indices)
        out.extend(sort_zone([narrow[i] for i in zone_indices]))
        out.append(wb)
        prev_y = wb_mid

    rem = [narrow[i] for i in range(len(narrow)) if i not in used]
    out.extend(sort_zone(rem))
    return "\n\n".join(b[4].strip() for b in out), True, len(bands)


def format_table_markdown(rows: List[List[Any]], max_rows: int = 60) -> str:
    clean_rows: List[List[str]] = []
    max_cols = 0
    for r in rows:
        # Handle merged-cell placeholders (None) by carrying forward left cell cleanly if non-empty
        cr: List[str] = []
        for c in r:
            if c is None:
                cr.append("")
            else:
                cr.append(re.sub(r"\s+", " ", str(c)).strip().replace("|", "\\|"))
        if any(cr):
            clean_rows.append(cr)
            max_cols = max(max_cols, len(cr))
    if not clean_rows or max_cols == 0:
        return ""
    padded = [r + [""] * (max_cols - len(r)) for r in clean_rows]
    lines = [
        "| " + " | ".join(padded[0]) + " |",
        "|-" * max_cols + "|",
    ]
    for r in padded[1:max_rows]:
        lines.append("| " + " | ".join(r) + " |")
    if len(padded) > max_rows:
        lines.append(f"*(truncated {len(padded) - max_rows} additional rows out of {len(padded)} total)*")
    return "\n".join(lines)


def strip_running_headers_footers(
    raw_pages: List[Dict[str, Any]],
    cfg: Dict[str, Any],
    source_name: str = "",
) -> Tuple[List[Dict[str, Any]], List[str], List[Dict[str, Any]]]:
    """Strip genuine repeated running headers/footers while protecting headings, prose, and middle lines."""
    min_pages = int(cfg.get("running_header_footer_min_pages", 2))
    min_ratio = float(cfg.get("running_header_footer_min_ratio", 0.4))
    extra_hazards: List[Dict[str, Any]] = []
    if len(raw_pages) < min_pages:
        return raw_pages, [], extra_hazards

    def norm_edge_line(s: str) -> str:
        st = s.strip()
        if _PAGE_NUM_RE.match(st):
            return "<page-number>"
        # Only fold trailing page-number suffixes, NEVER numbers inside prose or section titles!
        s2 = re.sub(r"[\s\-–—·|:]*(?:page|p\.|第)?\s*\d{1,4}\s*(?:页)?\s*$", "", st, flags=re.IGNORECASE).strip()
        if not s2 or _PAGE_NUM_RE.match(s2):
            return "<page-number>"
        return re.sub(r"\s+", " ", s2).lower()

    def edge_indices(ne: List[int]) -> List[int]:
        n = len(ne)
        if n <= 1:
            return []
        if n == 2:
            return [ne[0], ne[-1]]
        k = max(1, min(3, n // 3))
        return sorted(set(ne[:k] + ne[-k:]))

    # Build set of lines appearing in the middle of ANY page (never drop a body line as header/footer)
    middle_keys = set()
    for p in raw_pages:
        lines = p["text"].splitlines()
        ne = [i for i, ln in enumerate(lines) if ln.strip()]
        e_set = set(edge_indices(ne))
        for i in ne:
            if i not in e_set:
                middle_keys.add(norm_edge_line(lines[i]))

    edge_counter: Counter = Counter()
    edge_examples: Dict[str, str] = {}
    for p in raw_pages:
        lines = p["text"].splitlines()
        ne = [i for i, ln in enumerate(lines) if ln.strip()]
        candidates = set()
        for idx in edge_indices(ne):
            ln = lines[idx].strip()
            if len(ln) > 110 or _HEADING_LIKE_RE.match(ln):
                continue
            k = norm_edge_line(ln)
            if not k:
                continue
            if k != "<page-number>" and len(k) < 4:
                continue
            candidates.add(k)
            edge_examples.setdefault(k, ln)
        for k in candidates:
            edge_counter[k] += 1

    threshold = max(min_pages, int(len(raw_pages) * min_ratio + 0.999))
    if len(raw_pages) == 2:
        threshold = 2
    repeated_keys = {
        k for k, cnt in edge_counter.items()
        if cnt >= threshold and (k == "<page-number>" or k not in middle_keys)
    }
    if not repeated_keys:
        return raw_pages, [], extra_hazards

    cleaned_pages: List[Dict[str, Any]] = []
    warned_long = set()
    for p in raw_pages:
        lines = p["text"].splitlines()
        ne = [i for i, ln in enumerate(lines) if ln.strip()]
        drop_indices = set()
        for idx in edge_indices(ne):
            ln = lines[idx].strip()
            if len(ln) > 110 or _HEADING_LIKE_RE.match(ln):
                continue
            k = norm_edge_line(ln)
            if k in repeated_keys:
                if k != "<page-number>" and len(ln) > 65:
                    if k not in warned_long:
                        warned_long.add(k)
                        extra_hazards.append({
                            "type": "aggressive_header_strip_skipped",
                            "file": source_name,
                            "detail": f"Skipped stripping repeated long edge line (>65 chars): '{ln[:90]}'",
                        })
                    continue
                drop_indices.add(idx)
        new_text = "\n".join(ln for i, ln in enumerate(lines) if i not in drop_indices)
        cleaned_pages.append({**p, "text": new_text})

    removed_samples = [edge_examples[k] for k in sorted(repeated_keys) if k not in warned_long]
    return cleaned_pages, removed_samples, extra_hazards


def parse_pdftotext_bbox_xml(xml_text: str, cfg: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[int]]:
    """Parse `pdftotext -bbox-layout` XHTML into coverage-reordered pages using pure stdlib XML."""
    pages: List[Dict[str, Any]] = []
    multi_col_pages: List[int] = []
    root = ET.fromstring(xml_text)

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1] if "}" in tag else tag

    p_idx = 0
    for elem in root.iter():
        if local(elem.tag) != "page":
            continue
        p_idx += 1
        w = float(elem.attrib.get("width", "0") or 0)
        blocks: List[Tuple[float, float, float, float, str]] = []
        for child in elem.iter():
            if local(child.tag) == "block":
                x0 = float(child.attrib.get("xMin", "0") or 0)
                y0 = float(child.attrib.get("yMin", "0") or 0)
                x1 = float(child.attrib.get("xMax", "0") or 0)
                y1 = float(child.attrib.get("yMax", "0") or 0)
                lines_txt: List[str] = []
                for ln_el in child.iter():
                    if local(ln_el.tag) == "line":
                        words = [(w_el.text or "").strip() for w_el in ln_el.iter() if local(w_el.tag) == "word" and (w_el.text or "").strip()]
                        if words:
                            lines_txt.append(" ".join(words))
                blk_txt = "\n".join(lines_txt).strip()
                if blk_txt:
                    blocks.append((x0, y0, x1, y1, blk_txt))
        txt, is_mc, _ = reorder_bbox_blocks(blocks, w, cfg)
        if is_mc:
            multi_col_pages.append(p_idx)
        pages.append({
            "page": p_idx,
            "page_type": "physical",
            "text": txt,
            "extraction_method": "pdftotext_bbox_layout",
            "rendered_png": None,
        })
    return pages, multi_col_pages


def extract_office_ooxml(path: Path, cfg: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], str]:
    """Pure-stdlib OOXML extractor for .docx (with SDT/footnotes/tables), .pptx (with speaker notes/tables), .xlsx (with formulas)."""
    ext = path.suffix.lower()
    hazards: List[Dict[str, Any]] = []
    tables_out: List[Dict[str, Any]] = []
    pages: List[Dict[str, Any]] = []
    max_tbl_rows = int(cfg.get("max_table_rows_markdown", 60))

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1] if "}" in tag else tag

    try:
        zf = zipfile.ZipFile(str(path), "r")
    except Exception as exc:
        hazards.append({"type": "corrupt_file", "file": path.name, "detail": f"Cannot open OOXML zip: {exc}"})
        return [], hazards, tables_out, "corrupt_ooxml"

    with zf:
        if ext == ".docx":
            if "word/document.xml" not in zf.namelist():
                hazards.append({"type": "corrupt_file", "file": path.name, "detail": "Missing word/document.xml in .docx."})
                return [], hazards, tables_out, "corrupt_docx"
            root = ET.fromstring(zf.read("word/document.xml"))
            body = next((el for el in root.iter() if local(el.tag) == "body"), root)
            chunks: List[str] = []
            t_count = 0

            def extract_para_text_no_txbx(p_el: ET.Element) -> str:
                out_t: List[str] = []

                def walk(el: ET.Element) -> None:
                    tg = local(el.tag)
                    if tg == "txbxContent":
                        return
                    if tg == "t" and el.text:
                        out_t.append(el.text)
                    for ch in el:
                        walk(ch)

                walk(p_el)
                return "".join(out_t).strip()

            def iter_block_children(container: ET.Element) -> List[ET.Element]:
                res: List[ET.Element] = []
                for ch in list(container):
                    tg = local(ch.tag)
                    if tg in ("p", "tbl"):
                        res.append(ch)
                    elif tg == "sdt":
                        for sub in ch:
                            if local(sub.tag) == "sdtContent":
                                res.extend(iter_block_children(sub))
                return res

            for child in iter_block_children(body):
                tag = local(child.tag)
                if tag == "p":
                    style_val = ""
                    for ppr in child.iter():
                        if local(ppr.tag) == "pStyle":
                            for k, v in ppr.attrib.items():
                                if k.endswith("val"):
                                    style_val = v
                    line = extract_para_text_no_txbx(child)
                    if not line:
                        continue
                    m_h = re.match(r"^Heading(\d)$", style_val, re.IGNORECASE)
                    if m_h:
                        chunks.append("#" * min(int(m_h.group(1)), 4) + " " + line)
                    else:
                        chunks.append(line)
                elif tag == "tbl":
                    t_count += 1
                    rows: List[List[str]] = []
                    for tr in child:
                        if local(tr.tag) != "tr":
                            continue
                        row_cells: List[str] = []
                        for tc in tr:
                            if local(tc.tag) != "tc":
                                continue
                            gspan = 1
                            for el in tc.iter():
                                if local(el.tag) == "gridSpan":
                                    for k, v in el.attrib.items():
                                        if k.endswith("val") and v.isdigit():
                                            gspan = max(1, int(v))
                            ctext = " ".join(
                                extract_para_text_no_txbx(p) for p in tc if local(p.tag) == "p"
                            ).strip()
                            row_cells.append(ctext)
                            for _ in range(gspan - 1):
                                row_cells.append("")
                        if any(c.strip() for c in row_cells):
                            rows.append(row_cells)
                    md_tbl = format_table_markdown(rows, max_rows=max_tbl_rows)
                    if md_tbl:
                        tables_out.append({
                            "table_index": f"docx_t{t_count}",
                            "source_file": path.name,
                            "page": 1,
                            "rows": len(rows),
                            "rows_total": len(rows),
                            "cols": max((len(r) for r in rows), default=0),
                            "markdown": md_tbl,
                        })
                        chunks.append(md_tbl)

            # Also read word/footnotes.xml if present
            if "word/footnotes.xml" in zf.namelist():
                try:
                    froot = ET.fromstring(zf.read("word/footnotes.xml"))
                    fn_lines: List[str] = []
                    for fn in froot:
                        if local(fn.tag) == "footnote":
                            fid = ""
                            for k, v in fn.attrib.items():
                                if k.endswith("id"):
                                    fid = v
                            ftxt = " ".join(extract_para_text_no_txbx(p) for p in fn if local(p.tag) == "p").strip()
                            if ftxt and fid not in ("-1", "0"):
                                fn_lines.append(f"[Footnote {fid}] {ftxt}")
                    if fn_lines:
                        chunks.append("## Footnotes\n\n" + "\n\n".join(fn_lines))
                except Exception:
                    pass

            full_text = "\n\n".join(chunks)
            if not full_text.strip():
                hazards.append({"type": "empty_input", "file": path.name, "detail": "DOCX contains no extractable text."})
                return [], hazards, tables_out, "empty_docx"
            pages = paginate_text(full_text, max_chars_per_vpage=int(cfg.get("virtual_page_max_chars", 6000)))
            for p in pages:
                p["extraction_method"] = "ooxml_docx"
            return pages, hazards, tables_out, "ooxml_docx"

        if ext == ".pptx":
            slides = sorted(
                [n for n in zf.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)],
                key=lambda s: int(re.search(r"slide(\d+)\.xml$", s).group(1)),  # type: ignore
            )
            if not slides:
                hazards.append({"type": "empty_input", "file": path.name, "detail": "PPTX contains no slides."})
                return [], hazards, tables_out, "empty_pptx"
            for idx, sname in enumerate(slides, start=1):
                root = ET.fromstring(zf.read(sname))
                para_lines: List[str] = []
                # Extract slide tables cleanly
                t_sub = 0
                for tbl_el in root.iter():
                    if local(tbl_el.tag) == "tbl":
                        t_sub += 1
                        rows = []
                        for tr in tbl_el:
                            if local(tr.tag) == "tr":
                                rc = ["".join(t.text or "" for t in tc.iter() if local(t.tag) == "t").strip() for tc in tr if local(tc.tag) == "tc"]
                                if any(rc):
                                    rows.append(rc)
                        md_tbl = format_table_markdown(rows, max_rows=max_tbl_rows)
                        if md_tbl:
                            tables_out.append({
                                "table_index": f"pptx_s{idx}_t{t_sub}",
                                "source_file": path.name,
                                "page": idx,
                                "rows": len(rows),
                                "rows_total": len(rows),
                                "cols": max((len(r) for r in rows), default=0),
                                "markdown": md_tbl,
                            })
                # Extract non-table text paragraphs
                def collect_non_tbl_paras(el: ET.Element) -> None:
                    tg = local(el.tag)
                    if tg == "tbl":
                        return
                    if tg == "p":
                        txt = "".join(t.text or "" for t in el.iter() if local(t.tag) == "t").strip()
                        if txt:
                            para_lines.append(txt)
                        return
                    for ch in el:
                        collect_non_tbl_paras(ch)

                collect_non_tbl_paras(root)

                # Extract speaker notes if present
                note_path = f"ppt/notesSlides/notesSlide{idx}.xml"
                if note_path in zf.namelist():
                    try:
                        nroot = ET.fromstring(zf.read(note_path))
                        for p_el in nroot.iter():
                            if local(p_el.tag) == "p":
                                ntxt = "".join(t.text or "" for t in p_el.iter() if local(t.tag) == "t").strip()
                                if ntxt and not ntxt.isdigit():
                                    para_lines.append(f"[note] {ntxt}")
                    except Exception:
                        pass

                header = f"## Slide {idx}: {para_lines[0][:90]}" if para_lines else f"## Slide {idx}"
                body_lines = para_lines[1:] if len(para_lines) > 1 else para_lines
                slide_text = header + "\n\n" + "\n\n".join(body_lines)
                pages.append({
                    "page": idx,
                    "page_type": "physical",
                    "text": slide_text.strip(),
                    "extraction_method": "ooxml_pptx",
                    "rendered_png": None,
                })
            return pages, hazards, tables_out, "ooxml_pptx"

        if ext == ".xlsx":
            shared: List[str] = []
            if "xl/sharedStrings.xml" in zf.namelist():
                sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in sroot:
                    if local(si.tag) == "si":
                        shared.append("".join(t.text or "" for t in si.iter() if local(t.tag) == "t"))
            sheets = sorted(
                [n for n in zf.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)],
                key=lambda s: int(re.search(r"sheet(\d+)\.xml$", s).group(1)),  # type: ignore
            )
            if not sheets:
                hazards.append({"type": "empty_input", "file": path.name, "detail": "XLSX contains no worksheets."})
                return [], hazards, tables_out, "empty_xlsx"
            for idx, sh in enumerate(sheets, start=1):
                sroot = ET.fromstring(zf.read(sh))
                rows = []
                for row_el in sroot.iter():
                    if local(row_el.tag) != "row":
                        continue
                    rvals: List[str] = []
                    for c_el in row_el:
                        if local(c_el.tag) != "c":
                            continue
                        ctype = c_el.attrib.get("t", "")
                        v_el = next((x for x in c_el if local(x.tag) == "v"), None)
                        f_el = next((x for x in c_el if local(x.tag) == "f"), None)
                        if ctype == "s" and v_el is not None and v_el.text and v_el.text.isdigit():
                            si_idx = int(v_el.text)
                            rvals.append(shared[si_idx] if si_idx < len(shared) else "")
                        elif ctype == "inlineStr":
                            rvals.append("".join(t.text or "" for t in c_el.iter() if local(t.tag) == "t"))
                        elif v_el is not None and v_el.text is not None:
                            rvals.append(v_el.text)
                        elif f_el is not None and f_el.text:
                            rvals.append(f"[formula] ={f_el.text}")
                        else:
                            rvals.append("")
                    if any(v.strip() for v in rvals):
                        rows.append(rvals)
                # If row 0 is a single merged banner cell and row 1 has multiple columns, keep banner as note above table
                banner = ""
                if len(rows) >= 2 and sum(1 for c in rows[0] if c.strip()) == 1 and sum(1 for c in rows[1] if c.strip()) >= 2:
                    banner = next(c.strip() for c in rows[0] if c.strip())
                    rows = rows[1:]
                md_tbl = format_table_markdown(rows, max_rows=max_tbl_rows)
                tables_out.append({
                    "table_index": f"xlsx_s{idx}",
                    "source_file": path.name,
                    "page": idx,
                    "rows": min(len(rows), max_tbl_rows),
                    "rows_total": len(rows),
                    "cols": max((len(r) for r in rows), default=0),
                    "markdown": md_tbl,
                })
                page_txt = f"## Sheet {idx}" + (f": {banner}" if banner else "") + f"\n\n{md_tbl}"
                pages.append({
                    "page": idx,
                    "page_type": "physical",
                    "text": page_txt.strip(),
                    "extraction_method": "ooxml_xlsx",
                    "rendered_png": None,
                })
            return pages, hazards, tables_out, "ooxml_xlsx"

    return [], hazards, tables_out, "unsupported_ooxml"


def run_ocr_for_page(
    pdf_path: Path,
    page_num: int,
    pages_dir: Path,
    cfg: Dict[str, Any],
    pymupdf_mod: Optional[Any] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Render single PDF page via pdftoppm OR PyMuPDF get_pixmap, then OCR via tesseract if available."""
    pdftoppm = shutil.which("pdftoppm")
    tesseract = shutil.which("tesseract")
    dpi = int(cfg.get("ocr_dpi", 200))
    png_path: Optional[str] = None
    pages_dir.mkdir(parents=True, exist_ok=True)

    if pdftoppm:
        prefix = pages_dir / f"{pdf_path.stem}_p{page_num}"
        try:
            subprocess.run(
                [pdftoppm, "-png", "-r", str(dpi), "-f", str(page_num), "-l", str(page_num), str(pdf_path), str(prefix)],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=45,
            )
            png_candidates = sorted(pages_dir.glob(f"{pdf_path.stem}_p{page_num}*.png"))
            png_path = str(png_candidates[0]) if png_candidates else None
        except Exception:
            png_path = None

    # Fallback: render PNG directly with PyMuPDF get_pixmap when pdftoppm is absent
    if not png_path and pymupdf_mod is not None:
        try:
            doc = pymupdf_mod.open(str(pdf_path))
            if 1 <= page_num <= len(doc):
                pix = doc[page_num - 1].get_pixmap(dpi=dpi)
                out_png = pages_dir / f"{pdf_path.stem}_p{page_num}.png"
                pix.save(str(out_png))
                png_path = str(out_png)
            doc.close()
        except Exception:
            png_path = None

    if not png_path or not tesseract:
        return None, png_path

    langs = cfg.get("ocr_languages", ["eng+chi_sim", "eng"])
    for lang in langs:
        try:
            proc = subprocess.run(
                [tesseract, png_path, "stdout", "-l", str(lang)],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=60,
            )
            txt = proc.stdout.decode("utf-8", errors="replace").strip()
            if txt:
                return txt, png_path
        except Exception:
            continue
    return None, png_path


def _clean_raw_cells(rows: List[List[Any]], cap_rows: int = 500) -> List[List[str]]:
    out: List[List[str]] = []
    for r in rows[:cap_rows]:
        cr = [re.sub(r"\s+", " ", str(c)).strip() if c is not None else "" for c in r]
        if any(cr):
            out.append(cr)
    return out


def _extract_pdf_alt_pages(path: Path, exclude_backend: str, cfg: Dict[str, Any]) -> Tuple[str, Dict[int, str]]:
    """Try an alternate PDF text backend strictly for per-page garble rescue."""
    # Candidate 1: pdftotext -bbox-layout / plain pdftotext
    if not exclude_backend.startswith("pdftotext") and shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                ["pdftotext", str(path), "-"],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=45,
            )
            raw_pages = proc.stdout.decode("utf-8", errors="replace").split("\f")
            if raw_pages and not raw_pages[-1].strip():
                raw_pages = raw_pages[:-1]
            if raw_pages:
                return "pdftotext", {i: txt for i, txt in enumerate(raw_pages, start=1)}
        except Exception:
            pass

    # Candidate 2: pdfplumber
    if exclude_backend != "pdfplumber":
        try:
            import pdfplumber  # type: ignore

            out_map: Dict[int, str] = {}
            with pdfplumber.open(str(path)) as pdf:
                for idx, pg in enumerate(pdf.pages, start=1):
                    out_map[idx] = pg.extract_text(layout=False) or ""
            if out_map:
                return "pdfplumber", out_map
        except Exception:
            pass

    # Candidate 3: pypdf / PyPDF2
    if exclude_backend not in ("pypdf", "PyPDF2"):
        for mod_name in ("pypdf", "PyPDF2"):
            try:
                mod = __import__(mod_name)
                reader = mod.PdfReader(str(path))
                if not getattr(reader, "is_encrypted", False):
                    return mod_name, {i: (pg.extract_text() or "") for i, pg in enumerate(reader.pages, start=1)}
            except Exception:
                continue

    return "", {}


def extract_pdf(
    path: Path,
    work_dir: Path,
    ocr_max_pages: int,
    render_problem_pages: bool,
    cfg: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any], str]:
    hazards: List[Dict[str, Any]] = []
    pages: List[Dict[str, Any]] = []
    tables_out: List[Dict[str, Any]] = []
    meta_hints: Dict[str, Any] = {}
    pages_dir = work_dir / "pages"
    backend = "none"
    want_tables = bool(cfg.get("extract_tables", True))
    max_tbl_rows = int(cfg.get("max_table_rows_markdown", 60))

    fitz_mod = import_pymupdf_silent()

    # 1. Try PyMuPDF (pymupdf / fitz)
    if fitz_mod is not None:
        try:
            doc = fitz_mod.open(str(path))
            if doc.is_encrypted and not doc.authenticate(""):
                hazards.append({
                    "type": "encrypted_pdf",
                    "file": path.name,
                    "detail": "PDF is password-protected; refusing bypass per policy.",
                })
                doc.close()
                return [], hazards, tables_out, meta_hints, "pymupdf"

            backend = "pymupdf"
            raw_meta = doc.metadata or {}
            meta_hints = {
                "pdf_title_hint": raw_meta.get("title") or "",
                "pdf_author_hint": raw_meta.get("author") or "",
                "pdf_subject_hint": raw_meta.get("subject") or "",
                "note": "Metadata hints only; verify against actual paper body text.",
            }

            multi_col_pages: List[int] = []
            max_cols_seen = 1
            for idx, page in enumerate(doc, start=1):
                w = float(page.rect.width)
                raw_blocks = page.get_text("blocks")
                bbox_blocks = [
                    (float(b[0]), float(b[1]), float(b[2]), float(b[3]), str(b[4]))
                    for b in raw_blocks
                    if len(b) >= 5 and isinstance(b[4], str) and b[4].strip()
                ]
                txt, is_mc, ncols = reorder_bbox_blocks(bbox_blocks, w, cfg)
                if is_mc:
                    multi_col_pages.append(idx)
                    max_cols_seen = max(max_cols_seen, ncols)

                if want_tables and hasattr(page, "find_tables"):
                    try:
                        tf = page.find_tables()
                        found_tabs = list(getattr(tf, "tables", []) or [])
                        if not found_tabs:
                            # Fallback for booktabs / three-line academic tables without vertical rules
                            tf_txt = page.find_tables(vertical_strategy="text", horizontal_strategy="lines")
                            found_tabs = list(getattr(tf_txt, "tables", []) or [])
                        for t_idx, tb in enumerate(found_tabs, start=1):
                            rows = tb.extract()
                            md_grid = format_table_markdown(rows, max_rows=max_tbl_rows)
                            if md_grid and len(rows) >= 2:
                                tables_out.append({
                                    "table_index": f"p{idx}_t{t_idx}",
                                    "source_file": path.name,
                                    "page": idx,
                                    "rows": min(len(rows), max_tbl_rows),
                                    "rows_total": len(rows),
                                    "cols": max((len(r) for r in rows), default=0),
                                    "markdown": md_grid,
                                    "raw_cells": _clean_raw_cells(rows),
                                })
                    except Exception:
                        pass

                pages.append({
                    "page": idx,
                    "page_type": "physical",
                    "text": txt,
                    "extraction_method": "pymupdf_blocks",
                    "rendered_png": None,
                })
            doc.close()
            if multi_col_pages:
                hazards.append({
                    "type": "two_column_layout" if max_cols_seen == 2 else "multi_column_layout",
                    "file": path.name,
                    "pages": multi_col_pages,
                    "columns_detected": max_cols_seen,
                    "detail": f"Detected {max_cols_seen}-column layout; reordered via vertical coverage projection.",
                })
        except Exception as exc:
            # Cascade to other PDF extractors instead of dying immediately
            hazards.append({"type": "pymupdf_open_warning", "file": path.name, "detail": f"PyMuPDF failed ({exc}); trying fallback backends."})
            backend = "none"

    # 2. Try pdfplumber
    if backend == "none":
        try:
            import pdfplumber  # type: ignore

            try:
                multi_col_pages = []
                with pdfplumber.open(str(path)) as pdf:
                    backend = "pdfplumber"
                    for idx, page in enumerate(pdf.pages, start=1):
                        w = float(page.width or 0)
                        words = page.extract_words() or []
                        blocks = [(float(wd["x0"]), float(wd["top"]), float(wd["x1"]), float(wd["bottom"]), str(wd["text"])) for wd in words]
                        bands = _column_bounds(blocks, w) if w > 0 else []
                        if len(bands) >= 2:
                            multi_col_pages.append(idx)
                            parts = []
                            for b0, b1 in bands:
                                x0 = max(0.0, b0) if b0 != float("-inf") else 0.0
                                x1 = min(w, b1) if b1 != float("inf") else w
                                if x1 > x0:
                                    parts.append((page.crop((x0, 0, x1, page.height)).extract_text() or "").strip())
                            txt = "\n\n".join(pt for pt in parts if pt)
                        else:
                            txt = page.extract_text(layout=False) or ""

                        if want_tables:
                            try:
                                tbls = page.extract_tables() or []
                                if not tbls:
                                    tbls = page.extract_tables({
                                        "vertical_strategy": "text",
                                        "horizontal_strategy": "lines",
                                        "min_words_vertical": 3,
                                        "intersection_tolerance": 5,
                                    }) or []
                                for t_idx, rows in enumerate(tbls, start=1):
                                    md_grid = format_table_markdown(rows, max_rows=max_tbl_rows)
                                    if md_grid and len(rows) >= 2:
                                        tables_out.append({
                                            "table_index": f"p{idx}_t{t_idx}",
                                            "source_file": path.name,
                                            "page": idx,
                                            "rows": min(len(rows), max_tbl_rows),
                                            "rows_total": len(rows),
                                            "cols": max((len(r) for r in rows), default=0),
                                            "markdown": md_grid,
                                        })
                            except Exception:
                                pass

                        pages.append({
                            "page": idx,
                            "page_type": "physical",
                            "text": txt,
                            "extraction_method": "pdfplumber",
                            "rendered_png": None,
                        })
                if multi_col_pages:
                    hazards.append({
                        "type": "two_column_layout",
                        "file": path.name,
                        "pages": multi_col_pages,
                        "detail": "Detected multi-column layout via pdfplumber coverage bands.",
                    })
            except Exception as exc:
                msg = str(exc).lower()
                if "password" in msg or "encrypt" in msg:
                    hazards.append({"type": "encrypted_pdf", "file": path.name, "detail": f"pdfplumber failed: {exc}"})
                    return [], hazards, tables_out, meta_hints, "pdfplumber"
                backend = "none"
        except ImportError:
            pass

    # 3. Try pdftotext CLI (prefer -bbox-layout XML for exact multi-column bbox reordering!)
    if backend == "none" and shutil.which("pdftotext"):
        bbox_ok = False
        try:
            proc_b = subprocess.run(
                ["pdftotext", "-bbox-layout", str(path), "-"],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=60,
            )
            xml_txt = proc_b.stdout.decode("utf-8", errors="replace")
            if "<page" in xml_txt:
                pages, multi_col_pages = parse_pdftotext_bbox_xml(xml_txt, cfg)
                if pages:
                    backend = "pdftotext_bbox_layout"
                    bbox_ok = True
                    if multi_col_pages:
                        hazards.append({
                            "type": "two_column_layout",
                            "file": path.name,
                            "pages": multi_col_pages,
                            "detail": "Detected multi-column layout; reordered via pdftotext -bbox-layout XML.",
                        })
        except subprocess.CalledProcessError as exc:
            err = exc.stderr.decode("utf-8", errors="replace")
            if "password" in err.lower() or "encrypt" in err.lower():
                hazards.append({"type": "encrypted_pdf", "file": path.name, "detail": f"pdftotext error: {err.strip()[:240]}"})
                return [], hazards, tables_out, meta_hints, "pdftotext"
        except Exception:
            pass

        if not bbox_ok:
            try:
                proc = subprocess.run(
                    ["pdftotext", str(path), "-"],
                    check=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=60,
                )
                raw = proc.stdout.decode("utf-8", errors="replace")
                raw_pages = raw.split("\f")
                if raw_pages and not raw_pages[-1].strip():
                    raw_pages = raw_pages[:-1]
                backend = "pdftotext"
                for idx, txt in enumerate(raw_pages, start=1):
                    pages.append({
                        "page": idx,
                        "page_type": "physical",
                        "text": txt,
                        "extraction_method": "pdftotext",
                        "rendered_png": None,
                    })
            except subprocess.CalledProcessError as exc:
                err = exc.stderr.decode("utf-8", errors="replace")
                if "password" in err.lower() or "encrypt" in err.lower():
                    hazards.append({"type": "encrypted_pdf", "file": path.name, "detail": f"pdftotext error: {err.strip()[:240]}"})
                    return [], hazards, tables_out, meta_hints, "pdftotext"
            except Exception:
                pass

    # 4. Try pypdf / PyPDF2
    if backend == "none":
        for mod_name in ("pypdf", "PyPDF2"):
            try:
                mod = __import__(mod_name)
                reader = mod.PdfReader(str(path))
                if getattr(reader, "is_encrypted", False):
                    hazards.append({
                        "type": "encrypted_pdf",
                        "file": path.name,
                        "detail": "PDF is encrypted; refusing bypass.",
                    })
                    return [], hazards, tables_out, meta_hints, mod_name
                backend = mod_name
                for idx, page in enumerate(reader.pages, start=1):
                    txt = page.extract_text() or ""
                    pages.append({
                        "page": idx,
                        "page_type": "physical",
                        "text": txt,
                        "extraction_method": mod_name,
                        "rendered_png": None,
                    })
                break
            except ImportError:
                continue
            except Exception as exc:
                hazards.append({"type": "corrupt_file", "file": path.name, "detail": f"{mod_name} failed: {exc}"})
                return [], hazards, tables_out, meta_hints, mod_name

    if backend == "none":
        try:
            head = path.read_bytes()[:16]
            if not head.startswith(b"%PDF-"):
                hazards.append({
                    "type": "corrupt_file",
                    "file": path.name,
                    "detail": "File has .pdf extension but lacks %PDF- header.",
                })
            else:
                hazards.append({
                    "type": "corrupt_file" if any(h["type"] == "pymupdf_open_warning" for h in hazards) else "pdf_backend_unavailable",
                    "file": path.name,
                    "detail": "PDF could not be parsed by available backends.",
                })
        except Exception as exc:
            hazards.append({"type": "corrupt_file", "file": path.name, "detail": f"Cannot read PDF bytes: {exc}"})
        return [], hazards, tables_out, meta_hints, backend

    # 5. Per-page garbled-text alternate backend rescue (P0-5), then scanned OCR fallback
    min_chars = int(cfg.get("scanned_page_min_meaningful_chars", 40))
    bad_cnt_th = int(cfg.get("garbled_bad_char_count_threshold", 4))
    bad_ratio_th = float(cfg.get("garbled_bad_char_ratio_threshold", 0.015))

    garbled_candidates = [
        p for p in pages
        if detect_garbled_ratio(p["text"])[1] >= bad_cnt_th or detect_garbled_ratio(p["text"])[0] > bad_ratio_th
    ]
    if garbled_candidates:
        alt_name, alt_pages = _extract_pdf_alt_pages(path, backend, cfg)
        rescued_pages: List[int] = []
        if alt_name and alt_pages:
            for p in garbled_candidates:
                alt_txt = alt_pages.get(p["page"], "")
                if not alt_txt:
                    continue
                old_ratio, old_bad = detect_garbled_ratio(p["text"])
                new_ratio, new_bad = detect_garbled_ratio(alt_txt)
                if new_bad < old_bad and new_ratio <= old_ratio and count_meaningful_chars(alt_txt) >= min_chars:
                    p["text"] = alt_txt
                    p["extraction_method"] = f"{alt_name}_garble_rescue"
                    rescued_pages.append(p["page"])
        if rescued_pages:
            hazards.append({
                "type": "garbled_page_rescued",
                "file": path.name,
                "pages": rescued_pages,
                "detail": f"Replaced garbled {backend} text on page(s) {rescued_pages} using cleaner {alt_name} extraction.",
            })

    scanned_pages: List[int] = []
    ocr_applied: List[int] = []
    ocr_failed: List[int] = []
    for p in pages:
        if count_meaningful_chars(p["text"]) < min_chars:
            scanned_pages.append(p["page"])
            if len(ocr_applied) + len(ocr_failed) < ocr_max_pages:
                ocr_txt, png_path = run_ocr_for_page(path, p["page"], pages_dir, cfg, pymupdf_mod=fitz_mod)
                if png_path:
                    p["rendered_png"] = png_path
                if ocr_txt and count_meaningful_chars(ocr_txt) >= 20:
                    p["text"] = ocr_txt
                    p["extraction_method"] = "ocr_tesseract"
                    ocr_applied.append(p["page"])
                else:
                    ocr_failed.append(p["page"])
            else:
                ocr_failed.append(p["page"])
        elif render_problem_pages:
            ratio, bad = detect_garbled_ratio(p["text"])
            if bad >= bad_cnt_th or ratio > bad_ratio_th:
                _, png_path = run_ocr_for_page(path, p["page"], pages_dir, cfg, pymupdf_mod=fitz_mod)
                if png_path:
                    p["rendered_png"] = png_path

    if scanned_pages:
        hazards.append({
            "type": "scanned_pdf",
            "file": path.name,
            "pages": scanned_pages,
            "ocr_applied_pages": ocr_applied,
            "ocr_unresolved_pages": ocr_failed,
            "detail": (
                f"Detected {len(scanned_pages)} low-text/scanned page(s); "
                f"OCR succeeded on {len(ocr_applied)}, unresolved on {len(ocr_failed)}."
            ),
        })

    return pages, hazards, tables_out, meta_hints, backend


def paginate_text(raw: str, max_chars_per_vpage: int = 6000) -> List[Dict[str, Any]]:
    if "\f" in raw:
        chunks = [c for c in raw.split("\f") if c.strip()]
        return [
            {"page": i, "page_type": "physical", "text": c, "extraction_method": "text_formfeed", "rendered_png": None}
            for i, c in enumerate(chunks, start=1)
        ]

    marker_pat = re.compile(r"(?m)^\s*(?:---\s*Page\s*\d+\s*---|\[Page\s*\d+\]|===\s*Page\s*\d+\s*===)\s*$", re.IGNORECASE)
    if marker_pat.search(raw):
        parts = [p.strip() for p in marker_pat.split(raw) if p.strip()]
        return [
            {"page": i, "page_type": "physical", "text": p, "extraction_method": "text_page_marker", "rendered_png": None}
            for i, p in enumerate(parts, start=1)
        ]

    if len(raw) <= max_chars_per_vpage:
        return [{"page": 1, "page_type": "virtual", "text": raw, "extraction_method": "text_utf8", "rendered_png": None}]

    paras = re.split(r"\n\s*\n", raw)
    pages: List[Dict[str, Any]] = []
    buf: List[str] = []
    cur_len = 0
    for para in paras:
        if buf and cur_len + len(para) > max_chars_per_vpage:
            pages.append({
                "page": len(pages) + 1,
                "page_type": "virtual",
                "text": "\n\n".join(buf),
                "extraction_method": "text_virtual_pages",
                "rendered_png": None,
            })
            buf = [para]
            cur_len = len(para)
        else:
            buf.append(para)
            cur_len += len(para) + 2
    if buf:
        pages.append({
            "page": len(pages) + 1,
            "page_type": "virtual",
            "text": "\n\n".join(buf),
            "extraction_method": "text_virtual_pages",
            "rendered_png": None,
        })
    return pages


def extract_non_pdf(path: Path, cfg: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    hazards: List[Dict[str, Any]] = []
    ext = path.suffix.lower()
    try:
        raw_bytes = path.read_bytes()
    except Exception as exc:
        hazards.append({"type": "corrupt_file", "file": path.name, "detail": f"Read error: {exc}"})
        return [], hazards, "error"

    if not raw_bytes.strip():
        hazards.append({"type": "empty_input", "file": path.name, "detail": "Input file is empty."})
        return [], hazards, "empty"

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw_bytes.decode("gb18030")
        except UnicodeDecodeError:
            text = raw_bytes.decode("utf-8", errors="replace")
            hazards.append({
                "type": "corrupt_file",
                "file": path.name,
                "detail": "Non-UTF-8 binary/encoding issues detected; decoded with replacement characters.",
            })

    if ext in HTML_EXTS:
        parser = SimpleHTMLTextExtractor()
        parser.feed(text)
        text = parser.get_text()
        method = "html_parser"
    elif ext == ".json":
        try:
            parsed = json.loads(text)
            text = json.dumps(parsed, ensure_ascii=False, indent=2)
            method = "json_text"
        except Exception as exc:
            hazards.append({"type": "corrupt_file", "file": path.name, "detail": f"Invalid JSON: {exc}"})
            method = "raw_text_fallback"
    elif ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        rows = list(csv.reader(text.splitlines(), delimiter=delim))
        text = "\n".join(" | ".join(r) for r in rows)
        method = "csv_text"
    else:
        method = "plain_text"

    pages = paginate_text(text, max_chars_per_vpage=int(cfg.get("virtual_page_max_chars", 6000)))
    for p in pages:
        if p["extraction_method"] == "text_utf8":
            p["extraction_method"] = method
    return pages, hazards, method


def build_structure_for_source(
    source_name: str,
    raw_pages: List[Dict[str, Any]],
    cfg: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    cleaned_raw, running_hf, hf_hazards = strip_running_headers_footers(raw_pages, cfg, source_name=source_name)

    sections: List[Dict[str, Any]] = []
    paragraphs: List[Dict[str, Any]] = []
    objects: List[Dict[str, Any]] = []
    seen_objects = set()
    hazards: List[Dict[str, Any]] = list(hf_hazards)

    current_sec_id = "sec_0_frontmatter"
    current_sec_title = "Front Matter / Title"
    sec_counter = 0
    used_sec_ids = {current_sec_id}
    sections.append({
        "section_id": current_sec_id,
        "section_title": current_sec_title,
        "level": 1,
        "start_page": cleaned_raw[0]["page"] if cleaned_raw else 1,
        "end_page": cleaned_raw[0]["page"] if cleaned_raw else 1,
        "parent_id": None,
        "paragraph_count": 0,
        "heading_source": "derived_unheaded",
        "in_scope": True,
    })

    stack: List[Tuple[int, str]] = []
    structured_pages: List[Dict[str, Any]] = []
    garbled_pages: List[int] = []
    bad_cnt_th = int(cfg.get("garbled_bad_char_count_threshold", 4))
    bad_ratio_th = float(cfg.get("garbled_bad_char_ratio_threshold", 0.015))

    for p in cleaned_raw:
        pnum = p["page"]
        clean_text = dehyphenate(p["text"].replace("\r\n", "\n").replace("\r", "\n"))
        ratio, bad = detect_garbled_ratio(clean_text)
        if bad >= bad_cnt_th or ratio > bad_ratio_th:
            garbled_pages.append(pnum)

        raw_blocks = re.split(r"\n\s*\n", clean_text)
        page_para_ids: List[str] = []
        p_idx = 0
        cursor = 0

        for blk in raw_blocks:
            blk_stripped = blk.strip()
            if not blk_stripped:
                continue
            lines = [ln.rstrip() for ln in blk_stripped.splitlines() if ln.strip()]
            buf_lines: List[str] = []

            def flush_buf() -> None:
                nonlocal p_idx, cursor
                if not buf_lines:
                    return
                para_text = "\n".join(buf_lines).strip()
                buf_lines.clear()
                if not para_text:
                    return
                p_idx += 1
                pid = f"P{pnum}.{p_idx}"
                start_pos = clean_text.find(para_text[:40], cursor)
                if start_pos == -1:
                    start_pos = cursor
                end_pos = start_pos + len(para_text)
                cursor = min(end_pos, len(clean_text))

                p_ratio, p_bad = detect_garbled_ratio(para_text)
                is_quotable = not (p_bad >= bad_cnt_th or p_ratio > 0.05)

                paragraphs.append({
                    "paragraph_id": pid,
                    "source_file": source_name,
                    "page": pnum,
                    "section_id": current_sec_id,
                    "section_title": current_sec_title,
                    "char_start": start_pos,
                    "char_end": end_pos,
                    "quotable": is_quotable,
                    "text": para_text,
                })
                page_para_ids.append(pid)
                sections[-1]["end_page"] = pnum
                sections[-1]["paragraph_count"] += 1

                for obj_kind, pat in OBJECT_PATTERNS:
                    for m in pat.finditer(para_text):
                        label = m.group(0).strip()
                        key = (obj_kind, m.group(1).lower(), pnum, pid)
                        if key not in seen_objects:
                            seen_objects.add(key)
                            objects.append({
                                "kind": obj_kind,
                                "label": label,
                                "object_id": m.group(1),
                                "source_file": source_name,
                                "page": pnum,
                                "section_id": current_sec_id,
                                "paragraph_id": pid,
                                "context_snippet": para_text[max(0, m.start() - 40):min(len(para_text), m.end() + 80)],
                            })

            for ln in lines:
                hdr = detect_heading(ln)
                if hdr is not None:
                    flush_buf()
                    level, htitle = hdr
                    sec_counter += 1
                    base_id = slugify_section(htitle, sec_counter)
                    sec_id = base_id
                    suffix = 2
                    while sec_id in used_sec_ids:
                        sec_id = f"{base_id}_{suffix}"
                        suffix += 1
                    used_sec_ids.add(sec_id)

                    while stack and stack[-1][0] >= level:
                        stack.pop()
                    parent_id = stack[-1][1] if stack else None
                    stack.append((level, sec_id))

                    current_sec_id = sec_id
                    current_sec_title = htitle
                    sections.append({
                        "section_id": sec_id,
                        "section_title": htitle,
                        "level": level,
                        "start_page": pnum,
                        "end_page": pnum,
                        "parent_id": parent_id,
                        "paragraph_count": 0,
                        "heading_source": "native",
                        "in_scope": True,
                    })
                    buf_lines.append(ln)
                    flush_buf()
                else:
                    buf_lines.append(ln)
            flush_buf()

        structured_pages.append({
            "page": pnum,
            "page_type": p["page_type"],
            "extraction_method": p["extraction_method"],
            "rendered_png": p.get("rendered_png"),
            "char_count": len(clean_text),
            "paragraph_ids": page_para_ids,
            "text": clean_text,
        })

    if len(sections) > 1 and sections[0]["section_id"] == "sec_0_frontmatter" and sections[0]["paragraph_count"] == 0:
        sections = sections[1:]

    if garbled_pages:
        hazards.append({
            "type": "garbled_math_or_symbols",
            "file": source_name,
            "pages": garbled_pages,
            "detail": f"Detected replacement characters, CID glyphs, PUA math bytes, or control chars on pages {garbled_pages}.",
        })

    # Sanity guard against heading over-splitting on dense prose
    if len(structured_pages) > 0 and len(sections) > max(12, len(structured_pages) * 3):
        hazards.append({
            "type": "structure_suspect_section_count",
            "file": source_name,
            "detail": f"Detected {len(sections)} sections across {len(structured_pages)} pages; consider using refine_structure.py merge.",
        })

    return structured_pages, sections, paragraphs, objects, hazards, running_hf


def extract_body_identifiers(pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    # Scan full first 2 pages PLUS last 350 chars of every page (captures footer DOIs)
    head_text = "\n".join(p["text"] for p in pages[:2])
    tail_text = "\n".join(p["text"][-350:] for p in pages[2:])
    combined = head_text + "\n" + tail_text
    dois = sorted(set(DOI_RE.findall(combined)))
    arxivs = sorted(set(ARXIV_RE.findall(combined)))
    return {"dois": dois, "arxiv_ids": arxivs}


def parse_resources_yaml_subset(yaml_path: Path) -> List[Dict[str, str]]:
    if not yaml_path.exists():
        return []
    entries: List[Dict[str, str]] = []
    current: Optional[Dict[str, str]] = None
    try:
        for raw_ln in yaml_path.read_text(encoding="utf-8-sig").splitlines():
            ln = raw_ln.split("#", 1)[0].rstrip()
            if not ln.strip():
                continue
            m_item = re.match(r"^\s*-\s+([A-Za-z0-9_]+)\s*:\s*(.*)$", ln)
            if m_item:
                if current is not None:
                    entries.append(current)
                current = {m_item.group(1): m_item.group(2).strip().strip("'\"")}
                continue
            m_kv = re.match(r"^\s{2,}([A-Za-z0-9_]+)\s*:\s*(.*)$", ln)
            if m_kv and current is not None:
                current[m_kv.group(1)] = m_kv.group(2).strip().strip("'\"")
        if current is not None:
            entries.append(current)
    except Exception:
        return []
    return entries


def discover_resources_manifests(input_dir: Path, explicit_resources: Optional[Path] = None) -> List[Path]:
    candidates: List[Path] = []
    if explicit_resources and explicit_resources.exists():
        candidates.append(explicit_resources.resolve())
    for p in (
        input_dir / "environment" / "resources.yaml",
        input_dir / "resources.yaml",
        input_dir.parent / "environment" / "resources.yaml",
        Path("/environment/resources.yaml"),
        Path("/app/environment/resources.yaml"),
    ):
        try:
            if p.exists() and p.is_file() and p.resolve() not in candidates:
                candidates.append(p.resolve())
        except Exception:
            continue
    return candidates


def discover_input_files(input_dir: Path, explicit_resources: Optional[Path] = None) -> Tuple[List[Path], List[Dict[str, str]]]:
    found: List[Path] = []
    resource_entries: List[Dict[str, str]] = []
    if not input_dir.exists() and not explicit_resources:
        return found, resource_entries

    case_path = input_dir / "case.json"
    explicit_paths: List[Path] = []
    if case_path.exists():
        try:
            case_data = json.loads(case_path.read_text(encoding="utf-8-sig"))
            for key in ("files", "materials", "input_files", "documents", "papers", "paper", "pdf_path", "source_file"):
                val = case_data.get(key)
                if isinstance(val, str):
                    p = (input_dir / val) if not Path(val).is_absolute() else Path(val)
                    if p.exists() and p.is_file():
                        explicit_paths.append(p.resolve())
                elif isinstance(val, list):
                    for item in val:
                        s = item if isinstance(item, str) else (item.get("path") if isinstance(item, dict) else None)
                        if isinstance(s, str):
                            p = (input_dir / s) if not Path(s).is_absolute() else Path(s)
                            if p.exists() and p.is_file():
                                explicit_paths.append(p.resolve())
        except Exception:
            pass

    for rmanifest in discover_resources_manifests(input_dir, explicit_resources):
        base_dir = rmanifest.parent
        for entry in parse_resources_yaml_subset(rmanifest):
            resource_entries.append({**entry, "_manifest": str(rmanifest)})
            rel_p = entry.get("path", "")
            if rel_p:
                cand = Path(rel_p) if Path(rel_p).is_absolute() else (base_dir / rel_p)
                if cand.exists() and cand.is_file():
                    if cand.suffix.lower() in (PDF_EXTS | TEXT_EXTS | HTML_EXTS | DATA_EXTS | OFFICE_EXTS):
                        explicit_paths.append(cand.resolve())

    seen = set()
    for p in explicit_paths:
        if p.name.lower() not in SKIP_FILENAMES and p.name.lower() != "resources.yaml" and p not in seen:
            seen.add(p)
            found.append(p)

    if input_dir.exists():
        for root, dirs, files in os.walk(input_dir):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__")
            for fn in sorted(files):
                if fn.startswith(".") or fn.lower() in SKIP_FILENAMES or fn.lower() == "resources.yaml":
                    continue
                p = (Path(root) / fn).resolve()
                if p not in seen:
                    seen.add(p)
                    found.append(p)
    return found, resource_entries


def render_outline_md(doc_index: Dict[str, Any]) -> str:
    lines: List[str] = [
        "# Document Ingestion Outline",
        "",
        f"- Generated UTC: `{doc_index['generated_at_utc']}`",
        f"- Total source files: `{len(doc_index['sources'])}`",
        f"- Total pages: `{doc_index['stats']['total_pages']}`",
        f"- Total characters: `{doc_index['stats']['total_chars']}`",
        f"- Language profile: `{doc_index['stats']['language_profile']}`",
        "",
        "## Detected Material Hazards",
        "",
    ]

    if doc_index["hazards"]:
        for h in doc_index["hazards"]:
            lines.append(f"- **`{h['type']}`** ({h.get('file', 'global')}): {h.get('detail', '')}")
    else:
        lines.append("- None detected.")
    lines.append("")

    for src in doc_index["sources"]:
        lines.append(f"## Source: `{src['source_file']}` ({src['file_type']}, {src['page_count']} pages, backend=`{src['backend']}`)")
        if src.get("identifiers", {}).get("dois") or src.get("identifiers", {}).get("arxiv_ids"):
            lines.append(f"- Identifiers in text: DOI={src['identifiers'].get('dois')}, arXiv={src['identifiers'].get('arxiv_ids')}")
        if src.get("running_headers_footers"):
            lines.append(f"- Stripped running headers/footers: `{src['running_headers_footers'][:4]}`")
        lines.append("")
        lines.append("### Section Tree")
        lines.append("")
        if not src["sections"]:
            lines.append("- *(No sections extracted)*")
        for sec in src["sections"]:
            indent = "  " * max(0, sec["level"] - 1)
            lines.append(
                f"{indent}- `{sec['section_id']}` **{sec['section_title']}** "
                f"(p.{sec['start_page']}–{sec['end_page']}, {sec['paragraph_count']} paras)"
            )
        lines.append("")
        if src.get("tables"):
            lines.append(f"### Extracted Structured Tables ({len(src['tables'])})")
            lines.append("")
            for tb in src["tables"][:10]:
                lines.append(f"- `{tb['table_index']}` (p.{tb['page']}, {tb['rows']}x{tb['cols']})")
            lines.append("")
        if src["objects"]:
            lines.append("### Detected Figures / Tables / Equations (First 30)")
            lines.append("")
            for obj in src["objects"][:30]:
                lines.append(f"- `{obj['label']}` ({obj['kind']}) — p.{obj['page']}, `{obj['paragraph_id']}`, `{obj['section_id']}`")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def ingest_directory(
    input_dir: Path,
    work_dir: Path,
    ocr_max_pages: Optional[int] = None,
    render_problem_pages: bool = False,
    config_path: Optional[Path] = None,
    resources_path: Optional[Path] = None,
    deterministic: bool = False,
) -> Dict[str, Any]:
    cfg = load_config(config_path)
    effective_ocr_max = ocr_max_pages if ocr_max_pages is not None else int(cfg.get("ocr_default_max_pages", 15))
    work_dir.mkdir(parents=True, exist_ok=True)
    files, resource_entries = discover_input_files(input_dir, explicit_resources=resources_path)
    all_hazards: List[Dict[str, Any]] = []
    sources_out: List[Dict[str, Any]] = []
    all_text_for_lang: List[str] = []
    total_pages = 0
    total_chars = 0

    if not files:
        all_hazards.append({
            "type": "empty_input",
            "file": str(input_dir),
            "detail": "No scientific material files discovered under input directory.",
        })

    for path in files:
        try:
            rel_name = path.relative_to(input_dir.resolve()).as_posix()
        except Exception:
            rel_name = path.name
        ext = path.suffix.lower()
        try:
            sha = sha256_prefix(path)
        except Exception:
            sha = "unreadable"

        tables_out: List[Dict[str, Any]] = []
        meta_hints: Dict[str, Any] = {}
        file_hazards: List[Dict[str, Any]] = []
        backend = "unknown"
        ftype = ext.lstrip(".") or "unknown"
        pages: List[Dict[str, Any]] = []
        sections: List[Dict[str, Any]] = []
        paragraphs: List[Dict[str, Any]] = []
        objects: List[Dict[str, Any]] = []
        running_hf: List[str] = []
        identifiers: Dict[str, Any] = {"dois": [], "arxiv_ids": []}

        # Per-file exception isolation: one corrupt file NEVER destroys healthy sibling files!
        try:
            if ext in PDF_EXTS:
                raw_pages, file_hazards, tables_out, meta_hints, backend = extract_pdf(
                    path, work_dir, effective_ocr_max, render_problem_pages, cfg
                )
                ftype = "pdf"
            elif ext in OFFICE_EXTS:
                raw_pages, file_hazards, tables_out, backend = extract_office_ooxml(path, cfg)
                ftype = ext.lstrip(".")
            elif ext in TEXT_EXTS or ext in HTML_EXTS or ext in DATA_EXTS:
                raw_pages, file_hazards, backend = extract_non_pdf(path, cfg)
                ftype = ext.lstrip(".") or "text"
            else:
                file_hazards = [{
                    "type": "unsupported_file_format",
                    "file": rel_name,
                    "detail": f"Extension '{ext}' is not a directly supported text/PDF/OOXML format.",
                }]
                raw_pages = []
                backend = "unsupported"

            if raw_pages:
                pages, sections, paragraphs, objects, struct_hazards, running_hf = build_structure_for_source(
                    rel_name, raw_pages, cfg
                )
                file_hazards.extend(struct_hazards)
                identifiers = extract_body_identifiers(pages)
        except Exception as exc:
            file_hazards.append({
                "type": "extractor_exception",
                "file": rel_name,
                "detail": f"{type(exc).__name__}: {exc}",
            })
            backend = "error"

        src_chars = sum(p["char_count"] for p in pages)
        total_pages += len(pages)
        total_chars += src_chars
        all_text_for_lang.append(" ".join(p["text"][:2000] for p in pages[:5]))
        all_hazards.extend(file_hazards)

        sources_out.append({
            "source_file": rel_name,
            "basename": path.name,
            "file_type": ftype,
            "backend": backend,
            "sha256_prefix": sha,
            "page_count": len(pages),
            "char_count": src_chars,
            "metadata_hints": meta_hints,
            "identifiers": identifiers,
            "running_headers_footers": running_hf,
            "sections": sections,
            "pages": pages,
            "paragraphs": paragraphs,
            "tables": tables_out,
            "objects": objects,
        })

    lang_profile = detect_language_profile("\n".join(all_text_for_lang))
    if total_pages > int(cfg.get("ultra_long_page_threshold", 30)) or total_chars > int(cfg.get("ultra_long_char_threshold", 150000)):
        all_hazards.append({
            "type": "ultra_long_document",
            "file": "global",
            "detail": f"Combined corpus has {total_pages} pages and {total_chars} chars; use section-chunked Map-Reduce strategy.",
        })
    if lang_profile in ("en", "bilingual"):
        all_hazards.append({
            "type": "non_chinese_or_bilingual",
            "file": "global",
            "detail": f"Detected language profile '{lang_profile}'; keep anchor quotes in original source language and include bilingual terms where needed.",
        })

    ts = "1970-01-01T00:00:00Z" if deterministic else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    doc_index = {
        "schema_version": "1.4",
        "generated_at_utc": ts,
        "input_dir": str(input_dir),
        "resources_manifest_entries": resource_entries,
        "structure_corrections": [],
        "stats": {
            "source_count": len(sources_out),
            "total_pages": total_pages,
            "total_chars": total_chars,
            "language_profile": lang_profile,
        },
        "hazards": all_hazards,
        "sources": sources_out,
    }

    atomic_write_text(work_dir / "doc_index.json", json.dumps(doc_index, ensure_ascii=False, indent=2) + "\n")
    atomic_write_text(work_dir / "doc_outline.md", render_outline_md(doc_index))
    return doc_index


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest scientific papers into a canonical block index.")
    parser.add_argument("--input-dir", required=True, help="Input directory containing case.json, task.md, and papers.")
    parser.add_argument("--work-dir", required=True, help="Working directory for doc_index.json and doc_outline.md.")
    parser.add_argument("--config", default=None, help="Optional path to custom parser_config.json.")
    parser.add_argument("--resources", default=None, help="Optional path to environment/resources.yaml.")
    parser.add_argument("--ocr-max-pages", type=int, default=None, help="Max scanned pages to OCR if tesseract is installed.")
    parser.add_argument("--render-problem-pages", action="store_true", help="Render PNG previews for scanned/garbled pages.")
    parser.add_argument("--deterministic", action="store_true", help="Use fixed timestamp for byte-identical reproducible output.")
    args = parser.parse_args()

    try:
        doc_index = ingest_directory(
            Path(args.input_dir),
            Path(args.work_dir),
            ocr_max_pages=args.ocr_max_pages,
            render_problem_pages=args.render_problem_pages,
            config_path=Path(args.config) if args.config else None,
            resources_path=Path(args.resources) if args.resources else None,
            deterministic=args.deterministic,
        )
        print(json.dumps({
            "status": "ok",
            "work_dir": args.work_dir,
            "sources": doc_index["stats"]["source_count"],
            "total_pages": doc_index["stats"]["total_pages"],
            "hazards": [h["type"] for h in doc_index["hazards"]],
        }, ensure_ascii=False))
        return 0
    except Exception as exc:
        ts = "1970-01-01T00:00:00Z" if args.deterministic else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        fallback = {
            "schema_version": "1.4",
            "generated_at_utc": ts,
            "input_dir": str(args.input_dir),
            "resources_manifest_entries": [],
            "structure_corrections": [],
            "stats": {"source_count": 0, "total_pages": 0, "total_chars": 0, "language_profile": "unknown"},
            "hazards": [{"type": "ingest_fatal", "file": str(args.input_dir), "detail": f"{type(exc).__name__}: {exc}"}],
            "sources": [],
        }
        try:
            atomic_write_text(Path(args.work_dir) / "doc_index.json", json.dumps(fallback, ensure_ascii=False, indent=2) + "\n")
        except Exception:
            pass
        print(json.dumps({"status": "degraded", "hazards": ["ingest_fatal"], "detail": str(exc)}, ensure_ascii=False))
        return 0


if __name__ == "__main__":
    sys.exit(main())
