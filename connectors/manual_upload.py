"""
connectors/manual_upload.py — accept a CSV/XLSX/PDF from a reviewer.

Mahiti Kanaja and KPPP may block automated access.
This connector DOES NOT scrape or bypass any login/captcha.
A reviewer downloads the file themselves from those portals and uploads it here.
The same extract → normalize → stage pipeline runs on it.
"""
from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

RAW_DIR = Path(__file__).parent.parent / "data" / "raw"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def save_upload(filename: str, content: bytes, source_label: str) -> dict:
    """
    Save an uploaded file to /data/raw/ and return metadata.
    source_label: human-readable origin, e.g. 'Mahiti Kanaja export'.
    """
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = "".join(c if c.isalnum() or c in "-_." else "_" for c in filename)[:80]
    local_path = RAW_DIR / safe_name

    local_path.write_bytes(content)
    checksum = _sha256(content)
    ext = Path(safe_name).suffix.lower().lstrip(".")

    return {
        "local_path": str(local_path),
        "filename": safe_name,
        "source_label": source_label,
        "source_url": f"manual_upload:{safe_name}",
        "format": ext.upper(),
        "checksum": checksum,
        "size_bytes": len(content),
        "cached": False,
        "error": None,
    }
