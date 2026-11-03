"""Phone sub-type processors: phone_by_address (list1) and phone_by_unit_id (list2)."""
from __future__ import annotations

import structlog

from app.enums import FileType, MatchType, Outcome, ReviewStatus
from app.services.apply.standards import sanitize_record
from app.tasks.partial._helpers import _MAX_IN, _addr_composite, _base_record, _classify_match_type, _empty_counts
from app.tasks._task_helpers import _collect_fruns_set, _rows_have_col, _unique_col_values

logger = structlog.get_logger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# phone_by_address — fuzzy address match, always requires human review
# ─────────────────────────────────────────────────────────────────────────────

def process_phone_by_address(db, project_id, rows, uploaded_by_id, fuzzy_threshold, **_kwargs) -> tuple[list, dict]:
    from app.tasks.load_candidates import load_candidates
    from app.matching.normalizer import normalize_address
    from rapidfuzz import fuzz

    fruns_set = _collect_fruns_set(rows) if _rows_have_col(rows, "Fruns") else None

    candidates = load_candidates(db, FileType.unit_address, fruns_set=fruns_set, project_id=project_id)

    # Index by zip for fast geo-bucket lookup
    zip_idx: dict[str, list[dict]] = {}
    for c in candidates:
        z = str(c.get("Zip") or "").strip()[:5]
        if z:
            zip_idx.setdefault(z, []).append(c)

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

        row_zip = str(incoming.get("Zip") or "").strip()[:5]
        pool = zip_idx.get(row_zip, candidates[:500])

        best: dict | None = None
        best_score = 0.0
        inc_composite = normalize_address(_addr_composite(incoming))
        for c in pool:
            score = fuzz.token_sort_ratio(inc_composite, normalize_address(_addr_composite(c)))
            if score > best_score:
                best_score = score
                best = c

        if best and best_score >= fuzzy_threshold:
            outcome = Outcome.UPDATED_PHONE
            match_type = _classify_match_type(
                _addr_composite(incoming),
                _addr_composite(best),
                best_score,
                normalizer=normalize_address,
            )
            existing_data = [best]
            match_detail = {"rule": "phone_by_address_match", "score": best_score, "matched_unit_id": best.get("UnitId")}
            fid = best.get("FranchiseeId")
            review_status = ReviewStatus.approved
            counts["auto_approved"] += 1
        else:
            outcome = Outcome.REVIEW
            match_type = (
                _classify_match_type(
                    _addr_composite(incoming),
                    _addr_composite(best),
                    best_score,
                    normalizer=normalize_address,
                )
                if best else MatchType.need_review
            )
            existing_data = [best] if best else []
            match_detail = {"rule": "phone_by_address_no_match", "score": best_score}
            fid = None
            review_status = ReviewStatus.pending
            counts["need_review"] += 1

        records.append(_base_record(
            project_id, row_number, incoming, outcome, match_type,
            uploaded_by_id, existing_data=existing_data,
            match_detail=match_detail,
            review_status=review_status,
            franchisee_id=fid,
            confidence=round(best_score, 2) if best else None,
            incoming_raw=incoming_raw,
        ))

    return records, counts


# ─────────────────────────────────────────────────────────────────────────────
# phone_by_unit_id — direct unit ID lookup, auto-approved on match
# ─────────────────────────────────────────────────────────────────────────────

def process_phone_by_unit_id(db, project_id, rows, uploaded_by_id, fuzzy_threshold, **_kwargs) -> tuple[list, dict]:
    from sqlalchemy import select
    from app.models.existing_data import Unit, FranchiseeUnit

    # Batch-load all unit_ids present in the file
    unit_ids: list[int] = []
    if _rows_have_col(rows, "UnitId"):
        for v in _unique_col_values(rows, "UnitId"):
            try:
                unit_ids.append(int(v))
            except (TypeError, ValueError):
                pass

    unit_map: dict[int, dict] = {}
    for i in range(0, len(unit_ids), _MAX_IN):
        batch = unit_ids[i : i + _MAX_IN]
        db_rows = (db.execute(
            select(Unit.Id, Unit.Phone1, Unit.Ext1, Unit.Phone2, FranchiseeUnit.FranchiseeID)
            .outerjoin(FranchiseeUnit, FranchiseeUnit.UnitID == Unit.Id)
            .where(Unit.Id.in_(batch))
        )).all()
        seen: set[int] = set()
        for r in db_rows:
            if r.Id in seen:
                continue
            seen.add(r.Id)
            unit_map[r.Id] = {
                "UnitId": r.Id,
                "UnitPhone": r.Phone1,
                "UnitPhoneExt": r.Ext1,
                "UnitPhone2": r.Phone2,
                "FranchiseeId": r.FranchiseeID,
            }

    logger.debug("partial_update.phone_by_unit_id.batch_loaded", units=len(unit_map))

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

        unit_id_raw = incoming.get("UnitId")
        try:
            unit_id = int(unit_id_raw) if unit_id_raw else None
        except (TypeError, ValueError):
            unit_id = None

        if unit_id is None:
            records.append(_base_record(
                project_id, row_number, incoming, Outcome.REVIEW, MatchType.need_review,
                uploaded_by_id, match_detail={"rule": "phone_by_unit_id_no_id"},
                review_status=ReviewStatus.pending,
                incoming_raw=incoming_raw,
            ))
            counts["need_review"] += 1
            continue

        hit = unit_map.get(unit_id)
        if hit:
            records.append(_base_record(
                project_id, row_number, incoming, Outcome.UPDATED_PHONE, MatchType.exact_match,
                uploaded_by_id, existing_data=[hit],
                match_detail={"rule": "phone_by_unit_id_match", "matched_unit_id": hit["UnitId"]},
                review_status=ReviewStatus.approved,
                franchisee_id=hit.get("FranchiseeId"),
                incoming_raw=incoming_raw,
            ))
            counts["auto_approved"] += 1
        else:
            records.append(_base_record(
                project_id, row_number, incoming, Outcome.REVIEW, MatchType.need_review,
                uploaded_by_id,
                match_detail={"rule": "phone_by_unit_id_not_found", "unit_id": unit_id},
                review_status=ReviewStatus.pending,
                incoming_raw=incoming_raw,
            ))
            counts["need_review"] += 1

    return records, counts
