"""
app/matching/hq_phone.py
────────────────────────
Optional "group by HQ phone" feature (per-project toggle, unit_address files only).

When the toggle is ON:
  * HQPhone1 becomes an extra franchisee-match signal (incoming HQPhone1 vs the
    candidate franchisee's Phone1 / Phone2).
  * Incoming rows of one brand that share the same HQPhone1 form a logical group.
    The first row in file order (that has an address) is the leader and is matched
    normally; every other row (follower) inherits the leader's franchisee decision.

When the toggle is OFF nothing in this module is used, so the existing pipeline
runs unchanged.

This module is deliberately dependency-free (no DB / app imports).
"""
from __future__ import annotations

import re
from typing import Callable, Iterator

SETTING_KEY = "group_by_hq_phone"

_NON_DIGIT = re.compile(r"\D+")
_TRAILING_ZERO_DECIMAL = re.compile(r"\.0+$")
_ADDRESS_FIELDS = ("Address1", "City", "State", "Zip")


def normalize_hq_phone(raw) -> str:
    """
    10-digit comparison key for a phone number, or "" when it can't be trusted.

    Handles "(555) 123-4567", "+1 555 123 4567", spreadsheet floats (5551234567.0)
    and trailing extensions. Blank, <10 digits and repeated-digit junk
    (0000000000, 1111111111) never produce a key, so they can't group or match.
    """
    if raw is None:
        return ""
    text = _TRAILING_ZERO_DECIMAL.sub("", str(raw).strip())
    digits = _NON_DIGIT.sub("", text)
    if len(digits) >= 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) < 10:
        return ""
    digits = digits[:10]
    if len(set(digits)) == 1:
        return ""
    return digits


def is_enabled(project_settings: dict | None, file_type) -> bool:
    """True only for unit_address projects whose ProjectSettings turned the feature on."""
    if not isinstance(project_settings, dict) or not project_settings.get(SETTING_KEY):
        return False
    return str(getattr(file_type, "value", file_type)) == "unit_address"


def incoming_hq_key(incoming) -> str:
    """Normalised HQPhone1 of an incoming row (dict or namespace)."""
    getter = incoming.get if isinstance(incoming, dict) else (lambda k, d=None: getattr(incoming, k, d))
    return normalize_hq_phone(getter("HQPhone1"))


def candidate_phone_keys(candidate) -> set[str]:
    """Normalised franchisee phones (Phone1 / Phone2) carried by a DB candidate."""
    keys = {
        normalize_hq_phone(getattr(candidate, "HQPhone1", None)),
        normalize_hq_phone(getattr(candidate, "HQPhone2", None)),
    }
    keys.discard("")
    return keys


def _has_address(row: dict) -> bool:
    return any(str(row.get(f) or "").strip() for f in _ADDRESS_FIELDS)


def hq_two_phase_chunks(
    make_source: Callable[[], Iterator[list[dict]]],
    chunk_size: int,
) -> Iterator[list[dict]]:
    """
    Re-order a brand's chunk stream so group leaders are processed before followers.

    `make_source` must return a fresh iterator of row-dict chunks on every call.
    Rows are tagged (only when their HQ-phone group has >1 member):
        _hq_key        normalised HQPhone1
        _hq_leader_rn  None for the leader, the leader's _row_number for followers
    Phase 1 yields leaders + ungrouped rows, phase 2 yields followers. The caller
    consumes each chunk completely before pulling the next, so every leader decision
    is recorded before the first follower chunk is produced.
    """
    leader_rn: dict[str, int] = {}
    members: dict[str, int] = {}
    for chunk in make_source():
        for row in chunk:
            key = incoming_hq_key(row)
            if not key:
                continue
            members[key] = members.get(key, 0) + 1
            if not _has_address(row):
                continue                       # rows that get skipped can't lead
            rn = int(row["_row_number"])
            if key not in leader_rn or rn < leader_rn[key]:
                leader_rn[key] = rn

    def _tag(row: dict):
        key = incoming_hq_key(row)
        if not key or members.get(key, 0) < 2 or key not in leader_rn:
            return None
        row["_hq_key"] = key
        lead = leader_rn[key]
        row["_hq_leader_rn"] = None if int(row["_row_number"]) == lead else lead
        return row["_hq_leader_rn"] is not None

    def _emit(want_followers: bool) -> Iterator[list[dict]]:
        buf: list[dict] = []
        for chunk in make_source():
            for row in chunk:
                if bool(_tag(row)) == want_followers:
                    buf.append(row)
                    if len(buf) >= chunk_size:
                        yield buf
                        buf = []
        if buf:
            yield buf

    yield from _emit(False)
    yield from _emit(True)
