"""
data_loader.py — loads works.csv (or works_sample.csv) and city_budget.csv into pandas DataFrames.
Handles flexible column names from OpenCity exports. Normalises to canonical schema.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Tuple

import pandas as pd

DATA_DIR = Path(__file__).parent / "data"
PUBLISHED_DIR = Path(__file__).parent / "data" / "published"

# ── category keyword inference ────────────────────────────────────────────────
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


# ── column-name normalisation ─────────────────────────────────────────────────
# Maps common OpenCity / BBMP export column variations → canonical name
_COL_MAP: dict[str, str] = {
    # ward
    "ward": "ward", "ward_name": "ward", "ward name": "ward", "ward no": "ward",
    # description
    "work_description": "work_description", "work description": "work_description",
    "name of work": "work_description", "work name": "work_description",
    "description": "work_description",
    # category
    "category": "category", "work_category": "category",
    # contractor
    "contractor": "contractor", "agency": "contractor", "firm": "contractor",
    "contractor name": "contractor",
    # sanctioned
    "sanctioned_cr": "sanctioned_cr", "sanctioned amount": "sanctioned_raw",
    "estimate amount": "sanctioned_raw", "sanctioned (cr)": "sanctioned_cr",
    "sanctioned amount (lakhs)": "sanctioned_lakh", "amount sanctioned": "sanctioned_raw",
    # paid
    "paid_cr": "paid_cr", "amount paid": "paid_raw", "expenditure": "paid_raw",
    "paid (cr)": "paid_cr", "paid amount (lakhs)": "paid_lakh",
    "expenditure (lakhs)": "paid_lakh", "bill paid": "paid_raw",
    # year
    "year": "year", "financial year": "year", "fy": "year",
}


def _normalise_columns(df: pd.DataFrame) -> pd.DataFrame:
    df.columns = [c.strip().lower() for c in df.columns]
    df = df.rename(columns=_COL_MAP)

    # Convert lakhs → crore
    if "sanctioned_lakh" in df.columns:
        df["sanctioned_cr"] = pd.to_numeric(df["sanctioned_lakh"], errors="coerce") / 100
    if "paid_lakh" in df.columns:
        df["paid_cr"] = pd.to_numeric(df["paid_lakh"], errors="coerce") / 100

    # Convert raw rupees → crore (heuristic: if max value > 10_000, assume rupees)
    for raw_col, cr_col in [("sanctioned_raw", "sanctioned_cr"), ("paid_raw", "paid_cr")]:
        if raw_col in df.columns and cr_col not in df.columns:
            vals = pd.to_numeric(df[raw_col], errors="coerce")
            df[cr_col] = vals / 1e7 if vals.max(skipna=True) > 10_000 else vals
        elif raw_col in df.columns:
            df = df.drop(columns=[raw_col])

    return df


def _ensure_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Add missing canonical columns with sensible defaults."""
    defaults = {
        "ward": "Unknown",
        "work_description": "",
        "category": "",
        "contractor": "Unknown",
        "sanctioned_cr": 0.0,
        "paid_cr": 0.0,
        "year": "",
    }
    for col, default in defaults.items():
        if col not in df.columns:
            df[col] = default

    # Infer category from description where missing
    mask = df["category"].str.strip() == ""
    if mask.any():
        df.loc[mask, "category"] = df.loc[mask, "work_description"].apply(_infer_category)

    # Coerce numeric
    df["sanctioned_cr"] = pd.to_numeric(df["sanctioned_cr"], errors="coerce").fillna(0.0)
    df["paid_cr"] = pd.to_numeric(df["paid_cr"], errors="coerce").fillna(0.0)

    return df[["ward", "work_description", "category", "contractor", "sanctioned_cr", "paid_cr", "year"]]


# ── public loader ─────────────────────────────────────────────────────────────

_works_df: pd.DataFrame | None = None
_budget_df: pd.DataFrame | None = None
_using_sample: bool = False


def load_data() -> Tuple[pd.DataFrame, pd.DataFrame, bool]:
    """Load (works_df, budget_df, is_sample). Called once at startup.
    Priority: /data/published/ > /data/works.csv > /data/works_sample.csv
    """
    global _works_df, _budget_df, _using_sample

    # Prefer human-verified published data
    pub_works = PUBLISHED_DIR / "works.csv"
    real_works = DATA_DIR / "works.csv"
    sample_works = DATA_DIR / "works_sample.csv"

    if pub_works.exists():
        raw = pd.read_csv(pub_works)
        _using_sample = False
    elif real_works.exists():
        raw = pd.read_csv(real_works)
        _using_sample = False
    else:
        raw = pd.read_csv(sample_works)
        _using_sample = True

    raw = _normalise_columns(raw)
    _works_df = _ensure_columns(raw)

    # Budget file: prefer published
    pub_budget = PUBLISHED_DIR / "city_budget.csv"
    budget_path = pub_budget if pub_budget.exists() else DATA_DIR / "city_budget.csv"
    _budget_df = pd.read_csv(budget_path)

    return _works_df, _budget_df, _using_sample


def get_works() -> pd.DataFrame:
    if _works_df is None:
        load_data()
    return _works_df


def get_budget() -> pd.DataFrame:
    if _budget_df is None:
        load_data()
    return _budget_df


def is_sample() -> bool:
    return _using_sample
