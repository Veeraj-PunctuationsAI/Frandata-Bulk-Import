"""Units sub-type processor: units_for_franchisee (list4_5)."""
from __future__ import annotations

import structlog

from app.enums import MatchType, Outcome, ReviewStatus
from app.services.apply.standards import sanitize_record
from app.tasks.partial._helpers import _MAX_IN, _addr_composite, _base_record, _classify_match_type, _empty_counts
from app.tasks._task_helpers import _rows_have_col, _unique_col_values

logger = structlog.get_logger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# units_for_franchisee — match/add units under a given franchisee_id
# ─────────────────────────────────────────────────────────────────────────────

def process_units_for_franchisee(db, project_id, rows, uploaded_by_id, fuzzy_threshold, **_kwargs) -> tuple[list, dict]:
    from sqlalchemy import select
    from app.models.existing_data import Unit, Address, FranchiseeUnit, Franchisee
    from app.matching.normalizer import normalize_address
    from rapidfuzz import fuzz

    # Batch-load all units for every franchisee_id present in the file
    fids_in_file: list[int] = []
    if _rows_have_col(rows, "FranchiseeId"):
        for v in _unique_col_values(rows, "FranchiseeId"):
            try:
                fids_in_file.append(int(v))
            except (TypeError, ValueError):
                pass

    units_by_fid: dict[int, list[dict]] = {}
    for i in range(0, len(fids_in_file), _MAX_IN):
        batch = fids_in_file[i : i + _MAX_IN]
        db_rows = (db.execute(
            select(
                Unit.Id,
                Unit.UnitCompanyName,
                FranchiseeUnit.FranchiseeID,
                Franchisee.Name,
                Address.Address1,
                Address.Address2,
                Address.City,
                Address.State,
                Address.Zip,
            )
            .join(FranchiseeUnit, FranchiseeUnit.UnitID == Unit.Id)
            .join(Franchisee, Franchisee.Id == FranchiseeUnit.FranchiseeID)
            .outerjoin(Address, Unit.AddressID == Address.Id)
            .where(FranchiseeUnit.FranchiseeID.in_(batch))
        )).all()
        for r in db_rows:
            entry = {
                "UnitId": r.Id,
                "UnitCompanyName": r.UnitCompanyName or "",
                "FranchiseeCompany": r.Name or "",
                "Address1": r.Address1 or "",
                "Address2": r.Address2 or "",
                "City": r.City or "",
                "State": r.State or "",
                "Zip": r.Zip or "",
            }
            units_by_fid.setdefault(r.FranchiseeID, []).append(entry)

    logger.debug(
        "partial_update.units_for_franchisee.batch_loaded",
        franchisees=len(units_by_fid),
        total_units=sum(len(v) for v in units_by_fid.values()),
    )

    records = []
    counts = _empty_counts()

    for idx, row in enumerate(rows):
        if idx % 50 == 0:
            from app.tasks.partial import is_project_cancelled
            if is_project_cancelled(db, project_id):
                raise RuntimeError("Task stopped by user.")
        row_number = int(row["_row_number"])
        incoming_raw = {k: v for k, v in row.items() if k != "_row_number"}
        incoming = sanitize_record(incoming_raw)

        fid_raw = incoming.get("FranchiseeId")
        try:
            fid = int(fid_raw) if fid_raw else None
        except (TypeError, ValueError):
            fid = None

        if fid is None:
            records.append(_base_record(
                project_id, row_number, incoming, Outcome.REVIEW, MatchType.need_review,
                uploaded_by_id, match_detail={"rule": "units_for_franchisee_no_id"},
                review_status=ReviewStatus.pending,
                incoming_raw=incoming_raw,
            ))
            counts["need_review"] += 1
            continue

        existing_units = units_by_fid.get(fid, [])
        inc_composite = normalize_address(_addr_composite(incoming))
        best_match: dict | None = None
        best_score = 0.0

        for u in existing_units:
            score = fuzz.token_sort_ratio(inc_composite, normalize_address(_addr_composite(u)))
            if score > best_score:
                best_score = score
                best_match = u

        if best_match and best_score >= fuzzy_threshold:
            outcome = Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE
            match_type = _classify_match_type(
                _addr_composite(incoming),
                _addr_composite(best_match),
                best_score,
                normalizer=normalize_address,
            )
            existing_data = [best_match]
            match_detail = {"rule": "units_for_franchisee_existing_unit", "score": best_score}
            counts["auto_approved"] += 1
        else:
            outcome = Outcome.NEW_UNIT_EXISTING_FRANCHISEE
            match_type = MatchType.new_record
            existing_data = []
            match_detail = {"rule": "units_for_franchisee_new_unit", "franchisee_id": fid}
            counts["auto_approved"] += 1

        records.append(_base_record(
            project_id, row_number, incoming, outcome, match_type,
            uploaded_by_id, existing_data=existing_data,
            match_detail=match_detail,
            review_status=ReviewStatus.approved,
            franchisee_id=fid,
            confidence=round(best_score, 2) if best_match else None,
            incoming_raw=incoming_raw,
        ))

    return records, counts
