"""app/db/crud_report.py - Brand-level and overall Excel summary reports."""
from __future__ import annotations
import io, re
from datetime import date, datetime, timezone
from typing import Optional

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.brand import LocalBrand
from app.models.project import Project, Record
from app.enums import ReviewStatus
from app.db.id_maps import OUTCOME_IDS, FILE_TYPE_IDS, REVIEW_STATUS_IDS, OUTCOME_LABELS, _val, file_type_id

# -- Styles -------------------------------------------------------------------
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

# -- Low-level helpers --------------------------------------------------------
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

def _year_from(val) -> Optional[int]:
    """Extract 4-digit year from a source-date string in any common format."""
    if not val: return None
    s = str(val).strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%d/%m/%Y", "%m-%d-%Y"):
        try: return datetime.strptime(s, fmt).year
        except ValueError: pass
    m = re.search(r"\b(20\d{2}|19\d{2})\b", s)
    return int(m.group(1)) if m else None

# -- Generic sheet renderer ---------------------------------------------------
# spec item: (key, header_text, col_width, is_numeric, alignment)
# is_numeric=True  => _NUM_FONT, centered, accumulated in totals row
# is_numeric=False => _VALUE_FONT, given alignment; "TOTAL" label in col 1

def _render_sheet(ws, title: str, subtitle: str, spec: list, rows: list[dict]) -> None:
    n = len(spec)
    for i, s in enumerate(spec, 1):
        ws.column_dimensions[get_column_letter(i)].width = s[2]

    # Row 1: title
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=n)
    c = ws.cell(row=1, column=1, value=title)
    c.font, c.fill, c.alignment = (
        _TITLE_FONT,
        PatternFill("solid", fgColor="E8F0FB"),
        Alignment(horizontal="left", vertical="center"),
    )
    ws.row_dimensions[1].height = 28

    # Row 2: subtitle (row 3 intentionally blank)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=n)
    c = ws.cell(row=2, column=1, value=subtitle)
    c.font, c.alignment = Font(size=9, italic=True, color="888888"), _LEFT

    # Row 4: column headers
    hr = 4
    ws.row_dimensions[hr].height = 44
    for ci, (_, hdr, *_rest) in enumerate(spec, 1):
        _cell(ws, hr, ci, hdr, font=_SUBHDR_FONT, fill=_SUBHDR_FILL, align=_CENTER)

    # Data rows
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

    # Totals row
    bw   = Font(bold=True, size=10, color="1E3A5F")
    trow = hr + 1 + len(rows)
    for ci, (key, _, _, is_num, _) in enumerate(spec, 1):
        val = (tots.get(key) or "") if is_num else ("TOTAL" if ci == 1 else "")
        _cell(ws, trow, ci, val, font=bw, fill=_HEADER_FILL, align=_CENTER)


# -- Brand report -------------------------------------------------------------
_BRAND_OUTCOME_COLS = [
    ("existing_unit_existing_franchisee", "Existing Unit\nExisting Fr.", 13),
    ("existing_unit_new_franchisee",       "Existing Unit\nNew Fr.",     13),
    ("new_unit_existing_franchisee",       "New Unit\nExisting Fr.",     13),
    ("new_unit_new_franchisee",            "New Unit\nNew Fr.",          13),
    ("review",                             "Review",                     12),
]
_BRAND_SPEC = [
    ("date_str",  "Date Uploaded", 14, False, _CENTER),
    ("source",    "Source File",   36, False, _LEFT),
    ("total",     "Total Rows",     8, True,  _CENTER),
    *[(ok, lbl, w, True, _CENTER) for ok, lbl, w in _BRAND_OUTCOME_COLS],
    ("applied",   "Applied",       10, True,  _CENTER),
    ("archived",  "Archived",      10, True,  _CENTER),
]

def generate_brand_report(db: Session, brand_name: str, file_type: str) -> bytes:
    brand = db.execute(
        select(LocalBrand).where(
            LocalBrand.BrandName == brand_name,
            LocalBrand.FileTypeId == file_type_id(file_type)
        )
    ).scalars().first()

    stmt = (
        select(Project.ProjectId, Project.FileName, Project.CreatedAt, Record.OutcomeId, Record.ReviewStatusId)
        .join(Record, Record.ProjectId == Project.Id)
        .where(
            Record.BrandName == brand_name,
            Record.FileTypeId == file_type_id(file_type),
            Record.OutcomeId != OUTCOME_IDS["db_only"],
        )
        .order_by(Project.CreatedAt.asc())
    )
    _applied_id  = REVIEW_STATUS_IDS[_val(ReviewStatus.applied)]
    _archived_id = REVIEW_STATUS_IDS[_val(ReviewStatus.archived)]

    groups: dict[str, dict] = {}
    for r in db.execute(stmt):
        g = groups.setdefault(r.ProjectId, {
            "date_str": _fmt_date(r.CreatedAt), "source": r.FileName or "",
            "total": 0, "applied": 0, "archived": 0, **{ok: 0 for ok, *_ in _BRAND_OUTCOME_COLS},
        })
        g["total"] += 1
        if (oc := OUTCOME_LABELS.get(r.OutcomeId, "").lower()) in g: g[oc] += 1
        if r.ReviewStatusId == _applied_id: g["applied"] += 1
        elif r.ReviewStatusId == _archived_id: g["archived"] += 1

    fruns = str(brand.Fruns) if brand and brand.Fruns else ""
    title = brand_name + (f"  (FRUNS: {fruns})" if fruns else "")
    ts    = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Brand Report"
    _render_sheet(ws, title, f"Generated: {ts}", _BRAND_SPEC, list(groups.values()))
    buf = io.BytesIO(); wb.save(buf); return buf.getvalue()


_OV_OUTCOME_COLS = [
    ("existing_unit_existing_franchisee", "Existing Unit\nExisting Fr.", 13),
    ("existing_unit_new_franchisee",       "Existing Unit\nNew Fr.",     13),
    ("new_unit_existing_franchisee",       "New Unit\nExisting Fr.",     13),
    ("new_unit_new_franchisee",            "New Unit\nNew Fr.",          13),
]
_OVERALL_SPEC = [
    ("fruns",       "FRUNS",              9, False, _CENTER),
    ("brand_name",  "BRAND",             26, False, _LEFT),
    ("date_str",    "Date\nUploaded",    14, False, _CENTER),
    ("filename",    "Source File",       28, False, _LEFT),
    ("source_id",   "Filename/SourceID", 22, False, _LEFT),
    ("source_year", "Year",              10, False, _CENTER),
    ("total",       "Total\nRows",        9, True,  _CENTER),
    *[(ok, lbl, w, True, _CENTER) for ok, lbl, w in _OV_OUTCOME_COLS],
    ("review",      "Review",            13, True,  _CENTER),
    ("applied",     "Applied",           10, True,  _CENTER),
    ("archived",    "Archived",          10, True,  _CENTER),
]

def generate_overall_report(db: Session, date_from: date, date_to: date) -> bytes:
    from sqlalchemy.orm import selectinload
    stmt = (
        select(Record)
        .options(
            selectinload(Record.unit_record),
            selectinload(Record.partial_record),
            selectinload(Record.project),
        )
        .join(Project, Record.ProjectId == Project.Id)
        .where(
            Project.CreatedAt >= datetime.combine(date_from, datetime.min.time()),
            Project.CreatedAt <= datetime.combine(date_to,   datetime.max.time()),
        )
        .order_by(Project.CreatedAt.asc(), Record.BrandName.asc())
    )
    groups: dict[tuple, dict] = {}
    _applied_id  = REVIEW_STATUS_IDS[_val(ReviewStatus.applied)]
    _archived_id = REVIEW_STATUS_IDS[_val(ReviewStatus.archived)]
    _applied_ids = (_applied_id, _archived_id)
    _db_only_id  = OUTCOME_IDS["db_only"]
    for r in db.execute(stmt).scalars():
        key = (r.ProjectId, r.BrandName or "")
        g   = groups.setdefault(key, {
            "filename": r.project.FileName or "", "date_str": _fmt_date(r.project.CreatedAt),
            "brand_name": r.BrandName or "", "fruns": "",
            "_sids": set(), "_syrs": set(), "_nfr": set(), "_exnu": set(),
            "total": 0, "applied": 0, "archived": 0, "archived_deleted": 0, "review": 0,
            **{ok: 0 for ok, *_ in _OV_OUTCOME_COLS},
        })
        outcome  = OUTCOME_LABELS.get(r.OutcomeId, "").lower()
        incoming = r.IncomingData or {}

        sid = None
        sdate = None
        if r.FileTypeId in (1, 2) and r.unit_record:
            sid = r.unit_record.SourceId
            sdate = r.unit_record.SourceDate
        elif r.FileTypeId == 3 and r.partial_record:
            sid = r.partial_record.SourceId
            sdate = r.partial_record.SourceDate

        if sid:
            g["_sids"].add(str(sid).strip())
        if sdate:
            if yr := _year_from(sdate):
                g["_syrs"].add(yr)

        if r.OutcomeId == _db_only_id:
            g["archived_deleted"] += 1
        else:
            g["total"] += 1
            if outcome == "review" and r.ReviewStatusId not in _applied_ids:
                g["review"] += 1   # Remaining = not yet applied or archived
            elif outcome in g:
                g[outcome] += 1
            if r.ReviewStatusId == _applied_id:
                g["applied"] += 1
            elif r.ReviewStatusId == _archived_id:
                g["archived"] += 1

        if fid := r.MatchedFranchiseeId:
            if outcome in ("existing_unit_new_franchisee", "new_unit_new_franchisee"):
                g["_nfr"].add(fid)   # distinct franchisees new to this brand
            if outcome == "new_unit_existing_franchisee":
                g["_exnu"].add(fid)  # existing franchisees that gained new units


    if groups:
        bnames    = list({v["brand_name"] for v in groups.values() if v["brand_name"]})
        fruns_map = {r.BrandName: r.Fruns for r in db.execute(
            select(LocalBrand.BrandName, LocalBrand.Fruns).where(LocalBrand.BrandName.in_(bnames))
        )}
        for g in groups.values():
            g["fruns"] = fruns_map.get(g["brand_name"]) or ""

    rows = []
    for g in groups.values():
        sids = sorted(g.pop("_sids"))
        g["source_id"]       = ", ".join(sids) if sids else g["filename"]
        g["source_year"]     = ", ".join(str(y) for y in sorted(g.pop("_syrs")))
        g["new_franchisees"] = len(g.pop("_nfr"))
        g["ex_fr_new_units"] = len(g.pop("_exnu"))
        rows.append(g)

    ts  = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    rng = f"{date_from.isoformat()} -> {date_to.isoformat()}"
    wb  = openpyxl.Workbook(); ws = wb.active; ws.title = "Overall Report"
    _render_sheet(ws, "Overall Import Report", f"Period: {rng}    |    Generated: {ts}", _OVERALL_SPEC, rows)
    buf = io.BytesIO(); wb.save(buf); return buf.getvalue()
