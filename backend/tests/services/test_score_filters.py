"""
API, RBAC & Frontend sheet - score filters (app/services/score_filters.py).
TC IDs FE-001 .. FE-012.
"""
from __future__ import annotations

import pytest
from sqlalchemy.dialects import mssql

from app.models.project import Record
from app.services.score_filters import build_score_conditions, parse_score_filters


def test_FE_001_valid_filter():
    assert parse_score_filters("addr:gte:90") == [("addr", "gte", 90.0)]


def test_FE_002_lower_and_upper_bound_same_signal():
    assert parse_score_filters("addr:gte:50,addr:lte:90") == [
        ("addr", "gte", 50.0), ("addr", "lte", 90.0),
    ]


def test_FE_002_list_input_accepted():
    assert parse_score_filters(["addr:gte:50", "contact:lt:40"]) == [
        ("addr", "gte", 50.0), ("contact", "lt", 40.0),
    ]


def test_FE_003_wrong_number_of_parts():
    with pytest.raises(ValueError, match="Expected '<signal>:<op>:<value>'"):
        parse_score_filters("addr:gte")


def test_FE_004_unknown_signal():
    with pytest.raises(ValueError, match="Unknown score signal"):
        parse_score_filters("phone:gte:50")


def test_FE_005_unknown_operator():
    with pytest.raises(ValueError, match="Unknown score operator"):
        parse_score_filters("addr:ne:50")


def test_FE_006_value_not_a_number():
    with pytest.raises(ValueError, match="is not a number"):
        parse_score_filters("addr:gte:abc")


@pytest.mark.parametrize("raw", ["addr:gte:101", "addr:gte:-1"])
def test_FE_007_value_out_of_range(raw):
    with pytest.raises(ValueError, match="must be between 0 and 100"):
        parse_score_filters(raw)


@pytest.mark.parametrize("raw,expected", [
    ("addr:gte:0", [("addr", "gte", 0.0)]),
    ("addr:lte:100", [("addr", "lte", 100.0)]),
])
def test_FE_008_value_at_limits(raw, expected):
    assert parse_score_filters(raw) == expected


def test_FE_009_duplicate_signal_operator():
    with pytest.raises(ValueError, match="Duplicate score filter"):
        parse_score_filters("addr:gte:50,addr:gte:60")


def test_FE_010_case_whitespace_and_empty_items():
    assert parse_score_filters(" ADDR : GTE : 90 ,,  ") == [("addr", "gte", 90.0)]


def test_FE_010_none_returns_empty():
    assert parse_score_filters(None) == []


def _sql(cond) -> str:
    return str(cond.compile(dialect=mssql.dialect(), compile_kwargs={"literal_binds": True}))


def test_FE_011_company_maps_to_unit_company_path():
    (cond,) = build_score_conditions(Record, parse_score_filters("company:gte:90"))
    sql = _sql(cond)
    assert "$.scores.unit_company" in sql
    assert ">= 90" in sql


def test_FE_012_missing_or_invalid_json_excluded():
    """ISJSON guard yields NULL for bad JSON; JSON_VALUE yields NULL for a missing key.
    NULL >= 0 is never true in SQL, so such records are excluded."""
    (cond,) = build_score_conditions(Record, parse_score_filters("addr:gte:0"))
    sql = _sql(cond).lower()
    assert "case when (isjson(" in sql
    assert "else" not in sql or "else null" in sql   # no ELSE branch -> NULL
    assert "json_value" in sql and "$.scores.addr" in sql
