"""
data_loader.py — loads ONLY from data/published/ (human-verified data).

Priority:
  1. data/published/works.csv      ← only source accepted
  2. (nothing)                     ← raises DataNotPublishedError

There is NO fallback to sample or AI-generated data.
If nothing is published, tools must return a "no verified data" message.

Ward regime labels:
  BBMP-198  — pre-2020 BBMP ward list (198 wards)
  BBMP-225  — 2020 delimitation (225 wards, used in most OpenCity exports)
  BBMP-243  — proposed 2022 delimitation (not yet gazetted)
  GBA-300+  — Greater Bengaluru Authority common wards (working name)

The 'ward_regime' column is attached when the source CSV declares it;
otherwise regime is inferred as UNKNOWN and the ward is labelled accordingly.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Tuple

import pandas as pd

DATA_DIR    = Path(__file__).parent / "data"
PUBLISHED_DIR = DATA_DIR / "published"

# ── Ward-regime constants ─────────────────────────────────────────────────────
REGIME_BBMP_198 = "BBMP-198"
REGIME_BBMP_225 = "BBMP-225"
REGIME_BBMP_243 = "BBMP-243"
REGIME_GBA      = "GBA-300+"
REGIME_UNKNOWN  = "UNKNOWN"

# Known wards per regime (non-exhaustive; used for inference only)
_BBMP_198_SAMPLE = {
    "Jakkur", "Yelahanka", "Hebbal", "Vidyaranyapura", "Koramangala",
    "Indiranagar", "Jayanagar", "Rajajinagar", "Malleswaram", "Basavanagudi",
    "Shivajinagar", "Sadashivanagar", "Byatarayanapura", "Dasarahalli",
    "Yeshwantpur", "Whitefield", "Marathahalli", "Bellandur",
    "BTM Layout", "JP Nagar", "HSR Layout", "Bommanahalli",
    "Electronic City", "Sarjapur Road", "Bannerghatta Road",
}


class DataNotPublishedError(RuntimeError):
    """Raised when no human-verified data is available in data/published/."""
    pass


# ── category keyword inference ────────────────────────────────────────────────
_CATEGORY_KEYWORDS: dict[str, list[str]] = {
    "road":        ["road", "resurfac", "pothole", "carriageway", "tarring",
                    "bitumen", "widening", "median", "footpath"],
    "drain":       ["drain", "stormwater", "sewer", "desilting", "culvert", "nala"],
    "footpath":    ["footpath", "pavement", "sidewalk", "ramp", "tile"],
    "streetlight": ["streetlight", "street light", "led light", "lamp", "lighting"],
    "building":    ["building", "office", "school", "hall", "community centre",
                    "centre", "renovation"],
    "park":        ["park", "garden", "lake", "beautif", "play"],
}


def _infer_category(description: str) -> str:
    desc_lower = description.lower()
    for cat, keywords in _CATEGORY_KEYWORDS.items():
        if any(kw in desc_lower for kw in keywords):
            return cat
    return "other"


# ── column-name normalisation ─────────────────────────────────────────────────
_COL_MAP: dict[str, str] = {
    "ward": "ward", "ward_name": "ward", "ward name": "ward", "ward no": "ward",
    "work_description": "work_description", "work description": "work_description",
    "name of work": "work_description", "work name": "work_description",
    "description": "work_description",
    "category": "category", "work_category": "category",
    "contractor": "contractor", "agency": "contractor", "firm": "contractor",
    "contractor name": "contractor",
    "sanctioned_cr": "sanctioned_cr", "sanctioned amount": "sanctioned_raw",
    "estimate amount": "sanctioned_raw", "sanctioned (cr)": "sanctioned_cr",
    "sanctioned amount (lakhs)": "sanctioned_lakh", "amount sanctioned": "sanctioned_raw",
    "paid_cr": "paid_cr", "amount paid": "paid_raw", "expenditure": "paid_raw",
    "paid (cr)": "paid_cr", "paid amount (lakhs)": "paid_lakh",
    "expenditure (lakhs)": "paid_lakh", "bill paid": "paid_raw",
    "year": "year", "financial year": "year", "fy": "year",
    "ward_regime": "ward_regime",
}


def _normalise_columns(df: pd.DataFrame) -> pd.DataFrame:
    df.columns = [c.strip().lower() for c in df.columns]
    return df.rename(columns=_COL_MAP)


def _ensure_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Add missing canonical columns with safe defaults."""
    defaults = {
        "ward": "Unknown",
        "work_description": "",
        "category": "",
        "contractor": "Unknown",
        "sanctioned_cr": 0.0,
        "paid_cr": 0.0,
        "year": "",
        "ward_regime": REGIME_UNKNOWN,
    }
    for col, default in defaults.items():
        if col not in df.columns:
            df[col] = default

    # Convert lakhs → crore
    if "sanctioned_lakh" in df.columns:
        df["sanctioned_cr"] = pd.to_numeric(df["sanctioned_lakh"], errors="coerce") / 100
        df.drop(columns=["sanctioned_lakh"], inplace=True)
    if "paid_lakh" in df.columns:
        df["paid_cr"] = pd.to_numeric(df["paid_lakh"], errors="coerce") / 100
        df.drop(columns=["paid_lakh"], inplace=True)

    # Convert raw rupees → crore (heuristic)
    for raw_col, cr_col in [("sanctioned_raw", "sanctioned_cr"), ("paid_raw", "paid_cr")]:
        if raw_col in df.columns and cr_col not in df.columns:
            vals = pd.to_numeric(df[raw_col], errors="coerce")
            df[cr_col] = vals / 1e7 if (vals.max(skipna=True) or 0) > 10_000 else vals
        if raw_col in df.columns:
            df.drop(columns=[raw_col], inplace=True)

    # Infer category from description where missing
    df["category"] = df["category"].fillna("").astype(str)
    df["work_description"] = df["work_description"].fillna("").astype(str)
    mask = df["category"].str.strip() == ""
    if mask.any():
        df.loc[mask, "category"] = df.loc[mask, "work_description"].apply(_infer_category)

    # Coerce numeric
    df["sanctioned_cr"] = pd.to_numeric(df["sanctioned_cr"], errors="coerce").fillna(0.0)
    df["paid_cr"] = pd.to_numeric(df["paid_cr"], errors="coerce").fillna(0.0)

    # Infer ward_regime where UNKNOWN
    unknown_mask = df["ward_regime"] == REGIME_UNKNOWN
    if unknown_mask.any():
        def _guess_regime(ward: str) -> str:
            if ward in _BBMP_198_SAMPLE:
                return REGIME_BBMP_198
            return REGIME_UNKNOWN
        df.loc[unknown_mask, "ward_regime"] = df.loc[unknown_mask, "ward"].apply(_guess_regime)

    canonical_cols = [
        "ward", "ward_regime", "work_description", "category",
        "contractor", "sanctioned_cr", "paid_cr", "year",
    ]
    # Keep any extra columns from the source
    extra = [c for c in df.columns if c not in canonical_cols]
    return df[canonical_cols + extra]


# ── public loader ─────────────────────────────────────────────────────────────

_works_df: pd.DataFrame | None = None
_budget_df: pd.DataFrame | None = None
_revenue_df: pd.DataFrame | None = None


def load_data() -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Load (works_df, budget_df) EXCLUSIVELY from data/published/.
    Raises DataNotPublishedError if either file is missing.
    Call is_works_published() / is_budget_published() first if you want a soft check.
    """
    global _works_df, _budget_df

    pub_works  = PUBLISHED_DIR / "works.csv"
    pub_budget = PUBLISHED_DIR / "city_budget.csv"

    if not pub_works.exists():
        raise DataNotPublishedError(
            "No verified works data published yet. "
            "An admin must upload real BBMP data via /ingest, review it, "
            "and approve it before the agent can answer ward questions."
        )

    raw = pd.read_csv(pub_works)
    raw = _normalise_columns(raw)
    _works_df = _ensure_columns(raw)

    if not pub_budget.exists():
        raise DataNotPublishedError(
            "No verified budget data published yet. "
            "Upload data/city_budget.csv via /ingest and approve it."
        )

    _budget_df = pd.read_csv(pub_budget)
    return _works_df, _budget_df


def _try_load() -> None:
    """Attempt load; store None on failure (soft path for tools)."""
    global _works_df, _budget_df
    try:
        load_data()
    except DataNotPublishedError:
        _works_df = None
        _budget_df = None


def get_works() -> pd.DataFrame | None:
    """Return published works DataFrame, or None if not yet published."""
    if _works_df is None:
        _try_load()
    return _works_df


def get_budget() -> pd.DataFrame | None:
    """Return published budget DataFrame, or None if not yet published."""
    if _budget_df is None:
        _try_load()
    return _budget_df


def get_revenue() -> pd.DataFrame | None:
    """Return published revenue DataFrame (from data/published/revenue.csv), or None."""
    global _revenue_df
    if _revenue_df is None:
        pub_rev = PUBLISHED_DIR / "revenue.csv"
        if pub_rev.exists():
            _revenue_df = pd.read_csv(pub_rev)
    return _revenue_df


def is_works_published() -> bool:
    return (PUBLISHED_DIR / "works.csv").exists()


def is_budget_published() -> bool:
    return (PUBLISHED_DIR / "city_budget.csv").exists()


def is_sample() -> bool:
    """Always False — there is no sample fallback any more."""
    return False


def get_ward_regimes() -> dict[str, list[str]]:
    """Return wards grouped by regime from loaded works data."""
    df = get_works()
    if df is None:
        return {}
    out: dict[str, list[str]] = {}
    for regime, grp in df.groupby("ward_regime"):
        out[str(regime)] = sorted(grp["ward"].unique().tolist())
    return out
