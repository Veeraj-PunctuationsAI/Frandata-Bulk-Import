"""
app/db/crud_brand.py
Database helpers for FitLocalBrands.
"""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import func, select, or_, String
from sqlalchemy.orm import Session, undefer
from app.enums import FileType, ReviewStatus
from app.models.brand import LocalBrand
from app.db.id_maps import REVIEW_STATUS_IDS, FILE_TYPE_IDS, _val, file_type_id, review_status_id

_COUNT_OPTS = [
    undefer(LocalBrand.TotalRows),
    undefer(LocalBrand.ExactMatches),
    undefer(LocalBrand.NormalizedMatches),
    undefer(LocalBrand.FuzzyMatches),
    undefer(LocalBrand.AiResolved),
    undefer(LocalBrand.NeedReview),
    undefer(LocalBrand.NewRecords),
    undefer(LocalBrand.ApprovedCount),
    undefer(LocalBrand.PendingCount),
    undefer(LocalBrand.RejectedCount),
    undefer(LocalBrand.AppliedCount),
    undefer(LocalBrand.EditedCount),
    undefer(LocalBrand.ImportCount),
]


def get_brand(
    db: Session,
    brand_name: Optional[str] = None,
    file_type: Optional[FileType] = None,
    *,
    fruns: Optional[int] = None,
    with_counts: bool = False,
) -> Optional[LocalBrand]:
    """Look up by FRUNS (preferred) or BrandName. fruns is keyword-only."""
    if fruns is not None:
        q = select(LocalBrand).where(LocalBrand.Fruns == fruns)
    elif brand_name is not None:
        q = select(LocalBrand).where(LocalBrand.BrandName == brand_name)
    else:
        return None
    if file_type is not None:
        q = q.where(LocalBrand.FileTypeId == file_type_id(file_type))
    if with_counts:
        q = q.options(*_COUNT_OPTS)
    return db.execute(q).scalars().first()


def get_brand_by_id(
    db: Session,
    brand_id: int,
) -> Optional[LocalBrand]:
    """Look up by primary key ID."""
    return db.get(LocalBrand, brand_id)

_ALLOWED_SORT_COLS: frozenset[str] = frozenset([
    "BrandName", "Fruns", "TotalRows", "ExactMatches", "NormalizedMatches",
    "FuzzyMatches", "AiResolved", "NeedReview", "NewRecords",
    "ApprovedCount", "RejectedCount", "ImportCount",
])


def get_brand_projects(
    db: Session,
    brand_name: str,
    file_type: Optional[FileType] = None,
):
    from app.models.project import Record, Project

    brand = get_brand(db, brand_name, file_type=file_type)
    if not brand:
        return []

    archived_id = REVIEW_STATUS_IDS[_val(ReviewStatus.archived)]
    stmt = (
        select(Project.Id, Project.ProjectId, Project.FileName, func.count(Record.Id))
        .join(Record, Record.ProjectId == Project.Id)
        .where(Record.BrandId == brand.Id, Record.ReviewStatusId != archived_id)
    )
    if file_type:
        stmt = stmt.where(Record.FileTypeId == FILE_TYPE_IDS.get(_val(file_type)))

    stmt = stmt.group_by(Project.Id, Project.ProjectId, Project.FileName, Project.CreatedAt).order_by(Project.CreatedAt.desc())
    res = db.execute(stmt).all()
    return [{"Id": r[0], "ProjectId": r[1], "FileName": r[2], "Count": r[3]} for r in res]





def list_brands(
    db: Session,
    skip: int = 0,
    limit: int = 100,
    file_type: Optional[FileType] = None,
    search: Optional[str] = None,
    sort_by: str = "BrandName",
    sort_dir: str = "asc",
) -> tuple[list[LocalBrand], int]:
    from sqlalchemy import case, text, Integer
    from app.models.project import Record as _Rec
    from app.db.id_maps import MATCH_TYPE_IDS, REVIEW_STATUS_IDS, _val
    from app.enums import MatchType as _MT, ReviewStatus as _RS

    _db_only_id   = MATCH_TYPE_IDS[_val(_MT.db_only)]
    _approved_id  = REVIEW_STATUS_IDS[_val(_RS.approved)]
    _pending_id   = REVIEW_STATUS_IDS[_val(_RS.pending)]
    _rejected_id  = REVIEW_STATUS_IDS[_val(_RS.rejected)]
    _applied_id   = REVIEW_STATUS_IDS[_val(_RS.applied)]
    _archived_id = REVIEW_STATUS_IDS[_val(_RS.archived)]

    _not_db_only = (_Rec.MatchTypeId != _db_only_id) & (_Rec.ReviewStatusId != _archived_id)

    # Select individual brand columns explicitly so we can GROUP BY all of them
    _brand_cols = [
        LocalBrand.Id,
        LocalBrand.BrandName,
        LocalBrand.Fruns,
        LocalBrand.FileTypeId,
        LocalBrand.ScheduledDeleteAt,
        LocalBrand.CreatedAt,
        LocalBrand.UpdatedAt,
    ]

    _total_rows_expr = func.sum(case((_not_db_only, 1), else_=0))

    agg = (
        select(
            *_brand_cols,
            _total_rows_expr.label("TotalRows"),
            func.sum(case(((_Rec.MatchTypeId == MATCH_TYPE_IDS[_val(_MT.exact_match)])      & _not_db_only, 1), else_=0)).label("ExactMatches"),
            func.sum(case(((_Rec.MatchTypeId == MATCH_TYPE_IDS[_val(_MT.normalized_match)]) & _not_db_only, 1), else_=0)).label("NormalizedMatches"),
            func.sum(case(((_Rec.MatchTypeId == MATCH_TYPE_IDS[_val(_MT.fuzzy_match)])      & _not_db_only, 1), else_=0)).label("FuzzyMatches"),
            func.sum(case(((_Rec.MatchTypeId == MATCH_TYPE_IDS[_val(_MT.ai_resolved)])      & _not_db_only, 1), else_=0)).label("AiResolved"),
            func.sum(case(((_Rec.MatchTypeId == MATCH_TYPE_IDS[_val(_MT.need_review)])      & _not_db_only, 1), else_=0)).label("NeedReview"),
            func.sum(case(((_Rec.MatchTypeId == MATCH_TYPE_IDS[_val(_MT.new_record)])       & _not_db_only, 1), else_=0)).label("NewRecords"),
            func.sum(case(((_Rec.ReviewStatusId == _approved_id) & _not_db_only, 1), else_=0)).label("ApprovedCount"),
            func.sum(case(((_Rec.ReviewStatusId == _pending_id)  & _not_db_only, 1), else_=0)).label("PendingCount"),
            func.sum(case(((_Rec.ReviewStatusId == _rejected_id) & _not_db_only, 1), else_=0)).label("RejectedCount"),
            func.sum(case(((_Rec.ReviewStatusId == _applied_id)  & _not_db_only, 1), else_=0)).label("AppliedCount"),
            func.sum(case((
                _Rec.ReviewStatusId.in_([_approved_id, _applied_id])
                & _Rec.EditedData.isnot(None)
                & _not_db_only,
                1,
            ), else_=0)).label("EditedCount"),
            func.count(_Rec.ProjectId.distinct()).label("ImportCount"),
        )
        .select_from(LocalBrand)
        .outerjoin(_Rec, (_Rec.BrandId == LocalBrand.Id) & (_Rec.FileTypeId == LocalBrand.FileTypeId) & (_Rec.ReviewStatusId != _archived_id))
        .group_by(*_brand_cols)
        .having(func.count(_Rec.Id) > 0)
    )

    if file_type:
        agg = agg.where(LocalBrand.FileTypeId == file_type_id(file_type))
    if search:
        agg = agg.where(or_(
            LocalBrand.BrandName.ilike(f"%{search}%"),
            func.cast(LocalBrand.Fruns, String).ilike(f"%{search}%"),
        ))

    # Total count — use a subquery wrapping the having clause
    count_sq = agg.subquery()
    total = db.execute(select(func.count()).select_from(count_sq)).scalar_one()

    # Sorting — computed labels need text() for SQL Server ORDER BY
    safe_col = sort_by if sort_by in _ALLOWED_SORT_COLS else "BrandName"
    if safe_col == "BrandName":
        order_expr = LocalBrand.BrandName.desc() if sort_dir == "desc" else LocalBrand.BrandName.asc()
    else:
        order_expr = text(f"{safe_col} DESC" if sort_dir == "desc" else f"{safe_col} ASC")

    rows = db.execute(agg.order_by(order_expr).offset(skip).limit(limit)).all()

    # Build LocalBrand instances from raw rows and inject computed counts
    result: list[LocalBrand] = []
    for row in rows:
        brand = LocalBrand(
            Id=row.Id,
            BrandName=row.BrandName,
            Fruns=row.Fruns,
            FileTypeId=row.FileTypeId,
            ScheduledDeleteAt=row.ScheduledDeleteAt,
            CreatedAt=row.CreatedAt,
            UpdatedAt=row.UpdatedAt,
        )
        brand.TotalRows         = row.TotalRows         or 0
        brand.ExactMatches      = row.ExactMatches      or 0
        brand.NormalizedMatches = row.NormalizedMatches or 0
        brand.FuzzyMatches      = row.FuzzyMatches      or 0
        brand.AiResolved        = row.AiResolved        or 0
        brand.NeedReview        = row.NeedReview        or 0
        brand.NewRecords        = row.NewRecords        or 0
        brand.ApprovedCount     = row.ApprovedCount     or 0
        brand.PendingCount      = row.PendingCount      or 0
        brand.RejectedCount     = row.RejectedCount     or 0
        brand.AppliedCount      = row.AppliedCount      or 0
        brand.EditedCount       = row.EditedCount       or 0
        brand.ImportCount       = row.ImportCount       or 0
        result.append(brand)

    return result, total


def get_or_create_brand(
    db: Session,
    brand_name: str,
    file_type: FileType,
    fruns: Optional[int] = None,
) -> LocalBrand:
    brand = (
        get_brand(db, file_type=file_type, fruns=fruns)
        if fruns is not None
        else get_brand(db, brand_name, file_type=file_type)
    )
    ft_id = file_type_id(file_type)
    if brand is None:
        if fruns is None:
            current_min = db.execute(select(func.min(LocalBrand.Fruns))).scalar() or 0
            fruns = min(current_min, 0) - 1
        brand = LocalBrand(BrandName=brand_name, FileTypeId=ft_id, Fruns=fruns)
        db.add(brand)
        db.commit()
        db.refresh(brand)
    else:
        changed = False

        # Keep BrandName in sync when the display name changes
        if brand.BrandName != brand_name:
            brand.BrandName = brand_name
            changed = True

        # Ensure FileTypeId is populated for existing rows that may predate the migration
        if brand.FileTypeId != ft_id:
            brand.FileTypeId = ft_id
            changed = True

        # Brand appeared again in a new import — cancel any pending deletion.
        if brand.ScheduledDeleteAt is not None:
            brand.ScheduledDeleteAt = None
            changed = True

        if changed:
            brand.UpdatedAt = datetime.now(timezone.utc)
            db.commit()

    return brand


BRAND_DELETE_GRACE_DAYS = 20


def schedule_brand_delete_if_fully_applied(
    db: Session,
    brand_name: str,
    file_type: Optional[FileType] = None,
) -> bool:
    from app.models.project import Record

    brand = get_brand(db, brand_name, file_type=file_type)
    if not brand:
        return False

    pending_q = select(func.count()).select_from(Record).where(
        Record.BrandId == brand.Id,
        Record.ReviewStatusId == REVIEW_STATUS_IDS[_val(ReviewStatus.pending)],
    )
    pending_result = db.execute(pending_q)
    if pending_result.scalar_one() > 0:
        return False

    if brand.ScheduledDeleteAt is None:
        from datetime import timedelta
        brand.ScheduledDeleteAt = datetime.now(timezone.utc) + timedelta(days=BRAND_DELETE_GRACE_DAYS)
        brand.UpdatedAt = datetime.now(timezone.utc)
        db.commit()
    return True


def cancel_brand_delete(
    db: Session,
    brand_name: str,
    file_type: Optional[FileType] = None,
) -> bool:
    brand = get_brand(db, brand_name, file_type=file_type)
    if not brand:
        return False
    brand.ScheduledDeleteAt = None
    brand.UpdatedAt = datetime.now(timezone.utc)
    db.commit()
    return True


def purge_expired_brands(db: Session) -> int:
    from sqlalchemy import delete as sa_delete

    result = db.execute(
        sa_delete(LocalBrand).where(
            LocalBrand.ScheduledDeleteAt != None,  # noqa: E711
            LocalBrand.ScheduledDeleteAt <= datetime.now(timezone.utc),
        )
    )
    return result.rowcount


def mark_brand_completed(
    db: Session,
    brand_name: str,
    file_type: Optional[FileType] = None,
) -> int:
    """Transition all records under a brand with ReviewStatus 'applied' (5) to 'archived' (6).
    Records with any other status remain unchanged.

    Returns the count of archived records.
    """
    from app.models.project import Record as _Rec
    from app.db.id_maps import MATCH_TYPE_IDS, REVIEW_STATUS_IDS, FILE_TYPE_IDS, _val
    from app.enums import MatchType as _MT, ReviewStatus as _RS

    applied_id = REVIEW_STATUS_IDS[_val(_RS.applied)]
    archived_id = REVIEW_STATUS_IDS[_val(_RS.archived)]
    pending_id = REVIEW_STATUS_IDS[_val(_RS.pending)]
    approved_id = REVIEW_STATUS_IDS[_val(_RS.approved)]
    db_only_id = MATCH_TYPE_IDS[_val(_MT.db_only)]

    brand = get_brand(db, brand_name, file_type=file_type)
    if not brand:
        return 0

    # Ensure all records are Applied, Rejected, or Skipped before marking complete
    unapplied_stmt = select(func.count(_Rec.Id)).where(
        _Rec.BrandId == brand.Id,
        _Rec.ReviewStatusId.in_([pending_id, approved_id]),
        _Rec.MatchTypeId != db_only_id,
    )
    if file_type:
        unapplied_stmt = unapplied_stmt.where(_Rec.FileTypeId == FILE_TYPE_IDS.get(_val(file_type)))

    unapplied_count = db.execute(unapplied_stmt).scalar_one()
    if unapplied_count > 0:
        raise ValueError("Cannot mark brand as complete: All records must be Applied, Rejected, or Skipped first. Approved or Pending records still remain.")

    stmt = select(_Rec).where(
        _Rec.BrandId == brand.Id,
        _Rec.ReviewStatusId == applied_id,
    )
    if file_type:
        stmt = stmt.where(_Rec.FileTypeId == FILE_TYPE_IDS.get(_val(file_type)))

    records_to_update = db.execute(stmt).scalars().all()
    count = len(records_to_update)

    for rec in records_to_update:
        rec.ReviewStatusId = archived_id

    db.commit()
    return count
