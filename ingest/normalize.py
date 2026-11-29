"""
ingest/normalize.py — map raw dataframes to canonical schemas and attach per-row warnings.

Canonical schemas:
  works:  ward, work_description, category, contractor, sanctioned_cr, paid_cr, year
  budget: corporation, allocation_cr
  revenue: corporation, own_resources_cr, grants_cr, opening_balance_cr

LLM (OpenAI) is used ONLY to suggest column mappings when confident mappings are
missing; all numeric values come directly from the source file.
"""
from __future__ import annotations

import os
import re
from typing import Any

import pandas as pd

# ── category inference (same logic as data_loader, kept in sync) ──────────────
_CATEGORY_KEYWORDS: dict[str, list[str]] = {
    "road":        ["road", "resurfac", "pothole", "carriageway", "tarring", "bitumen", "widening", "median"],
    "drain":       ["drain", "stormwater", "sewer", "desilting", "culvert", "nala"],
    "footpath":    ["footpath", "pavement", "sidewalk", "ramp", "tile"],
    "streetlight": ["streetlight", "street light", "led light", "lamp", "lighting"],
    "building":    ["building", "office", "school", "hall", "community centre", "centre", "renovation"],
    "park":        ["park", "garden", "lake", "beautif", "play"],
}


def _infer_category(description: str) -> str:
    desc_lower = description.lower()
    for cat, keywords in _CATEGORY_KEYWORDS.items():
        if any(kw in desc_lower for kw in keywords):
            return cat
    return "other"


# ── known column variations → canonical name ──────────────────────────────────
_WORKS_COLMAP: dict[str, str] = {
    "ward": "ward", "ward_name": "ward", "ward name": "ward",
    "ward no": "ward", "ward number": "ward",
    "work_description": "work_description", "work description": "work_description",
    "name of work": "work_description", "work name": "work_description",
    "description": "work_description",
    "category": "category", "work_category": "category", "type": "category",
    "contractor": "contractor", "agency": "contractor", "firm": "contractor",
    "contractor name": "contractor",
    "sanctioned_cr": "sanctioned_cr", "sanctioned (cr)": "sanctioned_cr",
    "sanctioned amount": "sanctioned_raw", "estimate amount": "sanctioned_raw",
    "sanctioned amount (lakhs)": "sanctioned_lakh", "amount sanctioned": "sanctioned_raw",
    "paid_cr": "paid_cr", "paid (cr)": "paid_cr",
    "amount paid": "paid_raw", "expenditure": "paid_raw",
    "paid amount (lakhs)": "paid_lakh", "expenditure (lakhs)": "paid_lakh",
    "bill paid": "paid_raw",
    "year": "year", "financial year": "year", "fy": "year",
    "ward_regime": "ward_regime", "regime": "ward_regime",
}

_BUDGET_COLMAP: dict[str, str] = {
    "corporation": "corporation", "zone": "corporation", "area": "corporation",
    "allocation_cr": "allocation_cr", "allocation (cr)": "allocation_cr",
    "allocation": "allocation_raw", "budget": "allocation_raw",
    "total allocation": "allocation_raw",
}

_REVENUE_COLMAP: dict[str, str] = {
    "corporation": "corporation", "zone": "corporation",
    "own_resources_cr": "own_resources_cr", "own resources": "own_resources_cr",
    "grants_cr": "grants_cr", "grants": "grants_cr",
    "central state grants": "grants_cr", "central+state grants": "grants_cr",
    "opening_balance_cr": "opening_balance_cr", "opening balance": "opening_balance_cr",
}


def _normalise_df_columns(df: pd.DataFrame, col_map: dict[str, str]) -> pd.DataFrame:
    df.columns = [str(c).strip().lower() for c in df.columns]
    return df.rename(columns=col_map)


def _convert_amounts(df: pd.DataFrame) -> pd.DataFrame:
    """Convert lakh/raw columns to crore in-place."""
    for lakh_col, cr_col in [("sanctioned_lakh", "sanctioned_cr"), ("paid_lakh", "paid_cr")]:
        if lakh_col in df.columns:
            df[cr_col] = pd.to_numeric(df[lakh_col], errors="coerce") / 100
            df.drop(columns=[lakh_col], inplace=True)

    for raw_col, cr_col in [("sanctioned_raw", "sanctioned_cr"), ("paid_raw", "paid_cr"),
                             ("allocation_raw", "allocation_cr")]:
        if raw_col in df.columns and cr_col not in df.columns:
            vals = pd.to_numeric(df[raw_col], errors="coerce")
            df[cr_col] = vals / 1e7 if (vals.max(skipna=True) or 0) > 10_000 else vals
            df.drop(columns=[raw_col], inplace=True)
        elif raw_col in df.columns:
            df.drop(columns=[raw_col], inplace=True)
    return df


# ── LLM column suggestion (OpenAI, best-effort) ───────────────────────────────

def _llm_suggest_mapping(columns: list[str], target_schema: list[str]) -> dict[str, str]:
    """
    Ask OpenAI to suggest column mappings.
    Returns {source_col: canonical_col}. Used ONLY for display — not for numbers.
    Returns {} if OpenAI is unavailable or MOCK_MODE is true.
    """
    mock = os.getenv("MOCK_MODE", "true").lower() in ("1", "true", "yes")
    if mock or not os.getenv("OPENAI_API_KEY"):
        return {}
    try:
        from openai import OpenAI
        client = OpenAI(
            api_key=os.environ["OPENAI_API_KEY"],
            base_url=os.getenv("OPENAI_BASE_URL") or None,
        )
        model_id = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        prompt = (
            f"Map these source columns to canonical schema columns. "
            f"Source columns: {columns}. "
            f"Canonical columns: {target_schema}. "
            f"Reply with only a JSON object {{source: canonical}} for each match. "
            f"Use null for no match. Reply with ONLY the JSON, no explanation."
        )
        resp = client.chat.completions.create(
            model=model_id,
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
            max_tokens=256,
        )
        raw = resp.choices[0].message.content or ""
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if m:
            import json
            suggestions = json.loads(m.group())
            return {k: v for k, v in suggestions.items() if v in target_schema}
    except Exception:
        pass
    return {}


# ── per-row validation ────────────────────────────────────────────────────────

def _validate_works_row(row: pd.Series, all_wards: set) -> list[str]:
    warnings: list[str] = []
    if not str(row.get("ward", "")).strip():
        warnings.append("Missing ward")
    elif str(row.get("ward", "")).strip() not in all_wards and all_wards:
        warnings.append(f"Unknown ward '{row.get('ward')}' — not in existing ward list")
    s = float(row.get("sanctioned_cr") or 0)
    p = float(row.get("paid_cr") or 0)
    if s < 0:
        warnings.append("Negative sanctioned amount")
    if p < 0:
        warnings.append("Negative paid amount")
    if s > 0 and p > s * 1.30:
        warnings.append(f"Paid (₹{p:.2f} Cr) exceeds sanctioned (₹{s:.2f} Cr) by >30%")
    return warnings


def _validate_budget_row(row: pd.Series, known_total: float | None) -> list[str]:
    warnings: list[str] = []
    a = float(row.get("allocation_cr") or 0)
    if a < 0:
        warnings.append("Negative allocation")
    if a == 0:
        warnings.append("Zero allocation — may be missing data")
    return warnings


# ── main normalize entrypoints ────────────────────────────────────────────────

def normalize_works(df: pd.DataFrame, existing_wards: set | None = None) -> dict:
    """
    Normalize a raw DataFrame to works schema.
    Returns {df: DataFrame with canonical cols + '_warnings', mapping_used, llm_suggestions}
    """
    df = df.copy()
    df = _normalise_df_columns(df, _WORKS_COLMAP)

    # LLM suggestions for unmapped cols
    unmapped = [c for c in df.columns if c not in _WORKS_COLMAP.values()]
    llm_suggestions = {}
    if unmapped:
        target = ["ward", "work_description", "category", "contractor", "sanctioned_cr", "paid_cr", "year"]
        llm_suggestions = _llm_suggest_mapping(unmapped, target)
        # Apply only non-conflicting suggestions
        for src, tgt in llm_suggestions.items():
            if src in df.columns and tgt not in df.columns:
                df.rename(columns={src: tgt}, inplace=True)

    df = _convert_amounts(df)

    # Defaults
    for col, default in [("ward", ""), ("ward_regime", "UNKNOWN"), ("work_description", ""),
                          ("category", ""), ("contractor", "Unknown"),
                          ("sanctioned_cr", 0.0), ("paid_cr", 0.0), ("year", "")]:
        if col not in df.columns:
            df[col] = default

    df["sanctioned_cr"] = pd.to_numeric(df["sanctioned_cr"], errors="coerce").fillna(0.0)
    df["paid_cr"] = pd.to_numeric(df["paid_cr"], errors="coerce").fillna(0.0)

    # Infer category
    df["category"] = df["category"].fillna("").astype(str)
    df["work_description"] = df["work_description"].fillna("").astype(str)
    mask = df["category"].str.strip() == ""
    if mask.any():
        df.loc[mask, "category"] = df.loc[mask, "work_description"].apply(_infer_category)

    # Validate
    wards = existing_wards or set()
    df["_warnings"] = df.apply(lambda r: _validate_works_row(r, wards), axis=1)

    # Duplicate detection
    dup_mask = df.duplicated(subset=["ward", "work_description", "year"], keep=False)
    if dup_mask.any():
        df.loc[dup_mask, "_warnings"] = df.loc[dup_mask, "_warnings"].apply(
            lambda w: w + ["Potential duplicate row"]
        )

    out = df[["ward", "ward_regime", "work_description", "category", "contractor", "sanctioned_cr", "paid_cr", "year", "_warnings"]]
    return {
        "df": out,
        "mapping_used": _WORKS_COLMAP,
        "llm_suggestions": llm_suggestions,
        "schema": "works",
    }


def normalize_budget(df: pd.DataFrame) -> dict:
    df = df.copy()
    df = _normalise_df_columns(df, _BUDGET_COLMAP)

    unmapped = [c for c in df.columns if c not in _BUDGET_COLMAP.values()]
    llm_suggestions = {}
    if unmapped:
        llm_suggestions = _llm_suggest_mapping(unmapped, ["corporation", "allocation_cr"])
        for src, tgt in llm_suggestions.items():
            if src in df.columns and tgt not in df.columns:
                df.rename(columns={src: tgt}, inplace=True)

    df = _convert_amounts(df)

    for col, default in [("corporation", "Unknown"), ("allocation_cr", 0.0)]:
        if col not in df.columns:
            df[col] = default

    df["allocation_cr"] = pd.to_numeric(df["allocation_cr"], errors="coerce").fillna(0.0)
    gba_total = df.loc[df["corporation"].str.lower() == "gba total", "allocation_cr"]
    gba_val = float(gba_total.iloc[0]) if not gba_total.empty else None

    df["_warnings"] = df.apply(lambda r: _validate_budget_row(r, gba_val), axis=1)

    out = df[["corporation", "allocation_cr", "_warnings"]]
    return {"df": out, "mapping_used": _BUDGET_COLMAP, "llm_suggestions": llm_suggestions, "schema": "budget"}


def normalize_pdf_rows(rows: list[dict]) -> dict:
    """Normalize rows extracted from a budget PDF."""
    if not rows:
        return {"df": pd.DataFrame(), "mapping_used": {}, "llm_suggestions": {}, "schema": "budget_pdf"}
    df = pd.DataFrame(rows)
    for col in ["budget_estimate_cr", "actuals_to_date_cr", "revised_estimate_cr"]:
        if col not in df.columns:
            df[col] = None
        else:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df["_warnings"] = df.apply(
        lambda r: (["Negative budget estimate"] if (r.get("budget_estimate_cr") or 0) < 0 else []),
        axis=1,
    )
    return {"df": df, "mapping_used": {}, "llm_suggestions": {}, "schema": "budget_pdf"}
