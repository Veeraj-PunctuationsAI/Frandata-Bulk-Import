"""Tests for low-memory import staging helpers."""
from app.enums import FileType
from app.tasks._import_staging import BoundedLRUCache, _group_address_rows_incremental


def test_bounded_lru_cache_evicts_oldest():
    cache = BoundedLRUCache(maxsize=2)
    cache["a"] = 1
    cache["b"] = 2
    cache["c"] = 3
    assert "a" not in cache._data
    assert cache["b"] == 2
    assert cache["c"] == 3


def test_group_address_rows_carries_boundary_group():
    col_names = [
        "BrandName", "Fruns", "UnitCompanyName",
        "Address1", "Address2", "City", "State", "Zip",
        "ContactName", "_orig_idx",
    ]
    carry: dict = {}
    rows_win1 = [{
        "BrandName": "Brand",
        "Fruns": "1",
        "UnitCompanyName": "Acme",
        "Address1": "123 Main",
        "Address2": None,
        "City": "Austin",
        "State": "TX",
        "Zip": "78701",
        "ContactName": "Alice",
        "_orig_idx": 100,
    }]
    emitted1, carry = _group_address_rows_incremental(
        rows_win1, FileType.unit_address, col_names, carry,
        window_end=100, is_last_window=False,
    )
    assert len(emitted1) == 0
    assert len(carry) == 1

    rows_win2 = [{
        "BrandName": "Brand",
        "Fruns": "1",
        "UnitCompanyName": "Acme",
        "Address1": "123 Main",
        "Address2": None,
        "City": "Austin",
        "State": "TX",
        "Zip": "78701",
        "ContactName": "Bob",
        "_orig_idx": 101,
    }]
    emitted2, carry = _group_address_rows_incremental(
        rows_win2, FileType.unit_address, col_names, carry,
        window_end=101, is_last_window=True,
    )
    assert len(emitted2) == 1
    assert "Alice" in (emitted2[0].get("ContactName") or "")
    assert "Bob" in (emitted2[0].get("ContactName") or "")
    assert carry == {}
