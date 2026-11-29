"""
ingest/staging.py — write normalized data to /data/staging/<batch_id>/
Never writes to /data/published/. That is exclusively publish.py's job.

A batch is: {batch_id, source_name, source_url, file_path, checksum,
             fetched_at, schema, row_count, warning_count, status}
Batch status: "staged" → "approved" / "rejected"
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

STAGING_DIR = Path(__file__).parent.parent / "data" / "staging"
STAGING_INDEX = STAGING_DIR / "batches.jsonl"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _batch_dir(batch_id: str) -> Path:
    return STAGING_DIR / batch_id


# ─────────────────────────────────────────────────────────────────────────────
# Write a staged batch
# ─────────────────────────────────────────────────────────────────────────────

def stage_batch(
    df: pd.DataFrame,
    source_name: str,
    source_url: str,
    file_path: str,
    checksum: str,
    schema: str,
    column_mapping: dict,
    llm_suggestions: dict,
) -> dict[str, Any]:
    """
    Write a normalized DataFrame to staging.
    Returns batch metadata dict.
    """
    STAGING_DIR.mkdir(parents=True, exist_ok=True)
    batch_id = str(uuid.uuid4())[:12]
    bdir = _batch_dir(batch_id)
    bdir.mkdir(parents=True)

    # Serialize warnings (list → JSON string per row for CSV storage)
    df_out = df.copy()
    if "_warnings" in df_out.columns:
        df_out["_warnings"] = df_out["_warnings"].apply(
            lambda w: json.dumps(w) if isinstance(w, list) else str(w or "[]")
        )

    data_file = bdir / "data.csv"
    df_out.to_csv(data_file, index=False)

    warning_count = int(df["_warnings"].apply(lambda w: len(w) if isinstance(w, list) else 0).sum()) if "_warnings" in df.columns else 0

    meta: dict[str, Any] = {
        "batch_id": batch_id,
        "source_name": source_name,
        "source_url": source_url,
        "file_path": file_path,
        "checksum": checksum,
        "fetched_at": _now(),
        "schema": schema,
        "row_count": len(df),
        "warning_count": warning_count,
        "status": "staged",
        "column_mapping": column_mapping,
        "llm_suggestions": llm_suggestions,
        "data_file": str(data_file),
    }

    # Write per-batch meta
    meta_file = bdir / "meta.json"
    meta_file.write_text(json.dumps(meta, indent=2))

    # Append to index
    with STAGING_INDEX.open("a") as f:
        f.write(json.dumps(meta) + "\n")

    return meta


# ─────────────────────────────────────────────────────────────────────────────
# Read staged batches
# ─────────────────────────────────────────────────────────────────────────────

def list_batches(status: str | None = None) -> list[dict]:
    """List all batches (optionally filtered by status: staged/approved/rejected)."""
    if not STAGING_INDEX.exists():
        return []
    seen: dict[str, dict] = {}
    for line in STAGING_INDEX.read_text().splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
            seen[rec["batch_id"]] = rec   # later lines overwrite → get latest status
        except json.JSONDecodeError:
            pass
    batches = list(seen.values())
    if status:
        batches = [b for b in batches if b.get("status") == status]
    return sorted(batches, key=lambda b: b.get("fetched_at", ""), reverse=True)


def get_batch(batch_id: str) -> dict | None:
    for b in list_batches():
        if b["batch_id"] == batch_id:
            return b
    return None


def load_batch_df(batch_id: str) -> pd.DataFrame | None:
    b = get_batch(batch_id)
    if not b:
        return None
    p = Path(b["data_file"])
    if not p.exists():
        return None
    df = pd.read_csv(p)
    if "_warnings" in df.columns:
        df["_warnings"] = df["_warnings"].apply(
            lambda w: json.loads(w) if isinstance(w, str) and w.startswith("[") else []
        )
    return df


def update_batch_status(batch_id: str, status: str, reviewer: str, notes: str = "") -> None:
    """Update a batch's status in the index (append a new record — latest wins)."""
    b = get_batch(batch_id)
    if not b:
        return
    b["status"] = status
    b["reviewer"] = reviewer
    b["reviewed_at"] = _now()
    b["notes"] = notes
    with STAGING_INDEX.open("a") as f:
        f.write(json.dumps(b) + "\n")
    # Also update meta.json
    meta_file = _batch_dir(batch_id) / "meta.json"
    if meta_file.exists():
        meta_file.write_text(json.dumps(b, indent=2))


def save_edited_df(batch_id: str, df: pd.DataFrame) -> None:
    """Persist reviewer edits back to the staging data.csv."""
    bdir = _batch_dir(batch_id)
    bdir.mkdir(parents=True, exist_ok=True)
    df_out = df.copy()
    if "_warnings" in df_out.columns:
        df_out["_warnings"] = df_out["_warnings"].apply(
            lambda w: json.dumps(w) if isinstance(w, list) else str(w or "[]")
        )
    df_out.to_csv(bdir / "data.csv", index=False)
