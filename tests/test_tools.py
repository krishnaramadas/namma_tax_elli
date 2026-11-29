"""tests/test_tools.py — unit tests for all 6 civic transparency tools."""
from __future__ import annotations

from unittest.mock import patch
import pandas as pd

import tools


def test_unpublished_returns_clean_messages():
    with patch("tools.get_works", return_value=None), patch("tools.get_budget", return_value=None):
        b = tools.city_budget_overview()
        assert b["found"] is False and b["published"] is False

        for fn, kw in [
            (tools.ward_summary, {"ward": "Jakkur"}),
            (tools.list_works, {"ward": "Jakkur"}),
            (tools.contractor_lookup, {"name": "ABC"}),
            (tools.flag_gaps, {"ward": "Jakkur"}),
        ]:
            r = fn(**kw)
            assert r["found"] is False and r["published"] is False
            assert "No verified ward data published yet" in r["message"]


def test_ward_regimes_never_merged_silently():
    works_df = pd.DataFrame([
        {
            "ward": "Jakkur", "ward_regime": "BBMP-198",
            "work_description": "Road A", "category": "road",
            "contractor": "Alpha", "sanctioned_cr": 1.0, "paid_cr": 0.9, "year": "2023-24",
        },
        {
            "ward": "Jakkur", "ward_regime": "BBMP-225",
            "work_description": "Road B", "category": "road",
            "contractor": "Alpha", "sanctioned_cr": 2.0, "paid_cr": 1.5, "year": "2024-25",
        },
    ])
    with patch("tools.get_works", return_value=works_df):
        ws = tools.ward_summary("Jakkur")
        assert ws["found"] is True
        assert ws["multiple_regimes"] is True
        assert len(ws["by_regime"]) == 2
        assert ws["by_regime"][0]["total_sanctioned_cr"] == 1.0
        assert ws["by_regime"][1]["total_sanctioned_cr"] == 2.0
        assert "old BBMP" in ws["by_regime"][0]["regime_label"]

        cl = tools.contractor_lookup("Alpha")
        assert cl["found"] is True
        assert len(cl["by_ward"]) == 2


def test_flag_gaps_detects_zero_payment_and_deviation():
    works_df = pd.DataFrame([
        {
            "ward": "Hebbal", "ward_regime": "BBMP-225",
            "work_description": "Unpaid hall", "category": "building",
            "contractor": "X", "sanctioned_cr": 1.0, "paid_cr": 0.0, "year": "2024-25",
        },
        {
            "ward": "Hebbal", "ward_regime": "BBMP-225",
            "work_description": "Overpaid drain", "category": "drain",
            "contractor": "Y", "sanctioned_cr": 1.0, "paid_cr": 1.5, "year": "2024-25",
        },
        {
            "ward": "Hebbal", "ward_regime": "BBMP-225",
            "work_description": "Normal road", "category": "road",
            "contractor": "Z", "sanctioned_cr": 1.0, "paid_cr": 0.95, "year": "2024-25",
        },
    ])
    with patch("tools.get_works", return_value=works_df):
        res = tools.flag_gaps("Hebbal")
        assert res["total_works_checked"] == 3
        assert res["flagged_count"] == 2


def test_city_budget_reads_published_revenue_no_hardcoding():
    assert not hasattr(tools, "_EAST_REVENUE")
    budget_df = pd.DataFrame([
        {"corporation": "GBA Total", "allocation_cr": 20216.0},
        {"corporation": "Bengaluru East", "allocation_cr": 3889.98},
    ])
    rev_df = pd.DataFrame([
        {
            "corporation": "Bengaluru East",
            "own_resources_cr": 3354.0,
            "central_state_grants_cr": 534.0,
            "opening_balance_cr": 1.58,
            "pdf_page": 12,
        }
    ])
    with patch("tools.get_budget", return_value=budget_df), patch("tools.get_revenue", return_value=rev_df):
        res = tools.city_budget_overview()
        assert res["east_revenue_split"]["own_resources_cr"] == 3354.0
        assert res["east_revenue_split"]["pdf_page"] == "12"
