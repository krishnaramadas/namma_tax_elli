"""
tests/test_reconciliation.py — independent reconciliation tests (not using tools.py for expected values).

Checks:
1. Golden questions: expected answers computed directly via csv.DictReader from CSV,
   compared against tools.py within ±0.01 Cr.
2. GBA 2026-27 corporation budget totals vs GBA Total (20,216 Cr), reporting missing remainder.
3. FY 2024-25 paid amounts across all ward regimes + common wards vs OpenCity's published
   total of Rs 7,528 Cr (runs when data/published/works.csv is present; skips with clear note otherwise).
"""
from __future__ import annotations

import csv
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

import data_loader as dl
import tools

OPENCITY_FY2425_PUBLISHED_PAID_CR = 7528.0


def test_golden_questions_independent_csv_reconciliation(tmp_path):
    """Compute expected ward & contractor totals via raw csv.DictReader, compare with tools.py."""
    csv_path = tmp_path / "works.csv"
    rows = [
        {"ward": "Jakkur", "ward_regime": "BBMP-225", "work_description": "Road 1", "category": "road", "contractor": "Co A", "sanctioned_cr": "1.25", "paid_cr": "1.10", "year": "2024-25"},
        {"ward": "Jakkur", "ward_regime": "BBMP-225", "work_description": "Drain 1", "category": "drain", "contractor": "Co B", "sanctioned_cr": "2.40", "paid_cr": "0.00", "year": "2024-25"},
        {"ward": "Hebbal", "ward_regime": "BBMP-225", "work_description": "Road 2", "category": "road", "contractor": "Co A", "sanctioned_cr": "3.15", "paid_cr": "3.00", "year": "2024-25"},
    ]
    with csv_path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    # Independent calculation using pure csv.DictReader (not tools.py / pandas)
    with csv_path.open() as f:
        raw_rows = list(csv.DictReader(f))

    expected_jakkur_sanctioned = round(sum(float(r["sanctioned_cr"]) for r in raw_rows if r["ward"] == "Jakkur"), 2)
    expected_jakkur_paid = round(sum(float(r["paid_cr"]) for r in raw_rows if r["ward"] == "Jakkur"), 2)
    expected_coa_paid = round(sum(float(r["paid_cr"]) for r in raw_rows if r["contractor"] == "Co A"), 2)

    df = pd.read_csv(csv_path)
    with patch("tools.get_works", return_value=df):
        ws = tools.ward_summary("Jakkur")
        assert abs(ws["total_sanctioned_cr"] - expected_jakkur_sanctioned) <= 0.01
        assert abs(ws["total_paid_cr"] - expected_jakkur_paid) <= 0.01

        cl = tools.contractor_lookup("Co A")
        assert abs(cl["total_paid_cr"] - expected_coa_paid) <= 0.01


def test_gba_budget_reconciliation():
    """Reconcile corporation allocations against GBA Total in data/city_budget.csv."""
    budget_csv = Path(__file__).parent.parent / "data" / "city_budget.csv"
    assert budget_csv.exists(), "data/city_budget.csv missing"

    with budget_csv.open() as f:
        rows = list(csv.DictReader(f))

    gba_total = None
    corp_sum = 0.0
    missing = []
    for r in rows:
        name = r["corporation"].strip()
        val_str = (r["allocation_cr"] or "").strip()
        if name == "GBA Total":
            gba_total = float(val_str)
        elif val_str:
            corp_sum += float(val_str)
        else:
            missing.append(name)

    assert gba_total == 20216.43
    assert not missing, f"Missing corporations: {missing}"
    assert abs(gba_total - corp_sum) < 0.01, f"5-corp sum {corp_sum} != GBA Total {gba_total}"


def test_fy2425_paid_reconciliation_vs_opencity_7528_cr():
    """
    Reconcile sum of FY 2024-25 amounts across all ward regimes + common wards
    against OpenCity's published total of Rs 7,528 Cr, and report the difference.
    """
    pub_works = dl.PUBLISHED_DIR / "works.csv"
    if not pub_works.exists():
        pytest.skip(
            "data/published/works.csv not yet published — download real OpenCity FY 2024-25 "
            "works CSV via browser and approve via /ingest -> /review to run live reconciliation."
        )

    with pub_works.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    fy2425_rows = [r for r in rows if "2024" in str(r.get("year", ""))]
    total_gross_cr = round(sum(float(r.get("sanctioned_cr") or 0) for r in fy2425_rows), 2)
    total_nett_cr = round(sum(float(r.get("paid_cr") or 0) for r in fy2425_rows), 2)
    diff_gross = round(total_gross_cr - OPENCITY_FY2425_PUBLISHED_PAID_CR, 2)
    diff_nett = round(total_nett_cr - OPENCITY_FY2425_PUBLISHED_PAID_CR, 2)
    print(
        f"\n[RECONCILIATION] FY 2024-25 ({len(fy2425_rows)} rows): "
        f"gross(amount)={total_gross_cr} Cr (diff={diff_gross:+.2f} Cr), "
        f"nett(paid)={total_nett_cr} Cr (diff={diff_nett:+.2f} Cr) vs "
        f"OpenCity published={OPENCITY_FY2425_PUBLISHED_PAID_CR} Cr"
    )
    assert total_gross_cr > 0 and total_nett_cr > 0
    assert abs(diff_gross) < 1.0, f"Gross FY24-25 total {total_gross_cr} diverges from 7528 Cr"
