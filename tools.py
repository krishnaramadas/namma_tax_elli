"""
tools.py — agent tool implementations + JSON schemas for LLM function-calling.
Each tool returns a dict that is passed back to the LLM as an observation.
"""
from __future__ import annotations

import json
from typing import Any

import pandas as pd

from data_loader import get_works, get_budget, get_revenue, is_sample

# ── gap detection threshold ───────────────────────────────────────────────────
GAP_THRESHOLD = 0.30   # 30% difference between sanctioned and paid


def _regime_label(regime: str) -> str:
    """Return a human-readable label noting old BBMP regimes vs GBA."""
    r = str(regime or "UNKNOWN").strip()
    if r.startswith("BBMP-"):
        return f"{r} (old BBMP ward boundary)"
    if r == "GBA-300+":
        return "GBA-300+ (Greater Bengaluru Authority common ward)"
    return r


def _summarize_ward_df(wdf: pd.DataFrame, ward: str, regime: str) -> dict[str, Any]:
    total_works = len(wdf)
    total_sanctioned = round(float(wdf["sanctioned_cr"].sum()), 2)
    total_paid = round(float(wdf["paid_cr"].sum()), 2)
    pct_paid = round((total_paid / total_sanctioned * 100) if total_sanctioned > 0 else 0, 1)

    cat_grp = (
        wdf.groupby("category")
        .agg(sanctioned=("sanctioned_cr", "sum"), paid=("paid_cr", "sum"), count=("work_description", "count"))
        .reset_index()
        .sort_values("sanctioned", ascending=False)
    )
    categories = [
        {
            "category": r["category"],
            "sanctioned_cr": round(float(r["sanctioned"]), 2),
            "paid_cr": round(float(r["paid"]), 2),
            "num_works": int(r["count"]),
        }
        for _, r in cat_grp.iterrows()
    ]
    return {
        "ward": ward,
        "ward_regime": regime,
        "regime_label": _regime_label(regime),
        "found": True,
        "total_works": total_works,
        "total_sanctioned_cr": total_sanctioned,
        "total_paid_cr": total_paid,
        "pct_paid": pct_paid,
        "category_breakdown": categories,
        "is_sample_works_data": is_sample(),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Tool 1: city_budget_overview
# ─────────────────────────────────────────────────────────────────────────────

_NO_WORKS_MSG = (
    "No verified ward data published yet. "
    "An admin must upload real BBMP data via /ingest, review it, and approve it."
)
_NO_BUDGET_MSG = (
    "No verified budget data published yet. "
    "An admin must upload real GBA budget data via /ingest, review it, and approve it."
)


def city_budget_overview() -> dict[str, Any]:
    """Return corporation-level allocation totals and East revenue breakdown."""
    df = get_budget()
    if df is None:
        return {
            "found": False,
            "published": False,
            "corporations": [],
            "message": _NO_BUDGET_MSG,
            "is_sample_works_data": False,
        }
    corps = []
    missing_corps = []
    for _, row in df.iterrows():
        alloc = row.get("allocation_cr")
        val = float(alloc) if pd.notna(alloc) and str(alloc).strip() != "" else None
        corps.append({
            "corporation": row["corporation"],
            "allocation_cr": val,
        })
        if val is None:
            missing_corps.append(row["corporation"])

    # Load East revenue breakdown ONLY from published revenue.csv
    rev_df = get_revenue()
    east_rev = None
    revenue_note = None
    if rev_df is not None and not rev_df.empty:
        east_rows = rev_df[rev_df["corporation"].str.lower().str.contains("east", na=False)]
        if not east_rows.empty:
            r0 = east_rows.iloc[0]
            east_rev = {
                "own_resources_cr": float(r0.get("own_resources_cr", 0)),
                "central_state_grants_cr": float(r0.get("central_state_grants_cr", r0.get("grants_cr", 0))),
                "opening_balance_cr": float(r0.get("opening_balance_cr", 0)),
                "pdf_page": str(r0.get("pdf_page", "")) if pd.notna(r0.get("pdf_page")) else "",
            }
    if east_rev is None:
        revenue_note = (
            "East revenue breakdown not yet published — upload verified revenue.csv "
            "(with pdf_page) via /ingest."
        )

    note = "GBA 2026-27 budget."
    if missing_corps:
        note += f" Missing allocation data for: {', '.join(missing_corps)}."
    if revenue_note:
        note += f" {revenue_note}"

    return {
        "found": True,
        "published": True,
        "corporations": corps,
        "east_revenue_split": east_rev,
        "note": note,
        "is_sample_works_data": is_sample(),
    }


SCHEMA_city_budget_overview = {
    "name": "city_budget_overview",
    "description": (
        "Returns the GBA 2026-27 corporation-level budget allocations for all five "
        "Bengaluru corporations plus the East revenue breakdown (own resources, grants, opening balance)."
    ),
    "parameters": {
        "type": "object",
        "properties": {},
        "required": [],
    },
}


# ─────────────────────────────────────────────────────────────────────────────
# Tool 2: ward_summary
# ─────────────────────────────────────────────────────────────────────────────

def ward_summary(ward: str, ward_regime: str | None = None) -> dict[str, Any]:
    """Summarise works in a ward: totals, % paid, top categories. Never merges regimes silently."""
    df = get_works()
    if df is None:
        return {"ward": ward, "found": False, "published": False, "message": _NO_WORKS_MSG}
    wdf = df[df["ward"].str.lower() == ward.lower()]
    if ward_regime and "ward_regime" in wdf.columns:
        wdf = wdf[wdf["ward_regime"].str.lower() == ward_regime.lower()]

    if wdf.empty:
        available = sorted(df["ward"].dropna().unique().tolist())
        return {
            "ward": ward,
            "found": False,
            "message": f"No data for ward '{ward}'.",
            "available_wards": available,
        }

    regimes = sorted(wdf["ward_regime"].fillna("UNKNOWN").unique().tolist()) if "ward_regime" in wdf.columns else ["UNKNOWN"]
    if len(regimes) == 1:
        return _summarize_ward_df(wdf, ward, regimes[0])

    # Multiple regimes share this ward name — return each regime separately (never merge silently)
    by_regime = [
        _summarize_ward_df(wdf[wdf["ward_regime"] == reg], ward, reg)
        for reg in regimes
    ]
    return {
        "ward": ward,
        "found": True,
        "multiple_regimes": True,
        "ward_regimes": regimes,
        "message": (
            f"Ward '{ward}' appears in multiple ward regimes ({', '.join(regimes)}). "
            "Showing each regime separately — never merged."
        ),
        "by_regime": by_regime,
        "is_sample_works_data": is_sample(),
    }


SCHEMA_ward_summary = {
    "name": "ward_summary",
    "description": (
        "Returns a summary for a specific Bengaluru ward: total sanctioned vs paid (in crore), "
        "% utilisation, number of works, and breakdown by category (road, drain, footpath, etc.)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "ward": {
                "type": "string",
                "description": "Name of the BBMP ward, e.g. 'Jakkur', 'Hebbal', 'Yelahanka'.",
            }
        },
        "required": ["ward"],
    },
}


# ─────────────────────────────────────────────────────────────────────────────
# Tool 3: list_works
# ─────────────────────────────────────────────────────────────────────────────

def list_works(ward: str, category: str | None = None, limit: int = 10) -> dict[str, Any]:
    """List individual works for a ward, optionally filtered by category."""
    df = get_works()
    if df is None:
        return {"ward": ward, "category": category, "found": False, "published": False, "works": [], "message": _NO_WORKS_MSG}
    wdf = df[df["ward"].str.lower() == ward.lower()]

    if category:
        wdf = wdf[wdf["category"].str.lower() == category.lower()]

    if wdf.empty:
        return {
            "ward": ward,
            "category": category,
            "found": False,
            "works": [],
            "message": f"No works found for ward='{ward}' category='{category}'.",
        }

    top = wdf.sort_values("sanctioned_cr", ascending=False).head(limit)
    works = []
    for _, r in top.iterrows():
        works.append({
            "ward_regime": str(r.get("ward_regime", "UNKNOWN")),
            "description": r["work_description"],
            "category": r["category"],
            "contractor": r["contractor"],
            "sanctioned_cr": round(r["sanctioned_cr"], 2),
            "paid_cr": round(r["paid_cr"], 2),
            "year": str(r["year"]),
        })

    regimes = sorted(wdf["ward_regime"].fillna("UNKNOWN").unique().tolist()) if "ward_regime" in wdf.columns else ["UNKNOWN"]
    return {
        "ward": ward,
        "ward_regimes": regimes,
        "regime_labels": [_regime_label(reg) for reg in regimes],
        "category": category,
        "found": True,
        "total_matching": len(wdf),
        "showing": len(works),
        "works": works,
        "is_sample_works_data": is_sample(),
    }


SCHEMA_list_works = {
    "name": "list_works",
    "description": (
        "Lists individual works/projects in a ward from the BBMP works register. "
        "Optionally filter by category (road, drain, footpath, streetlight, building, park, other). "
        "Returns up to `limit` works sorted by sanctioned amount."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "ward": {
                "type": "string",
                "description": "Name of the ward.",
            },
            "category": {
                "type": "string",
                "description": "Optional category filter: road | drain | footpath | streetlight | building | park | other.",
                "enum": ["road", "drain", "footpath", "streetlight", "building", "park", "other"],
            },
            "limit": {
                "type": "integer",
                "description": "Max number of works to return (default 10).",
                "default": 10,
            },
        },
        "required": ["ward"],
    },
}


# ─────────────────────────────────────────────────────────────────────────────
# Tool 4: contractor_lookup
# ─────────────────────────────────────────────────────────────────────────────

def contractor_lookup(name: str) -> dict[str, Any]:
    """Look up all works for a contractor and total paid."""
    df = get_works()
    if df is None:
        return {"contractor": name, "found": False, "published": False, "message": _NO_WORKS_MSG}
    cdf = df[df["contractor"].str.lower().str.contains(name.lower(), na=False)]

    if cdf.empty:
        all_contractors = sorted(df["contractor"].dropna().unique().tolist())
        return {
            "contractor": name,
            "found": False,
            "message": f"No contractor matching '{name}' found.",
            "available_contractors": all_contractors,
        }

    total_sanctioned = round(cdf["sanctioned_cr"].sum(), 2)
    total_paid = round(cdf["paid_cr"].sum(), 2)
    pct_paid = round((total_paid / total_sanctioned * 100) if total_sanctioned > 0 else 0, 1)

    if "ward_regime" not in cdf.columns:
        cdf = cdf.copy()
        cdf["ward_regime"] = "UNKNOWN"
    ward_summary_df = (
        cdf.groupby(["ward", "ward_regime"])
        .agg(sanctioned=("sanctioned_cr", "sum"), paid=("paid_cr", "sum"), works=("work_description", "count"))
        .reset_index()
        .sort_values("sanctioned", ascending=False)
    )

    wards = []
    for _, r in ward_summary_df.iterrows():
        wards.append({
            "ward": r["ward"],
            "ward_regime": str(r["ward_regime"]),
            "regime_label": _regime_label(str(r["ward_regime"])),
            "sanctioned_cr": round(r["sanctioned"], 2),
            "paid_cr": round(r["paid"], 2),
            "num_works": int(r["works"]),
        })

    works_list = cdf.sort_values("sanctioned_cr", ascending=False).head(10)
    works = []
    for _, r in works_list.iterrows():
        works.append({
            "ward": r["ward"],
            "description": r["work_description"],
            "category": r["category"],
            "sanctioned_cr": round(r["sanctioned_cr"], 2),
            "paid_cr": round(r["paid_cr"], 2),
            "year": str(r["year"]),
        })

    return {
        "contractor": name,
        "found": True,
        "total_works": len(cdf),
        "total_sanctioned_cr": total_sanctioned,
        "total_paid_cr": total_paid,
        "pct_paid": pct_paid,
        "by_ward": wards,
        "top_works": works,
        "is_sample_works_data": is_sample(),
    }


SCHEMA_contractor_lookup = {
    "name": "contractor_lookup",
    "description": (
        "Looks up all works assigned to a contractor across all wards. "
        "Returns total sanctioned, total paid, and a ward-wise breakdown."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "Contractor name or partial name to search for.",
            }
        },
        "required": ["name"],
    },
}


# ─────────────────────────────────────────────────────────────────────────────
# Tool 5: flag_gaps
# ─────────────────────────────────────────────────────────────────────────────

def flag_gaps(ward: str) -> dict[str, Any]:
    """Find works where paid deviates >30% from sanctioned, or sanctioned but unpaid."""
    df = get_works()
    if df is None:
        return {"ward": ward, "found": False, "published": False, "flagged_works": [], "message": _NO_WORKS_MSG}
    wdf = df[df["ward"].str.lower() == ward.lower()]

    if wdf.empty:
        return {
            "ward": ward,
            "found": False,
            "flagged_works": [],
            "message": f"No data for ward '{ward}'.",
        }

    flagged = []
    for _, r in wdf.iterrows():
        s = r["sanctioned_cr"]
        p = r["paid_cr"]

        reason = None
        if s > 0 and p == 0:
            reason = "Sanctioned but no payment recorded — worth reviewing"
        elif s > 0:
            diff_pct = abs(s - p) / s * 100
            if diff_pct > GAP_THRESHOLD * 100:
                reason = f"Payment differs by {round(diff_pct, 1)}% from sanctioned amount — worth reviewing"

        if reason:
            flagged.append({
                "ward_regime": str(r.get("ward_regime", "UNKNOWN")),
                "description": r["work_description"],
                "category": r["category"],
                "contractor": r["contractor"],
                "sanctioned_cr": round(s, 2),
                "paid_cr": round(p, 2),
                "year": str(r["year"]),
                "note": reason,
            })

    regimes = sorted(wdf["ward_regime"].fillna("UNKNOWN").unique().tolist()) if "ward_regime" in wdf.columns else ["UNKNOWN"]
    return {
        "ward": ward,
        "ward_regimes": regimes,
        "regime_labels": [_regime_label(reg) for reg in regimes],
        "found": True,
        "total_works_checked": len(wdf),
        "flagged_count": len(flagged),
        "flagged_works": flagged,
        "threshold_used": f">{int(GAP_THRESHOLD * 100)}% deviation or zero payment",
        "is_sample_works_data": is_sample(),
    }


SCHEMA_flag_gaps = {
    "name": "flag_gaps",
    "description": (
        "Flags works in a ward where the paid amount deviates by more than 30% from the sanctioned amount, "
        "or where works have been sanctioned but zero payment is recorded. "
        "Results are labelled 'worth reviewing' and are NOT accusations of wrongdoing."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "ward": {
                "type": "string",
                "description": "Name of the ward to check.",
            }
        },
        "required": ["ward"],
    },
}


# ─────────────────────────────────────────────────────────────────────────────
# Tool 6: data_freshness
# ─────────────────────────────────────────────────────────────────────────────

def data_freshness() -> dict[str, Any]:
    """Return which datasets are loaded, when fetched, and verified by whom."""
    from pathlib import Path
    from data_loader import PUBLISHED_DIR

    schemas = ["works", "budget", "revenue", "budget_pdf"]
    schema_files = {
        "works":      "works.csv",
        "budget":     "city_budget.csv",
        "revenue":    "revenue.csv",
        "budget_pdf": "budget_functions.csv",
    }
    datasets = []
    for schema, fname in schema_files.items():
        pub_file = PUBLISHED_DIR / fname
        prov_file = PUBLISHED_DIR / (fname + ".provenance.json")
        entry: dict[str, Any] = {
            "schema": schema,
            "file": fname,
            "published": pub_file.exists(),
        }
        if prov_file.exists():
            try:
                import json
                prov = json.loads(prov_file.read_text())
                entry.update({
                    "source_name": prov.get("source_name", ""),
                    "source_url": prov.get("source_url", ""),
                    "fetched_at": prov.get("fetched_at", ""),
                    "reviewer": prov.get("reviewer", ""),
                    "published_at": prov.get("published_at", ""),
                    "rows": prov.get("rows_published", 0),
                })
            except Exception:
                pass
        elif pub_file.exists():
            entry["note"] = "Published but no provenance metadata"
        else:
            entry["note"] = "Not yet published — using sample/default data"
        datasets.append(entry)

    # Note which schemas would cover unanswered needs
    suggestions = {
        "kppp_tenders": "KPPP tender data not loaded — an admin can upload a KPPP export via /review",
        "mahiti_kanaja": "Mahiti Kanaja data not loaded — an admin can upload an export via /review",
    }
    return {
        "datasets": datasets,
        "suggestions": suggestions,
        "is_sample_works_data": is_sample(),
    }


SCHEMA_data_freshness = {
    "name": "data_freshness",
    "description": (
        "Returns which datasets are currently loaded in the agent, when they were fetched, "
        "and which human reviewer verified them. Use this when the user asks about data sources, "
        "data freshness, or when the agent needs to explain what data is available."
    ),
    "parameters": {
        "type": "object",
        "properties": {},
        "required": [],
    },
}


# ── registry ──────────────────────────────────────────────────────────────────

TOOLS: dict[str, Any] = {
    "city_budget_overview": city_budget_overview,
    "ward_summary": ward_summary,
    "list_works": list_works,
    "contractor_lookup": contractor_lookup,
    "flag_gaps": flag_gaps,
    "data_freshness": data_freshness,
}

SCHEMAS: list[dict] = [
    SCHEMA_city_budget_overview,
    SCHEMA_ward_summary,
    SCHEMA_list_works,
    SCHEMA_contractor_lookup,
    SCHEMA_flag_gaps,
    SCHEMA_data_freshness,
]


def call_tool(name: str, args: dict) -> dict:
    """Dispatch a tool call by name with args dict."""
    fn = TOOLS.get(name)
    if fn is None:
        return {"error": f"Unknown tool: {name}"}
    return fn(**args)
