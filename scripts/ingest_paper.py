#!/usr/bin/env python3
"""Layout-aware multi-format literature ingestion & canonical block indexer (v1.1).

Pure Python 3.9+ standard library core with opportunistic support for
PyMuPDF (fitz), pdfplumber, pdftotext, pypdf, pdftoppm, and tesseract.

Key capabilities:
  - Configurable thresholds via config/parser_config.json (--config)
  - Zone-aware two-column PDF reordering (handles mid-page wide figures/tables)
  - Running header/footer detection and isolation across multi-page PDFs
  - Structured table extraction (PyMuPDF find_tables / pdfplumber extract_tables)
  - Scanned-page OCR fallback (pdftoppm + tesseract) and optional PNG rendering
  - Garbled math/symbol detection including CID glyphs, U+FFFD, and Unicode PUA
  - PDF metadata / DOI / arXiv ID hint extraction (explicitly tagged as hints)
  - Canonical section tree, paragraph IDs P{page}.{idx}, and object refs

Produces:
  - <work-dir>/doc_index.json
  - <work-dir>/doc_outline.md
"""

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = SCRIPT_DIR.parent / "config" / "parser_config.json"

SKIP_FILENAMES = {"case.json", "task.md", ".ds_store", "thumbs.db"}
TEXT_EXTS = {".md", ".markdown", ".txt", ".text", ".tex", ".rst"}
HTML_EXTS = {".html", ".htm"}
DATA_EXTS = {".json", ".csv", ".tsv"}
PDF_EXTS = {".pdf"}

STANDARD_HEADINGS = {
    "abstract",
    "introduction",
    "background",
    "related work",
    "literature review",
    "materials and methods",
    "material and methods",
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
        "two_column_left_max_x_ratio": 0.54,
        "two_column_right_min_x_ratio": 0.46,
        "two_column_min_blocks_per_side": 3,
        "running_header_footer_min_pages": 3,
        "running_header_footer_min_ratio": 0.4,
        "extract_tables": True,
    }
    target = config_path or DEFAULT_CONFIG_PATH
    if target.exists():
        try:
            loaded = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("ingestion"), dict):
                defaults.update(loaded["ingestion"])
        except Exception:
            pass
    return defaults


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
    return re.sub(r"([A-Za-z])-\s*\n\s*([a-z])", r"\1\2", text)


def detect_garbled_ratio(text: str) -> Tuple[float, int]:
    """Detect broken PDF glyphs: (cid:N), U+FFFD, control chars, and Private Use Area math glyphs."""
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
    m_num = re.match(r"^(?:Section|Sec\.?)?\s*(\d+(?:\.\d+)*)", title, re.IGNORECASE)
    if m_num:
        return "sec_" + m_num.group(1).replace(".", "_")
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

    m_md = re.match(r"^(#{1,4})\s+(.+?)\s*#*$", s)
    if m_md:
        return len(m_md.group(1)), m_md.group(2).strip()

    m_tex = re.match(r"^\\(sub)*section\*?\{(.+?)\}\s*$", s)
    if m_tex:
        subs = s.count("sub")
        return min(subs + 1, 4), m_tex.group(2).strip()

    # Numbered academic headings: "1. Introduction", "2.1 Methods", "3.2.1 Ablation"
    m_num = re.match(r"^(\d+(?:\.\d+){0,3})[.)]?\s+([A-Za-z\u4e00-\u9fff].{1,120})$", s)
    if m_num:
        num_str, rest = m_num.group(1), m_num.group(2).strip()
        if re.match(r"^[\d.%+-]+\s+", rest):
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
        if not re.match(r"^[\d.%+-]+\s+", rest):
            level = min(code.count(".") + 1, 4)
            return level, f"{code} {rest}"

    m_rom = re.match(r"^([IVXLCDM]+)\.\s+([A-Z][A-Za-z0-9\s\-:&/]{2,100})$", s)
    if m_rom and len(m_rom.group(1)) <= 5:
        return 1, s

    m_zh1 = re.match(r"^([一二三四五六七八九十]+、|第[一二三四五六七八九十\d]+[章节部分])\s*(.{1,80})$", s)
    if m_zh1:
        return 1, s
    m_zh2 = re.match(r"^[（(][一二三四五六七八九十\d]+[）)]\s*(.{1,80})$", s)
    if m_zh2:
        return 2, s

    norm = re.sub(r"[:：\s]+$", "", s).lower()
    if norm in STANDARD_HEADINGS:
        return 1, s.rstrip(":：")

    return None


def reorder_bbox_blocks(
    blocks: List[Tuple[float, float, float, float, str]],
    page_width: float,
    cfg: Dict[str, Any],
) -> Tuple[str, bool]:
    """Zone-aware column reading order for bbox blocks (handles mid-page wide figures/tables)."""
    text_blocks = [b for b in blocks if b[4].strip()]
    if not text_blocks or page_width <= 0:
        return "", False

    left_max = page_width * float(cfg.get("two_column_left_max_x_ratio", 0.54))
    right_min = page_width * float(cfg.get("two_column_right_min_x_ratio", 0.46))
    min_per_side = int(cfg.get("two_column_min_blocks_per_side", 3))

    left_blocks = [b for b in text_blocks if b[2] <= left_max]
    right_blocks = [b for b in text_blocks if b[0] >= right_min]
    wide_blocks = [b for b in text_blocks if b not in left_blocks and b not in right_blocks]

    is_two_col = len(left_blocks) >= min_per_side and len(right_blocks) >= min_per_side
    if not is_two_col:
        ordered = sorted(text_blocks, key=lambda b: (round(b[1] / 6.0), b[0]))
        return "\n\n".join(b[4].strip() for b in ordered), False

    # Partition vertically using full-width blocks as horizontal zone dividers
    wide_sorted = sorted(wide_blocks, key=lambda b: (b[1], b[0]))
    narrow_blocks = left_blocks + right_blocks
    ordered: List[Tuple[float, float, float, float, str]] = []

    def sort_zone(zone_blocks: List[Tuple[float, float, float, float, str]]) -> List[Tuple[float, float, float, float, str]]:
        z_left = sorted([b for b in zone_blocks if b[2] <= left_max], key=lambda b: (b[1], b[0]))
        z_right = sorted([b for b in zone_blocks if b[0] >= right_min and b not in z_left], key=lambda b: (b[1], b[0]))
        return z_left + z_right

    prev_y = -1e9
    used_narrow = set()
    for wb in wide_sorted:
        wb_y_mid = (wb[1] + wb[3]) / 2.0
        zone = [
            b for i, b in enumerate(narrow_blocks)
            if i not in used_narrow and ((b[1] + b[3]) / 2.0) < wb_y_mid and ((b[1] + b[3]) / 2.0) >= prev_y
        ]
        for b in zone:
            used_narrow.add(narrow_blocks.index(b))
        ordered.extend(sort_zone(zone))
        ordered.append(wb)
        prev_y = wb_y_mid

    remaining = [b for i, b in enumerate(narrow_blocks) if i not in used_narrow]
    ordered.extend(sort_zone(remaining))
    return "\n\n".join(b[4].strip() for b in ordered), True


def format_table_markdown(rows: List[List[Any]]) -> str:
    clean_rows = []
    max_cols = 0
    for r in rows:
        cr = [re.sub(r"\s+", " ", str(c or "")).strip().replace("|", "\\|") for c in r]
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
    for r in padded[1:35]:
        lines.append("| " + " | ".join(r) + " |")
    if len(padded) > 35:
        lines.append(f"*(truncated {len(padded) - 35} additional rows)*")
    return "\n".join(lines)


def strip_running_headers_footers(
    raw_pages: List[Dict[str, Any]],
    cfg: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Detect repeated top/bottom running headers & footers across pages and strip them cleanly."""
    min_pages = int(cfg.get("running_header_footer_min_pages", 3))
    min_ratio = float(cfg.get("running_header_footer_min_ratio", 0.4))
    if len(raw_pages) < min_pages:
        return raw_pages, []

    def norm_edge_line(s: str) -> str:
        # Normalize page digits so "Journal Name 4" and "Journal Name 5" group together
        s2 = re.sub(r"\b\d+\b", "<N>", s.strip())
        return re.sub(r"\s+", " ", s2).lower()

    def edge_indices(non_empty_idx: List[int]) -> List[int]:
        n = len(non_empty_idx)
        if n < 3:
            return []
        if n >= 6:
            return non_empty_idx[:2] + non_empty_idx[-2:]
        return [non_empty_idx[0], non_empty_idx[-1]]

    edge_counter: Counter = Counter()
    edge_examples: Dict[str, str] = {}
    for p in raw_pages:
        lines = p["text"].splitlines()
        ne = [i for i, ln in enumerate(lines) if ln.strip()]
        candidates = set()
        for idx in edge_indices(ne):
            ln = lines[idx].strip()
            if len(ln) <= 110:
                k = norm_edge_line(ln)
                candidates.add(k)
                edge_examples.setdefault(k, ln)
        for k in candidates:
            edge_counter[k] += 1

    threshold = max(min_pages, int(len(raw_pages) * min_ratio))
    repeated_keys = {k for k, cnt in edge_counter.items() if cnt >= threshold}
    if not repeated_keys:
        return raw_pages, []

    cleaned_pages: List[Dict[str, Any]] = []
    for p in raw_pages:
        lines = p["text"].splitlines()
        ne = [i for i, ln in enumerate(lines) if ln.strip()]
        drop_indices = set()
        for idx in edge_indices(ne):
            ln = lines[idx].strip()
            if len(ln) <= 110 and norm_edge_line(ln) in repeated_keys:
                drop_indices.add(idx)
        new_text = "\n".join(ln for i, ln in enumerate(lines) if i not in drop_indices)
        cleaned_pages.append({**p, "text": new_text})

    removed_samples = [edge_examples[k] for k in sorted(repeated_keys)]
    return cleaned_pages, removed_samples


def run_ocr_for_page(pdf_path: Path, page_num: int, pages_dir: Path, cfg: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    pdftoppm = shutil.which("pdftoppm")
    tesseract = shutil.which("tesseract")
    if not pdftoppm:
        return None, None
    pages_dir.mkdir(parents=True, exist_ok=True)
    dpi = str(cfg.get("ocr_dpi", 200))
    prefix = pages_dir / f"{pdf_path.stem}_p{page_num}"
    try:
        subprocess.run(
            [pdftoppm, "-png", "-r", dpi, "-f", str(page_num), "-l", str(page_num), str(pdf_path), str(prefix)],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=45,
        )
    except Exception:
        return None, None

    png_candidates = sorted(pages_dir.glob(f"{pdf_path.stem}_p{page_num}*.png"))
    png_path = str(png_candidates[0]) if png_candidates else None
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

    # 1. Try PyMuPDF (fitz)
    try:
        import fitz  # type: ignore

        backend = "pymupdf"
        try:
            doc = fitz.open(str(path))
        except Exception as exc:
            hazards.append({"type": "corrupt_file", "file": path.name, "detail": f"PyMuPDF failed to open: {exc}"})
            return [], hazards, tables_out, meta_hints, backend

        if doc.is_encrypted:
            if not doc.authenticate(""):
                hazards.append({
                    "type": "encrypted_pdf",
                    "file": path.name,
                    "detail": "PDF is password-protected; refusing bypass per policy.",
                })
                doc.close()
                return [], hazards, tables_out, meta_hints, backend

        raw_meta = doc.metadata or {}
        meta_hints = {
            "pdf_title_hint": raw_meta.get("title") or "",
            "pdf_author_hint": raw_meta.get("author") or "",
            "pdf_subject_hint": raw_meta.get("subject") or "",
            "note": "Metadata hints only; verify against actual paper body text.",
        }

        two_col_pages: List[int] = []
        for idx, page in enumerate(doc, start=1):
            w = float(page.rect.width)
            raw_blocks = page.get_text("blocks")
            bbox_blocks = [
                (float(b[0]), float(b[1]), float(b[2]), float(b[3]), str(b[4]))
                for b in raw_blocks
                if len(b) >= 5 and isinstance(b[4], str) and b[4].strip()
            ]
            txt, is_two_col = reorder_bbox_blocks(bbox_blocks, w, cfg)
            if is_two_col:
                two_col_pages.append(idx)

            if want_tables and hasattr(page, "find_tables"):
                try:
                    tf = page.find_tables()
                    for t_idx, tb in enumerate(getattr(tf, "tables", []) or [], start=1):
                        rows = tb.extract()
                        md_grid = format_table_markdown(rows)
                        if md_grid:
                            tables_out.append({
                                "table_index": f"p{idx}_t{t_idx}",
                                "source_file": path.name,
                                "page": idx,
                                "rows": len(rows),
                                "cols": max((len(r) for r in rows), default=0),
                                "markdown": md_grid,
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
        if two_col_pages:
            hazards.append({
                "type": "two_column_layout",
                "file": path.name,
                "pages": two_col_pages,
                "detail": "Detected two-column layout; reordered zone-by-zone (left column before right) via PyMuPDF bboxes.",
            })
    except ImportError:
        pass

    # 2. Try pdfplumber
    if backend == "none":
        try:
            import pdfplumber  # type: ignore

            backend = "pdfplumber"
            try:
                two_col_pages = []
                with pdfplumber.open(str(path)) as pdf:
                    for idx, page in enumerate(pdf.pages, start=1):
                        w = float(page.width or 0)
                        words = page.extract_words() or []
                        # Check simple two-column split using word bboxes
                        left_w = [wd for wd in words if float(wd["x1"]) <= w * 0.52]
                        right_w = [wd for wd in words if float(wd["x0"]) >= w * 0.48]
                        if w > 0 and len(left_w) >= 25 and len(right_w) >= 25:
                            two_col_pages.append(idx)
                            l_txt = page.crop((0, 0, w * 0.51, page.height)).extract_text() or ""
                            r_txt = page.crop((w * 0.49, 0, w, page.height)).extract_text() or ""
                            txt = (l_txt.strip() + "\n\n" + r_txt.strip()).strip()
                        else:
                            txt = page.extract_text(layout=False) or ""

                        if want_tables:
                            try:
                                for t_idx, rows in enumerate(page.extract_tables() or [], start=1):
                                    md_grid = format_table_markdown(rows)
                                    if md_grid:
                                        tables_out.append({
                                            "table_index": f"p{idx}_t{t_idx}",
                                            "source_file": path.name,
                                            "page": idx,
                                            "rows": len(rows),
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
                if two_col_pages:
                    hazards.append({
                        "type": "two_column_layout",
                        "file": path.name,
                        "pages": two_col_pages,
                        "detail": "Detected two-column layout; cropped left/right columns via pdfplumber.",
                    })
            except Exception as exc:
                msg = str(exc).lower()
                htype = "encrypted_pdf" if "password" in msg or "encrypt" in msg else "corrupt_file"
                hazards.append({"type": htype, "file": path.name, "detail": f"pdfplumber failed: {exc}"})
                return [], hazards, tables_out, meta_hints, backend
        except ImportError:
            pass

    # 3. Try pdftotext CLI
    if backend == "none" and shutil.which("pdftotext"):
        backend = "pdftotext"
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
            htype = "encrypted_pdf" if "password" in err.lower() or "encrypt" in err.lower() else "corrupt_file"
            hazards.append({"type": htype, "file": path.name, "detail": f"pdftotext error: {err.strip()[:240]}"})
            return [], hazards, tables_out, meta_hints, backend
        except Exception as exc:
            hazards.append({"type": "corrupt_file", "file": path.name, "detail": f"pdftotext exception: {exc}"})
            return [], hazards, tables_out, meta_hints, backend

    # 4. Try pypdf / PyPDF2
    if backend == "none":
        for mod_name in ("pypdf", "PyPDF2"):
            try:
                mod = __import__(mod_name)
                backend = mod_name
                reader = mod.PdfReader(str(path))
                if getattr(reader, "is_encrypted", False):
                    hazards.append({
                        "type": "encrypted_pdf",
                        "file": path.name,
                        "detail": "PDF is encrypted; refusing bypass.",
                    })
                    return [], hazards, tables_out, meta_hints, backend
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
                return [], hazards, tables_out, meta_hints, backend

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
                    "type": "pdf_backend_unavailable",
                    "file": path.name,
                    "detail": "No PDF backend (pymupdf/pdfplumber/pdftotext/pypdf) found in environment.",
                })
        except Exception as exc:
            hazards.append({"type": "corrupt_file", "file": path.name, "detail": f"Cannot read PDF bytes: {exc}"})
        return [], hazards, tables_out, meta_hints, backend

    # 5. Scanned page OCR fallback & garbled-symbol rendering
    min_chars = int(cfg.get("scanned_page_min_meaningful_chars", 40))
    bad_cnt_th = int(cfg.get("garbled_bad_char_count_threshold", 4))
    bad_ratio_th = float(cfg.get("garbled_bad_char_ratio_threshold", 0.015))

    scanned_pages: List[int] = []
    ocr_applied: List[int] = []
    ocr_failed: List[int] = []
    for p in pages:
        if count_meaningful_chars(p["text"]) < min_chars:
            scanned_pages.append(p["page"])
            if len(ocr_applied) + len(ocr_failed) < ocr_max_pages:
                ocr_txt, png_path = run_ocr_for_page(path, p["page"], pages_dir, cfg)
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
                _, png_path = run_ocr_for_page(path, p["page"], pages_dir, cfg)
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
        text = raw_bytes.decode("utf-8")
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
    """Strip running headers/footers, then segment into sections, paragraphs P{page}.{idx}, objects, and hazards."""
    cleaned_raw, running_hf = strip_running_headers_footers(raw_pages, cfg)

    sections: List[Dict[str, Any]] = []
    paragraphs: List[Dict[str, Any]] = []
    objects: List[Dict[str, Any]] = []
    seen_objects = set()
    hazards: List[Dict[str, Any]] = []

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

                paragraphs.append({
                    "paragraph_id": pid,
                    "source_file": source_name,
                    "page": pnum,
                    "section_id": current_sec_id,
                    "section_title": current_sec_title,
                    "char_start": start_pos,
                    "char_end": end_pos,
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

    return structured_pages, sections, paragraphs, objects, hazards, running_hf


def extract_body_identifiers(pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    head_text = "\n".join(p["text"][:3000] for p in pages[:2])
    dois = sorted(set(DOI_RE.findall(head_text)))
    arxivs = sorted(set(ARXIV_RE.findall(head_text)))
    return {"dois": dois, "arxiv_ids": arxivs}


def parse_resources_yaml_subset(yaml_path: Path) -> List[Dict[str, str]]:
    """Conservative pure-stdlib parser for Harbor environment/resources.yaml."""
    if not yaml_path.exists():
        return []
    entries: List[Dict[str, str]] = []
    current: Optional[Dict[str, str]] = None
    try:
        for raw_ln in yaml_path.read_text(encoding="utf-8").splitlines():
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
            case_data = json.loads(case_path.read_text(encoding="utf-8"))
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

    # Resolve bundled files listed in environment/resources.yaml relative to its directory
    for rmanifest in discover_resources_manifests(input_dir, explicit_resources):
        base_dir = rmanifest.parent
        for entry in parse_resources_yaml_subset(rmanifest):
            resource_entries.append({**entry, "_manifest": str(rmanifest)})
            rel_p = entry.get("path", "")
            if rel_p:
                cand = Path(rel_p) if Path(rel_p).is_absolute() else (base_dir / rel_p)
                if cand.exists() and cand.is_file():
                    if cand.suffix.lower() in (PDF_EXTS | TEXT_EXTS | HTML_EXTS | DATA_EXTS):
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
        sha = sha256_prefix(path)
        tables_out: List[Dict[str, Any]] = []
        meta_hints: Dict[str, Any] = {}

        if ext in PDF_EXTS:
            raw_pages, file_hazards, tables_out, meta_hints, backend = extract_pdf(
                path, work_dir, effective_ocr_max, render_problem_pages, cfg
            )
            ftype = "pdf"
        elif ext in TEXT_EXTS or ext in HTML_EXTS or ext in DATA_EXTS:
            raw_pages, file_hazards, backend = extract_non_pdf(path, cfg)
            ftype = ext.lstrip(".") or "text"
        else:
            file_hazards = [{
                "type": "unsupported_file_format",
                "file": rel_name,
                "detail": f"Extension '{ext}' is not a directly supported text/PDF format.",
            }]
            raw_pages = []
            backend = "unsupported"
            ftype = ext.lstrip(".") or "unknown"

        if raw_pages:
            pages, sections, paragraphs, objects, struct_hazards, running_hf = build_structure_for_source(
                rel_name, raw_pages, cfg
            )
            file_hazards.extend(struct_hazards)
            identifiers = extract_body_identifiers(pages)
        else:
            pages, sections, paragraphs, objects, running_hf, identifiers = [], [], [], [], [], {"dois": [], "arxiv_ids": []}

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

    doc_index = {
        "schema_version": "1.2",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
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

    (work_dir / "doc_index.json").write_text(json.dumps(doc_index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (work_dir / "doc_outline.md").write_text(render_outline_md(doc_index), encoding="utf-8")
    return doc_index


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest scientific papers into a canonical block index.")
    parser.add_argument("--input-dir", required=True, help="Input directory containing case.json, task.md, and papers.")
    parser.add_argument("--work-dir", required=True, help="Working directory for doc_index.json and doc_outline.md.")
    parser.add_argument("--config", default=None, help="Optional path to custom parser_config.json.")
    parser.add_argument("--resources", default=None, help="Optional path to environment/resources.yaml.")
    parser.add_argument("--ocr-max-pages", type=int, default=None, help="Max scanned pages to OCR if tesseract is installed.")
    parser.add_argument("--render-problem-pages", action="store_true", help="Render PNG previews for scanned/garbled pages.")
    args = parser.parse_args()

    doc_index = ingest_directory(
        Path(args.input_dir),
        Path(args.work_dir),
        ocr_max_pages=args.ocr_max_pages,
        render_problem_pages=args.render_problem_pages,
        config_path=Path(args.config) if args.config else None,
        resources_path=Path(args.resources) if args.resources else None,
    )
    print(json.dumps({
        "status": "ok",
        "work_dir": args.work_dir,
        "sources": doc_index["stats"]["source_count"],
        "total_pages": doc_index["stats"]["total_pages"],
        "hazards": [h["type"] for h in doc_index["hazards"]],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
