"""Tests for dynamic DuckDB resource profiling."""
from __future__ import annotations

import pytest

from app.services.duckdb_resources import (
    DuckDBResourceError,
    build_duckdb_profile,
    humanize_duckdb_error,
    wrap_duckdb_error,
)


def test_build_profile_respects_bounds(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "app.services.duckdb_resources.get_available_memory_bytes",
        lambda: 8 * 1024 * 1024 * 1024,
    )
    monkeypatch.setattr(
        "app.services.duckdb_resources.get_free_disk_bytes",
        lambda _path: 10 * 1024 * 1024 * 1024,
    )

    profile = build_duckdb_profile(str(tmp_path), file_size_bytes=5 * 1024 * 1024)

    assert 128 <= profile.memory_limit_mb <= 2048
    assert profile.threads >= 1
    assert profile.temp_max_mb is not None
    assert profile.temp_max_mb >= 256


def test_build_profile_rejects_low_disk(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "app.services.duckdb_resources.get_available_memory_bytes",
        lambda: 2 * 1024 * 1024 * 1024,
    )
    monkeypatch.setattr(
        "app.services.duckdb_resources.get_free_disk_bytes",
        lambda _path: 100 * 1024 * 1024,
    )

    with pytest.raises(DuckDBResourceError, match="Not enough free disk space"):
        build_duckdb_profile(str(tmp_path))


def test_humanize_out_of_memory():
    class OutOfMemoryException(Exception):
        pass

    msg = humanize_duckdb_error(OutOfMemoryException("Out of Memory"))
    assert msg is not None
    assert "out of memory" in msg.lower()


def test_wrap_duckdb_error_preserves_chain():
    original = RuntimeError("disk full on device")
    wrapped = wrap_duckdb_error(original, stage="test")
    assert wrapped is original  # not a duckdb error — returned as-is
