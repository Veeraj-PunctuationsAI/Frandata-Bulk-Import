"""
app/tasks/partial/__init__.py
──────────────────────────────
Entry point for partial-update imports.
Dispatched from _task_import._async_process when file_type == FileType.partial_update.
Reads project.SubType and delegates to the appropriate processor module.

Sub-type → module mapping:
  phone_by_address        → _phone.process_phone_by_address
  phone_by_unit_id        → _phone.process_phone_by_unit_id
  units_for_franchisee    → _units.process_units_for_franchisee
  contact_social          → _contacts.process_contact_social
  contact_by_id           → _contacts.process_contact_by_id
  contacts_for_franchisee → _contacts.process_contacts_for_franchisee
  contacts_by_company     → _contacts.process_contacts_by_company
"""
from __future__ import annotations

import structlog

from app.enums import FileType, PartialUpdateSubType, ProjectStatus, ReviewStatus
from app.tasks._task_helpers import _parse_file_to_rows, _apply_column_aliases
from app.tasks.db_run import _db_run
from app.db.session import SessionLocal
from sqlalchemy import select
from app.models.project import Project as DBProject, Record as DBRecord
from app.services.storage import read_file
from app.db.crud_project import get_project, update_project_status, bulk_insert_records
from app.db.crud_task import upsert_task, update_task_progress, mark_task_terminal
from app.db.crud_audit import get_setting_typed
from app.db.id_maps import REVIEW_STATUS_IDS, _val
from app.db.crud_brand import get_or_create_brand
from app.tasks.partial._phone import process_phone_by_address, process_phone_by_unit_id
from app.tasks.partial._units import process_units_for_franchisee
from app.tasks.partial._contacts import (
    process_contact_social,
    process_contact_by_id,
    process_contacts_for_franchisee,
    process_contacts_by_company,
)

logger = structlog.get_logger(__name__)


def _process_partial(
    project_id: str,
    file_path: str,
    file_type: FileType,
    uploaded_by_id: str,
    fuzzy_threshold: float,
    sheet_name: str | None = None,
    task=None,
) -> dict:
    _PROCESSORS = {
        PartialUpdateSubType.phone_by_address:        process_phone_by_address,
        PartialUpdateSubType.phone_by_unit_id:        process_phone_by_unit_id,
        PartialUpdateSubType.units_for_franchisee:    process_units_for_franchisee,
        PartialUpdateSubType.contact_social:          process_contact_social,
        PartialUpdateSubType.contact_by_id:           process_contact_by_id,
        PartialUpdateSubType.contacts_for_franchisee: process_contacts_for_franchisee,
        PartialUpdateSubType.contacts_by_company:     process_contacts_by_company,
    }

    task_id = task.request.id if task else None
    _display_name = file_path.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if "_" in _display_name:
        _display_name = "_".join(_display_name.split("_")[1:])

    # ── Phase 1: mark project as processing (short-lived session + retry) ─────
    db_init = SessionLocal()
    try:
        project_obj = get_project(db_init, project_id)
        if not project_obj:
            raise ValueError(f"Project {project_id} not found.")
        project_id_int = project_obj.Id
    finally:
        db_init.close()

    def _setup(db):
        update_project_status(db, project_id_int, ProjectStatus.processing)
        if task_id:
            upsert_task(
                db, task_id=task_id, user_id=uploaded_by_id, task_type="import",
                project_id=project_id, file_name=_display_name, status="STARTED",
            )
    _db_run(_setup)

    db = SessionLocal()
    try:
        project = get_project(db, project_id)
        sub_type_str = project.SubType if project else None
        try:
            sub_type = PartialUpdateSubType(sub_type_str) if sub_type_str else None
        except ValueError:
            sub_type = None

        if sub_type is None:
            update_project_status(
                db, project_id_int, ProjectStatus.failed,
                error_message=f"Unknown or missing SubType '{sub_type_str}'.",
            )
            db.commit()
            return {"error": f"Unknown sub_type '{sub_type_str}'"}

        fuzzy_threshold = get_setting_typed(db, "fuzzy_match_threshold", fuzzy_threshold)
        fuzzy_company_threshold = get_setting_typed(db, "fuzzy_company_threshold", fuzzy_threshold)
        fuzzy_contact_threshold = get_setting_typed(db, "fuzzy_contact_threshold", fuzzy_threshold)

        file_bytes = read_file(file_path)
        raw_totalRecords, _col_names, rows = _parse_file_to_rows(
            file_bytes, file_path, file_type, sheet_name=sheet_name, group_by_address=False,
            project_id=project_id,
            task_id=task_id,
        )
        del file_bytes

        # Apply sub-type column aliases so processors always see canonical names
        # (mirrors what validate_partial_update does at analyze time)
        from app.services.file_validator import PARTIAL_UPDATE_SCHEMAS
        _schema = PARTIAL_UPDATE_SCHEMAS.get(sub_type.value, {})
        _aliases: dict[str, str] = _schema.get("_aliases", {})
        _rename = _apply_column_aliases(rows, _aliases)
        if _rename:
            logger.info(
                "partial_update.column_aliases_applied",
                sub_type=sub_type.value, renamed=_rename,
            )

        project_db_id = db.execute(
            select(DBProject.Id).where(DBProject.ProjectId == project_id)
        ).scalar()
        
        applied_row_numbers = set()
        if project_db_id is not None:
            applied_row_numbers = set(
                db.execute(
                    select(DBRecord.RowNumber).where(
                        DBRecord.ProjectId == project_db_id,
                        DBRecord.ReviewStatusId == REVIEW_STATUS_IDS[_val(ReviewStatus.applied)]
                    )
                ).scalars().all()
            )

        unapplied_rows = []
        for row in rows:
            rn = int(row.get("_row_number") or 0)
            if rn not in applied_row_numbers:
                unapplied_rows.append(row)
        rows = unapplied_rows
        total_rows = len(rows)

        logger.info(
            "partial_update.parsed",
            project_id=project_id, sub_type=sub_type.value, total_rows=total_rows,
        )

        processor = _PROCESSORS.get(sub_type)
        if processor is None:
            update_project_status(
                db, project_id_int, ProjectStatus.failed,
                error_message=f"No processor registered for sub_type '{sub_type.value}'.",
            )
            db.commit()
            return {"error": "No processor"}
        
        db.expire_all()
        project = get_project(db, project_id)
        if project and project.Status == ProjectStatus.failed:
            raise RuntimeError("Task stopped by user.")

        try:
            all_records, counts = processor(
                db=db,
                project_id=project_id,
                rows=rows,
                uploaded_by_id=uploaded_by_id,
                fuzzy_threshold=float(fuzzy_threshold),
                fuzzy_company_threshold=float(fuzzy_company_threshold),
                fuzzy_contact_threshold=float(fuzzy_contact_threshold),
            )
            bulk_insert_records(db, all_records)
            db.commit()

            # Ensure LocalBrand rows exist for all brands in the file.
            # Counts are now computed live via column_property — no stored values to update.
            _seen_brand_keys: set = set()
            for rec in all_records:
                brand_nm = rec.get("BrandName") or ""
                if not brand_nm:
                    continue
                fruns_raw = (rec.get("IncomingData") or {}).get("Fruns")
                try:
                    fruns_int = int(float(fruns_raw)) if fruns_raw is not None else None
                except (TypeError, ValueError):
                    fruns_int = None
                key = (brand_nm, fruns_int)
                if key not in _seen_brand_keys:
                    _seen_brand_keys.add(key)
                    get_or_create_brand(
                        db, brand_name=brand_nm,
                        file_type=FileType.partial_update, fruns=fruns_int,
                    )
            db.commit()

            update_project_status(db, project_id_int, ProjectStatus.review)
            project = get_project(db, project_id)
            if project:
                project.totalRecords = raw_totalRecords
            db.commit()

            logger.info(
                "partial_update.completed",
                project_id=project_id,
                sub_type=sub_type.value,
                total_rows=total_rows,
                need_review=counts.get("need_review", 0),
                auto_approved=counts.get("auto_approved", 0),
                new_record=counts.get("new_record", 0),
            )
        except Exception as exc:
            logger.error("partial_update.failed", project_id=project_id, error=str(exc), exc_info=True)
            update_project_status(
                db, project_id_int, ProjectStatus.failed, error_message=str(exc),
            )
            db.commit()
            if task_id:
                mark_task_terminal(db, task_id, "FAILURE", error_message=str(exc))
                db.commit()
            raise

        if task_id:
            mark_task_terminal(db, task_id, "SUCCESS")
            db.commit()

        return {"project_id": project_id, "total_rows": total_rows, "counts": counts}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def is_project_cancelled(db, project_id: str) -> bool:
    """Helper to cooperatively check if project status has been set to failed/cancelled."""
    from app.models.project import Project as DBProject, ProjectStatus
    from sqlalchemy import select
    try:
        stmt = select(DBProject.Status).where(DBProject.ProjectId == project_id).with_hint(DBProject, "WITH (NOLOCK)")
        status = db.execute(stmt).scalar()
        return status == ProjectStatus.failed
    except Exception:
        return False

