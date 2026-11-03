"""
app/db/crud_project.py
Database helpers for FitUploadFiles and FitRecords.
"""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from typing import Callable, Generator, Optional
from sqlalchemy import and_, case, cast, delete, func, literal_column, or_, select, text, update
from sqlalchemy.dialects.mssql import NVARCHAR
from sqlalchemy.orm import Session
from app.enums import MatchType as _MT, ReviewStatus as _RS, Outcome as _O, ContactField
from app.models.user import User
from sqlalchemy.orm.attributes import flag_modified
from app.models.project import (
    FileType, MatchType, PartialUpdateSubType, Project, ProjectStatus, Record, ReviewStatus,
)
from app.db.id_maps import (
    MATCH_TYPE_IDS as _MATCH_TYPE_IDS,
    OUTCOME_IDS as _OUTCOME_IDS,
    REVIEW_STATUS_IDS as _REVIEW_STATUS_IDS,
    FILE_TYPE_IDS as _FILE_TYPE_IDS,
    _val,
)




def create_project(
    db: Session,
    project_id: str,
    file_name: str,
    file_type: FileType,
    uploaded_by: str,
    file_path: Optional[str] = None,
    status: ProjectStatus = ProjectStatus.uploading,
    sub_type: Optional[str] = None,
    sheet_name: Optional[str] = None,
    project_settings: Optional[dict] = None,
) -> Project:
    project = Project(
        ProjectId=project_id,
        FileName=file_name,
        FileType=file_type,
        SubType=sub_type,
        UploadedBy=uploaded_by,
        FilePath=file_path,
        Status=status,
        CreatedBy=uploaded_by,
        SheetName=sheet_name,
        ProjectSettings=project_settings,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


def get_project(db: Session, project_id: str | int) -> Optional[Project]:
    if isinstance(project_id, int):
        result = db.execute(
            select(Project).where(Project.Id == project_id)
        )
    elif isinstance(project_id, str) and project_id.isdigit():
        result = db.execute(
            select(Project).where(Project.Id == int(project_id))
        )
    else:
        result = db.execute(
            select(Project).where(Project.ProjectId == project_id)
        )
    return result.scalar_one_or_none()


def delete_project(db: Session, project_id: str) -> bool:
    """Delete a project and all its child records quickly using bulk delete."""
    project = get_project(db, project_id)
    if not project:
        return False
    # Bulk delete records associated with the project directly in the DB
    db.execute(delete(Record).where(Record.ProjectId == project.Id))
    db.delete(project)
    db.commit()
    return True


def delete_old_project_records(db: Session, project_id: int | str) -> bool:
    # Delete existing records from Record table that have NOT been applied
    project = get_project(db, project_id)
    if not project:
        return False
    db.execute(
        delete(Record).where(
            Record.ProjectId == project.Id,
            Record.ReviewStatusId != _REVIEW_STATUS_IDS[_val(ReviewStatus.applied)],
            Record.ReviewStatusId != _REVIEW_STATUS_IDS[_val(ReviewStatus.archived)]
        )
    )
    return True


def delete_project_records_in_chunks(
    db: Session,
    project_id: int,
    chunk_size: int = 500,
    on_chunk: Callable[[int, int], None] | None = None,
) -> int:
    """
    Delete all FitRecords for a project in batches of `chunk_size`.

    After every committed batch `on_chunk(deleted_so_far, total)` is called
    so the caller (Celery task) can push PROGRESS state to the result backend.

    Returns the total number of record rows deleted.
    """
    # Count total records up-front so the caller can show a denominator
    total: int = db.execute(
        select(func.count()).select_from(Record).where(Record.ProjectId == project_id)
    ).scalar_one()

    deleted = 0

    if total == 0:
        return 0

    # Chunk-delete: fetch a page of PKs then delete them.
    # Using a subquery of PKs avoids holding a lock on the full table.
    while True:
        id_page = db.execute(
            select(Record.Id)
            .where(Record.ProjectId == project_id)
            .limit(chunk_size)
        ).scalars().all()

        if not id_page:
            break

        db.execute(delete(Record).where(Record.Id.in_(id_page)))
        db.commit()

        deleted += len(id_page)
        if on_chunk:
            on_chunk(deleted, total)

    return deleted

def check_file_exists_by_filetype_and_sub_type(
    db: Session,
    file_name: str,
    file_type: FileType,
    sub_type: Optional[PartialUpdateSubType] = None,
) -> bool:
    """Check if a project with the same file name, type, and optional sub_type already exists."""
    existing = db.execute(
        select(Project).where(
            and_(
                Project.FileName == file_name,
                Project.FileType == file_type,
                Project.SubType == sub_type if sub_type is not None else True,
                Project.Status.notin_([ProjectStatus.uploaded, ProjectStatus.failed]),  # ignore projects still in 'uploaded' or 'failed' status to allow re-uploads after failed attempts
            )
        ).limit(1)
    ).scalar_one_or_none()

    return existing is not None


def _record_counts_subq():
    """Single subquery: one row per ProjectId with all aggregate counts.
    Used in list and detail endpoints so counts are fetched in one JOIN, not 5 correlated subqueries per row."""
    _db_only_id = _MATCH_TYPE_IDS[_val(MatchType.db_only)]
    db_only_excl = Record.MatchTypeId != _db_only_id
    return (
        select(
            Record.ProjectId,
            func.sum(case((db_only_excl, 1), else_=0)).label("TotalRows"),
            func.sum(case(((Record.ReviewStatusId == _REVIEW_STATUS_IDS[_val(ReviewStatus.approved)]) & db_only_excl, 1), else_=0)).label("ApprovedCount"),
            func.sum(case(((Record.ReviewStatusId == _REVIEW_STATUS_IDS[_val(ReviewStatus.rejected)]) & db_only_excl, 1), else_=0)).label("RejectedCount"),
            func.sum(case(((Record.ReviewStatusId == _REVIEW_STATUS_IDS[_val(ReviewStatus.applied)])  & db_only_excl, 1), else_=0)).label("AppliedCount"),
            func.sum(case(((Record.ReviewStatusId == _REVIEW_STATUS_IDS[_val(ReviewStatus.archived)]) & db_only_excl, 1), else_=0)).label("ArchivedCount"),
            func.sum(case(((Record.MatchTypeId == _MATCH_TYPE_IDS[_val(MatchType.need_review)]) & db_only_excl, 1), else_=0)).label("NeedReview"),
            func.sum(case(((Record.MatchTypeId == _MATCH_TYPE_IDS[_val(MatchType.new_record)]) & db_only_excl, 1), else_=0)).label("NewRecords"),
            func.sum(case(
                (and_(
                    Record.ReviewStatusId.in_([
                        _REVIEW_STATUS_IDS[_val(ReviewStatus.approved)],
                        _REVIEW_STATUS_IDS[_val(ReviewStatus.applied)],
                    ]),
                    Record.EditedData.isnot(None),
                    db_only_excl,
                ), 1),
                else_=0,
            )).label("EditedCount"),
            func.sum(case(((Record.ReviewStatusId == _REVIEW_STATUS_IDS[_val(ReviewStatus.pending)]) & db_only_excl, 1), else_=0)).label("PendingCount"),
        )
        .group_by(Record.ProjectId)
        .subquery("rc")
    )


def _project_select_with_counts(rc):
    """SELECT clause for Project + all count columns from the rc subquery."""
    return select(
        Project.Id, Project.ProjectId, Project.FileName, Project.FileType,
        Project.SubType, Project.Status, Project.ErrorMessage,
        Project.CreatedAt, Project.CompletedAt, Project.totalRecords,
        func.coalesce(rc.c.TotalRows,     0).label("TotalRows"),
        func.coalesce(rc.c.TotalRows,     0).label("ProcessedRows"),
        func.coalesce(rc.c.ApprovedCount, 0).label("ApprovedCount"),
        func.coalesce(rc.c.RejectedCount, 0).label("RejectedCount"),
        func.coalesce(rc.c.AppliedCount,  0).label("AppliedCount"),
        func.coalesce(rc.c.ArchivedCount, 0).label("ArchivedCount"),
        func.coalesce(rc.c.NeedReview,    0).label("NeedReview"),
        func.coalesce(rc.c.NewRecords,    0).label("NewRecords"),
        func.coalesce(rc.c.EditedCount,   0).label("EditedCount"),
        func.coalesce(rc.c.PendingCount,  0).label("PendingCount"),
    ).outerjoin(rc, rc.c.ProjectId == Project.Id)


def get_project_with_counts(db: Session, project_id: str):
    """Return one Row with all ProjectResponse fields including counts — one query total."""
    rc = _record_counts_subq()
    return db.execute(
        _project_select_with_counts(rc).where(Project.ProjectId == project_id)
    ).first()


def list_projects(
    db: Session,
    skip: int = 0,
    limit: int = 50,
    uploaded_by: Optional[str] = None,
    status: Optional[ProjectStatus] = None,
    file_type: Optional[FileType] = None,
    search: Optional[str] = None,
    sort_by: Optional[str] = None,
    sort_dir: Optional[str] = None,
) -> tuple[list, int]:
    # Build shared filter list — applied to both the count query and the data query
    filters = [Project.Status != ProjectStatus.uploaded]
    if uploaded_by: filters.append(Project.UploadedBy == uploaded_by)
    if status:      filters.append(Project.Status == status)
    if file_type:   filters.append(Project.FileType == file_type)
    if search:      filters.append(Project.FileName.contains(search))

    total = db.execute(
        select(func.count(Project.ProjectId)).where(*filters)
    ).scalar_one()

    # Dynamic sorting support
    sort_map = {
        "FileName": Project.FileName,
        "Status": Project.Status,
        "TotalRows": literal_column("TotalRows"),
        "ApprovedCount": literal_column("ApprovedCount"),
        "PendingCount": literal_column("PendingCount"),
        "AppliedCount": literal_column("AppliedCount"),
        "ArchivedCount": literal_column("ArchivedCount"),
        "CreatedAt": Project.CreatedAt,
    }

    sort_col = Project.CreatedAt
    if sort_by:
        for key, val in sort_map.items():
            if key.lower() == sort_by.lower():
                sort_col = val
                break

    if sort_dir and sort_dir.lower() == "asc":
        order_clause = sort_col.asc()
    else:
        order_clause = sort_col.desc()

    # One LEFT JOIN to the counts subquery — no N×5 correlated subqueries
    rc   = _record_counts_subq()
    rows = db.execute(
        _project_select_with_counts(rc)
        .where(*filters)
        .order_by(order_clause)
        .offset(skip).limit(limit)
    ).all()

    return rows, total


def update_project_status(
    db: Session,
    project_id: int,
    status: ProjectStatus,
    error_message: Optional[str] = None,
    updated_by: Optional[str] = None,
) -> None:
    values: dict = {"Status": status}
    if error_message:
        values["ErrorMessage"] = error_message
    if updated_by:
        values["UpdatedBy"] = updated_by
        values["UpdatedAt"] = datetime.now(timezone.utc)
    if status == ProjectStatus.completed:
        values["CompletedAt"] = datetime.now(timezone.utc)
    db.execute(
        update(Project).where(Project.Id == project_id).values(**values)
    )


def recalculate_project_status(db: Session, project_id: int | str) -> ProjectStatus:
    """Re-derive the project status from its records and persist it.

    Rules:
    - Skip projects that are still processing / uploading / failed — those have
      their own lifecycle and should not be touched here.
    - If ALL non-db_only records are in ``applied`` or ``completed`` review status
      → set project status to ``completed``.
    - Otherwise → set project status to ``review``.

    Returns the new status that was written.
    """
    project = get_project(db, project_id)
    if not project:
        return ProjectStatus.review

    # Don't interfere with non-review lifecycle states (e.g. processing, uploading, failed)
    if project.Status not in (ProjectStatus.review, ProjectStatus.completed, ProjectStatus.applying):
        return project.Status

    _pending_id  = _REVIEW_STATUS_IDS[_val(ReviewStatus.pending)]
    _approved_id = _REVIEW_STATUS_IDS[_val(ReviewStatus.approved)]

    # Count records still waiting to be reviewed or applied
    remaining = db.execute(
        select(func.count(Record.Id)).where(
            Record.ProjectId == project.Id,
            Record.ReviewStatusId.in_([_pending_id, _approved_id]),
        )
    ).scalar_one() or 0

    new_status = ProjectStatus.completed if remaining == 0 else ProjectStatus.review
    update_project_status(db, project.Id, new_status)
    return new_status


# SQL Server ODBC hard limit is 2100 parameters per statement.
# Keep IN-clause batches well below that.
_MSSQL_IN_LIMIT = 200


def bulk_insert_records(db: Session, records: list[dict]) -> None:
    if not records:
        return

    # Map string ProjectIds to integer Ids
    project_uuids = [p for p in {r.get("ProjectId") for r in records} if p and isinstance(p, str)]
    uuid_to_id = {}
    if project_uuids:
        projects = db.execute(
            select(Project.ProjectId, Project.Id).where(Project.ProjectId.in_(project_uuids))
        ).all()
        uuid_to_id = {p.ProjectId: p.Id for p in projects}

    for r in records:
        pid = r.get("ProjectId")
        if isinstance(pid, str) and pid in uuid_to_id:
            r["ProjectId"] = uuid_to_id[pid]

    project_ids = [p for p in {r.get("ProjectId") for r in records} if p]
    hashes = [r["DataHash"] for r in records if r.get("DataHash")]
    is_partial_batch = any(r.get("FileType") == FileType.partial_update for r in records)

    partial_existing_keys: set[tuple] = set()   # key = (ProjectId, BrandName, DataHash)
    unit_existing_keys: set[tuple] = set()       # key = (ProjectId, DataHash) — from DB
    unit_seen_in_batch: set[tuple] = set()       # key = (ProjectId, DataHash) — intra-batch

    # Always check DB for existing unit/hq records so that applied/completed rows
    # kept by delete_old_project_records are not re-inserted on refresh.
    if not is_partial_batch:
        for i in range(0, max(len(hashes), 1), _MSSQL_IN_LIMIT):
            batch_hashes = hashes[i: i + _MSSQL_IN_LIMIT]
            if not batch_hashes:
                break
            existing = db.execute(
                select(Record.ProjectId, Record.DataHash)
                .where(
                    Record.DataHash.in_(batch_hashes),
                    Record.ProjectId.in_(project_ids),
                )
            ).all()
            for r in existing:
                unit_existing_keys.add((r.ProjectId, r.DataHash))

    if is_partial_batch:
        # For partial_update we still need to skip re-uploads within the same project.
        for i in range(0, max(len(hashes), 1), _MSSQL_IN_LIMIT):
            batch_hashes = hashes[i: i + _MSSQL_IN_LIMIT]
            if not batch_hashes:
                break
            existing = (db.execute(
                select(Record.ProjectId, Record.BrandName, Record.DataHash)
                .where(
                    Record.DataHash.in_(batch_hashes),
                    Record.ProjectId.in_(project_ids),
                )
            )).all()
            for r in existing:
                partial_existing_keys.add((r.ProjectId, r.BrandName, r.DataHash))

    to_insert = []
    for rec in records:
        data_hash = rec.get("DataHash")
        if not data_hash:
            to_insert.append(rec)
            continue

        if is_partial_batch:
            key = (rec.get("ProjectId"), rec.get("BrandName"), data_hash)
            if key in partial_existing_keys:
                continue  # keep existing partial row immutable
            partial_existing_keys.add(key)
        else:
            key = (rec.get("ProjectId"), data_hash)
            if key in unit_existing_keys:
                continue  # skip rows already in DB (e.g. applied/completed kept on refresh)
            if key in unit_seen_in_batch:
                continue  # dedupe within the same upload batch
            unit_seen_in_batch.add(key)

        to_insert.append(rec)

    if to_insert:
        from app.models.brand import LocalBrand
        
        # Load all existing brands from the database
        brands_q = db.execute(
            select(LocalBrand.Id, LocalBrand.BrandName, LocalBrand.Fruns, LocalBrand.FileTypeId)
        ).all()

        # Map both (Fruns, FileTypeId) and (BrandName.upper(), FileTypeId) to Id
        brand_to_id = {}
        for b in brands_q:
            if b.Fruns is not None:
                brand_to_id[(b.Fruns, b.FileTypeId)] = b.Id
            if b.BrandName:
                brand_to_id[(b.BrandName.strip().upper(), b.FileTypeId)] = b.Id

        # Query DB once for current min Fruns to base our negative sequence on
        current_min = db.execute(select(func.min(LocalBrand.Fruns))).scalar() or 0
        next_neg = min(current_min, 0) - 1

        for r in to_insert:
            b_name = r.get("BrandName")
            ft_id = r.get("FileTypeId")
            if not b_name:
                continue

            fr = r.get("Fruns")
            fr_int = None
            if fr is not None:
                try:
                    fr_int = int(float(fr))
                except (TypeError, ValueError):
                    pass

            # 1. Look up by Fruns first, then fallback to case-insensitive BrandName
            b_key = (fr_int, ft_id) if fr_int is not None else None
            name_key = (b_name.strip().upper(), ft_id)

            brand_id = None
            if b_key and b_key in brand_to_id:
                brand_id = brand_to_id[b_key]
            elif name_key in brand_to_id:
                brand_id = brand_to_id[name_key]

            # 2. If the brand does not exist, create it on the fly
            if brand_id is None:
                target_fr = fr_int if fr_int is not None else next_neg
                if fr_int is None:
                    next_neg -= 1

                new_brand = LocalBrand(BrandName=b_name.strip(), FileTypeId=ft_id, Fruns=target_fr)
                db.add(new_brand)
                db.flush()  # Populates new_brand.Id
                brand_id = new_brand.Id

                # Cache it so other records in this batch reuse it
                if target_fr is not None:
                    brand_to_id[(target_fr, ft_id)] = brand_id
                brand_to_id[name_key] = brand_id

            r["BrandId"] = brand_id

        insert_payload = []
        for r in to_insert:
            brand_name = r.get("BrandName")
            ft_id = r.get("FileTypeId")

            insert_payload.append({
                "ProjectId":           r["ProjectId"],
                "BrandName":           brand_name,
                "Fruns":               r.get("Fruns"),
                "RowNumber":           r["RowNumber"],
                "DataHash":            r.get("DataHash"),
                "ConfidenceScore":     r.get("ConfidenceScore"),
                "MatchedFranchiseeId": r.get("MatchedFranchiseeId"),
                "MatchedUnitId":       r.get("MatchedUnitId"),
                "MatchDetail":         r.get("MatchDetail") or r.get("MatchDetails"),
                "AiReasoning":         r.get("AiReasoning"),
                "CreatedBy":           r.get("CreatedBy"),
                "MatchTypeId":         r.get("MatchTypeId"),
                "OutcomeId":           r.get("OutcomeId"),
                "ReviewStatusId":      r.get("ReviewStatusId"),
                "FileTypeId":          ft_id,
                "BrandId":             r.get("BrandId"),
            })

        db.execute(
            Record.__table__.insert(),
            insert_payload,
        )

        # ── Step 2: Child Table Splits (UnitRecords, PartialRecords, Candidates) ──
        project_ids = list({r["ProjectId"] for r in insert_payload})
        data_hashes = list(
            {
                r["DataHash"]
                for r in to_insert
                if r.get("DataHash") is not None
            }
        )

        db_rows = []

        # Fetch ONLY the Record rows that belong to this batch.
        for i in range(0, max(len(data_hashes), 1), _MSSQL_IN_LIMIT):
            batch_hashes = data_hashes[i : i + _MSSQL_IN_LIMIT]

            if not batch_hashes:
                continue

            rows = db.execute(
                select(
                    Record.Id,
                    Record.ProjectId,
                    Record.DataHash,
                    Record.FileTypeId,
                    Record.MatchedFranchiseeId,
                    Record.MatchedUnitId,
                ).where(
                    Record.ProjectId.in_(project_ids),
                    Record.DataHash.in_(batch_hashes),
                )
            ).all()

            db_rows.extend(rows)

        to_insert_map = {
            (r["ProjectId"], r["DataHash"]): r
            for r in to_insert
        }

        from app.models.record_types import (
            UnitRecord,
            UnitCandidateRecord,
            PartialRecord,
            PartialCandidateRecord,
        )

        unit_recs_payload = []
        unit_cands_payload = []
        partial_recs_payload = []
        partial_cands_payload = []

        for r_db in db_rows:
            key = (r_db.ProjectId, r_db.DataHash)

            if key not in to_insert_map:
                continue

            r_orig = to_insert_map[key]
            rec_id = r_db.Id
            ft_id = r_db.FileTypeId
            mfid = r_db.MatchedFranchiseeId
            munit_id = r_db.MatchedUnitId

            incoming = r_orig.get("IncomingData") or {}
            existing = r_orig.get("ExistingData") or []

            if not isinstance(existing, list):
                existing = []

            if ft_id in (1, 2):  # unit_address or hq_address
                unit_recs_payload.append(
                    _extract_unit_record_dict(rec_id, incoming)
                )
                unit_cands_payload.extend(
                    _extract_unit_candidate_dicts(
                        rec_id,
                        existing,
                        munit_id,
                        mfid,
                    )
                )

            elif ft_id == 3:  # partial_update
                proj_subtype = getattr(r_db.project, "SubType", None) if hasattr(r_db, "project") and r_db.project else r_orig.get("SubType")
                partial_recs_payload.append(
                    _extract_partial_record_dict(rec_id, incoming, sub_type=proj_subtype)
                )
                partial_cands_payload.extend(
                    _extract_partial_candidate_dicts(
                        rec_id,
                        existing,
                        munit_id,
                        mfid,
                        sub_type=proj_subtype,
                    )
                )

        def _existing_record_ids(model, record_ids: list) -> set:
            """Return the set of RecordIds already present in a child table."""
            existing = set()
            for i in range(0, max(len(record_ids), 1), _MSSQL_IN_LIMIT):
                batch = record_ids[i : i + _MSSQL_IN_LIMIT]
                if not batch:
                    continue
                rows = db.execute(
                    select(model.RecordId).where(model.RecordId.in_(batch))
                ).scalars().all()
                existing.update(rows)
            return existing

        if unit_recs_payload:
            existing_unit_ids = _existing_record_ids(
                UnitRecord, [r["RecordId"] for r in unit_recs_payload]
            )
            unit_recs_payload = [r for r in unit_recs_payload if r["RecordId"] not in existing_unit_ids]
            if unit_recs_payload:
                db.execute(UnitRecord.__table__.insert(), unit_recs_payload)

        if unit_cands_payload:
            existing_unit_cand_ids = _existing_record_ids(
                UnitCandidateRecord, [r["RecordId"] for r in unit_cands_payload]
            )
            unit_cands_payload = [r for r in unit_cands_payload if r["RecordId"] not in existing_unit_cand_ids]
            if unit_cands_payload:
                db.execute(UnitCandidateRecord.__table__.insert(), unit_cands_payload)

        if partial_recs_payload:
            existing_partial_ids = _existing_record_ids(
                PartialRecord, [r["RecordId"] for r in partial_recs_payload]
            )
            partial_recs_payload = [r for r in partial_recs_payload if r["RecordId"] not in existing_partial_ids]
            if partial_recs_payload:
                db.execute(PartialRecord.__table__.insert(), partial_recs_payload)

        if partial_cands_payload:
            existing_partial_cand_ids = _existing_record_ids(
                PartialCandidateRecord, [r["RecordId"] for r in partial_cands_payload]
            )
            partial_cands_payload = [r for r in partial_cands_payload if r["RecordId"] not in existing_partial_cand_ids]
            if partial_cands_payload:
                db.execute(PartialCandidateRecord.__table__.insert(), partial_cands_payload)





def _build_search_condition(search: str, search_field: Optional[str], file_type: Optional["FileType"] = None, db_only: bool = False):
    """Return a SQLAlchemy WHERE condition for the given search term + target field using child tables."""
    from sqlalchemy import or_, cast, NVARCHAR
    from app.models.record_types import UnitRecord, PartialRecord
    sv = f"%{search}%"
    
    if search_field == "brand_name":
        return Record.BrandName.ilike(sv)

    if file_type in (FileType.unit_address, FileType.hq_address):
        if search_field == "company_name":
            return UnitRecord.UnitCompanyName.ilike(sv)
        if search_field == "address":
            return or_(
                UnitRecord.Address1.ilike(sv),
                UnitRecord.Address2.ilike(sv),
                UnitRecord.HQAddress1.ilike(sv),
            )
        # General / default search
        return or_(
            Record.BrandName.ilike(sv),
            UnitRecord.UnitCompanyName.ilike(sv),
            UnitRecord.Address1.ilike(sv),
            UnitRecord.Address2.ilike(sv),
            UnitRecord.HQAddress1.ilike(sv),
            cast(UnitRecord.Contacts, NVARCHAR).ilike(sv)
        )
    elif file_type == FileType.partial_update:
        if search_field == "company_name":
            return or_(
                PartialRecord.UnitCompanyName.ilike(sv),
                PartialRecord.CompanyName.ilike(sv)
            )
        if search_field == "address":
            return or_(
                PartialRecord.Address1.ilike(sv),
                PartialRecord.Address2.ilike(sv)
            )
        # General / default search
        return or_(
            Record.BrandName.ilike(sv),
            PartialRecord.UnitCompanyName.ilike(sv),
            PartialRecord.CompanyName.ilike(sv),
            PartialRecord.Address1.ilike(sv),
            PartialRecord.Address2.ilike(sv),
            PartialRecord.ContactName.ilike(sv)
        )
    else:
        # Fallback to broad search if file_type is unknown
        return or_(
            Record.BrandName.ilike(sv),
            UnitRecord.UnitCompanyName.ilike(sv),
            PartialRecord.UnitCompanyName.ilike(sv),
            PartialRecord.CompanyName.ilike(sv),
            UnitRecord.Address1.ilike(sv),
            UnitRecord.Address2.ilike(sv),
            UnitRecord.HQAddress1.ilike(sv),
            PartialRecord.Address1.ilike(sv),
            PartialRecord.Address2.ilike(sv),
            PartialRecord.ContactName.ilike(sv),
            cast(UnitRecord.Contacts, NVARCHAR).ilike(sv)
        )


def fetch_live_existing_data(db: Session, file_type_id: int, match_detail: dict) -> list[dict]:
    if not match_detail:
        return []

    from sqlalchemy import select
    from app.models.existing_data import Unit, Address, FranchiseeUnit, Franchisee, FranchiseeOffice, FranchiseeContact, Contact, Brand

    if file_type_id in (1, 2):  # unit_address or hq_address
        unit_id = match_detail.get("matched_unit_id") or match_detail.get("unit_id") or match_detail.get("candidate_id")
        if not unit_id:
            return []
        try:
            unit = db.execute(select(Unit).where(Unit.Id == int(unit_id))).scalars().first()
        except Exception:
            unit = None
        if not unit:
            return []

        cand: dict = {
            "UnitId": unit.Id,
            "UnitStoreId": unit.UnitNumber,
            "UnitCompanyName": unit.UnitCompanyName,
            "UnitPhone": unit.Phone1,
            "UnitPhone2": unit.Phone2,
            "UnitPhoneExt": unit.Ext1,
            "UnitEmail": unit.Email,
        }

        if unit.FRUNS:
            cand["Fruns"] = unit.FRUNS
            try:
                brand = db.execute(select(Brand).where(Brand.FRUNS == unit.FRUNS)).scalars().first()
            except Exception:
                brand = None
            if brand:
                cand["BrandName"] = brand.BrandName

        if unit.AddressID:
            try:
                addr = db.execute(select(Address).where(Address.Id == unit.AddressID)).scalars().first()
            except Exception:
                addr = None
            if addr:
                cand.update({
                    "Address1": addr.Address1, "Address2": addr.Address2,
                    "City": addr.City, "State": addr.State, "Zip": addr.Zip,
                    "County": addr.County, "Zip4": addr.Zip4, "MSA": addr.MSA, "CBSA": addr.CBSA,
                })

        try:
            fu = db.execute(select(FranchiseeUnit).where(FranchiseeUnit.UnitID == unit.Id)).scalars().first()
        except Exception:
            fu = None
        if fu:
            try:
                fran = db.execute(select(Franchisee).where(Franchisee.Id == fu.FranchiseeID)).scalars().first()
            except Exception:
                fran = None
            if fran:
                cand["FranchiseeCompany"] = fran.Name
                cand["FranchiseeId"] = fran.Id

                try:
                    fo = db.execute(
                        select(FranchiseeOffice)
                        .where(FranchiseeOffice.FranchiseeID == fran.Id, FranchiseeOffice.IsHQ == True)
                    ).scalars().first()
                except Exception:
                    fo = None
                if fo and fo.AddressID:
                    try:
                        hq_addr = db.execute(select(Address).where(Address.Id == fo.AddressID)).scalars().first()
                    except Exception:
                        hq_addr = None
                    if hq_addr:
                        cand.update({
                            "HQAddress1": hq_addr.Address1, "HQAddress2": hq_addr.Address2,
                            "HQCity": hq_addr.City, "HQState": hq_addr.State, "HQZip": hq_addr.Zip,
                            "HQPhone1": fran.Phone1, "HQPhone2": fran.Phone2,
                            "HQEmail": fran.Email, "HQWebsite": fran.Website,
                        })

                try:
                    fcs = db.execute(select(FranchiseeContact).where(FranchiseeContact.FranchiseeID == fran.Id)).scalars().all()
                except Exception:
                    fcs = []
                contacts_list = []
                for fc in fcs:
                    try:
                        c = db.execute(select(Contact).where(Contact.Id == fc.ContactID)).scalars().first()
                    except Exception:
                        c = None
                    if c:
                        contacts_list.append({
                            ContactField.ID: c.Id, ContactField.NAME: c.Name,
                            ContactField.PHONE1: c.Phone1, ContactField.PHONE_EXT: c.Ext1,
                            ContactField.PHONE2: c.Phone2, ContactField.EMAIL1: c.Email,
                            ContactField.EMAIL2: c.Email2, ContactField.TITLE: c.Title,
                        })
                cand["Contacts"] = contacts_list

        return [cand]

    elif file_type_id == 3:  # partial_update
        contact_id = match_detail.get(ContactField.ID) or match_detail.get("candidate_id") or match_detail.get("matched_unit_id")
        if not contact_id:
            return []
        try:
            contact = db.execute(select(Contact).where(Contact.Id == int(contact_id))).scalars().first()
        except Exception:
            contact = None
        if not contact:
            return []

        cand: dict = {
            "ContactId": contact.Id,
            "ContactName": contact.Name,
            "ContactPhone1": contact.Phone1,
            "ContactPhone2": contact.Phone2,
            "ContactPhoneExt": contact.Ext1,
            "ContactEmail1": contact.Email,
            "ContactEmail2": contact.Email2,
            "ContactTitle": contact.Title,
        }

        try:
            fc = db.execute(select(FranchiseeContact).where(FranchiseeContact.ContactID == contact.Id)).scalars().first()
        except Exception:
            fc = None
        if fc:
            try:
                fran = db.execute(select(Franchisee).where(Franchisee.Id == fc.FranchiseeID)).scalars().first()
            except Exception:
                fran = None
            if fran:
                cand["FranchiseeCompany"] = fran.Name
                cand["FranchiseeId"] = fran.Id

                try:
                    fo = db.execute(
                        select(FranchiseeOffice)
                        .where(FranchiseeOffice.FranchiseeID == fran.Id, FranchiseeOffice.IsHQ == True)
                    ).scalars().first()
                except Exception:
                    fo = None
                if fo and fo.AddressID:
                    try:
                        hq_addr = db.execute(select(Address).where(Address.Id == fo.AddressID)).scalars().first()
                    except Exception:
                        hq_addr = None
                    if hq_addr:
                        cand.update({
                            "HQAddress1": hq_addr.Address1, "HQAddress2": hq_addr.Address2,
                            "HQCity": hq_addr.City, "HQState": hq_addr.State, "HQZip": hq_addr.Zip,
                            "HQPhone1": fran.Phone1, "HQPhone2": fran.Phone2,
                            "HQEmail": fran.Email, "HQWebsite": fran.Website,
                        })

def get_record(db: Session, record_id: int) -> Optional[Record]:
    from sqlalchemy.orm import selectinload
    result = db.execute(
        select(Record)
        .options(
            selectinload(Record.unit_record),
            selectinload(Record.unit_candidates),
            selectinload(Record.partial_record),
            selectinload(Record.partial_candidates),
            selectinload(Record.project),
        )
        .where(Record.Id == record_id)
    )
    return result.scalar_one_or_none()


def _parse_multi_sort(sort_by: Optional[str], default_dir: Optional[str], sort_model: Any) -> tuple[list[Any], bool]:
    """
    Parses single or multi-column sort expressions (e.g. '_scoreAddr:desc,_scoreContact:desc' or '_scoreAddr').
    Returns tuple: (order_clause_list, use_project_join)
    """
    if not sort_by:
        return [], False

    _SCORE_JSON_PATHS = {
        "_scoreaddr":               "$.scores.addr",
        "_scorecontact":            "$.scores.contact",
        "_scorecompany":            "$.scores.unit_company",
        "_scorecontactfranchisee":  "$.scores.contact_franchisee",
        "_scorecompanyfranchisee":  "$.scores.company_franchisee",
    }
    def _md_sort_expr(json_path: str) -> str:
        col = "CAST([MatchDetail] AS NVARCHAR(MAX))"
        return (
            f"CASE WHEN ISJSON({col}) = 1 "
            f"THEN CAST(JSON_VALUE({col}, '{json_path}') AS FLOAT) "
            f"ELSE NULL END"
        )

    items = [s.strip() for s in sort_by.split(",") if s.strip()]
    order_clause = []
    use_project_join = False

    from sqlalchemy import inspect, cast, NVARCHAR
    from app.models.record_types import UnitRecord, PartialRecord

    for item in items:
        if ":" in item:
            field_name, item_dir = item.split(":", 1)
        else:
            field_name, item_dir = item, default_dir

        is_asc = (str(item_dir or "").lower() != "desc")
        dir_sql = "ASC" if is_asc else "DESC"
        sort_key = field_name.lower().replace("-", "")

        if sort_key in _SCORE_JSON_PATHS:
            order_clause.append(text(f"{_md_sort_expr(_SCORE_JSON_PATHS[sort_key])} {dir_sql}"))
        else:
            key = field_name.lower()
            if key in ("brandname", "fruns", "projectname"):
                if key == "brandname":
                    order_clause.append(Record.BrandName.asc() if is_asc else Record.BrandName.desc())
                elif key == "fruns":
                    order_clause.append(Record.Fruns.asc() if is_asc else Record.Fruns.desc())
                else:
                    order_clause.append(Project.FileName.asc() if is_asc else Project.FileName.desc())
                    use_project_join = True
            elif sort_model:
                norm_sort_by = field_name.lower().replace("_", "")
                if norm_sort_by == "address":
                    norm_sort_by = "address1"
                elif norm_sort_by == "email":
                    norm_sort_by = "unitemail"
                elif norm_sort_by == "companyname":
                    norm_sort_by = "unitcompanyname"
                elif norm_sort_by == "contactphone":
                    norm_sort_by = "contactphone1"
                elif norm_sort_by == "contactemail":
                    norm_sort_by = "contactemail1"

                try:
                    mapper = inspect(sort_model)
                    col_attr = None
                    for attr in mapper.column_attrs:
                        if attr.key.lower().replace("_", "") == norm_sort_by:
                            col_attr = getattr(sort_model, attr.key)
                            break

                    if col_attr is not None:
                        order_clause.append(col_attr.asc() if is_asc else col_attr.desc())
                    elif norm_sort_by == "contactname" and sort_model == UnitRecord:
                        col = func.json_value(cast(UnitRecord.Contacts, NVARCHAR), f'$[0].{ContactField.NAME.value}')
                        order_clause.append(col.asc() if is_asc else col.desc())
                    elif norm_sort_by in ("contactphone", "contactphone1") and sort_model == UnitRecord:
                        col = func.json_value(cast(UnitRecord.Contacts, NVARCHAR), f'$[0].{ContactField.PHONE1.value}')
                        order_clause.append(col.asc() if is_asc else col.desc())
                    elif norm_sort_by in ("contactemail", "contactemail1") and sort_model == UnitRecord:
                        col = func.json_value(cast(UnitRecord.Contacts, NVARCHAR), f'$[0].{ContactField.EMAIL1.value}')
                        order_clause.append(col.asc() if is_asc else col.desc())
                except Exception:
                    pass

    return order_clause, use_project_join


def get_records(
    db: Session,
    project_id: str,
    search: Optional[str] = None,
    search_field: Optional[str] = None,
    match_type: Optional[MatchType] = None,
    review_status: Optional[ReviewStatus] = None,
    exclude_approved: bool = False,
    exclude_applied: bool = False,
    outcome: Optional[str] = None,
    db_only: bool = False,
    file_type: Optional[FileType] = None,
    sort_by: Optional[str] = None,
    sort_dir: Optional[str] = None,
    skip: int = 0,
    limit: int = 50,
    brand_name: Optional[str] = None,
    fruns: Optional[int] = None,
    with_matched_franchisee_id: Optional[bool] = None,
    project=None,
    skip_count: bool = False,
    score_filters=None,
) -> tuple[list[Record], int]:
    if project is None:
        project = get_project(db, project_id)
    if not project:
        return [], 0

    from app.models.record_types import UnitRecord, PartialRecord

    _ft = file_type or (project.FileType if project else None)
    sort_model = None
    if _ft in (FileType.unit_address, FileType.hq_address):
        sort_model = UnitRecord
    elif _ft == FileType.partial_update:
        sort_model = PartialRecord

    _SCORE_KEYS = {"_scoreaddr", "_scorecontact", "_scorecompany", "_scorecontactfranchisee", "_scorecompanyfranchisee"}
    _RECORD_SORT_KEYS = {"brandname", "fruns", "projectname"}.union(_SCORE_KEYS)

    _requires_child = False
    if sort_by:
        for item in sort_by.split(","):
            fk = item.split(":")[0].strip().lower().replace("-", "")
            if fk not in _RECORD_SORT_KEYS:
                _requires_child = True
                break

    _needs_unit_join = (
        (sort_model == UnitRecord and _requires_child)
        or (search and search_field != "brand_name" and _ft in (FileType.unit_address, FileType.hq_address))
    )
    _needs_partial_join = (
        (sort_model == PartialRecord and _requires_child)
        or (search and search_field != "brand_name" and _ft == FileType.partial_update)
    )

    conditions = [Record.ProjectId == project.Id]
    
    _db_only_id = _MATCH_TYPE_IDS[_val(MatchType.db_only)]

    allowed_statuses = {1, 2, 3, 4, 5, 6}
    if exclude_applied:
        allowed_statuses.discard(_REVIEW_STATUS_IDS[_val(ReviewStatus.applied)])
        allowed_statuses.discard(_REVIEW_STATUS_IDS[_val(ReviewStatus.archived)])
    if review_status:
        if isinstance(review_status, (list, set, tuple)):
            rs_list = list(review_status)
        else:
            rs_list = [s.strip() for s in str(review_status).split(",") if s.strip()]
        matched_ids = {_REVIEW_STATUS_IDS.get(_val(s)) for s in rs_list if _REVIEW_STATUS_IDS.get(_val(s))}
        if matched_ids:
            allowed_statuses = allowed_statuses.intersection(matched_ids)

    if len(allowed_statuses) < 6:
        conditions.append(Record.ReviewStatusId.in_(list(allowed_statuses)))

    if match_type:
        if isinstance(match_type, (list, set, tuple)):
            mt_list = list(match_type)
        else:
            mt_list = [m.strip() for m in str(match_type).split(",") if m.strip()]
        matched_mt_ids = [_MATCH_TYPE_IDS.get(_val(m)) for m in mt_list if _MATCH_TYPE_IDS.get(_val(m))]
        if matched_mt_ids:
            conditions.append(Record.MatchTypeId.in_(matched_mt_ids))

    if db_only:
        conditions.append(Record.MatchTypeId == _db_only_id)
    elif outcome:
        if isinstance(outcome, (list, set, tuple)):
            oc_list = [o.strip() for o in outcome if o and str(o).strip()]
        else:
            oc_list = [o.strip() for o in str(outcome).split(",") if o.strip()]
        
        has_transfer = "existing_unit_transfer_franchisee" in oc_list
        has_new_fran = _O.EXISTING_UNIT_NEW_FRANCHISEE.value in oc_list or _O.EXISTING_UNIT_NEW_FRANCHISEE in oc_list
        
        mapped_oc_list = [
            _O.EXISTING_UNIT_NEW_FRANCHISEE.value if o == "existing_unit_transfer_franchisee" else o
            for o in oc_list
        ]
        matched_oc_ids = [_OUTCOME_IDS.get(_val(o)) for o in mapped_oc_list if _OUTCOME_IDS.get(_val(o))]
        if matched_oc_ids:
            conditions.append(Record.OutcomeId.in_(matched_oc_ids))
        
        if with_matched_franchisee_id is True:
            conditions.append(Record.MatchedFranchiseeId != None)  # noqa: E711
        elif with_matched_franchisee_id is False:
            conditions.append(Record.MatchedFranchiseeId == None)  # noqa: E711
        elif has_transfer and not has_new_fran:
            conditions.append(Record.MatchedFranchiseeId != None)  # noqa: E711
        elif has_new_fran and not has_transfer:
            conditions.append(Record.MatchedFranchiseeId == None)  # noqa: E711
    else:
        conditions.append(Record.MatchTypeId != _db_only_id)  # by default, hide db-only records
    if score_filters and not db_only:
        from app.services.score_filters import parse_score_filters, build_score_conditions
        conditions.extend(build_score_conditions(Record, parse_score_filters(score_filters)))
    if brand_name:
        conditions.append(Record.BrandName == brand_name)
    if fruns is not None:
        conditions.append(Record.Fruns == fruns)
    if search:
        _cond = _build_search_condition(search, search_field, _ft, db_only)
        if _cond is not None:
            conditions.append(_cond)

    where_clause = and_(*conditions)

    if skip_count:
        total = -1  # sentinel: caller opted out of counting
    elif len(conditions) == 1:
        # Only ProjectId filter — use NOLOCK fast path to avoid lock contention
        total = db.execute(
            text(f"SELECT COUNT(*) FROM [{Record.__tablename__}] WITH (NOLOCK) WHERE [ProjectId] = :pid"),
            {"pid": project.Id},
        ).scalar_one()
    else:
        # Additional filters active — run accurate filtered count
        count_q = select(func.count()).select_from(Record).with_hint(Record, "WITH (INDEX(ix_fit_Records_ProjectId), NOLOCK)")
        if _needs_unit_join:
            count_q = count_q.outerjoin(UnitRecord, Record.Id == UnitRecord.RecordId)
        if _needs_partial_join:
            count_q = count_q.outerjoin(PartialRecord, Record.Id == PartialRecord.RecordId)
        total = db.execute(count_q.where(where_clause)).scalar_one()

    # Multi-column sort parsing
    order_clause, use_project_join = _parse_multi_sort(sort_by, sort_dir, sort_model)
    if not order_clause:
        order_clause = [Record.RowNumber]

    from sqlalchemy.orm import joinedload, selectinload
    from app.models.record_types import UnitRecord, PartialRecord

    # Only load relationships relevant to this file type
    # Use joinedload for 1-to-1 / many-to-1 relationships to avoid network roundtrips,
    # and selectinload only for one-to-many collections.
    _ft = file_type or (project.FileType if project else None)
    if _ft in (FileType.unit_address, FileType.hq_address):
        _load_opts = [
            joinedload(Record.unit_record),
            selectinload(Record.unit_candidates),
        ]
    elif _ft == FileType.partial_update:
        _load_opts = [
            joinedload(Record.partial_record),
            selectinload(Record.partial_candidates),
        ]
    else:
        # Safety fallback — file type unknown, load all (should not happen in practice)
        _load_opts = [
            joinedload(Record.unit_record),
            selectinload(Record.unit_candidates),
            joinedload(Record.partial_record),
            selectinload(Record.partial_candidates),
            joinedload(Record.project),
        ]

    # Outer joins applied dynamically based on search/sort columns resolved earlier

    query = select(Record).with_hint(Record, "WITH (INDEX(ix_fit_Records_ProjectId), NOLOCK)").options(*_load_opts)
    if _needs_unit_join:
        query = query.outerjoin(UnitRecord, Record.Id == UnitRecord.RecordId)
    if _needs_partial_join:
        query = query.outerjoin(PartialRecord, Record.Id == PartialRecord.RecordId)
    if use_project_join:
        query = query.outerjoin(Project, Record.ProjectId == Project.Id)

    rows = list((db.execute(query.where(where_clause).order_by(*order_clause).offset(skip).limit(limit))).scalars().all())
    return rows, total


def get_records_by_brand(
    db: Session,
    brand_name: str,
    file_type: Optional[FileType] = None,
    sub_type: Optional[str] = None,
    search: Optional[str] = None,
    search_field: Optional[str] = None,
    match_type: Optional[MatchType] = None,
    review_status: Optional[ReviewStatus] = None,
    exclude_approved: bool = False,
    exclude_applied: bool = False,
    outcome: Optional[str] = None,
    db_only: bool = False,
    sort_by: Optional[str] = None,
    sort_dir: Optional[str] = None,
    skip: int = 0,
    limit: int = 50,
    with_matched_franchisee_id: Optional[bool] = None,
    skip_count: bool = False,
    fruns: Optional[int] = None,
    brand_id: Optional[int] = None,
    project_id: Optional[int] = None,
    score_filters=None,
) -> tuple[list[Record], int]:

    if not file_type:
        return [], 0

    if brand_id is None:
        from app.db.crud_brand import get_brand as _get_brand
        _brand = _get_brand(db, brand_name, file_type=file_type, fruns=fruns)
        if _brand:
            brand_id = _brand.Id
            if fruns is None:
                fruns = _brand.Fruns

    # Resolve fruns if not provided and brand_id was not resolved/passed
    if fruns is None:
        # Fallback: lookup in existing Brand table by name
        from app.models.existing_data import Brand
        fruns = db.execute(select(Brand.FRUNS).where(Brand.BrandName == brand_name)).scalar()

    if fruns is None:
        return [], 0

    # 2. If db_only, calculate dynamically
    if db_only:
        if project_id:
            raise ValueError("db_only query does not support filtering by Project filter")
        return _calculate_db_only_records_dynamically(
            db=db,
            file_type=file_type,
            fruns=fruns,
            search=search,
            search_field=search_field,
            sort_by=sort_by,
            sort_dir=sort_dir,
            exclude_applied=exclude_applied,
            skip=skip,
            limit=limit,
            skip_count=skip_count,
        )

    # 3. Standard records query
    conditions = []

    allowed_statuses = {1, 2, 3, 4, 5, 6}
    if exclude_applied:
        allowed_statuses.discard(_REVIEW_STATUS_IDS[_val(ReviewStatus.applied)])
        allowed_statuses.discard(_REVIEW_STATUS_IDS[_val(ReviewStatus.archived)])
    if exclude_approved:
        allowed_statuses.discard(_REVIEW_STATUS_IDS[_val(ReviewStatus.approved)])
    if review_status:
        if isinstance(review_status, (list, set, tuple)):
            rs_list = list(review_status)
        else:
            rs_list = [s.strip() for s in str(review_status).split(",") if s.strip()]
        matched_ids = {_REVIEW_STATUS_IDS.get(_val(s)) for s in rs_list if _REVIEW_STATUS_IDS.get(_val(s))}
        if matched_ids:
            allowed_statuses = allowed_statuses.intersection(matched_ids)

    if len(allowed_statuses) < 6:
        conditions.append(Record.ReviewStatusId.in_(list(allowed_statuses)))
    
    if project_id:
        conditions.append(Record.ProjectId == project_id)

    if file_type != FileType.partial_update:
        if brand_id is not None:
            conditions.append(Record.BrandId == brand_id)
        else:
            conditions.append(Record.BrandName == brand_name)

    if file_type:
        conditions.append(Record.FileTypeId == _FILE_TYPE_IDS.get(_val(file_type)))
    if match_type:
        if isinstance(match_type, (list, set, tuple)):
            mt_list = list(match_type)
        else:
            mt_list = [m.strip() for m in str(match_type).split(",") if m.strip()]
        matched_mt_ids = [_MATCH_TYPE_IDS.get(_val(m)) for m in mt_list if _MATCH_TYPE_IDS.get(_val(m))]
        if matched_mt_ids:
            conditions.append(Record.MatchTypeId.in_(matched_mt_ids))
    
    if outcome:
        if isinstance(outcome, (list, set, tuple)):
            oc_list = [o.strip() for o in outcome if o and str(o).strip()]
        else:
            oc_list = [o.strip() for o in str(outcome).split(",") if o.strip()]
        
        has_transfer = "existing_unit_transfer_franchisee" in oc_list
        has_new_fran = _O.EXISTING_UNIT_NEW_FRANCHISEE.value in oc_list or _O.EXISTING_UNIT_NEW_FRANCHISEE in oc_list
        
        mapped_oc_list = [
            _O.EXISTING_UNIT_NEW_FRANCHISEE.value if o == "existing_unit_transfer_franchisee" else o
            for o in oc_list
        ]
        matched_oc_ids = [_OUTCOME_IDS.get(_val(o)) for o in mapped_oc_list if _OUTCOME_IDS.get(_val(o))]
        if matched_oc_ids:
            conditions.append(Record.OutcomeId.in_(matched_oc_ids))
        
        if with_matched_franchisee_id is True:
            conditions.append(Record.MatchedFranchiseeId != None)  # noqa: E711
        elif with_matched_franchisee_id is False:
            conditions.append(Record.MatchedFranchiseeId == None)  # noqa: E711
        elif has_transfer and not has_new_fran:
            conditions.append(Record.MatchedFranchiseeId != None)  # noqa: E711
        elif has_new_fran and not has_transfer:
            conditions.append(Record.MatchedFranchiseeId == None)  # noqa: E711

    if score_filters:
        from app.services.score_filters import parse_score_filters, build_score_conditions
        conditions.extend(build_score_conditions(Record, parse_score_filters(score_filters)))

    if search:
        _cond = _build_search_condition(search, search_field, file_type, db_only)
        if _cond is not None:
            conditions.append(_cond)

    if sub_type and file_type == FileType.partial_update:
        sub_q = select(Project.Id).where(Project.SubType == sub_type)
        conditions.append(Record.ProjectId.in_(sub_q))

    where_clause = and_(*conditions)

    # 4. Count query
    if skip_count:
        total = -1
    else:
        count_q = select(func.count()).select_from(Record).with_hint(Record, "WITH (NOLOCK)")
        total = db.execute(count_q.where(where_clause)).scalar_one()

    # 5. Sorting
    from app.models.record_types import UnitRecord, PartialRecord
    sort_model = UnitRecord if file_type in (FileType.unit_address, FileType.hq_address) else PartialRecord

    _needs_unit_join = (
        (sort_model == UnitRecord and sort_by and sort_by.lower() not in ("brandname", "fruns", "projectname"))
        or (search and search_field != "brand_name" and file_type in (FileType.unit_address, FileType.hq_address))
    )
    _needs_partial_join = (
        (sort_model == PartialRecord and sort_by and sort_by.lower() not in ("brandname", "fruns", "projectname"))
        or (search and search_field != "brand_name" and file_type == FileType.partial_update)
    )

    # Multi-column sort parsing
    order_clause, use_project_join = _parse_multi_sort(sort_by, sort_dir, sort_model)
    if not order_clause:
        order_clause = [
            case(
                (Record.OutcomeId == _OUTCOME_IDS[_val(_O.REVIEW)], 0),
                (Record.OutcomeId == _OUTCOME_IDS[_val(_O.NEW_UNIT_NEW_FRANCHISEE)], 4),
                (Record.OutcomeId == _OUTCOME_IDS[_val(_O.NEW_UNIT_EXISTING_FRANCHISEE)], 3),
                (Record.OutcomeId == _OUTCOME_IDS[_val(_O.EXISTING_UNIT_NEW_FRANCHISEE)], 2),
                (Record.OutcomeId == _OUTCOME_IDS[_val(_O.EXISTING_UNIT_EXISTING_FRANCHISEE)], 1),
                else_=5,
            ),
            Record.RowNumber,
        ]

    # 6. Eager load relationships
    from sqlalchemy.orm import joinedload, selectinload
    if file_type in (FileType.unit_address, FileType.hq_address):
        _load_opts = [
            joinedload(Record.unit_record),
            selectinload(Record.unit_candidates),
            # joinedload(Record.project),
        ]
    elif file_type == FileType.partial_update:
        _load_opts = [
            joinedload(Record.partial_record),
            selectinload(Record.partial_candidates),
            # joinedload(Record.project),
        ]
    else:
        _load_opts = [
            joinedload(Record.unit_record),
            selectinload(Record.unit_candidates),
            joinedload(Record.partial_record),
            selectinload(Record.partial_candidates),
            joinedload(Record.project),
        ]

    # 7. Execute Query
    query = select(Record).with_hint(Record, "WITH (NOLOCK)").options(*_load_opts)
    if _needs_unit_join:
        query = query.outerjoin(UnitRecord, Record.Id == UnitRecord.RecordId)
    if _needs_partial_join:
        query = query.outerjoin(PartialRecord, Record.Id == PartialRecord.RecordId)
    if use_project_join:
        query = query.outerjoin(Project, Record.ProjectId == Project.Id)

    rows = list(
        db.execute(
            query
            .where(where_clause)
            
            .order_by(*order_clause)
            .offset(skip)
            .limit(limit)
        ).scalars().all()
    )
    return rows, total


def list_records_for_review(
    db: Session,
    project_id: str,
    match_type: Optional[MatchType] = None,
    review_status: Optional[ReviewStatus] = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[Record], int]:
    project = get_project(db, project_id)
    if not project:
        return [], 0
    conditions = [Record.ProjectId == project.Id]
    if match_type:
        conditions.append(Record.MatchTypeId == _MATCH_TYPE_IDS.get(_val(match_type)))
    if review_status:
        conditions.append(Record.ReviewStatusId == _REVIEW_STATUS_IDS.get(_val(review_status)))

    count_q = select(func.count()).select_from(Record).where(and_(*conditions))
    total = (db.execute(count_q)).scalar_one()

    from sqlalchemy.orm import selectinload
    # Resolve file type from already-fetched project (avoid extra SELECT)
    # Also eagerly load project to avoid N+1 lazy loads for project_uuid / ProjectName
    _ft = project.FileType if project else None
    if _ft in (FileType.unit_address, FileType.hq_address):
        _review_load_opts = [
            selectinload(Record.unit_record),
            selectinload(Record.unit_candidates),
            selectinload(Record.project),
        ]
    elif _ft == FileType.partial_update:
        _review_load_opts = [
            selectinload(Record.partial_record),
            selectinload(Record.partial_candidates),
            selectinload(Record.project),
        ]
    else:
        _review_load_opts = [
            selectinload(Record.unit_record),
            selectinload(Record.unit_candidates),
            selectinload(Record.partial_record),
            selectinload(Record.partial_candidates),
            selectinload(Record.project),
        ]

    data_q = (
        select(Record)
        .options(*_review_load_opts)
        .where(and_(*conditions))
        .order_by(Record.RowNumber)
        .offset(skip)
        .limit(limit)
    )
    rows = list((db.execute(data_q)).scalars().all())
    return rows, total


def review_record(
    db: Session,
    record_id: int,
    reviewer_id: str,
    review_status: ReviewStatus,
    edited_data: Optional[dict] = None,
    rejection_reason: Optional[str] = None,
    new_outcome: Optional[str] = None,
    new_matched_franchisee_id: Optional[int] = None,
    clear_franchisee_id: bool = False,
    selected_candidate_unit_id: Optional[int] = None,
    deleted_candidate_ids: Optional[list[int]] = None,
) -> Optional[Record]:
    record = get_record(db, record_id)
    if not record:
        return None
    # Write ReviewStatusId directly (column is now the authoritative source)
    record.ReviewStatusId = _REVIEW_STATUS_IDS[_val(review_status)]
    record.ReviewedBy = reviewer_id
    record.ReviewedAt = datetime.now(timezone.utc)
    record.UpdatedBy = reviewer_id
    record.UpdatedAt = datetime.now(timezone.utc)
    if edited_data:
        from app.enums import ContactField
        # Reconcile contacts list of dicts inside edited_data
        orig_contacts = (record.IncomingData or {}).get("Contacts") or (record.IncomingData or {}).get("contacts") or []
        orig_contacts = [dict(c) for c in orig_contacts if isinstance(c, dict)]
        
        # Determine the new list of contact definitions from edited_data
        new_contacts_def = None
        contacts_key = "Contacts" if "Contacts" in edited_data else ("contacts" if "contacts" in edited_data else None)
        if contacts_key:
            new_contacts_def = [dict(c) for c in (edited_data[contacts_key] or []) if isinstance(c, dict)]
            
        reconciled_contacts = []
        if new_contacts_def is not None:
            for i, new_c in enumerate(new_contacts_def):
                name = new_c.get(ContactField.NAME) or new_c.get("ContactName") or ""
                if i < len(orig_contacts):
                    # Start with original contact dict, override with new contact's fields
                    c_dict = dict(orig_contacts[i])
                    c_dict[ContactField.NAME] = name
                    # Update other fields if present in new_c and not None
                    for key, val in new_c.items():
                        norm_key = key.lower().replace("_", "")
                        if norm_key != "contactname" and val is not None:
                            matched_key = key
                            for field in ContactField:
                                if field.value.lower() == norm_key:
                                    matched_key = field.value
                                    break
                            c_dict[matched_key] = val
                else:
                    c_dict = {
                        ContactField.NAME: name,
                        ContactField.PHONE1: new_c.get(ContactField.PHONE1) or new_c.get("ContactPhone1"),
                        ContactField.PHONE2: new_c.get(ContactField.PHONE2) or new_c.get("ContactPhone2"),
                        ContactField.PHONE_EXT: new_c.get(ContactField.PHONE_EXT) or new_c.get("ContactPhoneExt"),
                        ContactField.EMAIL1: new_c.get(ContactField.EMAIL1) or new_c.get("ContactEmail1"),
                        ContactField.EMAIL2: new_c.get(ContactField.EMAIL2) or new_c.get("ContactEmail2"),
                        ContactField.TITLE: new_c.get(ContactField.TITLE) or new_c.get("ContactTitle"),
                        ContactField.LINKEDIN: new_c.get(ContactField.LINKEDIN) or new_c.get("ContactLinkedIn"),
                        ContactField.FACEBOOK: new_c.get(ContactField.FACEBOOK) or new_c.get("ContactFacebook"),
                    }
                reconciled_contacts.append(c_dict)
        else:
            reconciled_contacts = [dict(c) for c in orig_contacts]
            
        if reconciled_contacts:
            first_c = reconciled_contacts[0]
            for field in [
                ContactField.PHONE1, ContactField.PHONE2, ContactField.PHONE_EXT,
                ContactField.EMAIL1, ContactField.EMAIL2, ContactField.TITLE,
                ContactField.LINKEDIN, ContactField.FACEBOOK
            ]:
                norm_field = field.replace("_", "").lower()
                val = None
                for k, v in edited_data.items():
                    if k.replace("_", "").lower() == norm_field:
                        val = v
                        break
                if val is not None:
                    first_c[field] = val
                else:
                    # check record.IncomingData
                    inc_val = None
                    for k, v in (record.IncomingData or {}).items():
                        if k.replace("_", "").lower() == norm_field:
                            inc_val = v
                            break
                    if inc_val is not None:
                        first_c[field] = first_c.get(field) or inc_val
                    
        edited_data["Contacts"] = reconciled_contacts
        if "contacts" in edited_data:
            del edited_data["contacts"]
        # Ensure flat contact_name in edited_data is consistent with the list of names
        if reconciled_contacts:
            joined_name = " / ".join(
                c[ContactField.NAME] for c in reconciled_contacts if c.get(ContactField.NAME)
            )
            edited_data["ContactName"] = joined_name
            if ContactField.NAME in edited_data:
                del edited_data[ContactField.NAME]
            
        record.EditedData = edited_data

        # ── Direct write to child record tables ──
        from app.schemas.project import extract_dict_to_orm_attrs
        if record.FileTypeId in (1, 2):
            from app.models.record_types import UnitRecord
            ur = record.unit_record
            if not ur:
                ur = UnitRecord(RecordId=record.Id)
                db.add(ur)
            mapped_attrs = extract_dict_to_orm_attrs(edited_data, UnitRecord)
            for attr, v in mapped_attrs.items():
                if attr in ("UnitStartedDate", "UnitAgreementDate", "SourceDate"):
                    v = _safe_dt(v)
                setattr(ur, attr, v)
        elif record.FileTypeId == 3:
            from app.models.record_types import PartialRecord
            pr = record.partial_record
            if not pr:
                pr = PartialRecord(RecordId=record.Id)
                db.add(pr)
            mapped_attrs = extract_dict_to_orm_attrs(edited_data, PartialRecord)
            for attr, v in mapped_attrs.items():
                if attr in ("UnitStartedDate", "UnitAgreementDate", "SourceDate"):
                    v = _safe_dt(v)
                setattr(pr, attr, v)


    if rejection_reason:

        record.RejectionReason = rejection_reason
    if new_outcome is not None:
        record.OutcomeId = _OUTCOME_IDS.get(new_outcome)
    if clear_franchisee_id:
        record.MatchedFranchiseeId = None
    elif new_matched_franchisee_id is not None:
        record.MatchedFranchiseeId = new_matched_franchisee_id

    match_detail = dict(record.MatchDetail or {})
    if selected_candidate_unit_id is not None:
        match_detail["MatchedUnitId"] = selected_candidate_unit_id
        match_detail["matched_unit_id"] = selected_candidate_unit_id
        record.MatchedUnitId = selected_candidate_unit_id
    if deleted_candidate_ids is not None:
        match_detail["deleted_candidate_ids"] = deleted_candidate_ids
    _effective_outcome_id = record.OutcomeId  # already updated above if new_outcome was set
    _new_record_outcome_ids = {
        _OUTCOME_IDS[_val(_O.NEW_UNIT_NEW_FRANCHISEE)],
        _OUTCOME_IDS[_val(_O.NEW_UNIT_EXISTING_FRANCHISEE)],
        _OUTCOME_IDS[_val(_O.HQ_NEW_ADDRESS)],
        _OUTCOME_IDS[_val(_O.NEW_CONTACT)],
    }
    if _effective_outcome_id in _new_record_outcome_ids:
        match_detail["MatchedUnitId"] = None
        match_detail["matched_unit_id"] = None
        record.MatchedUnitId = None
    record.MatchDetail = match_detail
    
    # Update IsSelectedMatch inside the child candidate tables
    _eff_uid = record.MatchedUnitId
    _eff_fid = record.MatchedFranchiseeId
    
    # If explicitly approving (or already approved), ensure the selected match is flagged
    if record.ReviewStatusId == _REVIEW_STATUS_IDS[_val(_RS.approved)]:
        if _eff_uid is None:
            _eff_uid = match_detail.get("matched_unit_id")
        if _eff_fid is None:
            _eff_fid = record.MatchedFranchiseeId

    _is_new_unit_outcome = _effective_outcome_id == _OUTCOME_IDS[_val(_O.NEW_UNIT_EXISTING_FRANCHISEE)]
    if record.FileTypeId in (1, 2):
        from app.models.record_types import UnitCandidateRecord
        cands = db.execute(
            select(UnitCandidateRecord).where(UnitCandidateRecord.RecordId == record.Id)
        ).scalars().all()
        has_sel = False
        for c in cands:
            c.IsSelectedMatch = 0
            if _is_new_unit_outcome:
                # new_unit_existing_franchisee: mark only the FIRST matching franchisee candidate
                if _eff_fid is not None:
                    for c in cands:
                        if c.FranchiseeId == _eff_fid:
                            c.IsSelectedMatch = 1
                            has_sel = True
                            break
            else:
                if _eff_uid is not None:
                    for c in cands:
                        if c.UnitId is not None and c.UnitId == _eff_uid:
                            c.IsSelectedMatch = 1
                            has_sel = True
                            break
                if not has_sel and _eff_fid is not None:
                    for c in cands:
                        if c.FranchiseeId == _eff_fid:
                            c.IsSelectedMatch = 1
                            has_sel = True
                            break
        if cands and not has_sel:
            cands[0].IsSelectedMatch = 1
    elif record.FileTypeId == 3:
        from app.models.record_types import PartialCandidateRecord
        cands = db.execute(
            select(PartialCandidateRecord).where(PartialCandidateRecord.RecordId == record.Id)
        ).scalars().all()
        _eff_cid = match_detail.get("matched_contact_id") or match_detail.get("MatchedContactId")
        if not _eff_cid and hasattr(record, "partial_record") and record.partial_record:
            _eff_cid = record.partial_record.ContactId

        has_sel = False
        for c in cands:
            c.IsSelectedMatch = 0
            if _eff_cid is not None and c.ContactId is not None and c.ContactId == _eff_cid:
                c.IsSelectedMatch = 1
                has_sel = True
            elif _eff_uid is not None and c.UnitId is not None and c.UnitId == _eff_uid:
                c.IsSelectedMatch = 1
                has_sel = True
            elif _eff_fid is not None and c.FranchiseeId is not None and c.FranchiseeId == _eff_fid:
                c.IsSelectedMatch = 1
                has_sel = True

        if cands and not has_sel:
            cands[0].IsSelectedMatch = 1

    flag_modified(record, "MatchDetail")


    _approved_id = _REVIEW_STATUS_IDS[_val(_RS.approved)]
    _ai_resolved_id = _MATCH_TYPE_IDS[_val(_MT.ai_resolved)]
    if record.ReviewStatusId == _approved_id:
        if _effective_outcome_id in _new_record_outcome_ids:
            # Reviewer confirmed / set a "create new" outcome.
            # Preserve ai_resolved if AI already classified this record — do not
            # downgrade it back to new_record simply because the outcome type is new.
            if record.MatchTypeId != _ai_resolved_id:
                record.MatchTypeId = _MATCH_TYPE_IDS[_val(_MT.new_record)]
        elif _effective_outcome_id:
            # Reviewer changed to any "existing" or update outcome
            if record.MatchTypeId == _MATCH_TYPE_IDS[_val(_MT.new_record)]:
                # Was classified as new but reviewer says it's an existing record
                record.MatchTypeId = _MATCH_TYPE_IDS[_val(_MT.fuzzy_match)]
            elif record.MatchTypeId == _MATCH_TYPE_IDS[_val(_MT.need_review)]:
                record.MatchTypeId = _MATCH_TYPE_IDS[_val(_MT.fuzzy_match)]

    # Sync BrandId FK
    if record.BrandName and record.FileTypeId:
        from app.models.brand import LocalBrand
        brand_row = db.execute(
            select(LocalBrand.Id).where(
                LocalBrand.BrandName == record.BrandName,
                LocalBrand.FileTypeId == record.FileTypeId,
            )
        ).scalar()
        record.BrandId = brand_row

    db.commit()
    db.refresh(record)
    return record


def get_pending_count(db: Session, project_id: str) -> int:
    project = get_project(db, project_id)
    if not project:
        return 0
    result = db.execute(
        select(func.count())
        .select_from(Record)
        .where(
            and_(
                Record.ProjectId == project.Id,
                Record.ReviewStatusId == _REVIEW_STATUS_IDS[_val(_RS.pending)],
            )
        )
    )
    return result.scalar_one()

def purge_stale_projects(db: Session) -> int:
    """Delete projects that have been in 'uploaded' status for more than 24 hours.
    Returns the number of deleted projects."""
    threshold = datetime.now(timezone.utc) - timedelta(hours=48)
    result = db.execute(
        select(Project.ProjectId)
        .where(
            and_(
                Project.Status == ProjectStatus.uploaded,
                Project.CreatedAt < threshold,
            )
        )
    )
    stale_project_ids = [r[0] for r in result.fetchall()]
    if stale_project_ids:
        db.execute(
            delete(Project).where(Project.ProjectId.in_(stale_project_ids))
        )
        db.commit()
    return len(stale_project_ids)


# ── Export helpers ────────────────────────────────────────────────────────────

_EXPORT_CHUNK = 1_000


def stream_records_for_export(
    db: Session,
    project_id: str,
    sheet: str = "incoming",   # "incoming" or "db_only"
) -> Generator[Record, None, None]:
    """
    Yield Record ORM objects in chunks of 1,000 to keep memory flat
    even for 50k+ rows. Used by the project export endpoint.

    sheet="incoming" → MatchType != db_only
    sheet="db_only"  → MatchType == db_only
    """
    project = get_project(db, project_id)
    if not project:
        return

    if sheet == "db_only":
        distinct_fruns = db.execute(
            select(Record.Fruns)
            .where(Record.ProjectId == project.Id)
            .distinct()
        ).scalars().all()
        
        all_db_only = []
        for fruns in distinct_fruns:
            if fruns is not None:
                db_recs, _ = _calculate_db_only_records_dynamically(
                    db=db,
                    file_type=project.FileType,
                    fruns=fruns,
                    skip=0,
                    limit=500000,
                    skip_count=True,
                )
                all_db_only.extend(db_recs)
        for i in range(0, len(all_db_only), _EXPORT_CHUNK):
            yield from all_db_only[i : i + _EXPORT_CHUNK]
        return

    _db_only_id = _MATCH_TYPE_IDS[_val(MatchType.db_only)]
    where = and_(
        Record.ProjectId == project.Id,
        Record.MatchTypeId != _db_only_id,
    )

    from sqlalchemy.orm import selectinload
    _load_opts = [
        selectinload(Record.unit_record),
        selectinload(Record.partial_record),
    ]

    offset = 0
    while True:
        rows = list(
            db.execute(
                select(Record)
                .options(*_load_opts)
                .where(where)
                .order_by(Record.RowNumber)
                .offset(offset)
                .limit(_EXPORT_CHUNK)
            ).scalars().all()
        )
        if not rows:
            break
        yield from rows
        offset += _EXPORT_CHUNK
        if len(rows) < _EXPORT_CHUNK:
            break


# ── Private extraction helper functions for child tables ──────────────────────

def _safe_str(val) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return s if s else None


def _safe_int(val) -> int | None:
    if val is None:
        return None
    try:
        return int(val)
    except (ValueError, TypeError):
        return None


def _safe_dt(val) -> datetime | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.replace(tzinfo=None)
    from datetime import date
    if isinstance(val, date):
        return datetime.combine(val, datetime.min.time())
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "null", "undefined", "0"):
        return None
        
    # Clean timezone offsets
    if s.endswith("Z"):
        s = s[:-1]
    if "+" in s:
        s = s.split("+")[0]
    elif len(s) > 19 and (s[19] == "-" or s[19] == "+"):
        s = s[:19]

    # Try parsing common formats
    for fmt in (
        "%Y-%m-%dT%H:%M:%S.%f",
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
        "%m/%d/%Y %H:%M:%S",
        "%m/%d/%Y %H:%M",
        "%m/%d/%Y",
        "%d/%m/%Y",
    ):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Generic model-driven extractor — replaces all hardcoded _extract_*_dict fns.
#
# Strategy: normalise both the column name and the incoming dict key by
#   lowercasing and stripping all underscores, then match.
# This handles quirky aliases like  unit_store__id → unitstoreid → UnitStoreId
# and keeps the code self-maintaining — adding a column to the model is enough.
# ─────────────────────────────────────────────────────────────────────────────

def _norm(s: str) -> str:
    """Lowercase + strip underscores for fuzzy key matching."""
    return s.replace("_", "").lower()


def _cast_col(val, col_type_str: str):
    """Apply the right _safe_* cast based on SQLAlchemy column type name."""
    t = col_type_str.lower()
    if "int" in t:
        return _safe_int(val)
    if "date" in t or "time" in t:
        return _safe_dt(val)
    return _safe_str(val) if val is not None else None


def _dict_from_model(
    model_cls,
    data: dict,
    overrides: dict | None = None,
    skip_cols: frozenset = frozenset({"Id"}),
) -> dict:
    """
    Build a column-keyed insert dict for *model_cls* from a flat *data* dict.

    - Columns listed in *skip_cols* are excluded (default: auto-increment PKs).
    - *overrides* are merged in last and take priority (use for RecordId,
      CandidateRank, IsSelectedMatch, MatchedFranchiseeId, etc.).
    - JSON columns (type name contains 'json') are passed through as-is.
    - Fallback aliases are resolved before the main loop via *data* itself.
    """
    from sqlalchemy import inspect as sa_inspect
    from sqlalchemy.types import JSON

    # Build a normalised lookup: norm_key → raw value from incoming data
    norm_lookup: dict[str, object] = {_norm(k): v for k, v in data.items()}

    result: dict = {}
    mapper = sa_inspect(model_cls)
    for attr in mapper.column_attrs:
        col_name = attr.key
        if col_name in skip_cols:
            continue

        col = attr.columns[0]
        col_type = type(col.type).__name__

        # JSON columns: pass through unchanged (list/dict) — don't stringify
        if isinstance(col.type, JSON):
            val = norm_lookup.get(_norm(col_name))
            result[col_name] = val if val is not None else []
            continue

        # Fuzzy match: normalised column name → normalised incoming key
        val = norm_lookup.get(_norm(col_name))
        result[col_name] = _cast_col(val, col_type)

    if overrides:
        result.update(overrides)
    return result


def _extract_unit_record_dict(record_id: int, incoming: dict) -> dict:
    from app.models.record_types import UnitRecord
    return _dict_from_model(UnitRecord, incoming, overrides={"RecordId": record_id})


def _clear_candidate_unit_details(cand):
    """Clear Unit ID and unit snapshot fields dynamically from a candidate dict or model instance."""
    if isinstance(cand, dict):
        for k in list(cand.keys()):
            if k == "UnitId" or k.startswith("Unit") or k in ("Address1", "Address2", "City", "State", "Zip", "Zip4", "County", "MSA", "CBSA"):
                cand[k] = None
    elif cand is not None:
        for k in dir(cand):
            if not k.startswith("_") and (k == "UnitId" or k.startswith("Unit") or k in ("Address1", "Address2", "City", "State", "Zip", "Zip4", "County", "MSA", "CBSA")):
                try:
                    setattr(cand, k, None)
                except Exception:
                    pass


def _extract_unit_candidate_dicts(record_id: int, existing_list: list, matched_uid: int | None, matched_fid: int | None) -> list[dict]:
    from app.models.record_types import UnitCandidateRecord
    rows = []
    has_match = False
    for rank, cand in enumerate(existing_list, start=1):
        if not isinstance(cand, dict):
            continue

        cand_uid = _safe_int(cand.get("UnitId"))
        cand_fid = _safe_int(cand.get("FranchiseeId"))

        is_match = 0
        if not has_match:
            if matched_uid is not None and cand_uid == matched_uid:
                is_match = 1
                has_match = True
            elif matched_fid is not None and (cand_uid is None or matched_uid is None) and cand_fid == matched_fid:
                is_match = 1
                has_match = True

        row_dict = _dict_from_model(
            UnitCandidateRecord, cand,
            overrides={
                "RecordId":            record_id,
                "CandidateRank":       rank,
                "IsSelectedMatch":     is_match,
            },
        )
        rows.append(row_dict)

    if rows and not has_match:
        rows[0]["IsSelectedMatch"] = 1

    return rows


def _extract_partial_record_dict(record_id: int, incoming: dict, sub_type: str | None = None) -> dict:
    from app.models.record_types import PartialRecord
    # Alias: "sub_type" / "subtype" both map to SubType; both normalise to
    # "subtype" which matches _norm("SubType") = "subtype" ✓
    # Alias: "franchisee_phone1" falls back to "hqphone1" when missing —
    # inject the resolved value upfront so the generic loop picks it up.
    resolved = dict(incoming)
    if sub_type and not any(_norm(k) == "subtype" for k in resolved.keys()):
        resolved["SubType"] = sub_type
    for col, fallbacks in (
        ("FranchiseePhone1", ["HQPhone1", "hqphone1", "franchisee_phone1"]),
        ("FranchiseePhone2", ["HQPhone2", "hqphone2", "franchisee_phone2"]),
        ("FranchiseeExt1",   ["HQPhoneExt", "hqphone_ext", "franchisee_ext1"]),
        ("FranchiseeEmail",  ["HQEmail", "hqemail", "franchisee_email"]),
        ("FranchiseeWebsite", ["HQWebsite", "hqwebsite", "franchisee_website"]),
    ):
        # Use a case-insensitive check for existing value
        _existing = None
        for k, v in resolved.items():
            if _norm(k) == _norm(col):
                _existing = v
                break
        
        if not _existing:
            for fb in fallbacks:
                # Check fallbacks case-insensitively too
                for k, v in resolved.items():
                    if _norm(k) == _norm(fb):
                        resolved[col] = v
                        break
                if resolved.get(col):
                    break
    return _dict_from_model(PartialRecord, resolved, overrides={"RecordId": record_id})


def _extract_partial_candidate_dicts(record_id: int, existing_list: list, matched_uid: int | None, matched_fid: int | None, sub_type: str | None = None) -> list[dict]:
    from app.models.record_types import PartialCandidateRecord
    rows = []
    has_match = False
    for rank, cand in enumerate(existing_list, start=1):
        if not isinstance(cand, dict):
            continue

        cand_uid = _safe_int(cand.get("UnitId"))
        cand_cid = _safe_int(cand.get("ContactId"))
        cand_fid = _safe_int(cand.get("FranchiseeId"))

        is_match = 0
        if matched_uid is not None:
             if cand_cid is not None and cand_cid == matched_uid:
                 is_match = 1
             elif cand_uid is not None and cand_uid == matched_uid:
                 is_match = 1
        elif matched_fid is not None and cand_uid is None and cand_cid is None and cand_fid == matched_fid:
            is_match = 1

        if is_match == 1:
            has_match = True

        overrides = {
            "RecordId":            record_id,
            "CandidateRank":       rank,
            "IsSelectedMatch":     is_match,
        }
        if sub_type and "SubType" not in cand and "sub_type" not in cand:
            overrides["SubType"] = sub_type

        rows.append(_dict_from_model(
            PartialCandidateRecord, cand,
            overrides=overrides,
        ))

    if rows and not has_match:
        rows[0]["IsSelectedMatch"] = 1

    return rows


def _extract_candidate_value(c: dict, field_name: str):
    if not field_name:
        return None
    key_norm = field_name.lower().replace("_", "").replace("-", "")

    if key_norm in ("companyname", "unitcompanyname", "company"):
        return c.get("UnitCompanyName") or ""
    if key_norm in ("franchiseecompany", "franchiseename"):
        return c.get("FranchiseeCompany") or ""
    if key_norm in ("address", "address1"):
        return c.get("Address1") or ""
    if key_norm in ("hqaddress", "hqaddress1"):
        return c.get("HQAddress1") or ""
    if key_norm in ("contactname", "contact"):
        val = c.get("ContactName")
        if not val and c.get("Contacts") and isinstance(c["Contacts"], list) and len(c["Contacts"]) > 0:
            first_c = c["Contacts"][0]
            if isinstance(first_c, dict):
                val = first_c.get("ContactName") or first_c.get("name")
        return val or ""
    if key_norm in ("contactphone", "contactphone1"):
        return c.get("ContactPhone1") or c.get("ContactPhone") or ""
    if key_norm in ("contactemail1", "contactemail"):
        return c.get("ContactEmail1") or c.get("ContactEmail") or ""
    if key_norm in ("brandname", "brand"):
        return c.get("BrandName") or ""
    if key_norm == "city":
        return c.get("City", "")
    if key_norm == "hqcity":
        return c.get("HQCity", "")
    if key_norm == "state":
        return c.get("State", "")
    if key_norm == "hqstate":
        return c.get("HQState","")
    if key_norm in ("zip", "zipcode"):
        return c.get("Zip", "")
    if key_norm == "hqzip":
        return c.get("HQZip") or c.get("Zip") or ""
    if key_norm in ("unitemail", "email"):
        return c.get("UnitEmail") or c.get("HQEmail") or ""
    if key_norm in ("unitphone", "phone"):
        return c.get("UnitPhone") or c.get("HQPhone1") or ""
    if key_norm in ("unitstoreid", "storeid"):
        return c.get("UnitStoreId") or ""
    if key_norm in ("unitid", "id"):
        return c.get("UnitId")
    if key_norm in ("franchiseeid", "fid"):
        return c.get("FranchiseeId")
    if key_norm == "fruns":
        return c.get("Fruns")

    for k, v in c.items():
        if k.lower().replace("_", "").replace("-", "") == key_norm:
            return v

    return None


def _calculate_db_only_records_dynamically(
    db: Session,
    file_type: FileType,
    fruns: int,
    search: Optional[str] = None,
    search_field: Optional[str] = None,
    sort_by: Optional[str] = None,
    sort_dir: Optional[str] = None,
    exclude_applied: bool = False,
    skip: int = 0,
    limit: int = 50,
    skip_count: bool = False,
) -> tuple[list[Record], int]:
    if file_type not in (FileType.unit_address, FileType.hq_address):
        return [], 0

    from sqlalchemy.orm import aliased
    from app.models.existing_data import (
        Unit, Address, Brand, Franchisee, FranchiseeUnit, FranchiseeOffice
    )
    from app.models.project import Record as _Rec
    from app.models.record_types import (
        UnitCandidateRecord, UnitRecord, PartialCandidateRecord, PartialRecord
    )
    from app.schemas.project import extract_dict_to_orm_attrs

    _archived_status_id = _REVIEW_STATUS_IDS[_val(ReviewStatus.archived)]

    active_cand_units = select(UnitCandidateRecord.UnitId).join(_Rec, UnitCandidateRecord.RecordId == _Rec.Id).where(_Rec.Fruns == fruns, _Rec.ReviewStatusId != _archived_status_id, UnitCandidateRecord.UnitId.isnot(None))
    active_rec_units = select(UnitRecord.UnitId).join(_Rec, UnitRecord.RecordId == _Rec.Id).where(_Rec.Fruns == fruns, _Rec.ReviewStatusId != _archived_status_id, UnitRecord.UnitId.isnot(None))
    active_partial_cands = select(PartialCandidateRecord.UnitId).join(_Rec, PartialCandidateRecord.RecordId == _Rec.Id).where(_Rec.Fruns == fruns, _Rec.ReviewStatusId != _archived_status_id, PartialCandidateRecord.UnitId.isnot(None))
    active_partial_recs = select(PartialRecord.UnitId).join(_Rec, PartialRecord.RecordId == _Rec.Id).where(_Rec.Fruns == fruns, _Rec.ReviewStatusId != _archived_status_id, PartialRecord.UnitId.isnot(None))
    active_matched_units = select(_Rec.MatchedUnitId).where(_Rec.Fruns == fruns, _Rec.ReviewStatusId != _archived_status_id, _Rec.MatchedUnitId.isnot(None))

    excluded_unit_ids = active_cand_units.union(active_rec_units, active_partial_cands, active_partial_recs, active_matched_units)

    OfficeAddress = aliased(Address)
    UnitAddress = aliased(Address)

    base_stmt = (
        select(
            Unit.Id.label("UnitId"),
            Franchisee.Id.label("FranchiseeId"),
            Franchisee.Name.label("FranchiseeCompany"),
            Unit.FRUNS.label("Fruns"),
            Brand.BrandName.label("BrandName"),
            Unit.UnitNumber.label("UnitStoreId"),
            Unit.UnitCompanyName.label("UnitCompanyName"),
            Unit.Phone1.label("UnitPhone"),
            Unit.Ext1.label("UnitPhoneExt"),
            Unit.Phone2.label("UnitPhone2"),
            Unit.Email.label("UnitEmail"),
            Unit.POS.label("UnitPOS"),
            UnitAddress.Address1.label("Address1"),
            UnitAddress.Address2.label("Address2"),
            UnitAddress.City.label("City"),
            UnitAddress.State.label("State"),
            UnitAddress.Zip.label("Zip"),
            UnitAddress.Zip4.label("Zip4"),
            UnitAddress.County.label("County"),
            UnitAddress.MSA.label("MSA"),
            UnitAddress.CBSA.label("CBSA"),
            UnitAddress.CSA.label("CSA"),
            UnitAddress.CBSA_MSA.label("CBSA_MSA"),
            OfficeAddress.Address1.label("HQAddress1"),
            OfficeAddress.Address2.label("HQAddress2"),
            OfficeAddress.City.label("HQCity"),
            OfficeAddress.State.label("HQState"),
            OfficeAddress.Zip.label("HQZip"),
            Franchisee.Phone1.label("HQPhone1"),
            Franchisee.Phone2.label("HQPhone2"),
            Franchisee.Email.label("HQEmail"),
            Franchisee.Website.label("HQWebsite"),
        )
        .join(Brand, Brand.FRUNS == Unit.FRUNS)
        .join(FranchiseeUnit, FranchiseeUnit.UnitID == Unit.Id)
        .join(Franchisee, and_(Franchisee.Id == FranchiseeUnit.FranchiseeID, Franchisee.StatusID == 1))
        .outerjoin(UnitAddress, Unit.AddressID == UnitAddress.Id)
        .outerjoin(
            FranchiseeOffice,
            and_(FranchiseeOffice.FranchiseeID == Franchisee.Id, FranchiseeOffice.IsHQ == True),
        )
        .outerjoin(OfficeAddress, FranchiseeOffice.AddressID == OfficeAddress.Id)
        .where(
            Unit.FRUNS == fruns,
            Unit.Id.notin_(excluded_unit_ids)
        )
    )

    if search:
        s_term = f"%{search.strip()}%"
        if search_field:
            sf_norm = search_field.lower().replace("_", "").replace("-", "")
            if sf_norm in ("companyname", "company_name", "company"):
                base_stmt = base_stmt.where(or_(Unit.UnitCompanyName.ilike(s_term), Franchisee.Name.ilike(s_term)))
            elif sf_norm in ("address", "address1"):
                base_stmt = base_stmt.where(or_(UnitAddress.Address1.ilike(s_term), UnitAddress.City.ilike(s_term), UnitAddress.State.ilike(s_term), UnitAddress.Zip.ilike(s_term)))
            else:
                base_stmt = base_stmt.where(or_(Unit.UnitCompanyName.ilike(s_term), Franchisee.Name.ilike(s_term), UnitAddress.Address1.ilike(s_term)))
        else:
            base_stmt = base_stmt.where(or_(Unit.UnitCompanyName.ilike(s_term), Franchisee.Name.ilike(s_term), UnitAddress.Address1.ilike(s_term), UnitAddress.City.ilike(s_term)))

    subq = base_stmt.subquery()

    if skip_count:
        total = -1
    else:
        count_stmt = select(func.count(func.distinct(subq.c.UnitId)))
        total = db.execute(count_stmt).scalar_one()

    rn_col = func.row_number().over(partition_by=subq.c.UnitId, order_by=subq.c.FranchiseeId).label("rn")
    dedup_subq = select(subq, rn_col).subquery()

    def _resolve_sort_col(sq, sb: str | None):
        if not sb:
            return sq.c.UnitId
        norm = sb.lower().replace("_", "").replace("-", "")
        mapping = {
            "unitid": sq.c.UnitId,
            "matchedunitid": sq.c.UnitId,
            "franchiseeid": sq.c.FranchiseeId,
            "matchedfranchiseeid": sq.c.FranchiseeId,
            "franchiseecompany": sq.c.FranchiseeCompany,
            "franchisee": sq.c.FranchiseeCompany,
            "companyname": sq.c.UnitCompanyName,
            "company": sq.c.UnitCompanyName,
            "unitcompanyname": sq.c.UnitCompanyName,
            "address1": sq.c.Address1,
            "address2": sq.c.Address2,
            "city": sq.c.City,
            "state": sq.c.State,
            "zip": sq.c.Zip,
            "zip4": sq.c.Zip4,
            "county": sq.c.County,
            "unitstoreid": sq.c.UnitStoreId,
            "unitnumber": sq.c.UnitStoreId,
            "unitphone": sq.c.UnitPhone,
            "unitphone2": sq.c.UnitPhone2,
            "unitemail": sq.c.UnitEmail,
            "unitpos": sq.c.UnitPOS,
            "hqaddress1": sq.c.HQAddress1,
            "hqaddress2": sq.c.HQAddress2,
            "hqcity": sq.c.HQCity,
            "hqstate": sq.c.HQState,
            "hqzip": sq.c.HQZip,
            "hqphone1": sq.c.HQPhone1,
            "hqemail": sq.c.HQEmail,
            "hqwebsite": sq.c.HQWebsite,
            "brandname": sq.c.BrandName,
            "fruns": sq.c.Fruns,
        }
        return mapping.get(norm, sq.c.UnitId)

    order_col = _resolve_sort_col(dedup_subq, sort_by)
    if sort_dir and str(sort_dir).lower() == "desc":
        order_clause = order_col.desc()
    else:
        order_clause = order_col.asc()

    order_cols = [order_clause]
    if getattr(order_col, "name", None) != "UnitId":
        order_cols.append(dedup_subq.c.UnitId)

    paged_stmt = select(dedup_subq).where(dedup_subq.c.rn == 1).order_by(*order_cols).offset(skip).limit(limit)
    rows = db.execute(paged_stmt).all()

    _db_only_outcome_id = _OUTCOME_IDS.get("db_only", 12)
    file_type_id = _FILE_TYPE_IDS.get(_val(file_type))

    records = []
    for r in rows:
        cand_dict = {
            "UnitId": r.UnitId,
            "FranchiseeId": r.FranchiseeId,
            "FranchiseeCompany": r.FranchiseeCompany or "",
            "Fruns": r.Fruns,
            "BrandName": r.BrandName,
            "UnitCompanyName": r.UnitCompanyName or "",
            "Address1": r.Address1 or "",
            "Address2": r.Address2 or "",
            "City": r.City or "",
            "State": r.State or "",
            "Zip": r.Zip or "",
            "Zip4": r.Zip4 or "",
            "County": r.County or "",
            "MSA": r.MSA or "",
            "CBSA": r.CBSA or "",
            "CSA": r.CSA or "",
            "CBSA_MSA": r.CBSA_MSA or "",
            "UnitPhone": r.UnitPhone or "",
            "UnitPhoneExt": r.UnitPhoneExt or "",
            "UnitPhone2": r.UnitPhone2 or "",
            "UnitEmail": r.UnitEmail or "",
            "UnitPOS": r.UnitPOS or "",
            "HQAddress1": r.HQAddress1 or "",
            "HQAddress2": r.HQAddress2 or "",
            "HQCity": r.HQCity or "",
            "HQState": r.HQState or "",
            "HQZip": r.HQZip or "",
            "HQPhone1": r.HQPhone1 or "",
            "HQPhone2": r.HQPhone2 or "",
            "HQEmail": r.HQEmail or "",
            "HQWebsite": r.HQWebsite or "",
            "Contacts": [],
        }
        rec = Record(
            Id                  = -(r.UnitId or 0),
            ProjectId           = None,
            RowNumber           = 0,
            BrandName           = r.BrandName or "",
            Fruns               = r.Fruns or fruns,
            MatchTypeId         = _MATCH_TYPE_IDS.get("db_only", 3),
            OutcomeId           = _db_only_outcome_id,
            FileTypeId          = file_type_id,
            MatchedFranchiseeId = r.FranchiseeId,
            MatchedUnitId       = r.UnitId,
            MatchDetail         = {
                "matched_unit_id": r.UnitId,
                "candidate_id":    r.UnitId,
                "unit_id":         r.UnitId,
                "franchisee_id":   r.FranchiseeId,
            },
        )
        rec.project = None
        attrs = extract_dict_to_orm_attrs(cand_dict, UnitCandidateRecord)
        cand_obj = UnitCandidateRecord(RecordId=rec.Id, **attrs)
        rec.unit_candidates = [cand_obj]
        records.append(rec)

    return records, total


def review_db_only_record(
    db: Session,
    record_id: int,
    reviewer_id: str,
    review_status: str,
    deleted_candidate_ids: Optional[list[int]],
    user: User,
) -> Record:
    from app.models.existing_data import Unit, FranchiseeOffice, Contact
    from app.db.id_maps import OUTCOME_IDS, FILE_TYPE_IDS
    from app.enums import FileType
    
    target_id = -record_id
    file_type = None
    brand_name_log = None
    fruns_log = None
    franchisee_id_log = None
    
    # 1. Resolve FileType and fetch metadata for audit logging
    if db.execute(select(Unit.Id).where(Unit.Id == target_id)).scalar():
        file_type = FileType.unit_address
        unit = db.execute(select(Unit).where(Unit.Id == target_id)).scalars().first()
        if unit:
            fruns_log = unit.FRUNS
            from app.models.existing_data import Brand, FranchiseeUnit
            brand = db.execute(select(Brand).where(Brand.FRUNS == unit.FRUNS)).scalars().first()
            if brand:
                brand_name_log = brand.BrandName
            fu = db.execute(select(FranchiseeUnit).where(FranchiseeUnit.UnitID == unit.Id)).scalars().first()
            if fu:
                franchisee_id_log = fu.FranchiseeID
    elif db.execute(select(FranchiseeOffice.Id).where(FranchiseeOffice.Id == target_id)).scalar():
        file_type = FileType.hq_address
        office = db.execute(select(FranchiseeOffice).where(FranchiseeOffice.Id == target_id)).scalars().first()
        if office:
            franchisee_id_log = office.FranchiseeID
    elif db.execute(select(Contact.Id).where(Contact.Id == target_id)).scalar():
        file_type = FileType.partial_update
        contact = db.execute(select(Contact).where(Contact.Id == target_id)).scalars().first()
        if contact:
            from app.models.existing_data import FranchiseeContact
            fc = db.execute(select(FranchiseeContact).where(FranchiseeContact.ContactID == contact.Id)).scalars().first()
            if fc:
                franchisee_id_log = fc.FranchiseeID
        
    if not file_type:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Candidate not found.")
        
    action = "kept"
    snapshot_before = None
    if review_status == "approved" or (deleted_candidate_ids and target_id in deleted_candidate_ids):
        # Capture snapshot before deleting the Unit
        if file_type == FileType.unit_address and unit:
            from app.models.existing_data import Franchisee, Contact, FranchiseeContact
            franchisee = None
            if franchisee_id_log:
                franchisee = db.execute(select(Franchisee).where(Franchisee.Id == franchisee_id_log)).scalars().first()
            
            contacts = []
            if franchisee_id_log:
                contact_rows = db.execute(
                    select(Contact)
                    .join(FranchiseeContact, FranchiseeContact.ContactID == Contact.Id)
                    .where(FranchiseeContact.FranchiseeID == franchisee_id_log)
                ).scalars().all()
                for c in contact_rows:
                    contacts.append({
                        "ContactId": c.Id,
                        "ContactName": c.Name,
                        "ContactPhone1": c.Phone1,
                        "ContactPhone2": c.Phone2,
                        "ContactEmail1": c.Email,
                        "ContactEmail2": c.Email2,
                        "ContactLinkedIn": c.LinkedIn,
                        "ContactFacebook": c.Facebook,
                        "ContactTitle": c.Title,
                        "ContactExt1": c.Ext1,
                        "ContactHomeAddressID": c.HomeAddressID,
                    })

            snapshot_before = {
                # General metadata
                "EntityType": "Unit",
                "BrandName": brand_name_log,
                
                # Unit fields (with their IDs)
                "UnitId": unit.Id,
                "UnitNumber": unit.UnitNumber,
                "UnitStoreId": unit.UnitNumber,
                "FRUNS": unit.FRUNS,
                "AddressID": unit.AddressID,
                "Program": unit.Program,
                "StartedDate": unit.StartedDate.isoformat() if getattr(unit, "StartedDate", None) else None,
                "AgreementDate": unit.AgreementDate.isoformat() if getattr(unit, "AgreementDate", None) else None,
                "Email": unit.Email,
                "UnitEmail": unit.Email,
                "Phone1": unit.Phone1,
                "UnitPhone": unit.Phone1,
                "Ext1": unit.Ext1,
                "Phone2": unit.Phone2,
                "UnitCompanyName": unit.UnitCompanyName,
                "POS": unit.POS,
                "SourceId": unit.SourceId,
                "SourceDate": unit.SourceDate.isoformat() if getattr(unit, "SourceDate", None) else None,
                "CreatedAt": unit.CreatedAt.isoformat() if getattr(unit, "CreatedAt", None) else None,
                "UpdatedAt": unit.UpdatedAt.isoformat() if getattr(unit, "UpdatedAt", None) else None,
                
                # Address fields (with their IDs)
                "AddressId": unit.address.Id if unit.address else None,
                "Address1": unit.address.Address1 if unit.address else None,
                "Address2": unit.address.Address2 if unit.address else None,
                "City": unit.address.City if unit.address else None,
                "State": unit.address.State if unit.address else None,
                "Zip": unit.address.Zip if unit.address else None,
                "County": unit.address.County if unit.address else None,
                "Zip4": unit.address.Zip4 if unit.address else None,
                "MSA": unit.address.MSA if unit.address else None,
                "CBSA": unit.address.CBSA if unit.address else None,
                "CSA": unit.address.CSA if unit.address else None,
                "CBSA_MSA": unit.address.CBSA_MSA if unit.address else None,
                
                # Franchisee fields (with their IDs)
                "FranchiseeId": franchisee.Id if franchisee else None,
                "FranchiseeNum": franchisee.FranchiseeNum if franchisee else None,
                "FranchiseeName": franchisee.Name if franchisee else None,
                "FranchiseeUnitCompanyName": franchisee.UnitCompanyName if franchisee else None,
                "FranchiseePhone1": franchisee.Phone1 if franchisee else None,
                "FranchiseePhone2": franchisee.Phone2 if franchisee else None,
                "FranchiseeWebsite": franchisee.Website if franchisee else None,
                "FranchiseeEmail": franchisee.Email if franchisee else None,
                "FranchiseeLastVerified": franchisee.LastVerified.isoformat() if franchisee and getattr(franchisee, "LastVerified", None) else None,
                "FranchiseeDescription": franchisee.Description if franchisee else None,
                "FranchiseeLinkedIn": franchisee.LinkedIn if franchisee else None,
                "FranchiseeFacebook": franchisee.Facebook if franchisee else None,
                "FranchiseeGeneralNotes": franchisee.GeneralNotes if franchisee else None,
                "FranchiseeCompanyNotes": franchisee.CompanyNotes if franchisee else None,
                "FranchiseeExt1": franchisee.Ext1 if franchisee else None,
                "FranchiseeStatusID": franchisee.StatusID if franchisee else None,
                
                # Contacts list
                "Contacts": contacts
            }
        elif file_type == FileType.hq_address and office:
            from app.models.existing_data import Franchisee
            franchisee = None
            if franchisee_id_log:
                franchisee = db.execute(select(Franchisee).where(Franchisee.Id == franchisee_id_log)).scalars().first()

            snapshot_before = {
                "EntityType": "Office",
                "OfficeId": office.Id,
                "IsHQ": office.IsHQ,

                "AddressId": office.address.Id if office.address else None,
                "HQAddress1": office.address.Address1 if office.address else None,
                "HQAddress2": office.address.Address2 if office.address else None,
                "HQCity": office.address.City if office.address else None,
                "HQState": office.address.State if office.address else None,
                "HQZip": office.address.Zip if office.address else None,
                "HQZip4": office.address.Zip4 if office.address else None,
                "HQCounty": office.address.County if office.address else None,

                "FranchiseeId": franchisee.Id if franchisee else None,
                "FranchiseeNum": franchisee.FranchiseeNum if franchisee else None,
                "FranchiseeName": franchisee.Name if franchisee else None,
            }
        elif file_type == FileType.partial_update and contact:
            from app.models.existing_data import Franchisee
            franchisee = None
            if franchisee_id_log:
                franchisee = db.execute(select(Franchisee).where(Franchisee.Id == franchisee_id_log)).scalars().first()

            snapshot_before = {
                "EntityType": "Contact",
                "ContactId": contact.Id,
                "ContactName": contact.Name,
                "ContactTitle": contact.Title,
                "ContactPhone1": contact.Phone1,
                "ContactPhone2": contact.Phone2,
                "ContactEmail1": contact.Email,
                "ContactEmail2": contact.Email2,
                "ContactExt1": contact.Ext1,
                "ContactLinkedIn": contact.LinkedIn,
                "ContactFacebook": contact.Facebook,
                "ContactHomeAddressID": contact.HomeAddressID,

                "FranchiseeId": franchisee.Id if franchisee else None,
                "FranchiseeNum": franchisee.FranchiseeNum if franchisee else None,
                "FranchiseeName": franchisee.Name if franchisee else None,
            }

        from app.services.apply.writers import archive_record
        archive_record(db, target_id, file_type)
        db.commit()
        action = "deleted"
        
    # Log review keep/delete action to system events
    from app.db.crud_logs import log_system_event, log_entity_change
    log_system_event(
        db,
        level="INFO",
        service="web.review",
        event_type="human_review",
        message=f"Reviewer {user.Name} kept/deleted db_only target {target_id} (action: {action})",
        details={"target_id": target_id, "action": action, "file_type": file_type.value if file_type else None},
        user_id=user.Id
    )
    
    # Create EntityChangeLog entry (data audit log)
    if action == "deleted":
        entity_type = "Unit"
        if file_type == FileType.hq_address:
            entity_type = "Office"
        elif file_type == FileType.partial_update:
            entity_type = "Contact"
            
        log_entity_change(
            db,
            entity_type=entity_type,
            entity_id=target_id,
            action="DELETE",
            fruns=fruns_log,
            brand_name=brand_name_log,
            franchisee_id=franchisee_id_log,
            unit_id=target_id if file_type == FileType.unit_address else None,
            contact_id=target_id if file_type == FileType.partial_update else None,
            trigger="human",
            user_id=user.Id,
            user_name=user.Name,
            snapshot_before=snapshot_before
        )
    db.commit()

    if franchisee_id_log:
        from app.services.apply.writers import update_franchisee_unit_count
        update_franchisee_unit_count(db, franchisee_id_log)
        
    status_id = _REVIEW_STATUS_IDS.get(_val(ReviewStatus.approved)) if review_status == "approved" else _REVIEW_STATUS_IDS.get(_val(ReviewStatus.rejected))
    mock_rec = Record(
        Id=record_id,
        RowNumber=0,
        MatchTypeId=_MATCH_TYPE_IDS[_val(MatchType.db_only)],
        OutcomeId=OUTCOME_IDS.get("db_only", 12),
        ReviewStatusId=status_id,
        FileTypeId=FILE_TYPE_IDS.get(_val(file_type)),
    )
    mock_rec.unit_candidates = []
    mock_rec.partial_candidates = []
    mock_rec.unit_record = None
    mock_rec.partial_record = None
    return mock_rec


