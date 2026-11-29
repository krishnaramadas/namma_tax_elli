"""tests/test_data_loader.py — published-only loader and ward regime tests."""
from __future__ import annotations

import pandas as pd
import pytest

import data_loader as dl


def test_unpublished_raises_error(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "PUBLISHED_DIR", tmp_path)
    monkeypatch.setattr(dl, "_works_df", None)
    monkeypatch.setattr(dl, "_budget_df", None)

    assert dl.is_works_published() is False
    assert dl.is_budget_published() is False
    assert dl.is_sample() is False

    with pytest.raises(dl.DataNotPublishedError):
        dl.load_data()

    assert dl.get_works() is None
    assert dl.get_budget() is None


def test_loads_only_from_published_and_preserves_regime(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "PUBLISHED_DIR", tmp_path)
    monkeypatch.setattr(dl, "_works_df", None)
    monkeypatch.setattr(dl, "_budget_df", None)

    works = pd.DataFrame([
        {
            "ward": "Jakkur",
            "ward_regime": "BBMP-225",
            "work_description": "Resurfacing main road",
            "category": "",
            "contractor": "Test Co",
            "sanctioned_cr": 1.5,
            "paid_cr": 1.2,
            "year": "2024-25",
        }
    ])
    budget = pd.DataFrame([
        {"corporation": "GBA Total", "allocation_cr": 20216.0},
    ])
    works.to_csv(tmp_path / "works.csv", index=False)
    budget.to_csv(tmp_path / "city_budget.csv", index=False)

    wdf, bdf = dl.load_data()
    assert len(wdf) == 1
    assert wdf.iloc[0]["ward_regime"] == "BBMP-225"
    assert wdf.iloc[0]["category"] == "road"
    assert len(bdf) == 1
    assert dl.is_sample() is False
