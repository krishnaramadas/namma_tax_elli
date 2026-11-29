"""
connectors/budget_pdf.py — extract Function Wise Abstract and Financial Position tables
from GBA corporation budget book PDFs using pdfplumber.

Returns rows: {corporation, function, budget_estimate_cr, actuals_to_date_cr,
               revised_estimate_cr, page_number, raw_unit}
Converts Rs lakhs → crore.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

# pdfplumber is optional — if not installed, extraction returns an error message
try:
    import pdfplumber
    _PDF_AVAILABLE = True
except ImportError:
    _PDF_AVAILABLE = False

# ── amount normalisation ──────────────────────────────────────────────────────
_LAKH_PATTERNS = re.compile(r"(lakh|lakhs|lacs?)", re.I)
_CRORE_PATTERNS = re.compile(r"(crore|cr\.?)", re.I)

# Column header keywords
_BUDGET_COLS = {
    "budget_estimate_cr": ["budget estimate", "b.e.", "be ", "budget est"],
    "actuals_to_date_cr": ["actual", "actuals", "expenditure", "spent"],
    "revised_estimate_cr": ["revised estimate", "r.e.", "re "],
    "function": ["function", "head of account", "description", "particulars"],
    "corporation": ["corporation", "zone", "area"],
}


def _to_crore(val: str, unit_hint: str) -> float | None:
    """Parse a number string and convert to crore based on unit hint."""
    if not val:
        return None
    cleaned = val.replace(",", "").strip()
    try:
        num = float(cleaned)
    except ValueError:
        return None
    if _LAKH_PATTERNS.search(unit_hint):
        return round(num / 100, 4)
    return round(num, 4)   # already crore


def _detect_unit(header_text: str) -> str:
    """Detect unit from header text: 'lakhs', 'crore', or 'unknown'."""
    if _LAKH_PATTERNS.search(header_text):
        return "lakhs"
    if _CRORE_PATTERNS.search(header_text):
        return "crore"
    return "unknown"


def _match_col(header: str, mapping: dict[str, list[str]]) -> str | None:
    """Match a column header string to a canonical field name."""
    h = header.lower().strip()
    for field, keywords in mapping.items():
        if any(kw in h for kw in keywords):
            return field
    return None


def _extract_table_rows(table: list[list], page_num: int, unit: str, corp_name: str) -> list[dict]:
    """
    Given a raw pdfplumber table (list of rows, first row = headers),
    map columns and extract rows.
    """
    if not table or len(table) < 2:
        return []

    headers = [str(h or "").lower().strip() for h in table[0]]
    col_map: dict[int, str] = {}
    for i, h in enumerate(headers):
        field = _match_col(h, _BUDGET_COLS)
        if field:
            col_map[i] = field

    rows = []
    for raw_row in table[1:]:
        if not raw_row or all(c is None or str(c).strip() == "" for c in raw_row):
            continue
        row: dict[str, Any] = {
            "corporation": corp_name,
            "function": "",
            "budget_estimate_cr": None,
            "actuals_to_date_cr": None,
            "revised_estimate_cr": None,
            "page_number": page_num,
            "raw_unit": unit,
        }
        for i, val in enumerate(raw_row):
            if i not in col_map:
                continue
            field = col_map[i]
            sv = str(val or "").strip()
            if field == "function":
                row["function"] = sv
            elif field == "corporation":
                row["corporation"] = sv or corp_name
            else:
                row[field] = _to_crore(sv, unit)

        # Skip completely empty / header-like rows
        if not row["function"] and all(
            row[f] is None for f in ["budget_estimate_cr", "actuals_to_date_cr", "revised_estimate_cr"]
        ):
            continue
        rows.append(row)
    return rows


# ── section-title patterns that indicate a relevant table ────────────────────
_RELEVANT_HEADINGS = re.compile(
    r"(function.?wise.?abstract|financial position|receipt.?and.?payment|"
    r"budget.?estimate|corporation.?total|zone.?wise)",
    re.I,
)


def extract_budget_tables(pdf_path: str, corporation_name: str = "Unknown") -> dict:
    """
    Extract all relevant tables from a budget PDF.
    Returns {rows: list[dict], pages_scanned: int, tables_found: int, error: str|None}
    """
    if not _PDF_AVAILABLE:
        return {
            "rows": [],
            "pages_scanned": 0,
            "tables_found": 0,
            "error": "pdfplumber not installed. Run: pip install pdfplumber",
        }

    path = Path(pdf_path)
    if not path.exists():
        return {"rows": [], "pages_scanned": 0, "tables_found": 0, "error": f"File not found: {pdf_path}"}

    all_rows: list[dict] = []
    pages_scanned = 0
    tables_found = 0
    global_unit = "unknown"

    try:
        with pdfplumber.open(str(path)) as pdf:
            pages_scanned = len(pdf.pages)
            for page in pdf.pages:
                page_num = page.page_number
                text = page.extract_text() or ""

                # Detect unit from page text
                page_unit = _detect_unit(text)
                if page_unit != "unknown":
                    global_unit = page_unit

                # Only process pages that look relevant
                if not _RELEVANT_HEADINGS.search(text) and not page.extract_tables():
                    continue

                tables = page.extract_tables()
                for tbl in tables:
                    if not tbl:
                        continue
                    tables_found += 1
                    unit = page_unit if page_unit != "unknown" else global_unit
                    rows = _extract_table_rows(tbl, page_num, unit, corporation_name)
                    all_rows.extend(rows)

    except Exception as exc:
        return {
            "rows": all_rows,
            "pages_scanned": pages_scanned,
            "tables_found": tables_found,
            "error": str(exc),
        }

    return {
        "rows": all_rows,
        "pages_scanned": pages_scanned,
        "tables_found": tables_found,
        "error": None,
    }
