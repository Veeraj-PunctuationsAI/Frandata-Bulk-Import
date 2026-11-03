"""Shared helpers for all partial-update processors."""
from __future__ import annotations

import hashlib
import json

from app.enums import FileType, MatchType, Outcome, ReviewStatus
from app.db.id_maps import MATCH_TYPE_IDS, OUTCOME_IDS, REVIEW_STATUS_IDS, FILE_TYPE_IDS, _val

_MAX_IN = 2000  # MSSQL IN-clause parameter limit


def _make_data_hash(row_dict: dict) -> str:
    return hashlib.sha256(
        json.dumps({k: str(v) for k, v in sorted(row_dict.items())}).encode()
    ).hexdigest()


def _base_record(
    project_id: str,
    row_number: int,
    incoming: dict,
    outcome: Outcome,
    match_type: MatchType,
    uploaded_by_id: str,
    existing_data: list | None = None,
    match_detail: dict | None = None,
    review_status: ReviewStatus = ReviewStatus.pending,
    franchisee_id: int | None = None,
    unit_id: int | None = None,
    confidence: float | None = None,
    incoming_raw: dict | None = None,
) -> dict:
    brand = str(incoming.get("brandname") or "").strip() or None
    data_hash = _make_data_hash({k: v for k, v in incoming.items() if k != "_row_number"})
    _display = incoming_raw if incoming_raw is not None else incoming
    return {
        "ProjectId": project_id,
        "BrandName": brand,
        "RowNumber": row_number,
        "DataHash": data_hash,
        "MatchTypeId": MATCH_TYPE_IDS.get(_val(match_type)),
        "OutcomeId": outcome.value if isinstance(outcome.value, int) else OUTCOME_IDS.get(_val(outcome)),
        "ConfidenceScore": confidence,
        "MatchedFranchiseeId": franchisee_id,
        "MatchedUnitId": unit_id,
        "IncomingData": {k: v for k, v in _display.items() if k != "_row_number"},
        "ExistingData": existing_data or [],
        "MatchDetail": match_detail or {},
        "AiReasoning": [],
        "ReviewStatusId": REVIEW_STATUS_IDS.get(_val(review_status)),
        "FileTypeId": FILE_TYPE_IDS.get(_val(FileType.partial_update)),
        "CreatedBy": uploaded_by_id,
    }


def _addr_composite(row: dict) -> str:
    """Full address string used for scoring and match-type classification."""
    from app.matching.context import _clean_addr1, _clean_addr2
    from app.matching.normalizer import normalize_zip
    parts = [
        _clean_addr1(str(row.get("Address1") or row.get("address1") or "")),
        _clean_addr2(str(row.get("Address2") or row.get("address2") or "")),
        str(row.get("City") or row.get("city")     or "").strip(),
        str(row.get("State") or row.get("state")    or "").strip(),
        normalize_zip(str(row.get("Zip") or row.get("zip")      or "")),
    ]
    return " ".join(p for p in parts if p)


def _classify_match_type(inc_raw: str, cand_raw: str, score: float, normalizer=None) -> MatchType:
    """
    Three-pass cascade mirroring FieldMatcher — pass the field-appropriate normalizer:
      normalize_contact  for contact name fields
      normalize_address  for address fields

      1. raw exact        — raw_prep(a) == raw_prep(b)               → exact_match
      2. normalized exact — normalizer(a) == normalizer(b)           → normalized_match
      3. fuzzy            — score >= threshold but strings differ    → fuzzy_match
    """
    from app.matching.normalizer import raw_prep
    if raw_prep(str(inc_raw)) == raw_prep(str(cand_raw)):
        return MatchType.exact_match
    if normalizer is not None:
        n_inc  = normalizer(str(inc_raw))
        n_cand = normalizer(str(cand_raw))
        if n_inc and n_cand and n_inc == n_cand:
            return MatchType.normalized_match
    return MatchType.fuzzy_match


def _empty_counts() -> dict:
    return {"need_review": 0, "auto_approved": 0, "new_record": 0}
