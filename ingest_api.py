"""
ingest_api.py — FastAPI router for all ingestion and review endpoints.
Mounted at /ingest and /review in main.py.

Endpoints:
  GET  /ingest              → serves ingest.html (admin search & upload page)
  GET  /review              → serves review.html (human review page)
  POST /ingest/search       → search OpenCity CKAN datasets
  POST /ingest/resources    → list resources for a dataset
  POST /ingest/fetch        → download + stage a resource
  POST /ingest/upload       → manual upload → stage
  GET  /ingest/batches      → list staged batches
  GET  /ingest/batch/{id}   → batch details + data rows
  POST /ingest/batch/{id}/edit_row  → reviewer edits a cell
  POST /ingest/batch/{id}/reject_row → reviewer rejects a row
  POST /ingest/batch/{id}/approve   → approve & publish
  POST /ingest/batch/{id}/reject    → reject batch
  POST /ingest/batch/{id}/rollback  → rollback schema
  GET  /ingest/audit        → audit log
"""
from __future__ import annotations

import io
import json
import os
import secrets
from pathlib import Path
from typing import Optional

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel

from connectors.opencity import search_datasets, list_resources, download_resource, default_queries
from connectors.manual_upload import save_upload
from ingest.normalize import normalize_works, normalize_budget
from ingest.staging import stage_batch, list_batches, get_batch, load_batch_df, save_edited_df
from ingest.publish import publish_batch, reject_batch, rollback, read_audit_log

_HERE = Path(__file__).parent / "static"
_security = HTTPBasic()


def require_admin(credentials: HTTPBasicCredentials = Depends(_security)) -> str:
    """Enforce HTTP Basic Auth on /ingest and /review endpoints."""
    expected_user = os.getenv("ADMIN_USER", "admin")
    expected_pass = os.getenv("ADMIN_PASSWORD", "")
    if not expected_pass:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Admin credentials not configured (set ADMIN_PASSWORD in .env).",
        )
    user_ok = secrets.compare_digest(credentials.username.encode("utf-8"), expected_user.encode("utf-8"))
    pass_ok = secrets.compare_digest(credentials.password.encode("utf-8"), expected_pass.encode("utf-8"))
    if not (user_ok and pass_ok):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid admin credentials",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credentials.username


router = APIRouter(dependencies=[Depends(require_admin)])


# ── Serve HTML pages ──────────────────────────────────────────────────────────

@router.get("/ingest")
def serve_ingest():
    return FileResponse(_HERE / "ingest.html")


@router.get("/review")
def serve_review():
    return FileResponse(_HERE / "review.html")


# ── OpenCity search ───────────────────────────────────────────────────────────

class SearchRequest(BaseModel):
    query: str
    rows: int = 10


@router.post("/ingest/search")
def api_search(req: SearchRequest):
    results = search_datasets(req.query, req.rows)
    return {"results": results, "default_queries": default_queries()}


@router.post("/ingest/resources")
def api_resources(payload: dict):
    dataset_id = payload.get("dataset_id", "")
    if not dataset_id:
        raise HTTPException(400, "dataset_id required")
    resources = list_resources(dataset_id)
    return {"resources": resources}


# ── Fetch & stage ─────────────────────────────────────────────────────────────

class FetchRequest(BaseModel):
    resource: dict
    dataset_title: str = ""


@router.post("/ingest/fetch")
def api_fetch(req: FetchRequest):
    """Download a CKAN resource and run it through normalize → stage."""
    dl = download_resource(req.resource)
    if dl.get("error") and not dl.get("local_path"):
        return JSONResponse({"success": False, "error": dl["error"]})

    local_path = dl["local_path"]
    fmt = req.resource.get("format", "").upper()

    try:
        df_raw, schema = _load_file(local_path, fmt)
    except Exception as exc:
        return JSONResponse({"success": False, "error": f"Could not parse file: {exc}"})

    result = _normalize_and_stage(
        df_raw=df_raw,
        schema=schema,
        source_name=req.dataset_title or req.resource.get("name", ""),
        source_url=req.resource.get("url", ""),
        file_path=local_path,
        checksum=dl.get("checksum", ""),
    )
    result["download_error"] = dl.get("error")
    return result


@router.post("/ingest/upload")
async def api_upload(
    file: UploadFile = File(...),
    source_label: str = Form("Manual upload"),
    schema: str = Form("works"),
):
    """Accept a manually uploaded CSV/XLSX/PDF."""
    content = await file.read()
    dl = save_upload(file.filename, content, source_label)
    fmt = dl["format"]
    local_path = dl["local_path"]

    try:
        df_raw, detected_schema = _load_file(local_path, fmt)
        # Allow user to override schema
        if schema in ("works", "budget", "revenue"):
            detected_schema = schema
    except Exception as exc:
        return JSONResponse({"success": False, "error": f"Could not parse file: {exc}"})

    result = _normalize_and_stage(
        df_raw=df_raw,
        schema=detected_schema,
        source_name=source_label,
        source_url=dl["source_url"],
        file_path=local_path,
        checksum=dl["checksum"],
    )
    return result


# ── Batch management ──────────────────────────────────────────────────────────

@router.get("/ingest/batches")
def api_list_batches(status: Optional[str] = None):
    return {"batches": list_batches(status)}


@router.get("/ingest/batch/{batch_id}")
def api_get_batch(batch_id: str):
    batch = get_batch(batch_id)
    if not batch:
        raise HTTPException(404, f"Batch {batch_id} not found")
    df = load_batch_df(batch_id)
    rows = []
    if df is not None:
        for i, row in df.iterrows():
            r = row.to_dict()
            # Convert warnings list to JSON string for transport
            if isinstance(r.get("_warnings"), list):
                r["_warnings"] = r["_warnings"]
            rows.append({"_idx": i, **r})

    # Diff vs published
    diff = _compute_diff(batch.get("schema", "works"), df)
    return {"batch": batch, "rows": rows, "diff": diff}


@router.post("/ingest/batch/{batch_id}/edit_row")
def api_edit_row(batch_id: str, payload: dict):
    """Reviewer edits a single cell."""
    idx = payload.get("idx")
    col = payload.get("col")
    value = payload.get("value")
    if idx is None or not col:
        raise HTTPException(400, "idx and col required")
    df = load_batch_df(batch_id)
    if df is None:
        raise HTTPException(404, "Batch data not found")
    if col in df.columns:
        df.at[idx, col] = value
        save_edited_df(batch_id, df)
        return {"success": True, "idx": idx, "col": col, "value": value}
    raise HTTPException(400, f"Column '{col}' not found")


@router.post("/ingest/batch/{batch_id}/reject_row")
def api_reject_row(batch_id: str, payload: dict):
    """Reviewer marks a single row for rejection."""
    idx = payload.get("idx")
    if idx is None:
        raise HTTPException(400, "idx required")
    df = load_batch_df(batch_id)
    if df is None:
        raise HTTPException(404, "Batch data not found")
    if "_rejected" not in df.columns:
        df["_rejected"] = False
    df.at[idx, "_rejected"] = True
    if "_warnings" in df.columns and isinstance(df.at[idx, "_warnings"], list):
        df.at[idx, "_warnings"] = df.at[idx, "_warnings"] + ["Rejected by reviewer"]
    save_edited_df(batch_id, df)
    return {"success": True, "idx": idx}


class ApproveRequest(BaseModel):
    reviewer: str
    notes: str = ""


@router.post("/ingest/batch/{batch_id}/approve")
def api_approve(batch_id: str, req: ApproveRequest):
    if not req.reviewer.strip():
        raise HTTPException(400, "Reviewer name is required")
    df = load_batch_df(batch_id)
    rows_to_reject = []
    if df is not None and "_rejected" in df.columns:
        rows_to_reject = list(df[df["_rejected"] == True].index)
    result = publish_batch(batch_id, req.reviewer, req.notes, rows_to_reject)
    if not result.get("success"):
        raise HTTPException(400, result.get("error", "Publish failed"))
    return result


@router.post("/ingest/batch/{batch_id}/reject")
def api_reject(batch_id: str, req: ApproveRequest):
    result = reject_batch(batch_id, req.reviewer, req.notes)
    return result


@router.post("/ingest/rollback/{schema}")
def api_rollback(schema: str):
    return rollback(schema)


# ── Audit log ─────────────────────────────────────────────────────────────────

@router.get("/ingest/audit")
def api_audit(limit: int = 50):
    return {"entries": read_audit_log(limit)}


# ── Helpers ───────────────────────────────────────────────────────────────────

def _load_file(local_path: str, fmt: str) -> tuple[pd.DataFrame, str]:
    """Load a file into a DataFrame and guess schema."""
    p = Path(local_path)
    if fmt in ("CSV",):
        df = pd.read_csv(p)
    elif fmt in ("XLSX", "XLS"):
        df = pd.read_excel(p)
    elif fmt == "PDF":
        # For PDFs, use budget_pdf extractor and return a budget_pdf-schema df
        from connectors.budget_pdf import extract_budget_tables
        result = extract_budget_tables(str(p))
        if result.get("error") and not result["rows"]:
            raise ValueError(result["error"])
        from ingest.normalize import normalize_pdf_rows
        norm = normalize_pdf_rows(result["rows"])
        return norm["df"], "budget_pdf"
    else:
        raise ValueError(f"Unsupported format: {fmt}")

    # Guess schema from column names
    cols_lower = [c.lower() for c in df.columns]
    if any(c in cols_lower for c in ["ward", "ward_name", "work_description", "name of work"]):
        return df, "works"
    if any(c in cols_lower for c in ["corporation", "allocation", "allocation_cr"]):
        return df, "budget"
    return df, "works"   # Default


def _normalize_and_stage(
    df_raw: pd.DataFrame,
    schema: str,
    source_name: str,
    source_url: str,
    file_path: str,
    checksum: str,
) -> dict:
    """Normalize a raw DataFrame and write it to staging."""
    from data_loader import get_works
    existing_wards: set = set()
    try:
        existing_wards = set(get_works()["ward"].unique())
    except Exception:
        pass

    if schema == "works":
        norm = normalize_works(df_raw, existing_wards)
    elif schema in ("budget", "revenue"):
        norm = normalize_budget(df_raw)
    else:
        norm = {"df": df_raw, "mapping_used": {}, "llm_suggestions": {}, "schema": schema}

    df = norm["df"]
    batch = stage_batch(
        df=df,
        source_name=source_name,
        source_url=source_url,
        file_path=file_path,
        checksum=checksum,
        schema=schema,
        column_mapping=norm.get("mapping_used", {}),
        llm_suggestions=norm.get("llm_suggestions", {}),
    )

    warning_rows = 0
    if "_warnings" in df.columns:
        warning_rows = int((df["_warnings"].apply(lambda w: len(w) if isinstance(w, list) else 0) > 0).sum())

    return {
        "success": True,
        "batch_id": batch["batch_id"],
        "schema": schema,
        "row_count": batch["row_count"],
        "warning_count": batch["warning_count"],
        "warning_rows": warning_rows,
        "llm_suggestions": norm.get("llm_suggestions", {}),
        "review_url": f"/review#{batch['batch_id']}",
    }


def _compute_diff(schema: str, new_df: pd.DataFrame | None) -> dict:
    """Compare new staged data vs currently published."""
    from ingest.publish import PUBLISHED_DIR, SCHEMA_FILES
    fname = SCHEMA_FILES.get(schema, f"{schema}.csv")
    pub_path = PUBLISHED_DIR / fname
    if not pub_path.exists() or new_df is None:
        return {"added": len(new_df) if new_df is not None else 0, "removed": 0, "changed": 0}
    try:
        old_df = pd.read_csv(pub_path)
        added = max(0, len(new_df) - len(old_df))
        removed = max(0, len(old_df) - len(new_df))
        return {"added": added, "removed": removed, "changed": abs(len(new_df) - len(old_df))}
    except Exception:
        return {"added": 0, "removed": 0, "changed": 0}
