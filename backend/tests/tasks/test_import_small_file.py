"""Tests for small-file in-memory import helpers."""
from app.tasks._import_staging import (
    _group_inmemory_by_fruns,
    _normalize_fruns_key,
)


def test_normalize_fruns_key():
    assert _normalize_fruns_key("123.0") == "123"
    assert _normalize_fruns_key(123) == "123"
    assert _normalize_fruns_key(None) == "__unknown__"
    assert _normalize_fruns_key("") == "__unknown__"


def test_group_inmemory_by_fruns_merges_numeric_variants():
    rows = [
        {"fruns": "1", "brandname": "A"},
        {"fruns": "1.0", "brandname": "A"},
        {"fruns": "2", "brandname": "B"},
    ]
    groups = _group_inmemory_by_fruns(rows, "fruns")
    assert sorted(groups.keys()) == ["1", "2"]
    assert len(groups["1"]) == 2
