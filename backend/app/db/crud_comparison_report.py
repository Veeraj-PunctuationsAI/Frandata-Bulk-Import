"""app/db/crud_comparison_report.py - Dynamic monthly brand performance comparison report with DB vs Logs split."""
from __future__ import annotations
import io
import calendar
from datetime import datetime, timezone
from typing import Optional

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.existing_data import Brand, Unit, FranchiseeUnit, FranchiseeBrand, Franchisee
from app.models.logs import EntityChangeLog

# -- Styles matching other reports ---------------------------------------------
_HEADER_FILL = PatternFill("solid", fgColor="E8F0FB")  # Soft blue for main headers
_SUBHDR_FILL = PatternFill("solid", fgColor="F2F6FC")  # Lighter blue for column headers
_STRIPE_FILL = PatternFill("solid", fgColor="FAFCFF")  # Softest blue for zebra stripes
_TITLE_FONT  = Font(bold=True, size=14, color="1E3A5F")
_SUBHDR_FONT = Font(color="1E3A5F", bold=True, size=10)
_VALUE_FONT  = Font(size=10)
_NUM_FONT    = Font(bold=True, size=10, color="1E3A5F")
_BORDER      = Border(
    left=Side(style="thin", color="D0D8E4"), right=Side(style="thin", color="D0D8E4"),
    top=Side(style="thin",  color="D0D8E4"), bottom=Side(style="thin", color="D0D8E4"),
)
_CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
_LEFT   = Alignment(horizontal="left",   vertical="center")


def _cell(ws, r, c, v, font=None, fill=None, align=None):
    cell = ws.cell(row=r, column=c, value=v)
    if font:  cell.font      = font
    if fill:  cell.fill      = fill
    if align: cell.alignment = align
    cell.border = _BORDER
    return cell


def get_monthly_snapshot_dates(date_from: datetime, date_to: datetime) -> list[tuple[str, datetime]]:
    """
    Generates a list of (month_label, snapshot_date) for each calendar month
    spanning from date_from to date_to.
    """
    # Normalize dates to start / end of day
    d_from = date_from.replace(hour=0, minute=0, second=0, microsecond=0)
    d_to = date_to.replace(hour=23, minute=59, second=59, microsecond=999999)
    
    current = d_from
    snapshots = []
    
    while current <= d_to:
        year = current.year
        month = current.month
        
        # Get last day of current month
        last_day = calendar.monthrange(year, month)[1]
        month_end = datetime(year, month, last_day, 23, 59, 59, 999999)
        
        # Snapshot date is either end of month or date_to, whichever is earlier
        snap_date = min(month_end, d_to)
        
        # Label like "May 2026"
        label = snap_date.strftime("%b %Y")
        snapshots.append((label, snap_date))
        
        # Move to first day of next month
        if month == 12:
            current = datetime(year + 1, 1, 1)
        else:
            current = datetime(year, month + 1, 1)
            
    return snapshots


def fetch_curr_units(session: Session):
    return session.execute(
        select(Unit.Id, Unit.FRUNS, FranchiseeUnit.FranchiseeID)
        .outerjoin(FranchiseeUnit, FranchiseeUnit.UnitID == Unit.Id)
    ).all()


def fetch_curr_active_frans(session: Session):
    return set(
        session.execute(
            select(Franchisee.Id).where(Franchisee.StatusID == 1)
        ).scalars().all()
    )


def fetch_all_logs_units(session: Session, min_snap_date: datetime):
    return session.execute(
        select(
            EntityChangeLog.EntityId,
            EntityChangeLog.Action,
            EntityChangeLog.Fruns,
            EntityChangeLog.FranchiseeId,
            EntityChangeLog.FieldChanges,
            EntityChangeLog.Timestamp
        )
        .where(
            EntityChangeLog.EntityType == "Unit",
            EntityChangeLog.Timestamp > min_snap_date
        )
        .order_by(EntityChangeLog.Timestamp.desc())
    ).all()


def fetch_all_logs_frans(session: Session, min_snap_date: datetime):
    return session.execute(
        select(
            EntityChangeLog.EntityId,
            EntityChangeLog.Action,
            EntityChangeLog.FieldChanges,
            EntityChangeLog.Timestamp
        )
        .where(
            EntityChangeLog.EntityType == "Franchisee",
            EntityChangeLog.Timestamp > min_snap_date
        )
        .order_by(EntityChangeLog.Timestamp.desc())
    ).all()


def fetch_inserted_unit_logs(session: Session, date2: datetime):
    return session.execute(
        select(EntityChangeLog.EntityId, EntityChangeLog.Timestamp)
        .where(
            EntityChangeLog.EntityType == "Unit",
            EntityChangeLog.Action == "INSERT",
            EntityChangeLog.Timestamp <= date2
        )
    ).all()


def fetch_inserted_fran_logs(session: Session, date2: datetime):
    return session.execute(
        select(EntityChangeLog.EntityId, EntityChangeLog.Timestamp)
        .where(
            EntityChangeLog.EntityType == "Franchisee",
            EntityChangeLog.Action == "INSERT",
            EntityChangeLog.Timestamp <= date2
        )
    ).all()


def fetch_deleted_units_logs(session: Session, start_of_period: datetime, date2: datetime):
    return session.execute(
        select(EntityChangeLog.Fruns, EntityChangeLog.Timestamp)
        .where(
            EntityChangeLog.EntityType == "Unit",
            EntityChangeLog.Action == "DELETE",
            EntityChangeLog.Timestamp >= start_of_period,
            EntityChangeLog.Timestamp <= date2
        )
    ).all()


def fetch_deactivated_frans_logs(session: Session, start_of_period: datetime, date2: datetime):
    return session.execute(
        select(FranchiseeBrand.FRUNS, Franchisee.Id, Franchisee.UpdatedAt)
        .join(FranchiseeBrand, FranchiseeBrand.FranchiseeID == Franchisee.Id)
        .where(
            Franchisee.StatusID == 3,
            Franchisee.UpdatedAt >= start_of_period,
            Franchisee.UpdatedAt <= date2
        )
    ).all()


def fetch_brands(session: Session):
    return session.execute(
        select(Brand).order_by(Brand.BrandName)
    ).scalars().all()


def run_in_session(query_fn, *args, **kwargs):
    from app.db.session import SessionLocal
    with SessionLocal() as session:
        return query_fn(session, *args, **kwargs)


def generate_comparison_report(db: Session, date1: datetime, date2: datetime) -> bytes:
    """Generate Excel report comparing historical dates with DB / Logs split."""
    import json
    import time
    from structlog import get_logger

    logger = get_logger(__name__)
    t_start = time.perf_counter()

    # 1. Generate the monthly snapshot dates in range
    months = get_monthly_snapshot_dates(date1, date2)
    if not months:
        # Fallback to single snap at date2
        months = [("Target Month", date2)]

    min_snap_date = min(snap_date for _, snap_date in months)
    start_of_period = min_snap_date.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    # 2. Fetch all data sequentially on the single database session connection
    t_db_start = time.perf_counter()
    curr_units = fetch_curr_units(db)
    curr_active_frans = fetch_curr_active_frans(db)
    all_logs_units = fetch_all_logs_units(db, min_snap_date)
    all_logs_frans = fetch_all_logs_frans(db, min_snap_date)
    inserted_unit_logs = fetch_inserted_unit_logs(db, date2)
    inserted_fran_logs = fetch_inserted_fran_logs(db, date2)
    deleted_units_logs = fetch_deleted_units_logs(db, start_of_period, date2)
    deactivated_frans_logs = fetch_deactivated_frans_logs(db, start_of_period, date2)
    brands = fetch_brands(db)
    t_db_end = time.perf_counter()
    db_time_ms = (t_db_end - t_db_start) * 1000

    # Normalize datetimes to naive to prevent timezone comparison TypeErrors
    class LogUnit:
        def __init__(self, r):
            self.EntityId = r.EntityId
            self.Action = r.Action
            self.Fruns = r.Fruns
            self.FranchiseeId = r.FranchiseeId
            self.FieldChanges = r.FieldChanges
            self.Timestamp = r.Timestamp.replace(tzinfo=None) if r.Timestamp and r.Timestamp.tzinfo else r.Timestamp

    class LogFran:
        def __init__(self, r):
            self.EntityId = r.EntityId
            self.Action = r.Action
            self.FieldChanges = r.FieldChanges
            self.Timestamp = r.Timestamp.replace(tzinfo=None) if r.Timestamp and r.Timestamp.tzinfo else r.Timestamp

    all_logs_units = [LogUnit(r) for r in all_logs_units]
    all_logs_frans = [LogFran(r) for r in all_logs_frans]

    inserted_unit_logs = [
        (r.EntityId, r.Timestamp.replace(tzinfo=None) if r.Timestamp and r.Timestamp.tzinfo else r.Timestamp)
        for r in inserted_unit_logs
    ]
    inserted_fran_logs = [
        (r.EntityId, r.Timestamp.replace(tzinfo=None) if r.Timestamp and r.Timestamp.tzinfo else r.Timestamp)
        for r in inserted_fran_logs
    ]
    deleted_units_logs = [
        (r.Fruns, r.Timestamp.replace(tzinfo=None) if r.Timestamp and r.Timestamp.tzinfo else r.Timestamp)
        for r in deleted_units_logs
    ]
    deactivated_frans_logs = [
        (r.FRUNS, r.Id, r.UpdatedAt.replace(tzinfo=None) if r.UpdatedAt and r.UpdatedAt.tzinfo else r.UpdatedAt)
        for r in deactivated_frans_logs
    ]

    # 3. Process data in memory
    t_process_start = time.perf_counter()

    # Sort months descending to backtrack state sequentially
    sorted_months = sorted(months, key=lambda x: x[1], reverse=True)

    # Initialize backtracking state with the current database state
    units_state = {uid: {"fruns": fruns, "franchisee_id": fid} for uid, fruns, fid in curr_units}
    active_frans = set(curr_active_frans)

    unit_log_idx = 0
    fran_log_idx = 0
    month_stats_dict = {}

    for label, snap_date in sorted_months:
        # Backtrack Unit states to snap_date
        while unit_log_idx < len(all_logs_units) and all_logs_units[unit_log_idx].Timestamp > snap_date:
            log = all_logs_units[unit_log_idx]
            uid = log.EntityId
            action = log.Action.upper()

            if action == "INSERT":
                # Unit didn't exist at snap_date
                units_state.pop(uid, None)
            elif action == "DELETE":
                # Unit still existed at snap_date
                units_state[uid] = {
                    "fruns": log.Fruns,
                    "franchisee_id": log.FranchiseeId
                }
            elif action == "UPDATE":
                # Restore old FranchiseeId / old Fruns
                changes = log.FieldChanges
                if isinstance(changes, str):
                    try:
                        changes = json.loads(changes)
                    except Exception:
                        changes = []
                if not isinstance(changes, list):
                    changes = []

                old_fid = None
                old_fruns = None
                for c in changes:
                    if isinstance(c, dict) and "field" in c:
                        if c["field"] == "FranchiseeId":
                            old_fid = c.get("old_value")
                        elif c["field"] == "Fruns":
                            old_fruns = c.get("old_value")

                if uid in units_state:
                    if old_fid is not None:
                        units_state[uid]["franchisee_id"] = old_fid
                    if old_fruns is not None:
                        units_state[uid]["fruns"] = old_fruns

            unit_log_idx += 1

        # Backtrack Franchisee states to snap_date
        while fran_log_idx < len(all_logs_frans) and all_logs_frans[fran_log_idx].Timestamp > snap_date:
            log = all_logs_frans[fran_log_idx]
            fid = log.EntityId
            action = log.Action.upper()

            if action == "INSERT":
                active_frans.discard(fid)
            elif action == "DELETE":
                active_frans.add(fid)
            elif action == "UPDATE":
                changes = log.FieldChanges
                if isinstance(changes, str):
                    try:
                        changes = json.loads(changes)
                    except Exception:
                        changes = []
                if not isinstance(changes, list):
                    changes = []

                old_status = None
                new_status = None
                for c in changes:
                    if isinstance(c, dict) and "field" in c and c["field"] == "StatusID":
                        old_status = c.get("old_value")
                        new_status = c.get("new_value")

                if old_status == 1 and new_status == 3:
                    active_frans.add(fid)
                elif old_status == 3 and new_status == 1:
                    active_frans.discard(fid)

            fran_log_idx += 1

        # Filter inserts relevant for this snap_date
        inserted_units_at_snap = {uid for uid, ts in inserted_unit_logs if ts <= snap_date}
        inserted_frans_at_snap = {fid for fid, ts in inserted_fran_logs if ts <= snap_date}

        brand_groups = {}
        for uid, info in units_state.items():
            fruns = info["fruns"]
            fid = info["franchisee_id"]
            if fruns is None:
                continue

            if fruns not in brand_groups:
                brand_groups[fruns] = {
                    "db_units": 0, "log_units": 0,
                    "db_franchisees": set(), "log_franchisees": set()
                }

            # Classify Unit source
            if uid in inserted_units_at_snap:
                brand_groups[fruns]["log_units"] += 1
            else:
                brand_groups[fruns]["db_units"] += 1

            # Classify Franchisee source (only if active at target date)
            if fid is not None and fid in active_frans:
                if fid in inserted_frans_at_snap:
                    brand_groups[fruns]["log_franchisees"].add(fid)
                else:
                    brand_groups[fruns]["db_franchisees"].add(fid)

        # Deletions / Deactivations in the month
        start_of_month = snap_date.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

        deleted_units_count = {}
        for fruns, ts in deleted_units_logs:
            if fruns is not None and start_of_month <= ts <= snap_date:
                deleted_units_count[fruns] = deleted_units_count.get(fruns, 0) + 1

        deleted_frans_count = {}
        for fruns, fid, ts in deactivated_frans_logs:
            if fruns is not None and start_of_month <= ts <= snap_date:
                deleted_frans_count[fruns] = deleted_frans_count.get(fruns, 0) + 1

        # Group and compile statistics
        all_fruns = set(brand_groups.keys()) | set(deleted_units_count.keys()) | set(deleted_frans_count.keys())
        stats = {}
        for fruns in all_fruns:
            vals = brand_groups.get(fruns, {
                "db_units": 0, "log_units": 0,
                "db_franchisees": set(), "log_franchisees": set()
            })
            stats[fruns] = {
                "db_units": vals["db_units"],
                "log_units": vals["log_units"],
                "db_franchisees": len(vals["db_franchisees"]),
                "log_franchisees": len(vals["log_franchisees"]),
                "deleted_units": deleted_units_count.get(fruns, 0),
                "deleted_franchisees": deleted_frans_count.get(fruns, 0),
            }
        month_stats_dict[label] = stats

    # Reconstruct month_stats back into chronological order
    month_stats = [(label, month_stats_dict[label]) for label, _ in months]

    t_process_end = time.perf_counter()
    process_time_ms = (t_process_end - t_process_start) * 1000

    # 4. Generate Excel Sheet
    t_file_start = time.perf_counter()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Comparison Summary"

    total_cols = 1 + 6 * len(months)

    # Set column widths
    ws.column_dimensions['A'].width = 25
    for col_idx in range(2, total_cols + 1):
        col_let = get_column_letter(col_idx)
        ws.column_dimensions[col_let].width = 16

    # Row 1: Title
    title_fill = PatternFill("solid", fgColor="E8F0FB")
    for col_idx in range(1, total_cols + 1):
        _cell(ws, 1, col_idx, "", fill=title_fill)
    _cell(ws, 1, 1, "Brand Performance Comparison Report", font=_TITLE_FONT, fill=title_fill)
    ws.cell(row=1, column=1).alignment = Alignment(horizontal="left", vertical="center")
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=total_cols)
    ws.row_dimensions[1].height = 28

    # Row 2: Subtitle / Range Info
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    _cell(ws, 2, 1, f"Generated: {ts}")
    ws.cell(row=2, column=1).font = Font(size=9, italic=True, color="888888")
    ws.cell(row=2, column=1).alignment = _LEFT
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=total_cols)
    ws.row_dimensions[2].height = 18

    # Row 3: Month Headers
    for m_idx, (label, _) in enumerate(months):
        start_col = 2 + 6 * m_idx
        end_col = start_col + 5

        _cell(ws, 3, start_col, label, font=_SUBHDR_FONT, fill=_HEADER_FILL, align=_CENTER)
        for col_idx in range(start_col + 1, end_col + 1):
            _cell(ws, 3, col_idx, "", fill=_HEADER_FILL)

        ws.merge_cells(start_row=3, start_column=start_col, end_row=3, end_column=end_col)
    ws.row_dimensions[3].height = 24

    # Row 4: Column Sub-headers
    _cell(ws, 4, 1, "Brand", font=_SUBHDR_FONT, fill=_SUBHDR_FILL, align=_LEFT)
    for m_idx in range(len(months)):
        start_col = 2 + 6 * m_idx
        _cell(ws, 4, start_col, "Franchisees (DB)", font=_SUBHDR_FONT, fill=_SUBHDR_FILL, align=_CENTER)
        _cell(ws, 4, start_col + 1, "Franchisees (Logs)", font=_SUBHDR_FONT, fill=_SUBHDR_FILL, align=_CENTER)
        _cell(ws, 4, start_col + 2, "Franchisees (Deleted)", font=_SUBHDR_FONT, fill=_SUBHDR_FILL, align=_CENTER)
        _cell(ws, 4, start_col + 3, "Units (DB)", font=_SUBHDR_FONT, fill=_SUBHDR_FILL, align=_CENTER)
        _cell(ws, 4, start_col + 4, "Units (Logs)", font=_SUBHDR_FONT, fill=_SUBHDR_FILL, align=_CENTER)
        _cell(ws, 4, start_col + 5, "Units (Deleted)", font=_SUBHDR_FONT, fill=_SUBHDR_FILL, align=_CENTER)
    ws.row_dimensions[4].height = 28

    # Filter brands to show only those with any activity in at least one month
    active_rows = []
    for brand in brands:
        has_activity = False
        brand_months_stats = []
        for label, stats in month_stats:
            b_stats = stats.get(brand.FRUNS, {
                "db_units": 0, "log_units": 0, "db_franchisees": 0, "log_franchisees": 0,
                "deleted_units": 0, "deleted_franchisees": 0
            })
            brand_months_stats.append(b_stats)
            if (b_stats["db_units"] > 0 or b_stats["log_units"] > 0 or
                b_stats["db_franchisees"] > 0 or b_stats["log_franchisees"] > 0 or
                b_stats["deleted_units"] > 0 or b_stats["deleted_franchisees"] > 0):
                has_activity = True

        if has_activity:
            active_rows.append((brand, brand_months_stats))

    # Row 5+: Data Rows
    hr = 4
    for idx, (brand, brand_months_stats) in enumerate(active_rows):
        fill = _STRIPE_FILL if idx % 2 == 0 else PatternFill("solid", fgColor="FFFFFF")
        row_num = hr + 1 + idx
        _cell(ws, row_num, 1, brand.BrandName, font=_VALUE_FONT, fill=fill, align=_LEFT)

        for m_idx, b_stats in enumerate(brand_months_stats):
            start_col = 2 + 6 * m_idx
            _cell(ws, row_num, start_col, b_stats["db_franchisees"], font=_NUM_FONT, fill=fill, align=_CENTER)
            _cell(ws, row_num, start_col + 1, b_stats["log_franchisees"], font=_NUM_FONT, fill=fill, align=_CENTER)
            _cell(ws, row_num, start_col + 2, b_stats["deleted_franchisees"], font=_NUM_FONT, fill=fill, align=_CENTER)
            _cell(ws, row_num, start_col + 3, b_stats["db_units"], font=_NUM_FONT, fill=fill, align=_CENTER)
            _cell(ws, row_num, start_col + 4, b_stats["log_units"], font=_NUM_FONT, fill=fill, align=_CENTER)
            _cell(ws, row_num, start_col + 5, b_stats["deleted_units"], font=_NUM_FONT, fill=fill, align=_CENTER)

    # Totals Row at the bottom
    trow = hr + 1 + len(active_rows)
    bw = Font(bold=True, size=10, color="1E3A5F")
    _cell(ws, trow, 1, "TOTAL", font=bw, fill=_HEADER_FILL, align=_LEFT)
    for col_idx in range(2, total_cols + 1):
        _cell(ws, trow, col_idx, "", fill=_HEADER_FILL)

    for m_idx in range(len(months)):
        start_col = 2 + 6 * m_idx
        tot_df = sum(r[1][m_idx]["db_franchisees"] for r in active_rows)
        tot_lf = sum(r[1][m_idx]["log_franchisees"] for r in active_rows)
        tot_de_f = sum(r[1][m_idx]["deleted_franchisees"] for r in active_rows)
        tot_du = sum(r[1][m_idx]["db_units"] for r in active_rows)
        tot_lu = sum(r[1][m_idx]["log_units"] for r in active_rows)
        tot_de_u = sum(r[1][m_idx]["deleted_units"] for r in active_rows)

        _cell(ws, trow, start_col, tot_df, font=bw, fill=_HEADER_FILL, align=_CENTER)
        _cell(ws, trow, start_col + 1, tot_lf, font=bw, fill=_HEADER_FILL, align=_CENTER)
        _cell(ws, trow, start_col + 2, tot_de_f, font=bw, fill=_HEADER_FILL, align=_CENTER)
        _cell(ws, trow, start_col + 3, tot_du, font=bw, fill=_HEADER_FILL, align=_CENTER)
        _cell(ws, trow, start_col + 4, tot_lu, font=bw, fill=_HEADER_FILL, align=_CENTER)
        _cell(ws, trow, start_col + 5, tot_de_u, font=bw, fill=_HEADER_FILL, align=_CENTER)

    ws.row_dimensions[trow].height = 24

    buf = io.BytesIO()
    wb.save(buf)

    t_file_end = time.perf_counter()
    file_gen_time_ms = (t_file_end - t_file_start) * 1000
    total_time_ms = (t_file_end - t_start) * 1000

    logger.info(
        "comparison_report.performance",
        db_time_ms=db_time_ms,
        process_time_ms=process_time_ms,
        file_gen_time_ms=file_gen_time_ms,
        total_time_ms=total_time_ms
    )

    return buf.getvalue()
