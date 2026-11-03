"""
app/services/storage.py
────────────────────────
Unified file storage service.
  USE_LOCAL=true  → saves/reads from LOCAL_UPLOAD_DIR (./uploads)
  USE_LOCAL=false → Azure Blob Storage
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

import structlog

from app.core.config import settings

logger = structlog.get_logger(__name__)


def _ensure_local_dir() -> Path:
    p = Path(settings.LOCAL_UPLOAD_DIR)
    p.mkdir(parents=True, exist_ok=True)
    return p


def save_file(file_bytes: bytes, filename: str) -> str:
    """
    Persist the file and return its path/URL.
    For local: returns the absolute file path.
    For Azure: returns the blob URL.
    """
    if settings.USE_LOCAL:
        return _save_local(file_bytes, filename)
    return _save_azure(file_bytes, filename)


def read_file(path_or_url: str) -> bytes:
    """Read a file back by its stored path/URL."""
    if settings.USE_LOCAL:
        return Path(path_or_url).read_bytes()
    return _read_azure(path_or_url)


def delete_file(path_or_url: str) -> None:
    if settings.USE_LOCAL:
        try:
            Path(path_or_url).unlink(missing_ok=True)
        except Exception as e:
            logger.warning("storage.delete_local.failed", path=path_or_url, error=str(e))
    else:
        _delete_azure(path_or_url)


# ── Local ──────────────────────────────────────────────────────────────────

def _save_local(file_bytes: bytes, filename: str) -> str:
    upload_dir = _ensure_local_dir()
    dest = upload_dir / filename
    dest.write_bytes(file_bytes)
    logger.info("storage.local.saved", path=str(dest))
    return str(dest.resolve())


# ── Azure Blob ─────────────────────────────────────────────────────────────

def _save_azure(file_bytes: bytes, filename: str) -> str:
    from azure.storage.blob import BlobServiceClient

    conn_str = settings.AZURE_STORAGE_CONNECTION_STRING
    container = settings.AZURE_BLOB_CONTAINER

    with BlobServiceClient.from_connection_string(conn_str) as client:
        container_client = client.get_container_client(container)
        try:
            container_client.create_container()
        except Exception:
            pass  # already exists
        blob_client = container_client.get_blob_client(filename)
        blob_client.upload_blob(file_bytes, overwrite=True)
        url = blob_client.url
        logger.info("storage.azure.saved", url=url)
        return url


def _read_azure(blob_url: str) -> bytes:
    from urllib.parse import urlparse, unquote
    from azure.storage.blob import BlobClient

    # 1. Parse the URL to get container and blob name, unquoting spaces (e.g. %20)
    path = unquote(urlparse(blob_url).path).lstrip('/')
    container_name, blob_name = path.split('/', 1)

    # 2. Create an authenticated client using your connection string
    with BlobClient.from_connection_string(
        conn_str=settings.AZURE_STORAGE_CONNECTION_STRING,
        container_name=container_name,
        blob_name=blob_name
    ) as blob_client:
        stream = blob_client.download_blob()
        return stream.readall()


def _delete_azure(blob_url: str) -> None:
    from urllib.parse import urlparse, unquote
    from azure.storage.blob import BlobClient

    # Parse the URL to get container and blob name, unquoting spaces (e.g. %20)
    path = unquote(urlparse(blob_url).path).lstrip('/')
    container_name, blob_name = path.split('/', 1)

    # Create an authenticated client using your connection string
    with BlobClient.from_connection_string(
        conn_str=settings.AZURE_STORAGE_CONNECTION_STRING,
        container_name=container_name,
        blob_name=blob_name
    ) as blob_client:
        blob_client.delete_blob(delete_snapshots="include")


# ── Presigned / download URL ───────────────────────────────────────────────

def generate_download_url(path_or_url: str, filename: str, expires_in: int = 300) -> str:
    """
    Azure  → SAS token URL valid for `expires_in` seconds (default 5 min).
    Local  → the existing /download API path (frontend uses its bearer token).
    """
    if settings.USE_LOCAL:
        # Local has no blob storage — the existing authenticated /download endpoint is the URL.
        # Extract project_id from the stored path (filename is prefixed with project_id_).
        from pathlib import Path
        stem = Path(path_or_url).name
        project_id = stem.split("_")[0] if "_" in stem else stem
        return f"/imports/{project_id}/download"

    from datetime import datetime, timedelta, timezone
    from urllib.parse import urlparse, unquote
    from azure.storage.blob import generate_blob_sas, BlobSasPermissions

    path = unquote(urlparse(path_or_url).path).lstrip("/")
    container_name, blob_name = path.split("/", 1)

    conn_str = settings.AZURE_STORAGE_CONNECTION_STRING
    _parts = dict(p.split("=", 1) for p in conn_str.split(";") if "=" in p)
    account_name = _parts.get("AccountName", "")
    account_key = _parts.get("AccountKey", "")

    sas_token = generate_blob_sas(
        account_name=account_name,
        container_name=container_name,
        blob_name=blob_name,
        account_key=account_key,
        permission=BlobSasPermissions(read=True),
        expiry=datetime.now(timezone.utc) + timedelta(seconds=expires_in),
    )
    return f"https://{account_name}.blob.core.windows.net/{container_name}/{blob_name}?{sas_token}"