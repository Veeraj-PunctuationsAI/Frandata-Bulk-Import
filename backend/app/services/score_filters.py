"""
app/services/score_filters.py

Score-based record filters over the per-record match scores stored in
Record.MatchDetail -> $.scores.*  (the same values the grid shows and sorts on).

Wire format (list endpoints take a comma-joined string, apply bodies a list):
    "<signal>:<op>:<value>"      e.g.  "addr:gte:90", "contact:lt:50"

Records with no stored value for a signal never satisfy a filter on it.
"""
from __future__ import annotations

from typing import Iterable, Optional, Union

from sqlalchemy import Float, NVARCHAR, case, cast, func

# signal key -> JSON path (keys match the grid's _score* columns / sort keys)
SCORE_SIGNAL_PATHS: dict[str, str] = {
    "addr":               "$.scores.addr",
    "contact":            "$.scores.contact",
    "company":            "$.scores.unit_company",
    "contact_franchisee": "$.scores.contact_franchisee",
    "company_franchisee": "$.scores.company_franchisee",
}

SCORE_OPS = ("gte", "lte", "gt", "lt", "eq")

ScoreFilter = tuple[str, str, float]


def parse_score_filters(raw: Optional[Union[str, Iterable[str]]]) -> list[ScoreFilter]:
    """Parse and validate. Raises ValueError with a user-facing message."""
    if raw is None:
        return []
    items = raw.split(",") if isinstance(raw, str) else list(raw)
    out: list[ScoreFilter] = []
    seen: set[tuple[str, str]] = set()
    for item in items:
        item = str(item).strip()
        if not item:
            continue
        parts = item.split(":")
        if len(parts) != 3:
            raise ValueError(f"Invalid score filter '{item}'. Expected '<signal>:<op>:<value>'.")
        signal, op, value = (p.strip().lower() for p in parts)
        if signal not in SCORE_SIGNAL_PATHS:
            raise ValueError(f"Unknown score signal '{signal}'. Allowed: {', '.join(SCORE_SIGNAL_PATHS)}.")
        if op not in SCORE_OPS:
            raise ValueError(f"Unknown score operator '{op}'. Allowed: {', '.join(SCORE_OPS)}.")
        try:
            num = float(value)
        except ValueError:
            raise ValueError(f"Score value '{value}' is not a number.") from None
        if not (0 <= num <= 100):
            raise ValueError(f"Score value {num:g} must be between 0 and 100.")
        # A signal may carry one lower and one upper bound (e.g. >=50 and <=90)
        # but the same signal+operator twice is a mistake.
        if (signal, op) in seen:
            raise ValueError(f"Duplicate score filter for '{signal}' with operator '{op}'.")
        seen.add((signal, op))
        out.append((signal, op, num))
    return out


def build_score_conditions(record_cls, filters: list[ScoreFilter]) -> list:
    """SQLAlchemy WHERE clauses (AND-ed by the caller) for the parsed filters."""
    conditions = []
    col = cast(record_cls.MatchDetail, NVARCHAR(None))
    for signal, op, num in filters:
        # ISJSON guard: JSON_VALUE raises on malformed JSON, CASE keeps it NULL.
        expr = case(
            (func.isjson(col) == 1, cast(func.json_value(col, SCORE_SIGNAL_PATHS[signal]), Float)),
            else_=None,
        )
        conditions.append({
            "gte": expr >= num,
            "lte": expr <= num,
            "gt":  expr > num,
            "lt":  expr < num,
            "eq":  expr == num,
        }[op])
    return conditions
