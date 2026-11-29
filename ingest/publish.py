"""
ingest/publish.py — copy an approved staged batch to /data/published/.
Keeps the previous version for one-click rollback.
Writes audit_log.jsonl.
Triggers a live reload of the chat agent's data (no server restart).
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from ingest.staging import get_batch, load_batch_df, update_batch_status

PUBLISHED_DIR = Path(__file__).parent.parent / "data" / "published"
PREV_DIR = Path(__file__).parent.parent / "data" / "published_prev"
AUDIT_LOG = Path(__file__).parent.parent / "data" / "audit_log.jsonl"

# Schema → published filename
SCHEMA_FILES = {
    "works":      "works.csv",
    "budget":     "city_budget.csv",
    "revenue":    "revenue.csv",
    "budget_pdf": "budget_functions.csv",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_audit(entry: dict) -> None:
    AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
    with AUDIT_LOG.open("a") as f:
        f.write(json.dumps(entry) + "\n")


def _diff_summary(old_df: pd.DataFrame | None, new_df: pd.DataFrame) -> dict:
    """Rough diff: added / removed / changed row counts."""
    if old_df is None:
        return {"added": len(new_df), "removed": 0, "changed": 0}
    added = max(0, len(new_df) - len(old_df))
    removed = max(0, len(old_df) - len(new_df))
    # 'changed' = rows in new not in old (by content, up to common length)
    try:
        old_key = set(old_df.apply(lambda r: str(list(r)), axis=1))
        new_key = set(new_df.apply(lambda r: str(list(r)), axis=1))
        changed = len(new_key - old_key) - added
    except Exception:
        changed = 0
    return {"added": added, "removed": removed, "changed": max(0, changed)}


def publish_batch(
    batch_id: str,
    reviewer: str,
    notes: str = "",
    rows_to_reject: list[int] | None = None,
) -> dict[str, Any]:
    """
    Approve and publish a batch.
    rows_to_reject: 0-based row indices to exclude before publishing.
    Returns {success, published_file, rows_published, rows_rejected, diff, error}.
    """
    batch = get_batch(batch_id)
    if not batch:
        return {"success": False, "error": f"Batch {batch_id} not found"}

    if batch.get("status") not in ("staged",):
        return {"success": False, "error": f"Batch status is '{batch.get('status')}', not 'staged'"}

    df = load_batch_df(batch_id)
    if df is None:
        return {"success": False, "error": "Could not load staged data"}

    rows_to_reject = rows_to_reject or []
    rows_rejected = len(rows_to_reject)
    if rows_to_reject:
        df = df.drop(index=rows_to_reject).reset_index(drop=True)

    # Drop internal _warnings column before publishing
    publish_df = df.drop(columns=["_warnings"], errors="ignore")

    PUBLISHED_DIR.mkdir(parents=True, exist_ok=True)
    schema = batch.get("schema", "works")
    filename = SCHEMA_FILES.get(schema, f"{schema}.csv")
    dest = PUBLISHED_DIR / filename

    # Back up current published file
    if dest.exists():
        PREV_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(dest, PREV_DIR / filename)
        old_df = pd.read_csv(dest)
    else:
        old_df = None

    # Persist provenance metadata alongside the CSV
    prov_file = PUBLISHED_DIR / (filename + ".provenance.json")
    provenance = {
        "batch_id": batch_id,
        "source_name": batch.get("source_name", ""),
        "source_url": batch.get("source_url", ""),
        "checksum": batch.get("checksum", ""),
        "fetched_at": batch.get("fetched_at", ""),
        "reviewer": reviewer,
        "published_at": _now(),
        "rows_published": len(publish_df),
        "rows_rejected": rows_rejected,
        "notes": notes,
    }
    prov_file.write_text(json.dumps(provenance, indent=2))

    # Write CSV
    publish_df.to_csv(dest, index=False)

    # Diff
    diff = _diff_summary(old_df, publish_df)

    # Audit log
    audit = {
        "batch_id": batch_id,
        "source_url": batch.get("source_url", ""),
        "checksum": batch.get("checksum", ""),
        "reviewer": reviewer,
        "timestamp": _now(),
        "rows_published": len(publish_df),
        "rows_rejected": rows_rejected,
        "schema": schema,
        "published_file": str(dest),
        "notes": notes,
        "diff": diff,
    }
    _write_audit(audit)

    # Update batch status
    update_batch_status(batch_id, "approved", reviewer, notes)

    # Hot-reload data in the chat agent
    _hot_reload(schema)

    return {
        "success": True,
        "published_file": str(dest),
        "rows_published": len(publish_df),
        "rows_rejected": rows_rejected,
        "diff": diff,
        "provenance": provenance,
    }


def reject_batch(batch_id: str, reviewer: str, notes: str = "") -> dict[str, Any]:
    """Mark a batch as rejected."""
    batch = get_batch(batch_id)
    if not batch:
        return {"success": False, "error": f"Batch {batch_id} not found"}
    update_batch_status(batch_id, "rejected", reviewer, notes)
    _write_audit({
        "batch_id": batch_id,
        "source_url": batch.get("source_url", ""),
        "checksum": batch.get("checksum", ""),
        "reviewer": reviewer,
        "timestamp": _now(),
        "action": "rejected",
        "notes": notes,
    })
    return {"success": True, "batch_id": batch_id, "status": "rejected"}


def rollback(schema: str) -> dict[str, Any]:
    """Restore previous version of a published file."""
    filename = SCHEMA_FILES.get(schema, f"{schema}.csv")
    prev = PREV_DIR / filename
    dest = PUBLISHED_DIR / filename
    if not prev.exists():
        return {"success": False, "error": "No previous version to roll back to"}
    shutil.copy2(prev, dest)
    _hot_reload(schema)
    _write_audit({"action": "rollback", "schema": schema, "timestamp": _now()})
    return {"success": True, "schema": schema, "message": "Rolled back to previous version"}


def get_published_provenance(schema: str) -> dict | None:
    """Return provenance metadata for the currently published file of this schema."""
    filename = SCHEMA_FILES.get(schema, f"{schema}.csv")
    prov_file = PUBLISHED_DIR / (filename + ".provenance.json")
    if not prov_file.exists():
        return None
    try:
        return json.loads(prov_file.read_text())
    except Exception:
        return None


def _hot_reload(schema: str) -> None:
    """
    Signal data_loader to reload from /data/published/ on the next request.
    Uses a simple module-level flag — no restart required.
    """
    try:
        import data_loader as dl
        dl._works_df = None
        dl._budget_df = None
        dl._using_sample = False
        # Also redirect data loader to load from /data/published/ if present
        _redirect_data_loader()
    except Exception:
        pass


def _redirect_data_loader() -> None:
    """
    If /data/published/works.csv exists, make data_loader use it.
    We do this by patching the DATA_DIR at runtime.
    """
    pub_works = PUBLISHED_DIR / "works.csv"
    pub_budget = PUBLISHED_DIR / "city_budget.csv"
    if not pub_works.exists() and not pub_budget.exists():
        return
    try:
        import data_loader as dl
        # Monkey-patch the loader's DATA_DIR to prefer published files
        dl.DATA_DIR = PUBLISHED_DIR
        dl.load_data()
    except Exception:
        pass


def read_audit_log(limit: int = 50) -> list[dict]:
    if not AUDIT_LOG.exists():
        return []
    lines = AUDIT_LOG.read_text().splitlines()
    entries = []
    for line in reversed(lines):
        if not line.strip():
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            pass
        if len(entries) >= limit:
            break
    return entries
