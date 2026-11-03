"""Tests for import auto-scaling profile."""
from unittest.mock import patch

from app.core.config import settings
from app.tasks._import_staging import get_import_runtime_profile


def test_auto_scale_uses_full_profile_when_ram_sufficient(monkeypatch):
    monkeypatch.setattr(settings, "IMPORT_AUTO_SCALE", True)
    monkeypatch.setattr(settings, "LOW_MEMORY_MODE", True)
    monkeypatch.setattr(settings, "IMPORT_LOW_MEMORY_RAM_MB", 5120)
    monkeypatch.setattr(settings, "BATCH_CHUNK_SIZE", 1000)

    with patch(
        "app.services.duckdb_resources.get_available_memory_bytes",
        return_value=16 * 1024 * 1024 * 1024,
    ):
        profile = get_import_runtime_profile()

    assert profile.low_memory is False
    assert profile.chunk_size >= 1000
    assert profile.window_size >= settings.IMPORT_RAW_WINDOW_SIZE


def test_auto_scale_conservative_on_low_ram(monkeypatch):
    monkeypatch.setattr(settings, "IMPORT_AUTO_SCALE", True)
    monkeypatch.setattr(settings, "LOW_MEMORY_MODE", False)
    monkeypatch.setattr(settings, "IMPORT_LOW_MEMORY_RAM_MB", 5120)
    monkeypatch.setattr(settings, "BATCH_CHUNK_SIZE", 1000)

    with patch(
        "app.services.duckdb_resources.get_available_memory_bytes",
        return_value=3 * 1024 * 1024 * 1024,
    ):
        profile = get_import_runtime_profile()

    assert profile.low_memory is True
    assert profile.chunk_size <= 250
