"""
app/db/id_maps.py

Integer ↔ string lookup maps for the FitRecords perf-optimisation columns.
These are the single source of truth — imported by both the ORM model layer
and the CRUD layer so neither needs to hardcode numbers.
"""
from __future__ import annotations

from app.enums import MatchType, Outcome, ReviewStatus, FileType

# ── Forward maps: enum value string → int (stored in DB) ─────────────────────

MATCH_TYPE_IDS: dict[str, int] = {
    MatchType.exact_match.value:        1,
    MatchType.normalized_match.value:   2,
    MatchType.fuzzy_match.value:        3,
    MatchType.ai_resolved.value:         4,
    MatchType.need_review.value:         5,
    MatchType.new_record.value:          6,
    MatchType.db_only.value:             7,
}

OUTCOME_IDS: dict[str, int] = {
    Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE.value: 1,
    Outcome.EXISTING_UNIT_NEW_FRANCHISEE.value:       2,
    Outcome.NEW_UNIT_EXISTING_FRANCHISEE.value:       3,
    Outcome.NEW_UNIT_NEW_FRANCHISEE.value:            4,
    Outcome.REVIEW.value:                             5,
    Outcome.HQ_EXISTING_ADDRESS.value:                6,
    Outcome.HQ_NEW_ADDRESS.value:                     7,
    Outcome.UPDATED_PHONE.value:                      8,
    Outcome.UPDATED_CONTACT.value:                    9,
    Outcome.NEW_CONTACT.value:                       10,
    Outcome.EXISTING_CONTACT_UPDATED.value:          11,
    "db_only":                                       12,  # db_only is a virtual outcome
}

REVIEW_STATUS_IDS: dict[str, int] = {
    ReviewStatus.pending.value:  1,
    ReviewStatus.approved.value: 2,
    ReviewStatus.rejected.value: 3,
    ReviewStatus.skipped.value:  4,
    ReviewStatus.applied.value:  5,
    ReviewStatus.archived.value: 6,
}

FILE_TYPE_IDS: dict[str, int] = {
    FileType.unit_address.value:   1,
    FileType.hq_address.value:     2,
    FileType.partial_update.value: 3,
}

# ── Reverse maps: int → enum value string (for API serialisation) ─────────────

MATCH_TYPE_LABELS:    dict[int, str] = {v: k for k, v in MATCH_TYPE_IDS.items()}
OUTCOME_LABELS:       dict[int, str] = {v: k for k, v in OUTCOME_IDS.items()}
REVIEW_STATUS_LABELS: dict[int, str] = {v: k for k, v in REVIEW_STATUS_IDS.items()}
FILE_TYPE_LABELS:     dict[int, str] = {v: k for k, v in FILE_TYPE_IDS.items()}


def _val(x) -> str | None:
    """Extract .value from an enum instance, or return the value as-is."""
    if x is None:
        return None
    return x.value if hasattr(x, "value") else x


def match_type_id(x) -> int | None:
    if isinstance(x, int) or x is None:
        return x
    return MATCH_TYPE_IDS.get(_val(x))


def outcome_id(x) -> int | None:
    if isinstance(x, int) or x is None:
        return x
    return OUTCOME_IDS.get(_val(x))


def review_status_id(x) -> int | None:
    if isinstance(x, int) or x is None:
        return x
    return REVIEW_STATUS_IDS.get(_val(x))


def file_type_id(x) -> int | None:
    if isinstance(x, int) or x is None:
        return x
    return FILE_TYPE_IDS.get(_val(x))
