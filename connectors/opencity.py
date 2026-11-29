"""
connectors/opencity.py — CKAN connector for data.opencity.in

Uses the CKAN Action API (no auth required for public datasets):
  package_search?q=<query>  → list matching datasets
  package_show?id=<id>      → list resources (CSV/XLSX/PDF) with URLs
  download resource         → polite: 1s delay, User-Agent, honor robots.txt,
                              SHA256 checksum, cache in /data/raw/

Does NOT scrape. Only fetches URLs returned by the CKAN API.
Falls back to any file already in /data/raw if network is unavailable.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from pathlib import Path
from typing import Any

# ── constants ─────────────────────────────────────────────────────────────────
CKAN_BASE = "https://data.opencity.in/api/3/action"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 NannaTaxElli/1.0"
)
REQUEST_DELAY = 1.0          # seconds between requests
MAX_RETRIES = 3
BACKOFF_BASE = 1.0           # 1s, 2s, 4s
RETRYABLE_HTTP_CODES = {403, 429, 500, 502, 503, 504}
RAW_DIR = Path(__file__).parent.parent / "data" / "raw"

HTTP_403_HINT = (
    "OpenCity CKAN returned HTTP 403 (Forbidden) after retries. "
    "data.opencity.in may block automated requests from this network; "
    "please download the CSV in your browser from https://data.opencity.in "
    "and upload it via the /ingest Manual Upload tab."
)

# ── robots.txt cache ──────────────────────────────────────────────────────────
_robots: urllib.robotparser.RobotFileParser | None = None


def _get_robots() -> urllib.robotparser.RobotFileParser:
    global _robots
    if _robots is None:
        _robots = urllib.robotparser.RobotFileParser()
        _robots.set_url("https://data.opencity.in/robots.txt")
        try:
            _robots.read()
        except Exception:
            pass   # If can't read robots.txt, proceed cautiously
    return _robots


def _can_fetch(url: str) -> bool:
    return _get_robots().can_fetch(USER_AGENT, url)


def _http_get(
    url: str,
    timeout: int = 20,
    max_retries: int = MAX_RETRIES,
    backoff_base: float = BACKOFF_BASE,
) -> bytes:
    """Polite HTTP GET with real User-Agent and exponential backoff on 403/429/5xx."""
    last_exc: Exception | None = None
    for attempt in range(max_retries):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json, text/csv, */*",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code in RETRYABLE_HTTP_CODES and attempt < max_retries - 1:
                delay = backoff_base * (2 ** attempt)
                time.sleep(delay)
                continue
            if exc.code == 403:
                raise urllib.error.HTTPError(
                    url, 403, HTTP_403_HINT, exc.headers, exc.fp
                ) from exc
            raise
        except urllib.error.URLError as exc:
            last_exc = exc
            if attempt < max_retries - 1:
                time.sleep(backoff_base * (2 ** attempt))
                continue
            raise
    assert last_exc is not None
    raise last_exc


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _ckan_action(action: str, params: dict[str, str]) -> dict[str, Any]:
    """Call a CKAN API action and return the result dict."""
    qs = "&".join(f"{k}={urllib.parse.quote(str(v))}" for k, v in params.items())
    url = f"{CKAN_BASE}/{action}?{qs}"
    time.sleep(REQUEST_DELAY)
    raw = _http_get(url)
    return json.loads(raw)


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def search_datasets(query: str, rows: int = 10) -> list[dict]:
    """
    Search OpenCity CKAN for datasets matching query.
    Returns list of {id, title, notes, num_resources, metadata_modified}.
    """
    try:
        resp = _ckan_action("package_search", {"q": query, "rows": str(rows)})
        if not resp.get("success"):
            return []
        results = []
        for pkg in resp.get("result", {}).get("results", []):
            results.append({
                "id": pkg.get("id", ""),
                "title": pkg.get("title", ""),
                "notes": (pkg.get("notes") or "")[:200],
                "num_resources": len(pkg.get("resources", [])),
                "metadata_modified": pkg.get("metadata_modified", ""),
            })
        return results
    except Exception as exc:
        return [{"error": str(exc)}]


def list_resources(dataset_id: str) -> list[dict]:
    """
    For a dataset ID, return all downloadable resources.
    Returns list of {resource_id, name, url, format, last_modified, size}.
    """
    try:
        resp = _ckan_action("package_show", {"id": dataset_id})
        if not resp.get("success"):
            return []
        resources = []
        for r in resp.get("result", {}).get("resources", []):
            fmt = (r.get("format") or "").upper()
            if fmt in ("CSV", "XLSX", "XLS", "PDF", "JSON"):
                resources.append({
                    "resource_id": r.get("id", ""),
                    "name": r.get("name", ""),
                    "url": r.get("url", ""),
                    "format": fmt,
                    "last_modified": r.get("last_modified") or r.get("created", ""),
                    "size": r.get("size"),
                    "dataset_id": dataset_id,
                })
        return resources
    except Exception as exc:
        return [{"error": str(exc)}]


def download_resource(resource: dict) -> dict:
    """
    Download a resource and cache it to /data/raw/.
    Returns {local_path, checksum, size_bytes, cached, error}.
    If network unavailable, looks for existing cached file.
    """
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    url = resource["url"]
    rid = resource["resource_id"][:12]
    ext = resource["format"].lower()
    safe_name = "".join(c if c.isalnum() or c in "-_." else "_" for c in resource["name"])[:60]
    filename = f"{rid}_{safe_name}.{ext}"
    local_path = RAW_DIR / filename

    # Already cached?
    if local_path.exists():
        data = local_path.read_bytes()
        return {
            "local_path": str(local_path),
            "checksum": _sha256(data),
            "size_bytes": len(data),
            "cached": True,
            "error": None,
        }

    # Check robots.txt
    if not _can_fetch(url):
        return {"local_path": None, "checksum": None, "size_bytes": 0,
                "cached": False, "error": f"robots.txt disallows fetching {url}"}

    try:
        time.sleep(REQUEST_DELAY)
        data = _http_get(url, timeout=60)
        local_path.write_bytes(data)
        return {
            "local_path": str(local_path),
            "checksum": _sha256(data),
            "size_bytes": len(data),
            "cached": False,
            "error": None,
        }
    except Exception as exc:
        # Network fallback: scan /data/raw for a file matching the resource name
        candidates = list(RAW_DIR.glob(f"*{safe_name[:20]}*"))
        if candidates:
            best = candidates[0]
            data = best.read_bytes()
            return {
                "local_path": str(best),
                "checksum": _sha256(data),
                "size_bytes": len(data),
                "cached": True,
                "error": f"Network error ({exc}); using local fallback: {best.name}",
            }
        return {"local_path": None, "checksum": None, "size_bytes": 0,
                "cached": False, "error": str(exc)}


def default_queries() -> list[str]:
    """Pre-defined CKAN search queries for the demo."""
    return [
        "ward works bill payments",
        "BBMP works expenditure",
        "GBA budget 2026",
        "Bengaluru corporation budget",
    ]
