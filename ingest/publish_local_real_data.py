"""
ingest/publish_local_real_data.py — Stage and publish real OpenCity BBMP work orders
and GBA 2026-27 budget/revenue data from the local `budget/` folder through the
human-reviewed staging -> publish pipeline (with SHA256 checksums, provenance, and audit log).
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pandas as pd

from ingest.normalize import _infer_category
from ingest.publish import publish_batch
from ingest.staging import stage_batch

ROOT = Path(__file__).parent.parent
BUDGET_DIR = ROOT / "budget"

_HTML_PREFIX_RE = re.compile(r"^[^<]*</a>\s*")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_bbmp198_ward_map() -> dict[str, str]:
    """Load Ward Number -> Ward Name mapping from 0a5cdb69...csv."""
    p = BUDGET_DIR / "0a5cdb69-09e4-4210-9360-12b973a02f2e.csv"
    if not p.exists():
        return {}
    df = pd.read_csv(p)
    mapping: dict[str, str] = {}
    for _, r in df.iterrows():
        num = r.get("Ward Number")
        name = str(r.get("Ward Name", "")).strip()
        if pd.notna(num) and name:
            try:
                mapping[str(int(float(num)))] = name
            except (ValueError, TypeError):
                continue
    return mapping


def _parse_work_orders_csv(path: Path, regime: str, year: str, ward_map: dict[str, str]) -> pd.DataFrame:
    df = pd.read_csv(path)
    ward_col = "ward" if "ward" in df.columns else ("Ward" if "Ward" in df.columns else "Ward No")

    wards: list[str] = []
    for raw_w in df[ward_col]:
        s = str(raw_w).strip()
        if s.endswith(".0"):
            s = s[:-2]
        if regime == "BBMP-198" and s in ward_map:
            wards.append(ward_map[s])
        elif s.isdigit():
            wards.append(f"Ward {s}")
        else:
            wards.append(s or "Unknown")

    descs = [
        _HTML_PREFIX_RE.sub("", str(x or "")).strip()
        for x in df["wodetails"]
    ]
    contractors = [str(x or "Unknown").strip() for x in df["contractor"]]
    sanctioned_cr = pd.to_numeric(df["amount"], errors="coerce").fillna(0.0) / 1e7
    paid_cr = pd.to_numeric(df["nett"], errors="coerce").fillna(0.0) / 1e7

    out = pd.DataFrame({
        "ward": wards,
        "ward_regime": regime,
        "work_description": descs,
        "category": [_infer_category(d) for d in descs],
        "contractor": contractors,
        "sanctioned_cr": sanctioned_cr.round(6),
        "paid_cr": paid_cr.round(6),
        "year": year,
    })
    return out


def build_and_publish(reviewer: str = "Arjun (verified local budget/)") -> None:
    ward_map = _load_bbmp198_ward_map()

    # 1. Works: FY 2024-25 + FY 2025-26 across all ward regimes
    sources = [
        ("5cfd015d-cc0b-4526-b6e2-e547e740345a.csv", "BBMP-198", "2024-25"),
        ("7b43174d-fa07-46f5-b27b-e7b6ccb1a4bd.csv", "BBMP-225", "2024-25"),
        ("c57cb808-16cc-4dc7-87e1-4ec55ae58dd3.csv", "BBMP-243", "2024-25"),
        ("bbmp-2025-26-198-wards-work-orders.csv", "BBMP-198", "2025-26"),
        ("bbmp-2025-26-225-wards-work-orders.csv", "BBMP-225", "2025-26"),
        ("bbmp-2025-26-243-wards-work-orders.csv", "BBMP-243", "2025-26"),
        ("bbmp-2025-26-common-wards-work-orders.csv", "GBA-COMMON", "2025-26"),
    ]
    frames = []
    checksums = []
    for fname, regime, year in sources:
        p = BUDGET_DIR / fname
        if p.exists():
            frames.append(_parse_work_orders_csv(p, regime, year, ward_map))
            checksums.append(f"{fname}:{_sha256_file(p)[:12]}")

    works_df = pd.concat(frames, ignore_index=True)
    works_batch = stage_batch(
        df=works_df,
        source_name="OpenCity BBMP Work Orders (FY 2024-25 & 2025-26, all regimes)",
        source_url="https://data.opencity.in",
        file_path=str(BUDGET_DIR),
        checksum=";".join(checksums),
        schema="works",
        column_mapping={"amount": "sanctioned_cr (/1e7)", "nett": "paid_cr (/1e7)"},
        llm_suggestions={},
    )
    pub_w = publish_batch(works_batch["batch_id"], reviewer=reviewer, notes="Published real OpenCity BBMP work orders from budget/")
    print("Published works:", pub_w["rows_published"], "rows ->", pub_w["published_file"])

    # 2. City Budget: all 5 GBA corporations (from 1_Financial_Position of all 5 books)
    budget_path = ROOT / "data" / "city_budget.csv"
    budget_df = pd.read_csv(budget_path)
    budget_batch = stage_batch(
        df=budget_df,
        source_name="GBA 2026-27 Budget Books (BCCC, BECC, BNCC, BSCC, BWCC — 1_Financial_Position)",
        source_url="local:budget/*_full_real_arjun.xlsx",
        file_path=str(budget_path),
        checksum=_sha256_file(budget_path),
        schema="budget",
        column_mapping={},
        llm_suggestions={},
    )
    pub_b = publish_batch(budget_batch["batch_id"], reviewer=reviewer, notes="All 5 GBA corporations 2026-27 Budget Estimate Payments")
    print("Published budget:", pub_b["rows_published"], "rows ->", pub_b["published_file"])

    # 3. East Revenue: verified from BECC Budget Book 2026-27 Pages 4-5, 7-23
    rev_df = pd.DataFrame([{
        "corporation": "Bengaluru East",
        "own_resources_cr": 3354.05,
        "central_state_grants_cr": 534.37,
        "opening_balance_cr": 1.58,
        "pdf_page": "Pages 4-5, 7-23",
    }])
    rev_batch = stage_batch(
        df=rev_df,
        source_name="BECC Budget Book 2026-27 (final_book-becc_bud2627.pdf)",
        source_url="local:budget/becc_full_real_arjun.xlsx",
        file_path=str(BUDGET_DIR / "becc_full_real_arjun.xlsx"),
        checksum=_sha256_file(BUDGET_DIR / "becc_full_real_arjun.xlsx"),
        schema="revenue",
        column_mapping={},
        llm_suggestions={},
    )
    pub_r = publish_batch(rev_batch["batch_id"], reviewer=reviewer, notes="Verified against BECC Budget Book 2026-27 Pages 4-5, 7-23")
    print("Published revenue:", pub_r["rows_published"], "rows ->", pub_r["published_file"])


if __name__ == "__main__":
    build_and_publish()
