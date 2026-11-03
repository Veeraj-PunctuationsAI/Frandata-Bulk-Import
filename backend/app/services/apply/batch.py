"""app/services/apply/batch.py"""
from __future__ import annotations
from typing import Optional
import structlog
from sqlalchemy.orm import Session
from app.db import crud_project
from app.models.project import FileType, MatchType, ProjectStatus, ReviewStatus
from app.models.user import User
from app.enums import ContactField, Outcome
from app.services.apply.audit import build_changes, log_change, mark_record_applied
from app.services.apply.writers import (
    archive_record,
    create_hq_office,
    insert_record,
    mark_office_as_hq,
    update_record,
    delete_marked_candidates,
    delete_unselected_candidates,
)
from datetime import datetime, timezone
from sqlalchemy import select
from app.db.id_maps import MATCH_TYPE_IDS, OUTCOME_IDS, REVIEW_STATUS_IDS, FILE_TYPE_IDS, _val

logger = structlog.get_logger(__name__)


def check_existing_data_changed(db: Session, record) -> Optional[str]:
    """
    Checks if the live database data has changed compared to the record's ExistingData snapshot.
    Only queries the specific target table(s) being updated.
    """
    if not record.ExistingData or not isinstance(record.ExistingData, list):
        return None

    match_detail = record.MatchDetail or {}
    matched_unit_id = match_detail.get("MatchedUnitId") or match_detail.get("matched_unit_id")
    matched_office_id = match_detail.get("MatchedOfficeId") or match_detail.get("matched_office_id")
    matched_franchisee_id = record.MatchedFranchiseeId or match_detail.get("MatchedFranchiseeId") or match_detail.get("matched_franchisee_id")
    outcome = getattr(record, "Outcome", None) or record.outcome_str or ""

    # Locate the old snapshot in ExistingData
    old_snapshot = None
    if matched_unit_id is not None:
        try:
            uid_int = int(matched_unit_id)
            for cand in record.ExistingData:
                if outcome in ("updated_contact", "existing_contact_updated") and (cand.get("ContactId") == uid_int or cand.get("contact_id") == uid_int):
                    old_snapshot = cand
                    break
                if cand.get("UnitId") == uid_int or cand.get("unit_id") == uid_int:
                    old_snapshot = cand
                    break
        except (ValueError, TypeError):
            pass

    if old_snapshot is None and matched_office_id is not None:
        try:
            oid_int = int(matched_office_id)
            for cand in record.ExistingData:
                if cand.get("OfficeId") == oid_int or cand.get("office_id") == oid_int:
                    old_snapshot = cand
                    break
        except (ValueError, TypeError):
            pass

    if old_snapshot is None and matched_franchisee_id is not None:
        try:
            fid_int = int(matched_franchisee_id)
            for cand in record.ExistingData:
                if cand.get("FranchiseeId") == fid_int or cand.get("franchisee_id") == fid_int:
                    old_snapshot = cand
                    break
        except (ValueError, TypeError):
            pass

    # Fallback to the first candidate if ExistingData contains exactly one item
    if old_snapshot is None and len(record.ExistingData) == 1:
        old_snapshot = record.ExistingData[0]

    if old_snapshot is None:
        return None

    # Semantic comparison helper
    def is_semantically_different(val1, val2) -> bool:
        v1 = "" if val1 is None else str(val1).strip().lower()
        v2 = "" if val2 is None else str(val2).strip().lower()
        return v1 != v2

    differences = []

    # 1. Contact / Partial Update Target
    if outcome in ("updated_contact", "existing_contact_updated") and matched_unit_id is not None:
        from app.models.existing_data import Contact
        contact_id = int(matched_unit_id)
        contact = db.get(Contact, contact_id)
        if not contact:
            return "The matched contact no longer exists in the production database."
        
        contact_fields = {
            ContactField.NAME: contact.Name,
            ContactField.PHONE1: contact.Phone1,
            ContactField.PHONE_EXT: contact.Ext1,
            ContactField.PHONE2: contact.Phone2,
            ContactField.EMAIL1: contact.Email,
            ContactField.EMAIL2: contact.Email2,
            ContactField.TITLE: contact.Title,
        }
        for field, live_val in contact_fields.items():
            if field in old_snapshot:
                old_val = old_snapshot.get(field)
                if is_semantically_different(old_val, live_val):
                    differences.append(f"{field} (was '{old_val}', now '{live_val}')")

    # 2. HQ / Office Target
    elif (outcome == "hq_existing_address" or matched_office_id is not None) and matched_office_id is not None:
        from app.models.existing_data import FranchiseeOffice, Address, Franchisee
        office_id = int(matched_office_id)
        office = db.get(FranchiseeOffice, office_id)
        if not office:
            return "The matched office no longer exists in the production database."
        
        addr = db.get(Address, office.AddressID) if office.AddressID else None
        if addr:
            addr_fields = {
                "HQAddress1": addr.Address1,
                "HQAddress2": addr.Address2,
                "HQCity": addr.City,
                "HQState": addr.State,
                "HQZip": addr.Zip,
            }
            for field, live_val in addr_fields.items():
                if field in old_snapshot:
                    old_val = old_snapshot.get(field)
                    if is_semantically_different(old_val, live_val):
                        differences.append(f"{field} (was '{old_val}', now '{live_val}')")
        
        fr = db.get(Franchisee, office.FranchiseeID) if office.FranchiseeID else None
        if fr:
            fr_fields = {
                "HQPhone1": fr.Phone1,
                "HQPhone2": fr.Phone2,
                "HQEmail": fr.Email,
                "HQWebsite": fr.Website,
            }
            for field, live_val in fr_fields.items():
                if field in old_snapshot:
                    old_val = old_snapshot.get(field)
                    if is_semantically_different(old_val, live_val):
                        differences.append(f"{field} (was '{old_val}', now '{live_val}')")

    # 3. Unit Target
    elif matched_unit_id is not None and outcome in ("existing_unit_existing_franchisee", "existing_unit_new_franchisee"):
        from app.models.existing_data import Unit, Address
        unit_id = int(matched_unit_id)
        unit = db.get(Unit, unit_id)
        if not unit:
            return "The matched unit no longer exists in the production database."
        
        unit_fields = {
            "UnitStoreId": unit.UnitNumber,
            "Fruns": unit.FRUNS,
            "UnitCompanyName": unit.UnitCompanyName,
            "UnitPhone": unit.Phone1,
            "UnitPhoneExt": unit.Ext1,
            "UnitPhone2": unit.Phone2,
            "UnitEmail": unit.Email,
            "UnitPOS": unit.POS,
        }
        for field, live_val in unit_fields.items():
            if field in old_snapshot:
                old_val = old_snapshot.get(field)
                if is_semantically_different(old_val, live_val):
                    differences.append(f"{field} (was '{old_val}', now '{live_val}')")
        
        addr = db.get(Address, unit.AddressID) if unit.AddressID else None
        if addr:
            addr_fields = {
                "Address1": addr.Address1,
                "Address2": addr.Address2,
                "City": addr.City,
                "State": addr.State,
                "Zip": addr.Zip,
            }
            for field, live_val in addr_fields.items():
                if field in old_snapshot:
                    old_val = old_snapshot.get(field)
                    if is_semantically_different(old_val, live_val):
                        differences.append(f"{field} (was '{old_val}', now '{live_val}')")

    if differences:
        return "Live database data has changed: " + ", ".join(differences)

    return None


def apply_batch_to_db(
    db: Session,
    batch_id: str,
    user: User,
    record_ids: list[int] | None = None,
    outcomes: list[str] | None = None,
    match_types: list[str] | None = None,
    brands: list[str] | None = None,
    celery_task=None,
    score_filters: list[str] | None = None,
) -> dict:
    triggered_by = user
    from app.db.crud_project import get_project
    from sqlalchemy import select, func
    from app.models.project import Record

    batch = get_project(db, batch_id)
    if not batch:
        raise ValueError(f"Project {batch_id} not found.")

    pending = crud_project.get_pending_count(db, batch_id)
    if pending > 0:
        logger.warning("db_apply.project_has_pending", batch_id=batch_id, pending=pending)

    # Count/retrieve matching approved record IDs upfront
    q = select(Record.Id).where(
        Record.ProjectId == batch.Id,
        Record.ReviewStatusId == REVIEW_STATUS_IDS[_val(ReviewStatus.approved)],
    )
    if record_ids is not None:
        q = q.where(Record.Id.in_(record_ids))
    if outcomes is not None:
        from sqlalchemy import or_, and_
        clauses = []
        for out in outcomes:
            if out == "existing_unit_transfer_franchisee":
                clauses.append(and_(Record.OutcomeId == OUTCOME_IDS["existing_unit_new_franchisee"], Record.MatchedFranchiseeId.isnot(None)))
            elif out == "existing_unit_new_franchisee":
                clauses.append(and_(Record.OutcomeId == OUTCOME_IDS["existing_unit_new_franchisee"], Record.MatchedFranchiseeId.is_(None)))
            else:
                clauses.append(Record.OutcomeId == OUTCOME_IDS.get(out))
        q = q.where(or_(*clauses))
    if match_types is not None:
        q = q.where(Record.MatchTypeId.in_([MATCH_TYPE_IDS.get(_val(m)) for m in match_types]))
    if brands is not None and len(brands) > 0:
        from sqlalchemy import or_, and_
        brand_clauses = []
        for b in brands:
            parts = b.split("|")
            b_name = parts[0]
            b_fruns = int(parts[1]) if len(parts) > 1 and parts[1] != "null" else None
            if b_fruns is not None:
                brand_clauses.append(and_(Record.BrandName == b_name, Record.Fruns == b_fruns))
            else:
                brand_clauses.append(Record.BrandName == b_name)
        if brand_clauses:
            q = q.where(or_(*brand_clauses))
    if score_filters:
        from app.services.score_filters import parse_score_filters, build_score_conditions
        for cond in build_score_conditions(Record, parse_score_filters(score_filters)):
            q = q.where(cond)
    
    matching_ids = list(db.execute(q).scalars().all())
    total_rows = len(matching_ids)

    crud_project.update_project_status(db, batch.Id, ProjectStatus.applying)

    summary = {"inserted": 0, "updated": 0, "rejected": 0, "errors": 0}
    processed = 0

    try:
        # Process in chunks of 500
        chunk_size = 500
        for chunk_idx in range(0, total_rows, chunk_size):
            chunk_ids = matching_ids[chunk_idx:chunk_idx + chunk_size]
            from sqlalchemy.orm import selectinload
            records = list(
                db.execute(
                    select(Record)
                    .options(
                        selectinload(Record.unit_record),
                        selectinload(Record.partial_record),
                        selectinload(Record.unit_candidates),
                        selectinload(Record.partial_candidates),
                    )
                    .where(Record.Id.in_(chunk_ids))
                ).scalars().all()
            )

            for record in records:
                rec_status = getattr(record, "ReviewStatus", None)
                is_rejected = (rec_status == ReviewStatus.rejected) or (record.ReviewStatusId == REVIEW_STATUS_IDS[_val(ReviewStatus.rejected)])
                if is_rejected:
                    summary["rejected"] += 1
                    log_change(db, record, "rejected", triggered_by, batch_id)
                    processed += 1
                    continue

                is_approved = (rec_status == ReviewStatus.approved) or (record.ReviewStatusId == REVIEW_STATUS_IDS[_val(ReviewStatus.approved)])
                if not is_approved:
                    processed += 1
                    continue

                incoming = record.IncomingData
                if not incoming:
                    from app.schemas.project import serialize_orm_to_dict
                    if record.FileTypeId in (1, 2) and record.unit_record:
                        incoming = serialize_orm_to_dict(record.unit_record)
                    elif record.FileTypeId == 3 and record.partial_record:
                        incoming = serialize_orm_to_dict(record.partial_record)

                raw_data = {**(incoming or {}), **(record.EditedData or {})}
                final_data = raw_data

                # Check if live database data has changed since review/import snapshot
                change_msg = check_existing_data_changed(db, record)
                if change_msg:
                    logger.warning("db_apply.record_changed_abort", record_id=record.Id, reason=change_msg)
                    record.ReviewStatusId = REVIEW_STATUS_IDS[_val(ReviewStatus.rejected)]
                    if hasattr(record, "ReviewStatus"):
                        record.ReviewStatus = ReviewStatus.rejected
                    record.RejectionReason = change_msg
                    record.UpdatedAt = datetime.now(timezone.utc)
                    db.commit()
                    summary["errors"] += 1
                    log_change(db, record, "rejected", triggered_by, batch_id)
                    processed += 1
                    continue

                sp = db.begin_nested()
                orig_commit = db.commit
                db.commit = db.flush
                try:
                    action, res = _apply_one(db, record, final_data, batch.FileType, summary)
                    applied_id = None
                    if res:
                        applied_id = res.get("UnitId") or res.get("OfficeId") or res.get("ContactId") or res.get("FranchiseeOfficeId")
                        new_incoming = {**record.IncomingData}
                        for k, v in res.items():
                            new_incoming[k] = v
                        record.IncomingData = new_incoming
                    delete_marked_candidates(db, record, batch.FileType, user=triggered_by)
                    delete_unselected_candidates(db, record)
                    is_create = (action == "created")
                    changes = build_changes(record.IncomingData, None if is_create else record.ExistingData, final_data)
                    log_change(db, record, action, triggered_by, batch_id,
                                     changes=changes,
                                     entity_id=applied_id)
                    mark_record_applied(db, record.Id, triggered_by.Id)

                    logger.debug("db_apply.record_applied", record_id=record.Id,
                                matched_id=record.MatchedFranchiseeId, action=action,
                                file_type=batch.FileType.value if batch.FileType else None)
                    db.commit = orig_commit
                    sp.commit()
                    db.commit()
                except Exception as exc:
                    db.commit = orig_commit
                    sp.rollback()
                    logger.error("db_apply.record_failed", record_id=record.Id, error=str(exc))
                    summary["errors"] += 1
                    
                    sp_err = db.begin_nested()
                    try:
                        record.ReviewStatusId = REVIEW_STATUS_IDS[_val(ReviewStatus.rejected)]
                        if hasattr(record, "ReviewStatus"):
                            record.ReviewStatus = ReviewStatus.rejected
                        err_msg = f"Apply failed: {str(exc)}"
                        record.RejectionReason = err_msg[:500]
                        record.UpdatedAt = datetime.now(timezone.utc)
                        sp_err.commit()
                        db.commit()
                    except Exception as inner_exc:
                        logger.error("db_apply.record_reject_save_failed", record_id=record.Id, error=str(inner_exc))
                        sp_err.rollback()

                processed += 1
                if processed % 50 == 0 or processed == total_rows:
                    if celery_task is not None and total_rows > 0:
                        celery_task.update_state(
                            state="PROGRESS",
                            meta={"current": processed, "total": total_rows,
                                  "percent": int((processed / total_rows) * 100),
                                  "stage": "applying_records"},
                        )
                    from app.db.crud_task import update_task_progress
                    task_id = celery_task.request.id if celery_task else None
                    if task_id:
                        update_task_progress(db, task_id, current=processed, total=total_rows)
                        db.commit()
    finally:
        # Guarantee project status is recalculated from current records
        crud_project.recalculate_project_status(db, batch.Id)
        _schedule_brand_deletes(db, batch_id)

    logger.info("db_apply.completed", batch_id=batch_id, **summary)
    return summary


def apply_brand_to_db(
    db: Session,
    brand_name: str,
    triggered_by: User,
    file_type=None,
    *,
    record_ids: list[int] | None = None,
    outcomes: list[str] | None = None,
    match_types: list[str] | None = None,
    celery_task=None,
    score_filters: list[str] | None = None,
) -> dict:
    from sqlalchemy import select, and_, func
    from app.models.project import Record
    from app.db.crud_project import get_project as _get_project

    summary = {"inserted": 0, "updated": 0, "rejected": 0, "errors": 0}
    processed = 0

    # Count/retrieve matching approved record IDs upfront
    count_conditions = [
        Record.BrandName == brand_name,
        Record.ReviewStatusId == REVIEW_STATUS_IDS[_val(ReviewStatus.approved)],
    ]
    if file_type is not None:
        count_conditions.append(Record.FileTypeId == FILE_TYPE_IDS.get(_val(file_type)))
    if record_ids is not None:
        count_conditions.append(Record.Id.in_(record_ids))
    if outcomes is not None:
        from sqlalchemy import or_, and_
        clauses = []
        for out in outcomes:
            if out == "existing_unit_transfer_franchisee":
                clauses.append(and_(Record.OutcomeId == OUTCOME_IDS["existing_unit_new_franchisee"], Record.MatchedFranchiseeId.isnot(None)))
            elif out == "existing_unit_new_franchisee":
                clauses.append(and_(Record.OutcomeId == OUTCOME_IDS["existing_unit_new_franchisee"], Record.MatchedFranchiseeId.is_(None)))
            else:
                clauses.append(Record.OutcomeId == OUTCOME_IDS.get(out))
        count_conditions.append(or_(*clauses))
    if match_types is not None:
        count_conditions.append(Record.MatchTypeId.in_([MATCH_TYPE_IDS.get(_val(m)) for m in match_types]))
    if score_filters:
        from app.services.score_filters import parse_score_filters, build_score_conditions
        count_conditions.extend(build_score_conditions(Record, parse_score_filters(score_filters)))
        
    q = select(Record.Id).where(and_(*count_conditions))
    matching_ids = list(db.execute(q).scalars().all())
    total_rows = len(matching_ids)

    affected_project_ids = set()

    try:
        # Process in chunks of 500
        chunk_size = 500
        for chunk_idx in range(0, total_rows, chunk_size):
            chunk_ids = matching_ids[chunk_idx:chunk_idx + chunk_size]
            from sqlalchemy.orm import selectinload
            rows = list(
                db.execute(
                    select(Record)
                    .options(
                        selectinload(Record.unit_record),
                        selectinload(Record.partial_record),
                        selectinload(Record.unit_candidates),
                        selectinload(Record.partial_candidates),
                    )
                    .where(Record.Id.in_(chunk_ids))
                    .order_by(Record.RowNumber)
                ).scalars().all()
            )

            for record in rows:
                project = _get_project(db, record.ProjectId)
                if not project:
                    processed += 1
                    continue

                affected_project_ids.add(record.ProjectId)

                incoming = record.IncomingData
                if not incoming:
                    from app.schemas.project import serialize_orm_to_dict
                    if record.FileTypeId in (1, 2) and record.unit_record:
                        incoming = serialize_orm_to_dict(record.unit_record)
                    elif record.FileTypeId == 3 and record.partial_record:
                        incoming = serialize_orm_to_dict(record.partial_record)

                raw_data = {**(incoming or {}), **(record.EditedData or {})}
                final_data = raw_data


                # Check if live database data has changed since review/import snapshot
                change_msg = check_existing_data_changed(db, record)
                if change_msg:
                    logger.warning("db_apply.brand_record_changed_abort", record_id=record.Id, reason=change_msg)
                    record.ReviewStatusId = REVIEW_STATUS_IDS[_val(ReviewStatus.rejected)]
                    if hasattr(record, "ReviewStatus"):
                        record.ReviewStatus = ReviewStatus.rejected
                    record.RejectionReason = change_msg
                    record.UpdatedAt = datetime.now(timezone.utc)
                    db.commit()
                    summary["errors"] += 1
                    log_change(db, record, "rejected", triggered_by, record.ProjectId)
                    processed += 1
                    continue

                sp = db.begin_nested()
                orig_commit = db.commit
                db.commit = db.flush
                try:
                    action, res = _apply_one(db, record, final_data, project.FileType, summary)
                    applied_id = None
                    if res:
                        applied_id = res.get("UnitId") or res.get("OfficeId") or res.get("ContactId") or res.get("FranchiseeOfficeId")
                        new_incoming = {**record.IncomingData}
                        for k, v in res.items():
                            new_incoming[k] = v
                        record.IncomingData = new_incoming
                    delete_marked_candidates(db, record, project.FileType, user=triggered_by)
                    delete_unselected_candidates(db, record)
                    is_create = (action == "created")
                    changes = build_changes(record.IncomingData, None if is_create else record.ExistingData, final_data)
                    log_change(db, record, action, triggered_by, record.ProjectId,
                                     changes=changes,
                                     entity_id=applied_id)
                    mark_record_applied(db, record.Id, triggered_by.Id)

                    logger.debug("db_apply.record_applied", record_id=record.Id,
                                matched_id=record.MatchedFranchiseeId, action=action,
                                brand=brand_name,
                                file_type=project.FileType.value if project.FileType else None)
                    db.commit = orig_commit
                    sp.commit()
                    db.commit()
                except Exception as exc:
                    db.commit = orig_commit
                    sp.rollback()
                    logger.error("db_apply.brand_record_failed", record_id=record.Id,
                                 brand=brand_name, error=str(exc))
                    summary["errors"] += 1
                    
                    sp_err = db.begin_nested()
                    try:
                        record.ReviewStatusId = REVIEW_STATUS_IDS[_val(ReviewStatus.rejected)]
                        if hasattr(record, "ReviewStatus"):
                            record.ReviewStatus = ReviewStatus.rejected
                        err_msg = f"Apply failed: {str(exc)}"
                        record.RejectionReason = err_msg[:500]
                        record.UpdatedAt = datetime.now(timezone.utc)
                        sp_err.commit()
                        db.commit()
                    except Exception as inner_exc:
                        logger.error("db_apply.brand_record_reject_save_failed", record_id=record.Id, error=str(inner_exc))
                        sp_err.rollback()

                processed += 1
                if processed % 50 == 0 or processed == total_rows:
                    if celery_task is not None and total_rows > 0:
                        celery_task.update_state(
                            state="PROGRESS",
                            meta={"current": processed, "total": total_rows,
                                  "percent": int((processed / total_rows) * 100),
                                  "stage": "applying_records"},
                        )
                    from app.db.crud_task import update_task_progress
                    task_id = celery_task.request.id if celery_task else None
                    if task_id:
                        update_task_progress(db, task_id, current=processed, total=total_rows)
                        db.commit()
    finally:
        # After applying, update project statuses for affected projects dynamically
        for pid in affected_project_ids:
            crud_project.recalculate_project_status(db, pid)
            _schedule_brand_deletes(db, pid)

    logger.info("db_apply.brand_completed", brand=brand_name, **summary)
    return summary

def _apply_one(db, record, final_data: dict, file_type, summary: dict) -> tuple[str, dict]:
    rec_status = getattr(record, "ReviewStatus", None)
    is_approved = (rec_status == ReviewStatus.approved) or (record.ReviewStatusId == REVIEW_STATUS_IDS[_val(ReviewStatus.approved)])
    if not is_approved:
        return "pending", {}

    outcome = getattr(record, "Outcome", None) or record.outcome_str or ""

    # Check project subtype to handle units_for_franchisee as unit_address
    project_sub_type = record.project.SubType if record.project else None
    if file_type == FileType.partial_update and project_sub_type == "units_for_franchisee":
        file_type = FileType.unit_address

    # Writers need the unit/office ID from the Record model column
    match_detail = record.MatchDetail or {}
    matched_unit_id = record.MatchedUnitId if record.MatchedUnitId is not None else (match_detail.get("MatchedUnitId") or match_detail.get("matched_unit_id"))
    matched_office_id = match_detail.get("MatchedOfficeId") or match_detail.get("matched_office_id")

    # ── HQ-address outcomes (franchisee / office scoped) ─────────────────────
    if outcome == "hq_existing_address":
        if file_type != FileType.hq_address or not matched_office_id:
            logger.error(
                "db_apply.hq_existing_missing_office",
                record_id=record.Id, office_id=matched_office_id, file_type=file_type,
            )
            summary["errors"] += 1
            return "error", {}
        res = mark_office_as_hq(db, int(matched_office_id), final_data)
        summary["updated"] += 1
        if res and "OfficeId" in res and "FranchiseeOfficeId" not in res:
            res["FranchiseeOfficeId"] = res["OfficeId"]
        return "updated", res

    if outcome == "hq_new_address":
        if file_type != FileType.hq_address or not record.MatchedFranchiseeId:
            logger.error(
                "db_apply.hq_new_missing_franchisee",
                record_id=record.Id, matched_franchisee_id=record.MatchedFranchiseeId,
            )
            summary["errors"] += 1
            return "error", {}
        res = create_hq_office(db, int(record.MatchedFranchiseeId), final_data)
        summary["inserted"] += 1
        if res and "OfficeId" in res and "FranchiseeOfficeId" not in res:
            res["FranchiseeOfficeId"] = res["OfficeId"]
        return "created", res

    # ── Partial update outcomes ───────────────────────────────────────────────
    if outcome == "updated_phone":
        if not matched_unit_id:
            logger.error("db_apply.updated_phone_missing_unit", record_id=record.Id)
            summary["errors"] += 1
            return "error", {}
        res = _apply_phone_update(db, int(matched_unit_id), final_data)
        summary["updated"] += 1
        return "updated", res

    if outcome in ("updated_contact", "existing_contact_updated"):
        if not matched_unit_id:
            logger.error("db_apply.updated_contact_missing_contact", record_id=record.Id)
            summary["errors"] += 1
            return "error", {}
        res = update_record(db, matched_unit_id, final_data, FileType.partial_update, record)
        summary["updated"] += 1
        return "updated", res

    if outcome == "new_contact":
        res = insert_record(db, final_data, FileType.partial_update,
                            existing_franchisee_id=record.MatchedFranchiseeId)
        summary["inserted"] += 1
        return "created", res

    # ── NEW records ───────────────────────────────────────────────────────────
    if outcome == "new_unit_new_franchisee":
        resolved_fid = record.MatchedFranchiseeId or _resolve_franchisee_id(db, final_data)
        _share_franchisee_with_hq_group(db, record, resolved_fid)
        res = insert_record(db, final_data, file_type, existing_franchisee_id=resolved_fid)
        _sync_local_brand_fruns(db, final_data, file_type=file_type)
        summary["inserted"] += 1
        return "created", res

    if outcome == "new_unit_existing_franchisee":
        # Prefer the matched franchisee ID already stored on the record; if not
        # present, look up by exact name — create only if truly not found.
        resolved_fid = record.MatchedFranchiseeId or _resolve_franchisee_id(db, final_data)
        res = insert_record(db, final_data, file_type, existing_franchisee_id=resolved_fid)
        _sync_local_brand_fruns(db, final_data, file_type=file_type)
        summary["inserted"] += 1
        return "created", res

    # ── EXISTING records — need matched_unit_id (unit / contact paths) ─────────
    if not matched_unit_id:
        logger.error("db_apply.missing_unit_id", record_id=record.Id, outcome=outcome)
        summary["errors"] += 1
        return "error", {}

    if outcome == "existing_unit_new_franchisee":
        new_fid = record.MatchedFranchiseeId or _resolve_franchisee_id(db, final_data)
        _share_franchisee_with_hq_group(db, record, new_fid)
        final_data = {**final_data, "MatchedFranchiseeId": new_fid}
        res = update_record(db, matched_unit_id, final_data, file_type, record)
        summary["updated"] += 1
        return "relinked", res

    res = update_record(db, matched_unit_id, final_data, file_type, record)
    summary["updated"] += 1
    return "updated", res



def _sync_local_brand_fruns(db, data: dict, file_type=None) -> None:
    """After a new unit is applied, back-fill LocalBrand.Fruns from the
    production Brand table so the local tracking record is consistent."""
    brand_name = data.get("BrandName")
    fruns = data.get("Fruns")
    if not brand_name or not fruns:
        return

    from app.db.crud_brand import get_brand
    from app.models.brand import LocalBrand as _LB

    local = get_brand(db, brand_name, file_type=file_type)
    if local and (local.Fruns is None or local.Fruns < 0):
        local.Fruns = fruns
        db.commit()
        logger.debug("db_apply.local_brand_fruns_synced",
                    brand=brand_name, fruns=fruns)


def _share_franchisee_with_hq_group(db, record, franchisee_id: Optional[int]) -> None:
    """
    HQ-phone group (project toggle on): when a record that points at a NEW franchisee is
    applied, hand that franchisee to the other not-yet-applied members of its group that
    also point at a new franchisee, so the whole group ends up under ONE franchisee.

    No-op for records without MatchDetail["hq_group"] (toggle off) and for records that
    already carry an explicit MatchedFranchiseeId (e.g. a reviewer picked one).
    """
    if franchisee_id is None or record.MatchedFranchiseeId is not None:
        return
    group_key = ((record.MatchDetail or {}).get("hq_group") or {}).get("key")
    if not group_key:
        return

    from sqlalchemy import NVARCHAR, case, cast, func
    from app.models.project import Record

    new_franchisee_outcomes = {
        OUTCOME_IDS[_val(Outcome.NEW_UNIT_NEW_FRANCHISEE)],
        OUTCOME_IDS[_val(Outcome.EXISTING_UNIT_NEW_FRANCHISEE)],
    }
    md = cast(Record.MatchDetail, NVARCHAR(None))
    siblings = db.execute(
        select(Record).where(
            Record.ProjectId == record.ProjectId,
            Record.Id != record.Id,
            Record.MatchedFranchiseeId.is_(None),
            Record.OutcomeId.in_(new_franchisee_outcomes),
            Record.ReviewStatusId != REVIEW_STATUS_IDS[_val(ReviewStatus.applied)],
            case(
                (func.isjson(md) == 1, func.json_value(md, "$.hq_group.key")),
                else_=None,
            ) == group_key,
        )
    ).scalars().all()
    for sibling in siblings:
        sibling.MatchedFranchiseeId = franchisee_id
    if siblings:
        logger.info(
            "db_apply.hq_group_franchisee_shared",
            record_id=record.Id, franchisee_id=franchisee_id, shared_with=len(siblings),
        )


def _resolve_franchisee_id(db, data: dict) -> int:
    """
    Look up a Franchisee by exact name (case-insensitive). If found, return
    its existing ID. If not found, create a new Franchisee and return its ID.
    """
    from app.models.existing_data import Franchisee
    from app.services.apply.writers import _clean_str
    from sqlalchemy import func

    company_name = _clean_str(data.get("FranchiseeCompany"), 255) or ""
    if not company_name:
        company_name = _clean_str(data.get("UnitCompanyName"), 255) or ""
        if not company_name:
            _raw_contacts = data.get("Contacts") or []
            if isinstance(_raw_contacts, str):
                import json
                try:
                    _raw_contacts = json.loads(_raw_contacts)
                except Exception:
                    _raw_contacts = []
            _contact_names = []
            if isinstance(_raw_contacts, list):
                for c in _raw_contacts:
                    if isinstance(c, dict):
                        name = c.get("ContactName")
                        if name:
                            _contact_names.append(name)
                    elif isinstance(c, str) and c:
                        _contact_names.append(c)

            # Check flat contact name keys
            flat_contact_name = data.get("ContactName")
            if not _contact_names and flat_contact_name:
                _contact_names = [flat_contact_name]

            # Fallback to ContactField name
            val_key = ContactField.NAME.value if 'ContactField' in globals() else "ContactName"
            if not _contact_names and data.get(val_key):
                _contact_names = [data[val_key]]

            if _contact_names:
                company_name = " / ".join(_contact_names).strip()

    company_name = _clean_str(company_name, 255)
    if not company_name:
        raise ValueError("Franchisee name is missing - cannot create franchisee")

    fruns = data.get("Fruns") or data.get("fruns") or data.get("FRUNS")
    try:
        fruns = int(fruns) if fruns is not None else None
    except (ValueError, TypeError):
        fruns = None

    from app.services.apply.writers import _find_franchisee_by_name_in_brand
    existing = _find_franchisee_by_name_in_brand(db, company_name, fruns)

    if existing:
        logger.debug("db_apply.found_existing_franchisee",
            franchisee_id=existing.Id,
            name=company_name,
            fruns=fruns,
        )
        return existing.Id

    return _create_franchisee_for_record(db, data)


def _create_franchisee_for_record(db, data: dict) -> int:
    """Create a new Franchisee row from incoming data and return its ID."""
    from datetime import datetime, timezone
    from app.models.existing_data import Franchisee
    from app.services.apply.writers import _clean_str, _clean_int

    company_name = _clean_str(data.get("FranchiseeCompany"), 255) or ""
    if not company_name:
        company_name = _clean_str(data.get("UnitCompanyName"), 255) or ""
        if not company_name:
            _raw_contacts = data.get("Contacts") or []
            if isinstance(_raw_contacts, str):
                import json
                try:
                    _raw_contacts = json.loads(_raw_contacts)
                except Exception:
                    _raw_contacts = []
            _contact_names = []
            if isinstance(_raw_contacts, list):
                for c in _raw_contacts:
                    if isinstance(c, dict):
                        name = c.get("ContactName")
                        if name:
                            _contact_names.append(name)
                    elif isinstance(c, str) and c:
                        _contact_names.append(c)

            # Check flat contact name keys
            flat_contact_name = data.get("ContactName")
            if not _contact_names and flat_contact_name:
                _contact_names = [flat_contact_name]

            # Fallback to ContactField name
            val_key = ContactField.NAME.value if 'ContactField' in globals() else "ContactName"
            if not _contact_names and data.get(val_key):
                _contact_names = [data[val_key]]

            if _contact_names:
                company_name = " / ".join(_contact_names).strip()

    company_name = _clean_str(company_name, 255)
    if not company_name:
        raise ValueError("Franchisee name is missing - cannot create franchisee")
    franchisee = Franchisee(
        Name=company_name,
        Phone1=_clean_str(data.get("Phone1"), 50),
        Phone2=_clean_str(data.get("Phone2"), 50),
        Email=_clean_str(data.get("Email"), 255),
        Website=_clean_str(data.get("Website"), 255),
        CreatedAt=datetime.now(timezone.utc),
        UpdatedAt=datetime.now(timezone.utc),
    )
    db.add(franchisee)
    db.commit()
    logger.debug("db_apply.created_franchisee", franchisee_id=franchisee.Id, name=company_name)
    return franchisee.Id


def _schedule_brand_deletes(db, batch_id: str | int) -> None:
    from app.db.crud_project import get_project
    from app.db.crud_brand import schedule_brand_delete_if_fully_applied
    from app.models.project import Record
    from sqlalchemy import select, distinct, tuple_

    project = get_project(db, batch_id)
    if not project:
        return

    brand_ft_pairs = list(
        (db.execute(
            select(Record.BrandName, Record.FileTypeId)
            .where(Record.ProjectId == project.Id, Record.BrandName != None)  # noqa: E711
            .distinct()
        )).all()
    )
    for brand, ft in brand_ft_pairs:
        schedule_brand_delete_if_fully_applied(db, brand, file_type=ft)


def _apply_phone_update(db, unit_id: int, data: dict) -> dict:
    """Update Unit.Phone1 (and optionally Phone2/Ext1) for a partial_update phone record."""
    from datetime import datetime, timezone
    from sqlalchemy import select
    from app.models.existing_data import Unit, FranchiseeUnit
    from app.services.apply.writers import _clean_str

    unit = (db.execute(select(Unit).where(Unit.Id == unit_id))).scalar_one_or_none()
    if not unit:
        logger.warning("db_apply.phone_update_unit_not_found", unit_id=unit_id)
        return {}
    _ph1 = _clean_str(data.get("UnitPhone"), 50)    
    if _ph1: unit.Phone1 = _ph1
    _ph2 = _clean_str(data.get("UnitPhone2"), 50)
    if _ph2: unit.Phone2 = _ph2
    _ext = _clean_str(data.get("UnitPhoneExt"), 50)
    if _ext: unit.Ext1 = _ext
    unit.UpdatedAt = datetime.now(timezone.utc)
    logger.debug("db_apply.phone_updated", unit_id=unit_id)

    fu_row = db.execute(select(FranchiseeUnit).where(FranchiseeUnit.UnitID == unit_id)).scalars().first()
    franchisee_id = fu_row.FranchiseeID if fu_row else None
    return {"UnitId": unit_id, "FranchiseeId": franchisee_id}
