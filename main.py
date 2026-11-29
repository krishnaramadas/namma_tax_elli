"""
main.py — FastAPI backend for Nanna Tax Elli?
Endpoints:
  GET  /           → serves index.html
  GET  /ingest     → serves ingest.html (admin data ingestion)
  GET  /review     → serves review.html (human-in-the-loop review)
  GET  /wards      → list of available wards
  POST /chat       → agent loop, returns answer + chart + tool_calls
  GET  /health     → liveness check
  + all /ingest/* API endpoints (via ingest_api router)
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from data_loader import load_data, get_works, is_sample
from agent import run_agent
from ingest_api import router as ingest_router

app = FastAPI(title="Nanna Tax Elli?", version="1.1.0")
app.include_router(ingest_router)

# ── Startup: load data ────────────────────────────────────────────────────────
_works_df = None
_budget_df = None
_sample = False


@app.on_event("startup")
def startup_event():
    global _works_df, _budget_df, _sample
    _works_df, _budget_df, _sample = load_data()
    mode = "MOCK" if os.getenv("MOCK_MODE", "true").lower() in ("1", "true", "yes") else "WATSONX"
    sample_str = " (SAMPLE DATA)" if _sample else ""
    print(f"[OK] Nanna Tax Elli loaded -- {len(_works_df)} works across {_works_df['ward'].nunique()} wards{sample_str}")
    print(f"[AI] Agent mode: {mode}")


# ── Static / UI ───────────────────────────────────────────────────────────────
_UI_PATH = Path(__file__).parent / "index.html"


@app.get("/")
def serve_ui():
    return FileResponse(_UI_PATH)


# ── Health ────────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {
        "status": "ok",
        "works_loaded": len(get_works()) if _works_df is not None else 0,
        "sample_data": is_sample(),
        "mock_mode": os.getenv("MOCK_MODE", "true").lower() in ("1", "true", "yes"),
    }


# ── Wards ─────────────────────────────────────────────────────────────────────

@app.get("/wards")
def list_wards():
    df = get_works()
    wards = sorted(df["ward"].dropna().unique().tolist())
    return {"wards": wards, "sample_data": is_sample()}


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
