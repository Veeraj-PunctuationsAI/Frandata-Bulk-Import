"""
app/tasks/_task_helpers.py
──────────────────────────
Pure utility functions shared across import task modules.
No Celery, no DB — safe to import anywhere.
"""
from __future__ import annotations

import io
import re

from app.enums import FileType, MatchPass, MatchType
from app.matching.models import Outcome, RuleResult
import structlog

logger = structlog.get_logger(__name__)

# ── Human-readable error messages ────────────────────────────────────────────

def _humanize_error(exc: Exception) -> str:
    """
    Convert any exception into a short, user-readable sentence suitable for
    storing in the project's ErrorMessage column and displaying in the UI.

    Rules:
    • Never expose raw SQL, table names, column names, or stack traces.
    • Classify by exception type / SQLSTATE first, fall back to a generic message.
    • Always return a non-empty string.
    """
    import celery.exceptions as _celery_exc

    exc_type = type(exc).__name__
    msg = str(exc)
    msg_lower = msg.lower()

    # ── User stops / cancellations ────────────────────────────────────────────
    if "stopped by user" in msg_lower or "aborted by user" in msg_lower:
        return "Task stopped by user."

    # ── Celery time limits ────────────────────────────────────────────────────
    if isinstance(exc, _celery_exc.SoftTimeLimitExceeded):
        return "The processing job took too long and was stopped. Please try with a smaller file or contact support."
    if isinstance(exc, _celery_exc.TimeLimitExceeded):
        return "The processing job exceeded the maximum allowed time and was force-stopped. Please contact support."

    # ── Database / connectivity errors ───────────────────────────────────────
    # Check SQLSTATE on the original pyodbc exception if present.
    orig = getattr(exc, "orig", exc)
    orig_args = getattr(orig, "args", ())
    sqlstate = str(orig_args[0]).strip() if orig_args else ""

    _CONNECTIVITY_STATES = {"08S01", "08001", "08003", "08006"}
    if sqlstate in _CONNECTIVITY_STATES or any(
        f in msg_lower for f in ("tcp provider", "error code 0x68", "communication link failure", "connection was reset")
    ):
        return "A temporary database connection error occurred. The system will retry automatically. If this keeps happening, please contact support."

    if sqlstate == "HYT00" or "query timeout" in msg_lower or "login timeout" in msg_lower:
        return "The database query timed out. The server may be under load — please try again in a few minutes."

    if sqlstate in ("23000",) and ("515" in msg or ("not allow nulls" in msg_lower and "column" in msg_lower)):
        return "An internal error occurred: a required field had no value. Please contact support."

    if sqlstate in ("23000", "2601", "2627") or any(
        f in msg_lower for f in ("duplicate key", "unique constraint", "violation of unique")
    ):
        return "A duplicate record was detected and could not be saved. Please check the file for duplicate entries."

    if sqlstate in ("22001", "22003") or "string or binary data would be truncated" in msg_lower:
        return "A value in the file is too long for its field. Please check for unusually long names, addresses, or other text."

    if sqlstate == "22018" or "conversion failed" in msg_lower or "invalid character value" in msg_lower:
        return "A value in the file could not be converted to the expected type (e.g. a non-numeric value in a numeric field)."

    if "foreign key" in msg_lower or sqlstate == "23503":
        return "A referenced record (such as a brand or project) was not found in the database."

    if exc_type in ("OperationalError", "DBAPIError", "DatabaseError") or sqlstate.startswith("08"):
        return "A database error occurred while processing your file. Please try again or contact support if the issue persists."

    if exc_type in ("DataError",):
        return "One or more values in the file are invalid or out of range for their column."

    if exc_type in ("IntegrityError",):
        return "The file contains data that conflicts with existing records (e.g. duplicate entries). Please review and re-upload."

    if exc_type in ("PendingRollbackError", "InvalidRequestError"):
        return "An internal database session error occurred. Please try again."

    # ── File / parsing errors ─────────────────────────────────────────────────
    if "no sheet named" in msg_lower or "worksheet" in msg_lower:
        return f"The expected worksheet was not found in the uploaded file. Please verify the sheet name and re-upload."

    if "xlrd" in msg_lower or "openpyxl" in msg_lower or "zipfile" in msg_lower or "excel" in msg_lower:
        return "The uploaded file could not be read as an Excel file. Please ensure it is a valid .xlsx or .xls file."

    if "codec" in msg_lower or "decode" in msg_lower or "encoding" in msg_lower:
        return "The file contains characters that could not be decoded. Please save it as UTF-8 and re-upload."

    if exc_type == "ParserError" or "tokenizing" in msg_lower:
        return "The CSV file could not be parsed. Please check the file for formatting errors and re-upload."

    if exc_type in ("EmptyDataError",) or "no columns to parse" in msg_lower:
        return "The uploaded file appears to be empty or has no recognisable columns."

    if exc_type == "UnicodeDecodeError":
        return "The file contains unsupported characters. Please save it as UTF-8 and re-upload."

    # ── Storage / blob errors ─────────────────────────────────────────────────
    if "blobnotfound" in msg_lower or "resourcenotfound" in msg_lower or "does not exist" in msg_lower:
        return "The uploaded file could not be found in storage. It may have been deleted. Please re-upload and try again."

    if "storageserviceerror" in msg_lower or "azure" in msg_lower and "storage" in msg_lower:
        return "There was a problem accessing the file storage service. Please try again or contact support."

    # ── Logic / validation errors ─────────────────────────────────────────────
    if exc_type == "ValueError":
        # Try to pass through short, clean ValueError messages (no SQL, no paths).
        clean = msg.split("\n")[0].strip()
        if len(clean) <= 200 and "select" not in clean.lower() and "update" not in clean.lower():
            return clean or "An invalid value was encountered while processing the file."
        return "An invalid value was encountered while processing the file."

    if exc_type == "KeyError":
        key = msg.strip("'\"")
        if key:
            return f"Expected column \"{key}\" was not found in the file. Please check the file format."
        return "A required column was missing from the file."

    if exc_type == "AttributeError":
        return "An unexpected data format was encountered in the file."

    if exc_type in ("MemoryError", "OSError") or "out of memory" in msg_lower:
        return "The file is too large to process. Please split it into smaller files and re-upload."

    from app.services.duckdb_resources import humanize_duckdb_error
    duckdb_msg = humanize_duckdb_error(exc)
    if duckdb_msg:
        return duckdb_msg

    # ── Fallback ──────────────────────────────────────────────────────────────
    return "An unexpected error occurred while processing the file. Please try again or contact support."




def _split_contacts(contact_str: str | None) -> list[str]:
    """Split a raw contact string into a list of individual contact names."""
    if not contact_str:
        return []
    return [c.strip() for c in str(contact_str).split("/") if c.strip()]


def _result_to_match_type(result: RuleResult) -> str:
    """
    Determine MatchType string from a RuleResult.

    Priority:
      1. AI resolved                 → ai_resolved
      2. Review / no-match outcomes  → need_review
      3. New unit outcomes           → new_record
      4. All scores == 100
           RAW_EXACT                 → exact_match
           NORM_EXACT                → normalized_match
      5. Any score 95 < 100 (fuzzy)     → fuzzy_match and outcomes will be auto-approved else need_review
      6. Fallback                    → need_review
    """
    if result.outcome == Outcome.REVIEW:
        return MatchType.need_review.value

    if result.outcome in (Outcome.HQ_EXISTING_ADDRESS,):
        return MatchType.normalized_match.value

    if result.outcome in (Outcome.HQ_NEW_ADDRESS,):
        return MatchType.new_record.value

    if result.match_pass == MatchPass.AI_MATCH:
        # outcome=REVIEW was already caught above; reaching here means AI
        # successfully resolved the record — store as ai_resolved.
        return MatchType.ai_resolved.value

    if result.outcome in (Outcome.NEW_UNIT_EXISTING_FRANCHISEE, Outcome.NEW_UNIT_NEW_FRANCHISEE):
        return MatchType.new_record.value

    scores = result.scores or {}
    field_scores = [
        v for k, v in scores.items()
        if k in ("addr", "address", "company", "contact", "hq_addr", "unit_geo") and v and v > 0
    ]

    if not field_scores:
        return {
            MatchPass.RAW_EXACT:  MatchType.exact_match.value,
            MatchPass.NORM_EXACT: MatchType.normalized_match.value,
            MatchPass.FUZZY_NORM: MatchType.fuzzy_match.value,
        }.get(result.match_pass, MatchType.need_review.value)

    if all(s == 100 for s in field_scores):
        if result.match_pass == MatchPass.RAW_EXACT:
            return MatchType.exact_match.value
        if result.match_pass == MatchPass.NORM_EXACT:
            return MatchType.normalized_match.value
        if result.match_pass == MatchPass.FUZZY_NORM:
            return MatchType.fuzzy_match.value
        return MatchType.exact_match.value

    return MatchType.fuzzy_match.value


def _combined_confidence(result: RuleResult) -> float:
    """Return average confidence score (0–100) across all available field scores."""
    scores = result.scores or {}
    field_scores = [
        v for k, v in scores.items()
        if k in ("addr", "address", "company", "contact", "hq_addr", "unit_geo") and v is not None
    ]
    if not field_scores:
        return 0.0
    return round(sum(field_scores) / len(field_scores), 2)


# ── DuckDB-backed file loading (Stages 1–3, unit_address only) ───────────────


def _q(name: str) -> str:
    """Double-quote a DuckDB column identifier."""
    return '"' + name.replace('"', '""') + '"'


def _duckdb_get_columns(con, table: str) -> list:
    """Return ordered list of column names for a DuckDB table."""
    return [
        row[0] for row in con.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = ? ORDER BY ordinal_position",
            [table],
        ).fetchall()
    ]


def _duckdb_read_csv_sql(csv_path: str, *, header: bool = False, encoding: str | None = None) -> str:
    """
    Build a read_csv() table-function call for DuckDB.

    parallel=false is required when null_padding=true and any field contains
    quoted newlines (common in Excel exports with multi-line addresses/notes).
    """
    safe_path = csv_path.replace("\\", "/")
    opts = [
        f"'{safe_path}'",
        "all_varchar=true",
        f"header={'true' if header else 'false'}",
        "null_padding=true",
        "parallel=false",
    ]
    if encoding:
        opts.append(f"encoding='{encoding}'")
    return f"read_csv({', '.join(opts)})"


def _parse_file_duckdb(
    file_bytes: bytes,
    file_path: str,
    file_type=None,
    sheet_name: str | None = None,
    *,
    project_id: str | None = None,
    task_id: str | None = None,
):
    """
    Write the uploaded file to disk and load it into a file-backed DuckDB database.
    Returns (con, tmp_dir, profile).  Caller must con.close() + shutil.rmtree(tmp_dir).
    """
    import os
    import shutil
    import tempfile
    import duckdb
    from app.services.duckdb_resources import (
        configure_duckdb_connection,
        import_stage,
        wrap_duckdb_error,
    )

    ext = file_path.rsplit(".", 1)[-1].lower()
    file_size_mb = round(len(file_bytes) / (1024 * 1024), 2)
    log_ctx = {
        "project_id": project_id,
        "task_id": task_id,
        "file_path": file_path,
        "file_type": str(file_type) if file_type is not None else None,
        "file_size_mb": file_size_mb,
        "file_ext": ext,
    }

    tmp_dir = tempfile.mkdtemp(prefix="import_")
    db_path = os.path.join(tmp_dir, "staging.duckdb")
    profile = None
    con = None
    try:
        with import_stage("duckdb.connect", temp_dir=tmp_dir, **log_ctx):
            con = duckdb.connect(db_path)
            profile = configure_duckdb_connection(
                con, tmp_dir, file_size_bytes=len(file_bytes),
            )

        with import_stage("duckdb.load_raw", temp_dir=tmp_dir, **log_ctx) as metrics:
            from app.services.excel_loader import excel_bytes_to_staging_csv

            csv_path = os.path.join(tmp_dir, "excel_staged.csv").replace("\\", "/")
            engine = excel_bytes_to_staging_csv(
                file_bytes,
                csv_path,
                sheet_name=sheet_name,
                file_ext=ext,
            )
            metrics["excel_engine"] = engine
            metrics["avoided_pyarrow"] = True

            con.execute(
                f"CREATE TABLE raw AS SELECT * FROM {_duckdb_read_csv_sql(csv_path, header=True)}"
            )

            metrics["raw_row_count"] = con.execute("SELECT COUNT(*) FROM raw").fetchone()[0]

        with import_stage("duckdb.normalize", temp_dir=tmp_dir, **log_ctx) as metrics:
            cols = _duckdb_get_columns(con, "raw")
            cast_sql = ", ".join(f"CAST({_q(c)} AS VARCHAR) AS {_q(c)}" for c in cols)
            con.execute(f"CREATE TABLE raw2 AS SELECT {cast_sql} FROM raw")
            con.execute("DROP TABLE raw")
            con.execute("ALTER TABLE raw2 RENAME TO raw")

            # Rename columns to PascalCase in one atomic pass using SELECT ... AS
            cols = _duckdb_get_columns(con, "raw")
            from app.models.project import FileType
            from app.services.file_validator import normalize_column_name
            ft = FileType(file_type) if isinstance(file_type, str) else file_type

            renamed: dict[str, str] = {}  # old -> new, deduplicated
            for old in cols:
                new = normalize_column_name(old, ft)
                # Skip if nothing changes or if target name already claimed by another column
                if new not in renamed.values():
                    renamed[old] = new
                else:
                    renamed[old] = old  # keep original to avoid collision

            select_parts = ", ".join(
                f"{_q(old)} AS {_q(new)}" for old, new in renamed.items()
            )
            con.execute(f"CREATE TABLE raw2 AS SELECT {select_parts} FROM raw")
            con.execute("DROP TABLE raw")
            con.execute("ALTER TABLE raw2 RENAME TO raw")

            # Drop embedded header rows: compare lowercased cell vs lowercased column name
            cols = _duckdb_get_columns(con, "raw")
            if cols:
                match_cases = " + ".join(
                    f"CASE WHEN LOWER(TRIM(COALESCE({_q(c)}, ''))) = '{c.lower()}' THEN 1 ELSE 0 END"
                    for c in cols
                )
                con.execute(f"CREATE TABLE raw2 AS SELECT * FROM raw WHERE ({match_cases}) < 3")
                con.execute("DROP TABLE raw")
                con.execute("ALTER TABLE raw2 RENAME TO raw")

            # Add row index
            cols = _duckdb_get_columns(con, "raw")
            clean_sql = ", ".join(
                f"CASE WHEN LOWER(TRIM(COALESCE({_q(c)}, ''))) IN ('', 'nan', 'null', 'none') "
                f"THEN NULL ELSE TRIM({_q(c)}) END AS {_q(c)}"
                for c in cols
            )
            con.execute(f"CREATE TABLE raw2 AS SELECT {clean_sql} FROM raw")
            con.execute("DROP TABLE raw")
            con.execute("ALTER TABLE raw2 RENAME TO raw")
            metrics["column_count"] = len(cols)
            metrics["row_count"] = con.execute("SELECT COUNT(*) FROM raw").fetchone()[0]

    except Exception as exc:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
        shutil.rmtree(tmp_dir, ignore_errors=True)
        wrapped = wrap_duckdb_error(
            exc, profile, stage="duckdb.parse_file",
            temp_dir=tmp_dir, project_id=project_id, task_id=task_id,
            file_path=file_path, file_type=log_ctx["file_type"],
        )
        raise wrapped from exc

    return con, tmp_dir, profile


def _duckdb_dedup(con, file_type) -> None:
    """
    Remove duplicate rows in the 'raw' DuckDB table in-place.
    Also adds '_orig_idx' BIGINT column for stable ordering in later steps.
    Exempt rows (has address1 value, or all key cols blank) are always kept.
    """
    import structlog
    _log = structlog.get_logger(__name__)

    if file_type == FileType.hq_address:
        key_cols = [
            "brandname", "hq_address1", "hq_address2", "hqcity", "hqstate", "hqzip",
            "unit_company_name", "contact_name",
        ]
    else:
        key_cols = [
            "brandname", "address1", "address2", "city", "state", "zip",
            "unit_company_name", "contact_name",
        ]

    existing = _duckdb_get_columns(con, "raw")
    present = [c for c in key_cols if c in existing]

    # Add stable insertion-order index (used for ordering throughout pipeline)
    con.execute("CREATE TABLE raw2 AS SELECT *, ROW_NUMBER() OVER () AS _orig_idx FROM raw")
    con.execute("DROP TABLE raw")
    con.execute("ALTER TABLE raw2 RENAME TO raw")

    if not present:
        return

    def _blank(c):
        return f"LOWER(TRIM(COALESCE({_q(c)}, ''))) IN ('', 'nan', 'none')"

    has_addr = (
        f"NOT ({_blank('address1')})"
        if file_type != FileType.hq_address and "address1" in present
        else "false"
    )
    all_blank = " AND ".join(_blank(c) for c in present)
    is_exempt = f"(({has_addr}) OR ({all_blank}))"

    # Partition key: exempt rows get their own unique partition (_orig_idx) so ROW_NUMBER=1 always.
    # Non-exempt rows partition by normalized key cols; only first occurrence (rn=1) is kept.
    partition_key = (
        f"CASE WHEN {is_exempt} THEN CAST(_orig_idx AS VARCHAR) "
        f"ELSE {' || chr(1) || '.join(f'LOWER(TRIM(COALESCE({_q(c)}, ' + chr(39) + chr(39) + ')))' for c in present)} END"
    )
    # Rebuild the concat cleanly
    concat_parts = " || chr(1) || ".join(
        f"LOWER(TRIM(COALESCE({_q(c)}, '')))" for c in present
    )
    partition_key = (
        f"CASE WHEN {is_exempt} THEN CAST(_orig_idx AS VARCHAR) ELSE {concat_parts} END"
    )

    before = con.execute("SELECT COUNT(*) FROM raw").fetchone()[0]
    con.execute(f"""
        CREATE TABLE raw2 AS
        SELECT * EXCLUDE (_rn)
        FROM (
            SELECT *,
                ROW_NUMBER() OVER (
                    PARTITION BY ({partition_key})
                    ORDER BY _orig_idx
                ) AS _rn
            FROM raw
        ) t
        WHERE _rn = 1
        ORDER BY _orig_idx
    """)
    con.execute("DROP TABLE raw")
    con.execute("ALTER TABLE raw2 RENAME TO raw")

    after = con.execute("SELECT COUNT(*) FROM raw").fetchone()[0]
    dropped = before - after
    if dropped > 0:
        _log.info("import.duplicate_rows_dropped", file_type=file_type, count=dropped)


def _mk_contact(name: str, row: dict, blank: set) -> dict:
    """Build a single contact dict from a row, for the Contacts JSON list."""
    def _v(*keys):
        for k in keys:
            v = row.get(k)
            if v and str(v).strip().lower() not in blank:
                return v
        return None

    return {
        "ContactName":      name,
        "ContactPhone1":    _v("ContactPhone1"),
        "ContactPhone2":    _v("ContactPhone2"),
        "ContactPhoneExt": _v("ContactPhoneExt"),
        "ContactEmail1":    _v("ContactEmail1"),
        "ContactEmail2":    _v("ContactEmail2"),
        "ContactTitle":     _v("ContactTitle"),
        "ContactLinkedIn":  _v("ContactLinkedIn"),
        "ContactFacebook":  _v("ContactFacebook"),
    }


def _duckdb_group_by_address(con, file_type) -> None:
    """
    Collapse rows sharing the same brand + company + address into one row.
    contact_name → 'A / B / C'; adds 'contacts' column as JSON string.
    All other columns: first non-null value in the group.
    Rows without a primary address are never grouped.
    Modifies 'raw' in-place.
    """
    import json
    import re as _re
    import structlog as _sl
    _log = _sl.get_logger(__name__)

    _BLANK_SET = {"", "nan", "none"}

    def _is_blank(v):
        return v is None or str(v).strip().lower() in _BLANK_SET

    if file_type == FileType.hq_address:
        primary_addr_col = "HQAddress1"
        group_addr_cols = ["HQAddress1", "HQAddress2", "HQCity", "HQState", "HQZip"]
    else:
        primary_addr_col = "Address1"
        group_addr_cols = ["Address1", "Address2", "City", "State", "Zip"]

    all_cols = _duckdb_get_columns(con, "raw")
    group_identity_cols = ["BrandName", "Fruns", "UnitCompanyName"]
    group_key_cols = [c for c in group_identity_cols + group_addr_cols if c in all_cols]

    if primary_addr_col not in all_cols or not group_key_cols:
        # No grouping possible — fetch rows and add empty Contacts
        cur = con.execute("SELECT * FROM raw ORDER BY _orig_idx")
        col_names = [d[0] for d in cur.description]
        rows = [dict(zip(col_names, r)) for r in cur.fetchall()]
        out_cols = [c for c in col_names if c != "_orig_idx"]
        if "Contacts" not in out_cols:
            out_cols.append("Contacts")
        out_cols.append("_row_number")
        for i, row in enumerate(rows, 1):
            row.setdefault("Contacts", "[]")
            row["_row_number"] = i
        return out_cols, rows

    # Fetch all rows into Python for contact-aware grouping
    cur = con.execute("SELECT * FROM raw ORDER BY _orig_idx")
    col_names = [d[0] for d in cur.description]
    all_rows = [dict(zip(col_names, row)) for row in cur.fetchall()]

    addr_rows    = [r for r in all_rows if not _is_blank(r.get(primary_addr_col))]
    no_addr_rows = [r for r in all_rows if     _is_blank(r.get(primary_addr_col))]
    del all_rows

    # Group address rows by normalized composite key
    from collections import defaultdict as _dd
    groups = _dd(list)
    for row in addr_rows:
        gkey = "|".join(str(row.get(c) or "").strip().lower() for c in group_key_cols)
        groups[gkey].append(row)
    del addr_rows

    output_rows = []
    for rows_in_group in groups.values():
        merged = {}
        for col in col_names:
            if col == "_orig_idx":
                merged[col] = rows_in_group[0][col]
                continue
            val = None
            for r in rows_in_group:
                v = r.get(col)
                if not _is_blank(v):
                    val = v
                    break
            merged[col] = val

        # Build merged ContactName and per-contact dicts from all rows in the group
        names, seen_n = [], set()
        contacts_list, seen_names = [], set()
        for row in rows_in_group:
            raw_name = str(row.get("ContactName") or "").strip()
            if not raw_name or raw_name.lower() in _BLANK_SET:
                continue
            for part in _re.split(r"[/&|;]+|\band\b", raw_name):
                part = part.strip()
                if part and part.lower() not in _BLANK_SET:
                    pl_lower = part.lower()
                    if pl_lower not in seen_n:
                        seen_n.add(pl_lower)
                        names.append(part)
                    if pl_lower not in seen_names:
                        seen_names.add(pl_lower)
                        contacts_list.append(_mk_contact(part, row, _BLANK_SET))

        merged["ContactName"] = " / ".join(names) if names else None
        merged["Contacts"] = json.dumps(contacts_list)
        output_rows.append(merged)

    # Build no-addr rows with Contacts JSON
    # For unit_address, rows missing both Address1 and Address2 have no usable
    # location — skip them entirely.
    if file_type == FileType.unit_address:
        no_addr_rows = [r for r in no_addr_rows if not _is_blank(r.get("Address2"))]
    for row in no_addr_rows:
        raw_name = str(row.get("ContactName") or "").strip()
        contacts_list, seen = [], set()
        if raw_name and raw_name.lower() not in _BLANK_SET:
            for part in _re.split(r"[/&|;]+|\band\b", raw_name):
                part = part.strip()
                if part and part.lower() not in _BLANK_SET and part.lower() not in seen:
                    seen.add(part.lower())
                    contacts_list.append(_mk_contact(part, row, _BLANK_SET))
        row["Contacts"] = json.dumps(contacts_list)
        output_rows.append(row)
    del no_addr_rows

    merged_count = sum(len(g) - 1 for g in groups.values() if len(g) > 1)
    if merged_count > 0:
        _log.info("import.rows_grouped_by_address", file_type=file_type, merged=merged_count)

    # Sort by original file order, assign sequential row numbers, return directly
    output_rows.sort(key=lambda r: r.get("_orig_idx") or 0)
    for i, row in enumerate(output_rows, 1):
        row["_row_number"] = i

    out_cols = [c for c in col_names if c != "_orig_idx"]
    if "Contacts" not in out_cols:
        out_cols.append("Contacts")
    out_cols.append("_row_number")

    return out_cols, output_rows


def _duckdb_fetch_rows(con) -> tuple[list[str], list[dict]]:
    """Read deduped 'raw' table into row dicts with sequential _row_number."""
    cur = con.execute("SELECT * FROM raw ORDER BY _orig_idx")
    col_names = [d[0] for d in cur.description]
    rows = [dict(zip(col_names, r)) for r in cur.fetchall()]
    out_cols = [c for c in col_names if c != "_orig_idx"]
    out_cols.append("_row_number")
    for i, row in enumerate(rows, 1):
        row["_row_number"] = i
    return out_cols, rows


def _parse_file_to_rows(
    file_bytes: bytes,
    file_path: str,
    file_type: FileType,
    sheet_name: str | None = None,
    *,
    group_by_address: bool = False,
    project_id: str | None = None,
    task_id: str | None = None,
) -> tuple[int, list[str], list[dict]]:
    """Parse + dedup a file via DuckDB. Returns (raw_row_count, columns, rows)."""
    import gc
    import shutil
    from app.services.duckdb_resources import get_host_snapshot, import_stage, wrap_duckdb_error

    log_ctx = {
        "project_id": project_id,
        "task_id": task_id,
        "file_path": file_path,
        "file_type": str(file_type),
        "group_by_address": group_by_address,
        "file_size_mb": round(len(file_bytes) / (1024 * 1024), 2),
    }
    logger.info("import.parse.started", host=get_host_snapshot(), **log_ctx)

    profile = None
    con = None
    tmp_dir = None
    try:
        con, tmp_dir, profile = _parse_file_duckdb(
            file_bytes, file_path, file_type, sheet_name=sheet_name,
            project_id=project_id, task_id=task_id,
        )
        del file_bytes
        gc.collect()

        with import_stage("duckdb.dedup", temp_dir=tmp_dir, **log_ctx) as metrics:
            raw_total = con.execute("SELECT COUNT(*) FROM raw").fetchone()[0]
            metrics["raw_row_count"] = raw_total
            _duckdb_dedup(con, file_type)
            metrics["deduped_row_count"] = con.execute("SELECT COUNT(*) FROM raw").fetchone()[0]

        stage_name = "duckdb.group_by_address" if group_by_address else "duckdb.fetch_rows"
        with import_stage(stage_name, temp_dir=tmp_dir, **log_ctx) as metrics:
            if group_by_address:
                cols, rows = _duckdb_group_by_address(con, file_type)
            else:
                cols, rows = _duckdb_fetch_rows(con)
            metrics["output_row_count"] = len(rows)
            metrics["column_count"] = len(cols)

        logger.info(
            "import.parse.completed",
            raw_row_count=raw_total,
            output_row_count=len(rows),
            host=get_host_snapshot(tmp_dir),
            **log_ctx,
        )
        return raw_total, cols, rows
    except Exception as exc:
        wrapped = wrap_duckdb_error(
            exc, profile, stage="duckdb.parse_pipeline",
            temp_dir=tmp_dir, project_id=project_id, task_id=task_id,
            file_path=file_path, file_type=str(file_type),
        )
        raise wrapped from exc
    finally:
        if con is not None:
            con.close()
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)


def _collect_fruns_set(rows: list[dict], col: str = "Fruns") -> set[int] | None:
    fruns_set: set[int] = set()
    for row in rows:
        v = row.get(col)
        if v is None:
            continue
        s = str(v).strip()
        if not s or s.lower() in ("nan", "none", ""):
            continue
        try:
            fruns_set.add(int(float(s)))
        except (ValueError, TypeError):
            pass
    return fruns_set or None


def _group_rows_by_col(rows: list[dict], col: str) -> list[tuple[str, list[dict]]]:
    from collections import defaultdict

    groups: dict[str, list] = defaultdict(list)
    for row in rows:
        v = row.get(col)
        if v is None or str(v).strip().lower() in ("nan", "none", ""):
            key = "__unknown__"
        else:
            key = str(v).strip()
        groups[key].append(row)
    return list(groups.items())


def _first_non_blank(rows: list[dict], col: str) -> str | None:
    for row in rows:
        v = row.get(col)
        if v is not None and str(v).strip().lower() not in ("nan", "none", ""):
            return str(v).strip()
    return None


def _unique_col_values(rows: list[dict], col: str) -> list:
    seen: set = set()
    out: list = []
    for row in rows:
        v = row.get(col)
        if v is None:
            continue
        s = str(v).strip()
        if not s or s.lower() in ("nan", "none"):
            continue
        key = (type(v), s)
        if key not in seen:
            seen.add(key)
            out.append(v)
    return out


def _rows_have_col(rows: list[dict], col: str) -> bool:
    return bool(rows) and col in rows[0]


# Re-export staging API for streaming imports (see _import_staging.py).
from app.tasks._import_staging import (  # noqa: E402
    BoundedLRUCache,
    ImportStaging,
    InMemoryImport,
    cleanup_staging,
    cleanup_import_source,
    get_import_chunk_size,
    get_raw_window_size,
    import_progress_meta,
    log_import_runtime_profile,
    release_brand_memory,
    _duckdb_brand_keys,
    _duckdb_connect_staging,
    _duckdb_count_brand_rows,
    _duckdb_drop_grouped,
    _duckdb_first_brandname,
    _duckdb_iter_grouped_batches,
    _duckdb_materialize_brand_rows,
    _group_address_rows_incremental as _group_address_rows,
    _inmemory_brand_keys,
    _inmemory_first_brandname,
    _normalize_fruns_key,
    _parse_file_for_import,
    _parse_file_to_staging,
    iter_chunks,
)


def _apply_column_aliases(rows: list[dict], aliases: dict[str, str]) -> dict[str, str]:
    if not rows or not aliases:
        return {}
    cols = set(rows[0].keys())
    rename = {src: tgt for src, tgt in aliases.items() if src in cols and tgt not in cols}
    for row in rows:
        for src, tgt in rename.items():
            if src in row:
                row[tgt] = row.pop(src)
    return rename


def resolve_brand_name(group_brand: str | None, incoming: dict) -> str | None:
    """
    Resolve the brand name from the group brand name or falls back to
    row-level fields in incoming (BrandName, brandname, brand_name, brand).
    """
    brand = group_brand or incoming.get("BrandName") or incoming.get("brandname") or incoming.get("brand_name") or incoming.get("brand")
    brand_str = str(brand).strip() if brand else None
    return brand_str or None





def normalize_contact_dict(c: dict) -> dict:
    """Standardize contact dictionary keys to match ContactField enum keys directly."""
    from app.enums import ContactField
    normalized_c = {
        ContactField.ID:        c.get(ContactField.ID.value),
        ContactField.NAME:      c.get(ContactField.NAME.value),
        ContactField.PHONE1:    c.get(ContactField.PHONE1.value) or c.get(ContactField.PHONE.value),
        ContactField.PHONE2:    c.get(ContactField.PHONE2.value),
        ContactField.PHONE_EXT: c.get(ContactField.PHONE_EXT.value),
        ContactField.EMAIL1:    c.get(ContactField.EMAIL1.value),
        ContactField.EMAIL2:    c.get(ContactField.EMAIL2.value),
        ContactField.TITLE:     c.get(ContactField.TITLE.value),
        ContactField.LINKEDIN:  c.get(ContactField.LINKEDIN.value),
        ContactField.FACEBOOK:  c.get(ContactField.FACEBOOK.value),
    }
    if normalized_c[ContactField.ID] is not None:
        try:
            normalized_c[ContactField.ID] = int(float(normalized_c[ContactField.ID]))
        except (ValueError, TypeError):
            normalized_c[ContactField.ID] = None
    for k in normalized_c:
        if k != ContactField.ID and normalized_c[k] is not None:
            normalized_c[k] = str(normalized_c[k]).strip()
    return normalized_c