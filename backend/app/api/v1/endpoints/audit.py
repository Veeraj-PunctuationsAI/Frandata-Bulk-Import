"""app/api/v1/endpoints/audit.py"""
from __future__ import annotations
import csv
import io
from datetime import date, datetime, timedelta
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import Date, and_, case, cast, desc, func, select
from sqlalchemy.orm import Session
from app.core.dependencies import get_current_user, require_admin
from app.db.crud_report import generate_overall_report
from app.db.session import get_db
from app.models.brand import LocalBrand
from app.models.existing_data import Unit as LiveUnit, Brand as LiveBrand
from app.models.project import Project, ProjectStatus, Record, ReviewStatus
from app.models.user import User
from app.db.id_maps import MATCH_TYPE_IDS, MATCH_TYPE_LABELS, OUTCOME_LABELS, REVIEW_STATUS_IDS, REVIEW_STATUS_LABELS, _val
from app.schemas.audit import (
    ChangeLogListResponse, DashboardStats,
    HardFallbackRow, LiveUnitContactListResponse, LiveUnitContactRow,
    MatchTypeBreakdown, OutcomeBreakdown,
    ReportData, WeeklyThroughput, YearWiseReportResponse,
    SystemLogListResponse,
)

router = APIRouter(prefix="/audit", tags=["Audit & Reporting"])

_UNIT_ADDR_KEYS = ("Address1", "Address2", "City", "State", "Zip")
_HQ_ADDR_KEYS = ("HQAddress1", "HQAddress2", "HQCity", "HQState", "HQZip")

_LOG_DEFAULT_RANGE_DAYS = 7
_LOG_MAX_RANGE_DAYS = 30


def _resolve_log_date_range(date_from: date | None, date_to: date | None) -> tuple[datetime, datetime]:
    """Default to the last 7 days; reject a range wider than 30 days."""
    today = date.today()
    resolved_to = date_to or today
    resolved_from = date_from or (resolved_to - timedelta(days=_LOG_DEFAULT_RANGE_DAYS - 1))

    if resolved_to < resolved_from:
        raise HTTPException(status_code=422, detail="date_to must be on or after date_from.")
    if (resolved_to - resolved_from).days + 1 > _LOG_MAX_RANGE_DAYS:
        raise HTTPException(status_code=422, detail=f"Date range cannot exceed {_LOG_MAX_RANGE_DAYS} days.")

    start = datetime.combine(resolved_from, datetime.min.time())
    end = datetime.combine(resolved_to, datetime.max.time())
    return start, end


def _address_search_clause(search_text: str):
    """Free-text address match across unit/HQ address keys in SnapshotBefore/
    SnapshotAfter (via JSON_VALUE per key) and FieldChanges (via a raw
    substring match, since its shape varies between a JSON object and a JSON
    array depending on the write path). The search text is split into words
    and each word must be found SOMEWHERE (any field, any column) — a single
    address field rarely holds the full "street, city, state" string a user
    might paste in, so requiring one field to contain the whole phrase would
    never match."""
    from sqlalchemy import text, bindparam, or_, and_

    words = [w for w in search_text.strip().split() if w]
    if not words:
        return text("1=0")

    word_clauses = []
    i = 0
    for word in words:
        word_like = f"%{word}%"
        per_word = []

        for col_name in ("SnapshotBefore", "SnapshotAfter"):
            col_sql = f"CAST([{col_name}] AS NVARCHAR(MAX))"
            for key in (*_UNIT_ADDR_KEYS, *_HQ_ADDR_KEYS):
                i += 1
                param_name = f"addr_search_{i}"
                per_word.append(
                    text(f"ISJSON({col_sql}) = 1 AND JSON_VALUE({col_sql}, '$.{key}') LIKE :{param_name}")
                    .bindparams(bindparam(param_name, value=word_like))
                )
            # FieldChanges shape varies (JSON object or array) — a raw substring
            # check on the stringified column is the only shape-agnostic option.
            i += 1
            param_name = f"addr_search_{i}"
            per_word.append(
                text(f"CAST([FieldChanges] AS NVARCHAR(MAX)) LIKE :{param_name}")
                .bindparams(bindparam(param_name, value=word_like))
            )

        word_clauses.append(or_(*per_word))

    return and_(*word_clauses)


def _extract_address(snapshot_after: dict | None, snapshot_before: dict | None, changes_list: list) -> str | None:
    """Best-effort formatted address string from snapshot/changes JSON, unit or HQ."""
    sources: list[dict] = []
    if isinstance(snapshot_after, dict):
        sources.append(snapshot_after)
    if isinstance(snapshot_before, dict):
        sources.append(snapshot_before)
    change_map = {c.get("field"): (c.get("new_value") if c.get("new_value") is not None else c.get("old_value")) for c in changes_list if isinstance(c, dict)}
    if change_map:
        sources.append(change_map)

    for keys in (_UNIT_ADDR_KEYS, _HQ_ADDR_KEYS):
        for src in sources:
            parts = [str(src.get(k)).strip() for k in keys if src.get(k)]
            if parts:
                return ", ".join(parts)
    return None


@router.get("/logs", response_model=ChangeLogListResponse)
async def list_logs(
    batch_id: str | None = None,
    franchisee_id: int | None = None,
    user_id: str | None = None,
    action: str | None = None,
    search: str | None = None,
    fruns: int | None = Query(None, description="Exact Fruns (brand) id to filter by."),
    date_from: date | None = Query(None, description="Defaults to 7 days before date_to."),
    date_to: date | None = Query(None, description="Defaults to today."),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from app.models.logs import EntityChangeLog
    range_start, range_end = _resolve_log_date_range(date_from, date_to)
    conditions = [EntityChangeLog.Timestamp >= range_start, EntityChangeLog.Timestamp <= range_end]
    if fruns is not None:
        conditions.append(EntityChangeLog.Fruns == fruns)
    if batch_id:
        from app.db import crud_project
        project = crud_project.get_project(db, batch_id)
        if project:
            conditions.append(EntityChangeLog.ProjectId == project.Id)
        else:
            return ChangeLogListResponse(Items=[], Total=0, Skip=skip, Limit=limit)
    if franchisee_id:
        conditions.append(EntityChangeLog.FranchiseeId == franchisee_id)
    if user_id:
        conditions.append(EntityChangeLog.UserId == user_id)
    if action:
        conditions.append(EntityChangeLog.Action == action)
    if search:
        search_like = f"%{search}%"
        from app.models.project import Project
        project_ids_subq = select(Project.Id).where(Project.ProjectId.ilike(search_like) | Project.FileName.ilike(search_like)).scalar_subquery()
        conditions.append(
            (EntityChangeLog.Action.ilike(search_like))
            | (EntityChangeLog.UserName.ilike(search_like))
            | (EntityChangeLog.EntityType.ilike(search_like))
            | (EntityChangeLog.BrandName.ilike(search_like))
            | (EntityChangeLog.ProjectId.in_(project_ids_subq))
            | (_address_search_clause(search))
        )

    from sqlalchemy.orm import selectinload
    q = select(EntityChangeLog).options(selectinload(EntityChangeLog.project)).order_by(desc(EntityChangeLog.Timestamp))
    if conditions:
        q = q.where(and_(*conditions))

    count_q = select(func.count()).select_from(EntityChangeLog)
    if conditions:
        count_q = count_q.where(and_(*conditions))

    import asyncio
    total = await asyncio.to_thread(lambda: db.execute(count_q).scalar_one())
    rows = await asyncio.to_thread(lambda: list(db.execute(q.offset(skip).limit(limit)).scalars().all()))

    items = []
    for r in rows:
        changes_list = []
        if isinstance(r.FieldChanges, dict):
            for field, vals in r.FieldChanges.items():
                changes_list.append({
                    "field": field,
                    "old_value": vals.get("before"),
                    "new_value": vals.get("after")
                })
        elif isinstance(r.FieldChanges, list):
            changes_list = r.FieldChanges
                
        proj_uuid = r.project.ProjectId if r.project else None

        items.append({
            "Id": r.Id,
            "RecordId": str(r.ImportRecordId or r.EntityId or ""),
            "FranchiseeId": r.FranchiseeId,
            "ProjectId": proj_uuid,
            "Action": r.Action,
            "MatchType": None,
            "ConfidenceScore": None,
            "Trigger": r.Trigger or "system",
            "UserId": r.UserId,
            "UserEmail": None,
            "UserName": r.UserName,
            "UserRole": None,
            "Changes": changes_list,
            "EditsMade": bool(changes_list),
            "RejectionReason": None,
            "SnapshotBefore": r.SnapshotBefore,
            "SnapshotAfter": r.SnapshotAfter,
            "EntityType": r.EntityType,
            "EntityId": r.EntityId,
            "BrandName": r.BrandName,
            "Fruns": r.Fruns,
            "Address": _extract_address(r.SnapshotAfter, r.SnapshotBefore, changes_list),
            "Timestamp": r.Timestamp
        })

    return ChangeLogListResponse(Items=items, Total=total, Skip=skip, Limit=limit)


@router.get("/logs/actions", response_model=list[str])
async def list_log_actions(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Distinct Action values actually present in EntityChangeLogs, for filter dropdowns."""
    from app.models.logs import EntityChangeLog
    import asyncio
    rows = await asyncio.to_thread(
        lambda: db.execute(
            select(EntityChangeLog.Action).distinct().order_by(EntityChangeLog.Action)
        ).scalars().all()
    )
    return [a for a in rows if a]


@router.get("/system-logs", response_model=SystemLogListResponse)
async def list_system_logs(
    level: str | None = None,
    service: str | None = None,
    event_type: str | None = None,
    search: str | None = None,
    date_from: date | None = Query(None, description="Defaults to 7 days before date_to."),
    date_to: date | None = Query(None, description="Defaults to today."),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from app.models.logs import SystemLog
    range_start, range_end = _resolve_log_date_range(date_from, date_to)
    conditions = [SystemLog.Timestamp >= range_start, SystemLog.Timestamp <= range_end]
    if level:
        conditions.append(SystemLog.Level == level)
    if service:
        conditions.append(SystemLog.Service == service)
    if event_type:
        conditions.append(SystemLog.EventType == event_type)
    if search:
        search_like = f"%{search}%"
        conditions.append(
            (SystemLog.Message.ilike(search_like))
            | (SystemLog.Service.ilike(search_like))
            | (SystemLog.EventType.ilike(search_like))
        )

    q = select(SystemLog).order_by(desc(SystemLog.Timestamp))
    if conditions:
        q = q.where(and_(*conditions))

    count_q = select(func.count()).select_from(SystemLog)
    if conditions:
        count_q = count_q.where(and_(*conditions))

    import asyncio
    total = await asyncio.to_thread(lambda: db.execute(count_q).scalar_one())
    rows = await asyncio.to_thread(lambda: list(db.execute(q.offset(skip).limit(limit)).scalars().all()))

    return SystemLogListResponse(Items=rows, Total=total, Skip=skip, Limit=limit)


@router.get("/live-unit-contacts", response_model=LiveUnitContactListResponse)
async def list_live_unit_contacts(
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Return paginated live unit contact coverage rows (Brand + Unit email/phone counts)."""
    base_q = (
        select(
            LiveBrand.BrandName.label("brandname"),
            LiveBrand.FRUNS.label("fruns"),
            func.sum(
                case((LiveUnit.Email.isnot(None), case((LiveUnit.Email != "", 1), else_=0)), else_=0)
            ).label("unit_email_count"),
            func.sum(
                case((LiveUnit.Phone1.isnot(None), case((LiveUnit.Phone1 != "", 1), else_=0)), else_=0)
            ).label("unit_phone_count"),
        )
        .select_from(LiveUnit)
        .join(LiveBrand, LiveUnit.FRUNS == LiveBrand.FRUNS)
        .group_by(LiveBrand.FRUNS, LiveBrand.BrandName)
        .order_by(LiveBrand.BrandName)
    )

    import asyncio
    total = await asyncio.to_thread(lambda: db.execute(
        select(func.count()).select_from(base_q.subquery())
    ).scalar_one())

    rows = await asyncio.to_thread(lambda: db.execute(base_q.offset(skip).limit(limit)).all())

    items = [
        LiveUnitContactRow(
            BrandName=row.brandname,
            Fruns=row.fruns,
            UnitEmailCount=int(row.unit_email_count or 0),
            UnitPhoneCount=int(row.unit_phone_count or 0),
        )
        for row in rows
    ]

    return LiveUnitContactListResponse(Items=items, Total=total, Skip=skip, Limit=limit)




@router.get("/dashboard", response_model=DashboardStats)
async def get_dashboard_stats(
    date_from: date | None = Query(default=None, description="Range start (YYYY-MM-DD). Defaults to 30 days ago."),
    date_to:   date | None = Query(default=None, description="Range end (YYYY-MM-DD). Defaults to today."),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    today = date.today()
    _date_to = date_to or today
    _date_from = date_from or (today - timedelta(days=30))

    _dt_from = datetime.combine(_date_from, datetime.min.time())
    _dt_to = datetime.combine(_date_to, datetime.max.time())

    _open_statuses = [
        ProjectStatus.processing,
        ProjectStatus.review,
        ProjectStatus.failed,
    ]

    stmt = (
        select(
            func.sum(
                case(
                    (Project.Status != ProjectStatus.uploaded, 1),
                    else_=0,
                )
            ).label("total_batches"),
            func.sum(
                case(
                    (Project.Status.in_(_open_statuses), 1),
                    else_=0,
                )
            ).label("open_projects"),
        )
        .where(
            Project.CreatedAt >= _dt_from,
            Project.CreatedAt <= _dt_to,
        )
    )

    import asyncio
    result = await asyncio.to_thread(lambda: db.execute(stmt).one())

    total_batches = result.total_batches or 0
    open_projects = result.open_projects or 0

    return DashboardStats(
        TotalBatches=total_batches,
        OpenProjects=open_projects,
        RangeFrom=_date_from.isoformat(),
        RangeTo=_date_to.isoformat(),
        RecentBatches=[],
    )


@router.get("/report", response_model=ReportData)
async def get_report(
    date_from: date = Query(default=None, description="Start date (YYYY-MM-DD). Defaults to 6 months ago."),
    date_to:   date = Query(default=None, description="End date (YYYY-MM-DD). Defaults to today."),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    _today = date.today()
    _date_to   = date_to   or _today
    _date_from = date_from or (_today.replace(year=_today.year - 1) if _today.month != 2 or _today.day != 29
                               else _today.replace(year=_today.year - 1, day=28))

    # Filter helper — all record/project queries are scoped to the date range
    _proj_date_filter = [
        Project.Status != ProjectStatus.uploaded,
        Project.CreatedAt >= datetime.combine(_date_from, datetime.min.time()),
        Project.CreatedAt <= datetime.combine(_date_to,   datetime.max.time()),
    ]
    _rec_date_subq = (
        select(Record.Id)
        .join(Project, Record.ProjectId == Project.Id)
        .where(*_proj_date_filter)
        .scalar_subquery()
    )
    # 1. Fetch overall combos (MatchTypeId, OutcomeId, ReviewStatusId, proj_date)
    stmt1 = (
        select(
            Record.MatchTypeId,
            Record.OutcomeId,
            Record.ReviewStatusId,
            cast(Project.CreatedAt, Date).label("proj_date"),
            func.count().label("cnt")
        )
        .join(Project, Record.ProjectId == Project.Id)
        .where(*_proj_date_filter)
        .group_by(Record.MatchTypeId, Record.OutcomeId, Record.ReviewStatusId, cast(Project.CreatedAt, Date))
    )

    # 2. Fetch brand-level counts for totals & fallbacks
    stmt2 = (
        select(
            Record.BrandName,
            func.count().label("total"),
            func.sum(case((Record.MatchTypeId == MATCH_TYPE_IDS["need_review"], 1), else_=0)).label("fallbacks")
        )
        .join(Project, Record.ProjectId == Project.Id)
        .where(Record.BrandName != None, *_proj_date_filter)  # noqa: E711
        .group_by(Record.BrandName)
    )

    stmt3 = select(func.count(Project.ProjectId)).where(*_proj_date_filter)

    import asyncio
    res = await asyncio.to_thread(lambda: db.execute(stmt1).all())
    brand_res = await asyncio.to_thread(lambda: db.execute(stmt2).all())
    total_projects = await asyncio.to_thread(lambda: db.execute(stmt3).scalar_one() or 0)

    # Compute Totals from res
    total_records = 0
    total_pending = 0
    total_approved = 0
    total_rejected = 0

    pending_id = REVIEW_STATUS_IDS[_val(ReviewStatus.pending)]
    approved_id = REVIEW_STATUS_IDS[_val(ReviewStatus.approved)]
    rejected_id = REVIEW_STATUS_IDS[_val(ReviewStatus.rejected)]

    match_counts = {}
    outcome_counts = {}

    # Build weekly buckets over the selected range (capped at 52 weeks)
    from math import ceil
    range_days   = (_date_to - _date_from).days
    num_weeks    = min(ceil(range_days / 7) + 1, 52)
    week_starts  = [_date_to - timedelta(weeks=i) for i in range(num_weeks - 1, -1, -1)]
    week_starts  = [d - timedelta(days=d.weekday()) for d in week_starts]

    weekly = {ws: {"submitted": 0, "approved": 0, "rejected": 0, "pending": 0} for ws in week_starts}

    for row in res:
        cnt = int(row.cnt or 0)
        total_records += cnt
        if row.ReviewStatusId == pending_id:
            total_pending += cnt
        elif row.ReviewStatusId == approved_id:
            total_approved += cnt
        elif row.ReviewStatusId == rejected_id:
            total_rejected += cnt

        mt = MATCH_TYPE_LABELS.get(row.MatchTypeId, "unknown")
        match_counts[mt] = match_counts.get(mt, 0) + cnt

        if row.OutcomeId is not None:
            oc = OUTCOME_LABELS.get(row.OutcomeId, "unknown")
            outcome_counts[oc] = outcome_counts.get(oc, 0) + cnt

        d = row.proj_date
        if d:
            d_val = d if isinstance(d, date) else d.date()
            ws = d_val - timedelta(days=d_val.weekday())
            if ws in weekly:
                weekly[ws]["submitted"] += cnt
                s = REVIEW_STATUS_LABELS.get(row.ReviewStatusId, "")
                if s == "approved":
                    weekly[ws]["approved"] += cnt
                elif s == "rejected":
                    weekly[ws]["rejected"] += cnt
                else:
                    weekly[ws]["pending"] += cnt

    # Match Type Breakdown
    match_type_breakdown = [MatchTypeBreakdown(MatchType=mt, Count=c) for mt, c in match_counts.items()]

    # Outcome Breakdown
    outcome_breakdown = [OutcomeBreakdown(Outcome=oc, Count=c) for oc, c in outcome_counts.items()]

    # Weekly Throughput
    weekly_throughput = [
        WeeklyThroughput(Week=ws.isoformat(), Submitted=counts["submitted"],
                         Approved=counts["approved"], Rejected=counts["rejected"],
                         Pending=counts["pending"])
        for ws, counts in weekly.items()
    ]

    # Brand Totals & Fallbacks
    total_brands = len(brand_res)
    fallback_list = []
    for row in brand_res:
        fb_cnt = int(row.fallbacks or 0)
        if fb_cnt > 0:
            fallback_list.append(row)
    fallback_list.sort(key=lambda r: int(r.fallbacks or 0), reverse=True)

    hard_fallback_rows = [
        HardFallbackRow(BrandName=str(r.BrandName), FallbackCount=int(r.fallbacks or 0), Total=int(r.total))
        for r in fallback_list[:20]
    ]

    # (total_projects fetched at start)

    return ReportData(
        LiveUnitContacts=[],
        MatchTypeBreakdown=match_type_breakdown,
        OutcomeBreakdown=outcome_breakdown,
        WeeklyThroughput=weekly_throughput,
        HardFallbackRows=hard_fallback_rows,
        TotalBrands=total_brands,
        TotalRecords=total_records,
        TotalPending=total_pending,
        TotalApproved=total_approved,
        TotalRejected=total_rejected,
        TotalProjects=total_projects,
    )


@router.get("/report/applied-summary/export")
async def export_applied_summary_report(
    date_from: date = Query(default=None, description="Start date (YYYY-MM-DD). Defaults to 6 months ago."),
    date_to:   date = Query(default=None, description="End date (YYYY-MM-DD). Defaults to today."),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Download brand-level applied records summary report as .xlsx."""
    import time
    import asyncio
    from structlog import get_logger
    from app.db.crud_applied_report import generate_applied_summary_report

    logger = get_logger(__name__)
    t_start = time.perf_counter()

    today = date.today()
    if date_to is None:
        date_to = today
    if date_from is None:
        date_from = date(date_to.year, date_to.month, 1) - timedelta(days=180)

    # Enforce max 2-year span
    if (date_to - date_from).days > 730:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=400,
            detail="Date range cannot exceed 2 years (730 days).",
        )

    xlsx_bytes = await asyncio.to_thread(generate_applied_summary_report, db, date_from=date_from, date_to=date_to)
    filename   = f"applied_summary_report_{date_from.isoformat()}_{date_to.isoformat()}.xlsx"

    logger.info(
        "api.report.applied_summary.export",
        duration_ms=(time.perf_counter() - t_start) * 1000,
        user_id=current_user.Id
    )

    return StreamingResponse(
        iter([xlsx_bytes]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/report/export")
async def export_overall_report(
    date_from: date = Query(default=None, description="Start date (YYYY-MM-DD). Defaults to 6 months ago."),
    date_to:   date = Query(default=None, description="End date (YYYY-MM-DD). Defaults to today."),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Download overall cross-brand import report as .xlsx."""
    import time
    import asyncio
    from structlog import get_logger

    logger = get_logger(__name__)
    t_start = time.perf_counter()

    today = date.today()
    if date_to is None:
        date_to = today
    if date_from is None:
        date_from = date(date_to.year, date_to.month, 1) - timedelta(days=180)

    # Enforce max 2-year span
    if (date_to - date_from).days > 730:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=400,
            detail="Date range cannot exceed 2 years (730 days).",
        )

    xlsx_bytes = await asyncio.to_thread(generate_overall_report, db, date_from=date_from, date_to=date_to)
    filename   = f"import_report_{date_from.isoformat()}_{date_to.isoformat()}.xlsx"

    logger.info(
        "api.report.overall.export",
        duration_ms=(time.perf_counter() - t_start) * 1000,
        user_id=current_user.Id
    )

    return StreamingResponse(
        iter([xlsx_bytes]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/report/year-wise", response_model=YearWiseReportResponse)
async def get_year_wise_report(
    entity_type: str | None = Query(default=None, description="Filter by Entity Type (e.g. Unit, Franchisee, Contact)"),
    action: str | None = Query(default=None, description="Filter by Action (e.g. INSERT, DELETE, UPDATE)"),
    year: int | None = Query(default=None, description="Filter by Event Year"),
    fruns: int | None = Query(default=None, description="Filter by FRUNS"),
    franchisee_id: int | None = Query(default=None, description="Filter by Franchisee ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Retrieve aggregated entity change logs grouped by year, type, and action for reports."""
    from app.db.crud_logs import get_entity_report
    from app.schemas.audit import YearWiseReportResponse, YearWiseReportRow

    report_rows = get_entity_report(
        db,
        entity_type=entity_type,
        action=action,
        year=year,
        fruns=fruns,
        franchisee_id=franchisee_id,
    )
    items = [
        YearWiseReportRow(
            EntityType=r["entity_type"],
            Action=r["action"],
            EventYear=r["event_year"] or 0,
            Count=r["count"],
        )
        for r in report_rows
    ]
    return YearWiseReportResponse(Items=items)


def _parse_date(d_str: str) -> datetime:
    d_str = d_str.strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%m-%d-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(d_str, fmt)
        except ValueError:
            pass
    # Try Month/Year (e.g., 1/2026)
    for fmt in ("%m/%Y", "%Y/%m", "%m-%Y", "%Y-%m"):
        try:
            return datetime.strptime(d_str, fmt)
        except ValueError:
            pass
    raise ValueError(f"Could not parse date format: {d_str}. Supported formats: YYYY-MM-DD, MM/DD/YYYY, MM/YYYY")


@router.get("/report/comparison")
async def get_comparison_report(
    date1: str = Query(..., description="First date for comparison (e.g. 2026-01-01 or 1/2026)"),
    date2: str = Query(..., description="Second date for comparison (e.g. 2026-06-01 or 6/1/2026)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Generate and download brand comparison report with DB/Logs split between two dates."""
    import time
    from fastapi import HTTPException
    from app.db.crud_comparison_report import generate_comparison_report
    import io
    import asyncio
    from structlog import get_logger

    logger = get_logger(__name__)
    t_start = time.perf_counter()

    try:
        parsed_d1 = _parse_date(date1)
        parsed_d2 = _parse_date(date2)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    excel_data = await asyncio.to_thread(generate_comparison_report, db, parsed_d1, parsed_d2)

    filename = f"brand_comparison_{parsed_d1.strftime('%Y%m%d')}_vs_{parsed_d2.strftime('%Y%m%d')}.xlsx"

    logger.info(
        "api.report.comparison",
        duration_ms=(time.perf_counter() - t_start) * 1000,
        user_id=current_user.Id
    )

    return StreamingResponse(
        io.BytesIO(excel_data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


