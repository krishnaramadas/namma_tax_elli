"""
main.py — FastAPI backend for Nanna Tax Elli?
Endpoints:
  GET  /           → serves index.html
  GET  /ingest     → serves ingest.html (admin data ingestion)
  GET  /review     → serves review.html (human-in-the-loop review)
  GET  /wards      → list of available wards (published only)
  POST /chat       → agent loop, returns answer + chart + tool_calls
  GET  /health     → liveness check
  + all /ingest/* API endpoints (via ingest_api router)
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel

from data_loader import (
    DataNotPublishedError,
    get_budget,
    get_ward_regimes,
    get_works,
    is_budget_published,
    is_sample,
    is_works_published,
    load_data,
)
from agent import run_agent
from ingest.publish import get_published_provenance
from ingest_api import router as ingest_router

app = FastAPI(title="Nanna Tax Elli?", version="1.2.0")
app.include_router(ingest_router)


# ── Startup: load published data if present ───────────────────────────────────
@app.on_event("startup")
def startup_event():
    mode = "MOCK" if os.getenv("MOCK_MODE", "true").lower() in ("1", "true", "yes") else "OPENAI"
    try:
        works_df, _ = load_data()
        print(
            f"[OK] Nanna Tax Elli loaded -- {len(works_df)} verified works "
            f"across {works_df['ward'].nunique()} wards"
        )
    except DataNotPublishedError as exc:
        print(f"[WARN] {exc}")
    print(f"[AI] Agent mode: {mode}")


# ── Static / UI ───────────────────────────────────────────────────────────────
_UI_PATH = Path(__file__).parent / "static" / "index.html"


@app.get("/")
def serve_ui():
    return FileResponse(_UI_PATH)


# ── Health ────────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    df = get_works()
    bdf = get_budget()
    return {
        "status": "ok",
        "works_loaded": len(df) if df is not None else 0,
        "budget_loaded": len(bdf) if bdf is not None else 0,
        "works_published": is_works_published(),
        "budget_published": is_budget_published(),
        "sample_data": is_sample(),
        "mock_mode": os.getenv("MOCK_MODE", "true").lower() in ("1", "true", "yes"),
    }


# ── Wards ─────────────────────────────────────────────────────────────────────

@app.get("/wards")
def list_wards():
    df = get_works()
    if df is None:
        return {"wards": [], "published": False, "regimes": {}, "sample_data": False}
    wards = sorted(df["ward"].dropna().unique().tolist())
    return {
        "wards": wards,
        "published": True,
        "regimes": get_ward_regimes(),
        "sample_data": False,
    }


@app.get("/provenance")
def public_provenance():
    """Public read-only provenance metadata for published datasets."""
    works_prov = get_published_provenance("works")
    budget_prov = get_published_provenance("budget")
    revenue_prov = get_published_provenance("revenue")
    return {
        "works": works_prov,
        "budget": budget_prov,
        "revenue": revenue_prov,
    }


# ── Chat ──────────────────────────────────────────────────────────────────────

class ChatRequest(BaseModel):
    message: str
    ward: Optional[str] = None


class ChatResponse(BaseModel):
    answer: str
    chart: dict
    tool_calls: list
    mock_mode: bool
    sample_data: bool


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    result = run_agent(req.message, ward_context=req.ward)
    result["sample_data"] = is_sample()
    return result
