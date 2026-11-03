"""app/db/crud_applied_report.py - Applied records summary report logic."""
from __future__ import annotations
import io
from datetime import date, datetime, timezone
from typing import Optional

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import select, func, and_
from sqlalchemy.orm import Session

from app.models.project import Project, Record
from app.enums import ReviewStatus
from app.models.existing_data import Franchisee, FranchiseeUnit
from app.db.id_maps import REVIEW_STATUS_IDS, OUTCOME_LABELS, _val

# -- Styles matching main crud_report.py ---------------------------------------
_HEADER_FILL = PatternFill("solid", fgColor="E8F0FB")  # Soft blue for Title & Totals
_SUBHDR_FILL = PatternFill("solid", fgColor="F2F6FC")  # Lighter blue for Table Headers
_STRIPE_FILL = PatternFill("solid", fgColor="FAFCFF")  # Softest blue for zebra rows
_TITLE_FONT  = Font(bold=True, size=16, color="1E3A5F")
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

def _fmt_date(dt) -> str:
    if isinstance(dt, datetime): return dt.strftime("%Y-%m-%d")
    return str(dt)[:10] if dt else ""

def generate_applied_summary_report(db: Session, date_from: date, date_to: date) -> bytes:
    import time
    from structlog import get_logger
    from sqlalchemy.orm import selectinload, load_only
    from app.models.record_types import UnitRecord, PartialRecord, UnitCandidateRecord, PartialCandidateRecord

    logger = get_logger(__name__)
    t_start = time.perf_counter()
    db_time_ms = 0.0

    _load_opts = [
        selectinload(Record.unit_record).load_only(UnitRecord.FranchiseeId),
        selectinload(Record.partial_record).load_only(PartialRecord.FranchiseeId),
        selectinload(Record.unit_candidates).load_only(UnitCandidateRecord.FranchiseeId),
        selectinload(Record.partial_candidates).load_only(PartialCandidateRecord.FranchiseeId),
        selectinload(Record.project).load_only(Project.FileName),
    ]

    # 1. Query all records that were successfully applied within the date range
    t_db1_start = time.perf_counter()
    stmt = (
        select(Record)
        .options(*_load_opts)
        .join(Project, Record.ProjectId == Project.Id)
        .where(
            Record.ReviewStatusId.in_([
                REVIEW_STATUS_IDS[_val(ReviewStatus.applied)],
                REVIEW_STATUS_IDS[_val(ReviewStatus.archived)]]
            ),
            Project.CreatedAt >= datetime.combine(date_from, datetime.min.time()),
            Project.CreatedAt <= datetime.combine(date_to,   datetime.max.time()),
        )
        .order_by(Record.BrandName.asc())
    )
    records = list(db.execute(stmt).scalars().all())
    t_db1_end = time.perf_counter()
    db_time_ms += (t_db1_end - t_db1_start) * 1000

    t_process1_start = time.perf_counter()

    # First pass to collect all unique Franchisee IDs that lost units across all records
    all_lost_unit_fids = set()
    for r in records:
        outcome = OUTCOME_LABELS.get(r.OutcomeId, "").lower()
        applied_fid = None
        applied_fid_raw = None
        if r.FileTypeId in (1, 2) and r.unit_record:
            applied_fid_raw = r.unit_record.FranchiseeId
        elif r.FileTypeId == 3 and r.partial_record:
            applied_fid_raw = r.partial_record.FranchiseeId

        if applied_fid_raw is not None:
            try:
                applied_fid = int(applied_fid_raw)
            except (ValueError, TypeError):
                pass

        if outcome == "db_only":
            if applied_fid is not None:
                all_lost_unit_fids.add(applied_fid)
        elif outcome == "existing_unit_new_franchisee":
            old_fid_raw = None
            if r.FileTypeId in (1, 2) and r.unit_candidates:
                old_fid_raw = r.unit_candidates[0].FranchiseeId
            elif r.FileTypeId == 3 and r.partial_candidates:
                old_fid_raw = r.partial_candidates[0].FranchiseeId

            if old_fid_raw is not None:
                try:
                    all_lost_unit_fids.add(int(old_fid_raw))
                except (ValueError, TypeError):
                    pass

    t_process1_end = time.perf_counter()
    process_time_ms = (t_process1_end - t_process1_start) * 1000

    # Batch query counts and active status for all lost unit Franchisee IDs
    t_db2_start = time.perf_counter()
    unit_counts = {}
    franchisee_status = {}
    if all_lost_unit_fids:
        unit_counts_rows = db.execute(
            select(FranchiseeUnit.FranchiseeID, func.count(FranchiseeUnit.UnitID))
            .where(FranchiseeUnit.FranchiseeID.in_(all_lost_unit_fids))
            .group_by(FranchiseeUnit.FranchiseeID)
        ).all()
        unit_counts = {fid: count for fid, count in unit_counts_rows}

        fr_rows = db.execute(
            select(Franchisee.Id, Franchisee.StatusID)
            .where(Franchisee.Id.in_(all_lost_unit_fids))
        ).all()
        franchisee_status = {fid: status_id for fid, status_id in fr_rows}
    t_db2_end = time.perf_counter()
    db_time_ms += (t_db2_end - t_db2_start) * 1000

    t_process2_start = time.perf_counter()

    # Group records by brand
    brands_data: dict[str, list[Record]] = {}
    for r in records:
        brand = r.BrandName or "Unknown Brand"
        brands_data.setdefault(brand, []).append(r)

    rows = []
    for brand, recs in brands_data.items():
        brand_row = {
            "brand_name": brand,
            "source_files": "",
            "new_units": 0,
            "closed_units": 0,
            "transferred_internal": 0,
            "transferred_external": 0,
            "new_franchisees": 0,
            "existing_fr_transferred": 0,
            "existing_fr_new_units": 0,
            "exited_franchisees": 0,
            "remaining_franchisees": 0
        }

        new_franchisee_ids = set()
        existing_fr_transferred_ids = set()
        existing_fr_new_units_ids = set()
        lost_unit_fids = set()

        for r in recs:
            outcome = OUTCOME_LABELS.get(r.OutcomeId, "").lower()
            matched_fid = r.MatchedFranchiseeId
            
            applied_fid_raw = None
            if r.FileTypeId in (1, 2) and r.unit_record:
                applied_fid_raw = r.unit_record.FranchiseeId
            elif r.FileTypeId == 3 and r.partial_record:
                applied_fid_raw = r.partial_record.FranchiseeId

            applied_fid = None
            if applied_fid_raw is not None:
                try:
                    applied_fid = int(applied_fid_raw)
                except (ValueError, TypeError):
                    pass

            # 1. New unit addresses added
            if outcome in ("new_unit_new_franchisee", "new_unit_existing_franchisee"):
                brand_row["new_units"] += 1

            # 2. Units closed (archived/deleted)
            elif outcome == "db_only":
                brand_row["closed_units"] += 1
                if applied_fid is not None:
                    lost_unit_fids.add(applied_fid)

            # 3 & 4. Transfers (internal / external)
            elif outcome == "existing_unit_new_franchisee":
                if matched_fid is not None:
                    brand_row["transferred_internal"] += 1
                    existing_fr_transferred_ids.add(int(matched_fid))
                else:
                    brand_row["transferred_external"] += 1
                
                old_fid_raw = None
                if r.FileTypeId in (1, 2) and r.unit_candidates:
                    old_fid_raw = r.unit_candidates[0].FranchiseeId
                elif r.FileTypeId == 3 and r.partial_candidates:
                    old_fid_raw = r.partial_candidates[0].FranchiseeId

                if old_fid_raw is not None:
                    try:
                        lost_unit_fids.add(int(old_fid_raw))
                    except (ValueError, TypeError):
                        pass

            # 5. New Franchisees Added
            if matched_fid is None and applied_fid is not None:
                new_franchisee_ids.add(applied_fid)

            # 7. Existing Franchisees adding NEW units
            if outcome == "new_unit_existing_franchisee" and matched_fid is not None:
                existing_fr_new_units_ids.add(int(matched_fid))

        # Save counts of distinct franchisees
        brand_row["new_franchisees"] = len(new_franchisee_ids)
        brand_row["existing_fr_transferred"] = len(existing_fr_transferred_ids)
        brand_row["existing_fr_new_units"] = len(existing_fr_new_units_ids)

        # Collect unique file names
        file_names = sorted(list({r.project.FileName for r in recs if r.project and r.project.FileName}))
        brand_row["source_files"] = ", ".join(file_names)

        # 8 & 9. Exited vs Remaining Franchisees (among those that lost/closed units)
        for fid in lost_unit_fids:
            has_units = unit_counts.get(fid, 0)
            status_id = franchisee_status.get(fid, 3)
            is_deleted = (status_id == 3)

            if has_units == 0 or is_deleted:
                brand_row["exited_franchisees"] += 1
            else:
                brand_row["remaining_franchisees"] += 1

        rows.append(brand_row)

    t_process2_end = time.perf_counter()
    process_time_ms += (t_process2_end - t_process2_start) * 1000

    # 2. Render styled Excel spreadsheet
    t_file_start = time.perf_counter()
    spec = [
        ("brand_name",           "Brand Name",                                               26, False, _LEFT),
        ("source_files",         "Source File(s)",                                           30, False, _LEFT),
        ("new_units",            "New Units\nAdded",                                         13, True,  _CENTER),
        ("closed_units",         "Units\nClosed",                                            13, True,  _CENTER),
        ("transferred_internal", "Transferred\nWithin Brand",                                15, True,  _CENTER),
        ("transferred_external", "Transferred to\nNew Franchisee",                           15, True,  _CENTER),
        ("new_franchisees",      "New Franchisees\nAdded",                                   15, True,  _CENTER),
        ("existing_fr_transferred", "Existing Franchisees\n- Transferred Units",             18, True,  _CENTER),
        ("existing_fr_new_units", "Existing Franchisees\n- New Units",                       18, True,  _CENTER),
        ("exited_franchisees",   "Franchisees\nExited",                                      14, True,  _CENTER),
        ("remaining_franchisees","Franchisees with\nClosed/Transferred Units",               18, True,  _CENTER),
    ]

    n = len(spec)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Applied Summary"

    # Set column widths
    for i, s in enumerate(spec, 1):
        ws.column_dimensions[get_column_letter(i)].width = s[2]

    # Row 1: Title
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=n)
    c = ws.cell(row=1, column=1, value="Applied Records Summary Report")
    c.font = _TITLE_FONT
    c.fill = PatternFill("solid", fgColor="E8F0FB")
    c.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 28

    # Row 2: Subtitle / Range
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=n)
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    rng = f"{date_from.isoformat()} -> {date_to.isoformat()}"
    c = ws.cell(row=2, column=1, value=f"Period: {rng}    |    Generated: {ts}")
    c.font = Font(size=9, italic=True, color="888888")
    c.alignment = _LEFT

    # Row 4: Column Headers
    hr = 4
    ws.row_dimensions[hr].height = 44
    for ci, (_, hdr, *_rest) in enumerate(spec, 1):
        _cell(ws, hr, ci, hdr, font=_SUBHDR_FONT, fill=_SUBHDR_FILL, align=_CENTER)

    # Data Rows
    tots = {s[0]: 0 for s in spec if s[3]}
    for i, p in enumerate(rows):
        fill = _STRIPE_FILL if i % 2 == 0 else PatternFill("solid", fgColor="FFFFFF")
        for ci, (key, _, _, is_num, align) in enumerate(spec, 1):
            val = p.get(key, "")
            if is_num:
                _cell(ws, hr+1+i, ci, val or "", font=_NUM_FONT, fill=fill, align=_CENTER)
                tots[key] += val or 0
            else:
                _cell(ws, hr+1+i, ci, val, font=_VALUE_FONT, fill=fill, align=align)

    # Totals Row
    bw = Font(bold=True, size=10, color="1E3A5F")
    trow = hr + 1 + len(rows)
    for ci, (key, _, _, is_num, _) in enumerate(spec, 1):
        val = (tots.get(key) or "") if is_num else ("TOTAL" if ci == 1 else "")
        _cell(ws, trow, ci, val, font=bw, fill=_HEADER_FILL, align=_CENTER)

    buf = io.BytesIO()
    wb.save(buf)

    t_file_end = time.perf_counter()
    file_gen_time_ms = (t_file_end - t_file_start) * 1000
    total_time_ms = (t_file_end - t_start) * 1000

    logger.info(
        "applied_summary_report.performance",
        db_time_ms=db_time_ms,
        process_time_ms=process_time_ms,
        file_gen_time_ms=file_gen_time_ms,
        total_time_ms=total_time_ms
    )

    return buf.getvalue()
