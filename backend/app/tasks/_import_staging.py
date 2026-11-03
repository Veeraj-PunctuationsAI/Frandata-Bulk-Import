"""
Disk-backed import staging: per-brand / windowed processing for low-memory workers.
"""
from __future__ import annotations

import gc
import json
import os
import re
import shutil
import structlog
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Iterator

from app.enums import FileType

logger = structlog.get_logger(__name__)

_MB = 1024 * 1024


@dataclass(frozen=True)
class ImportRuntimeProfile:
    low_memory: bool
    chunk_size: int
    window_size: int
    available_memory_mb: int | None
    cpu_count: int


def get_import_runtime_profile() -> ImportRuntimeProfile:
    """
    Scale import batch/window sizes from host resources.
    When IMPORT_AUTO_SCALE=true, workers with enough RAM use larger chunks/windows
    even if LOW_MEMORY_MODE is set in .env.
    """
    from app.core.config import settings
    from app.services.duckdb_resources import get_available_memory_bytes

    avail_bytes = get_available_memory_bytes()
    avail_mb = int(avail_bytes / _MB) if avail_bytes is not None else None
    cpu = os.cpu_count() or 1

    if settings.IMPORT_AUTO_SCALE:
        low_memory = (
            avail_mb is not None
            and avail_mb < settings.IMPORT_LOW_MEMORY_RAM_MB
        ) if avail_mb is not None else settings.LOW_MEMORY_MODE
    else:
        low_memory = settings.LOW_MEMORY_MODE

    base_chunk = min(settings.BATCH_CHUNK_SIZE, 2000)
    if low_memory:
        chunk_size = min(base_chunk, 250)
        window_size = min(settings.IMPORT_RAW_WINDOW_SIZE, 15000)
    else:
        chunk_size = base_chunk
        if avail_mb is not None:
            # More RAM → larger match/insert batches (fewer DB round-trips)
            chunk_size = min(2000, max(chunk_size, min(avail_mb // 8, 1500)))
        window_size = settings.IMPORT_RAW_WINDOW_SIZE
        if avail_mb is not None and avail_mb >= 12288:
            window_size = max(window_size, 50000)

    return ImportRuntimeProfile(
        low_memory=low_memory,
        chunk_size=chunk_size,
        window_size=window_size,
        available_memory_mb=avail_mb,
        cpu_count=cpu,
    )


def effective_low_memory_mode() -> bool:
    return get_import_runtime_profile().low_memory


def get_import_chunk_size() -> int:
    return get_import_runtime_profile().chunk_size


def get_raw_window_size() -> int:
    return get_import_runtime_profile().window_size


def log_import_runtime_profile(**ctx: Any) -> ImportRuntimeProfile:
    profile = get_import_runtime_profile()
    logger.debug(
        "import.runtime_profile",
        low_memory=profile.low_memory,
        chunk_size=profile.chunk_size,
        window_size=profile.window_size,
        available_memory_mb=profile.available_memory_mb,
        cpu_count=profile.cpu_count,
        **ctx,
    )
    return profile

_BLANK_SET = {"", "nan", "none"}


class BoundedLRUCache:
    """Dict-like LRU cache with max size (for xbrand lookups)."""

    def __init__(self, maxsize: int = 2000):
        import threading
        self._lock = threading.Lock()
        self.maxsize = max(1, maxsize)
        self._data: OrderedDict = OrderedDict()

    def __contains__(self, key) -> bool:
        with self._lock:
            return key in self._data

    def __getitem__(self, key):
        with self._lock:
            self._data.move_to_end(key)
            return self._data[key]

    def __setitem__(self, key, value) -> None:
        with self._lock:
            if key in self._data:
                self._data.move_to_end(key)
            self._data[key] = value
            while len(self._data) > self.maxsize:
                self._data.popitem(last=False)

    def get(self, key, default=None):
        with self._lock:
            if key not in self._data:
                return default
            self._data.move_to_end(key)
            return self._data[key]

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)


@dataclass
class ImportStaging:
    tmp_dir: str
    db_path: str
    raw_total: int
    deduped_total: int
    columns: list[str]
    fruns_col: str | None
    brand_col: str | None


@dataclass
class InMemoryImport:
    """Small-file fast path — grouped rows kept in RAM (no disk staging loop)."""
    raw_total: int
    deduped_total: int
    grouped_total: int
    columns: list[str]
    fruns_col: str | None
    brand_col: str | None
    rows: list[dict]
    brand_groups: dict[str, list[dict]]


ImportSource = ImportStaging | InMemoryImport


def _normalize_fruns_key(val) -> str:
    if val is None:
        return "__unknown__"
    s = str(val).strip().lower()
    if s in _BLANK_SET:
        return "__unknown__"
    try:
        return str(int(float(str(val).strip())))
    except (TypeError, ValueError):
        return str(val).strip()


def _group_inmemory_by_fruns(
    rows: list[dict],
    fruns_col: str | None,
) -> dict[str, list[dict]]:
    if not fruns_col:
        return {"__all__": rows}
    from collections import defaultdict

    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        groups[_normalize_fruns_key(row.get(fruns_col))].append(row)
    return dict(groups)


def _inmemory_brand_keys(brand_groups: dict[str, list[dict]]) -> list[str]:
    return sorted(brand_groups.keys())


def _inmemory_first_brandname(rows: list[dict], brand_col: str | None) -> str | None:
    if not brand_col:
        return None
    for row in rows:
        v = row.get(brand_col)
        if v is not None and str(v).strip().lower() not in _BLANK_SET:
            return str(v).strip()
    return None


def cleanup_staging(staging: ImportStaging | None) -> None:
    if staging and staging.tmp_dir:
        shutil.rmtree(staging.tmp_dir, ignore_errors=True)


def cleanup_import_source(source: ImportSource | None) -> None:
    if source is None:
        return
    if isinstance(source, ImportStaging):
        cleanup_staging(source)
    elif isinstance(source, InMemoryImport):
        source.rows.clear()
        source.brand_groups.clear()


def _duckdb_fruns_key_sql(fruns_col: str) -> str:
    """Normalize fruns to a stable brand key (123.0 and 123 → same key)."""
    c = _q(fruns_col)
    return f"""
        CASE
            WHEN {c} IS NULL
              OR LOWER(TRIM(COALESCE(CAST({c} AS VARCHAR), '')))
                 IN ('', 'nan', 'none')
            THEN '__unknown__'
            WHEN TRY_CAST(TRIM(CAST({c} AS VARCHAR)) AS DOUBLE) IS NOT NULL
            THEN CAST(CAST(TRY_CAST(TRIM(CAST({c} AS VARCHAR)) AS DOUBLE) AS BIGINT) AS VARCHAR)
            ELSE TRIM(CAST({c} AS VARCHAR))
        END
    """


def _duckdb_fruns_where(fruns_col: str | None, fruns_val: str) -> tuple[str, list]:
    """SQL fragment + params to filter raw rows for one brand key."""
    if fruns_val == "__all__":
        return "TRUE", []
    if not fruns_col:
        return "TRUE", []
    key_sql = _duckdb_fruns_key_sql(fruns_col)
    if fruns_val == "__unknown__":
        return f"({key_sql}) = '__unknown__'", []
    return f"({key_sql}) = ?", [str(fruns_val)]


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _is_blank(v) -> bool:
    return v is None or str(v).strip().lower() in _BLANK_SET


def _mk_contact(name: str, row: dict, blank: set) -> dict:
    def _v(*keys):
        for k in keys:
            val = row.get(k)
            if val and str(val).strip().lower() not in blank:
                return val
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


def _grouping_config(file_type: FileType, col_names: list[str]):
    if file_type == FileType.hq_address:
        primary = "HQAddress1"
        addr_cols = ["HQAddress1", "HQAddress2", "HQCity", "HQState", "HQZip"]
    else:
        primary = "Address1"
        addr_cols = ["Address1", "Address2", "City", "State", "Zip"]
    identity = ["BrandName", "Fruns", "UnitCompanyName"]
    key_cols = [c for c in identity + addr_cols if c in col_names]
    return primary, key_cols


def _row_gkey(row: dict, key_cols: list[str]) -> str:
    return "|".join(str(row.get(c) or "").strip().lower() for c in key_cols)


def _merge_group_rows(rows_in_group: list[dict], col_names: list[str]) -> dict:
    merged: dict = {}
    for col in col_names:
        if col == "_orig_idx":
            merged[col] = min((r.get(col) or 0) for r in rows_in_group)
            continue
        val = None
        for r in rows_in_group:
            v = r.get(col)
            if not _is_blank(v):
                val = v
                break
        merged[col] = val

    names, seen_n = [], set()
    contacts_list, seen_names = [], set()
    for row in rows_in_group:
        raw_name = str(row.get("ContactName") or "").strip()
        if not raw_name or raw_name.lower() in _BLANK_SET:
            continue
        for part in re.split(r"[/&|;]+|\band\b", raw_name):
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
    return merged


def _group_address_rows_incremental(
    rows: list[dict],
    file_type: FileType,
    col_names: list[str],
    carry_groups: dict[str, list[dict]],
    *,
    window_end: int,
    is_last_window: bool = False,
) -> tuple[list[dict], dict[str, list[dict]]]:
    """
    Incrementally group rows by address. Emits completed groups; carries open groups
  at the window boundary (max _orig_idx == window_end) into the next window.
    """
    primary, key_cols = _grouping_config(file_type, col_names)
    if primary not in col_names or not key_cols:
        emitted = []
        for row in rows:
            r = dict(row)
            r.setdefault("Contacts", "[]")
            emitted.append(r)
        return emitted, carry_groups

    emitted: list[dict] = []
    no_addr: list[dict] = []

    for row in rows:
        if _is_blank(row.get(primary)):
            no_addr.append(row)
            continue
        gkey = _row_gkey(row, key_cols)
        carry_groups.setdefault(gkey, []).append(row)

    for row in no_addr:
        # For unit_address, rows with neither Address1 nor Address2 carry no
        # usable location data — skip them entirely.
        if file_type == FileType.unit_address and _is_blank(row.get("Address2")):
            continue
        raw_name = str(row.get("ContactName") or "").strip()
        contacts_list, seen = [], set()
        if raw_name and raw_name.lower() not in _BLANK_SET:
            for part in re.split(r"[/&|;]+|\band\b", raw_name):
                part = part.strip()
                if part and part.lower() not in _BLANK_SET and part.lower() not in seen:
                    seen.add(part.lower())
                    contacts_list.append(_mk_contact(part, row, _BLANK_SET))
        r = dict(row)
        r["Contacts"] = json.dumps(contacts_list)
        emitted.append(r)

    to_remove: list[str] = []
    for gkey, grp in carry_groups.items():
        max_idx = max((r.get("_orig_idx") or 0) for r in grp)
        if is_last_window or max_idx < window_end:
            emitted.append(_merge_group_rows(grp, col_names))
            to_remove.append(gkey)
    for gkey in to_remove:
        del carry_groups[gkey]

    emitted.sort(key=lambda r: r.get("_orig_idx") or 0)
    return emitted, carry_groups


def _duckdb_connect_staging(staging: ImportStaging):
    import duckdb
    from app.services.duckdb_resources import configure_duckdb_connection

    con = duckdb.connect(staging.db_path)
    configure_duckdb_connection(con, staging.tmp_dir, file_size_bytes=0)
    return con


def _duckdb_brand_keys(con, fruns_col: str | None) -> list[str]:
    if not fruns_col:
        return ["__all__"]
    key_sql = _duckdb_fruns_key_sql(fruns_col)
    rows = con.execute(
        f"SELECT DISTINCT ({key_sql}) AS k FROM raw ORDER BY k"
    ).fetchall()
    return [r[0] for r in rows]


def _duckdb_count_brand_rows(con, fruns_col: str | None, fruns_val: str) -> int:
    where_sql, params = _duckdb_fruns_where(fruns_col, fruns_val)
    return con.execute(f"SELECT COUNT(*) FROM raw WHERE {where_sql}", params).fetchone()[0]


def _duckdb_orig_idx_bounds(con, fruns_col: str | None, fruns_val: str) -> tuple[int, int]:
    where_sql, params = _duckdb_fruns_where(fruns_col, fruns_val)
    row = con.execute(
        f"SELECT MIN(_orig_idx), MAX(_orig_idx) FROM raw WHERE {where_sql}",
        params,
    ).fetchone()
    if row[0] is None or row[1] is None:
        return 0, -1
    return int(row[0]), int(row[1])


def _duckdb_fetch_raw_window(
    con,
    fruns_col: str | None,
    fruns_val: str,
    idx_start: int,
    idx_end: int,
) -> list[dict]:
    brand_where, brand_params = _duckdb_fruns_where(fruns_col, fruns_val)
    sql = f"""
        SELECT * FROM raw
        WHERE _orig_idx BETWEEN ? AND ?
          AND ({brand_where})
        ORDER BY _orig_idx
    """
    params = [idx_start, idx_end, *brand_params]
    cur = con.execute(sql, params)
    col_names = [d[0] for d in cur.description]
    return [dict(zip(col_names, r)) for r in cur.fetchall()]


def _duckdb_drop_grouped(con) -> None:
    con.execute("DROP TABLE IF EXISTS grouped")


def _duckdb_append_grouped(con, rows: list[dict], row_number_start: int) -> int:
    """Append grouped rows; assign _row_number. Returns next row number."""
    if not rows:
        return row_number_start

    out_cols = [c for c in rows[0].keys() if c != "_orig_idx"]
    if "Contacts" not in out_cols:
        out_cols.append("Contacts")
    if "_row_number" not in out_cols:
        out_cols.append("_row_number")

    exists = con.execute(
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = 'grouped'"
    ).fetchone()[0]
    if not exists:
        col_defs = ", ".join(f"{_q(c)} VARCHAR" for c in out_cols)
        con.execute(f"CREATE TABLE grouped ({col_defs})")

    rn = row_number_start
    for row in rows:
        row = dict(row)
        row.pop("_orig_idx", None)
        row["_row_number"] = str(rn)
        vals = [None if row.get(c) is None else str(row.get(c)) for c in out_cols]
        placeholders = ", ".join(["?"] * len(out_cols))
        cols_sql = ", ".join(_q(c) for c in out_cols)
        con.execute(f"INSERT INTO grouped ({cols_sql}) VALUES ({placeholders})", vals)
        rn += 1
    return rn


def _duckdb_count_grouped(con) -> int:
    try:
        return con.execute("SELECT COUNT(*) FROM grouped").fetchone()[0]
    except Exception:
        return 0


def _duckdb_iter_grouped_batches(con, chunk_size: int) -> Iterator[list[dict]]:
    exists = con.execute(
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = 'grouped'"
    ).fetchone()[0]
    if not exists:
        return
    offset = 0
    while True:
        cur = con.execute(
            f"SELECT * FROM grouped ORDER BY CAST(_row_number AS INTEGER) "
            f"LIMIT {int(chunk_size)} OFFSET {int(offset)}"
        )
        col_names = [d[0] for d in cur.description]
        batch = [dict(zip(col_names, r)) for r in cur.fetchall()]
        if not batch:
            break
        offset += len(batch)
        yield batch


def _duckdb_assign_row_numbers_simple(rows: list[dict], start: int) -> list[dict]:
    out = []
    rn = start
    for row in rows:
        r = dict(row)
        r.pop("_orig_idx", None)
        r["_row_number"] = rn
        rn += 1
        out.append(r)
    return out


def _duckdb_first_brandname(
    con,
    fruns_col: str | None,
    fruns_val: str,
    brand_col: str | None,
) -> str | None:
    if not brand_col:
        return None
    if fruns_val == "__all__":
        row = con.execute(
            f"""
            SELECT {_q(brand_col)} FROM raw
            WHERE {_q(brand_col)} IS NOT NULL
              AND LOWER(TRIM(CAST({_q(brand_col)} AS VARCHAR))) NOT IN ('', 'nan', 'none')
            LIMIT 1
            """
        ).fetchone()
    else:
        brand_where, brand_params = _duckdb_fruns_where(fruns_col, fruns_val)
        row = con.execute(
            f"""
            SELECT {_q(brand_col)} FROM raw
            WHERE ({brand_where})
              AND {_q(brand_col)} IS NOT NULL
              AND LOWER(TRIM(CAST({_q(brand_col)} AS VARCHAR))) NOT IN ('', 'nan', 'none')
            LIMIT 1
            """,
            brand_params,
        ).fetchone()
    if row and row[0] is not None:
        return str(row[0]).strip()
    return None


def _duckdb_materialize_brand_rows(
    con,
    staging: ImportStaging,
    fruns_val: str,
    file_type: FileType,
    *,
    group_by_address: bool,
    project_id: str | None = None,
    row_number_start: int = 1,
) -> int:
    """
    Window-fetch raw rows for one brand, optionally group, append to grouped table.
    Returns grouped row count for this brand.
    """
    from app.services.duckdb_resources import get_host_snapshot

    _duckdb_drop_grouped(con)
    window = get_raw_window_size()
    idx_min, idx_max = _duckdb_orig_idx_bounds(con, staging.fruns_col, fruns_val)
    if idx_max < idx_min:
        return 0

    col_names = staging.columns
    carry: dict[str, list[dict]] = {}
    row_number = row_number_start
    total_emitted = 0

    for win_start in range(idx_min, idx_max + 1, window):
        win_end = min(win_start + window - 1, idx_max)
        is_last = win_end >= idx_max
        raw_rows = _duckdb_fetch_raw_window(
            con, staging.fruns_col, fruns_val, win_start, win_end,
        )
        logger.debug(
            "import.window.fetched",
            project_id=project_id,
            fruns=fruns_val,
            window_start=win_start,
            window_end=win_end,
            raw_rows=len(raw_rows),
            grouped_emitted_so_far=total_emitted,
            xbrand_cache_size=None,
            is_last_window=is_last,
            host=get_host_snapshot(staging.tmp_dir),
        )

        if group_by_address:
            emitted, carry = _group_address_rows_incremental(
                raw_rows,
                file_type,
                col_names,
                carry,
                window_end=win_end,
                is_last_window=is_last,
            )
        else:
            emitted = _duckdb_assign_row_numbers_simple(raw_rows, row_number)
            row_number += len(emitted)

        del raw_rows
        if group_by_address:
            row_number = _duckdb_append_grouped(con, emitted, row_number)
        else:
            _duckdb_append_grouped(con, emitted, row_number - len(emitted))
        total_emitted += len(emitted)
        del emitted
        if effective_low_memory_mode():
            gc.collect()

    if carry and group_by_address:
        trailing = [_merge_group_rows(grp, col_names) for grp in carry.values()]
        row_number = _duckdb_append_grouped(con, trailing, row_number)
        total_emitted += len(trailing)
        carry.clear()
        logger.warning(
            "import.window.carry_flushed_at_brand_end",
            project_id=project_id,
            fruns=fruns_val,
            flushed=len(trailing),
        )

    grouped_count = _duckdb_count_grouped(con)
    if grouped_count != total_emitted:
        logger.warning(
            "import.grouped_count_mismatch",
            project_id=project_id,
            fruns=fruns_val,
            emitted=total_emitted,
            grouped_table=grouped_count,
        )
    return grouped_count


def _parse_file_for_import(
    file_bytes: bytes,
    file_path: str,
    file_type: FileType,
    sheet_name: str | None = None,
    *,
    project_id: str | None = None,
    task_id: str | None = None,
    group_by_address: bool = True,
) -> ImportSource:
    """
    Parse + dedup once. Small files (deduped rows <= threshold) return InMemoryImport;
    larger files persist DuckDB staging on disk for windowed per-brand processing.
    """
    from app.core.config import settings
    from app.tasks._task_helpers import (
        _duckdb_dedup,
        _duckdb_fetch_rows,
        _duckdb_group_by_address,
        _parse_file_duckdb,
    )
    from app.services.duckdb_resources import get_host_snapshot, import_stage, wrap_duckdb_error

    log_ctx = {
        "project_id": project_id,
        "task_id": task_id,
        "file_path": file_path,
        "file_type": str(file_type),
    }
    logger.debug("import.parse.started", host=get_host_snapshot(), **log_ctx)

    profile = None
    con = None
    tmp_dir = None
    try:
        con, tmp_dir, profile = _parse_file_duckdb(
            file_bytes, file_path, file_type, sheet_name=sheet_name,
            project_id=project_id, task_id=task_id,
        )
        del file_bytes
        if effective_low_memory_mode():
            gc.collect()

        with import_stage("duckdb.dedup", temp_dir=tmp_dir, **log_ctx) as metrics:
            raw_total = con.execute("SELECT COUNT(*) FROM raw").fetchone()[0]
            metrics["raw_row_count"] = raw_total
            _duckdb_dedup(con, file_type)
            deduped_total = con.execute("SELECT COUNT(*) FROM raw").fetchone()[0]
            metrics["deduped_row_count"] = deduped_total

        cols = [
            row[0] for row in con.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'raw' ORDER BY ordinal_position"
            ).fetchall()
        ]
        fruns_col = "Fruns" if "Fruns" in cols else None
        brand_col = "BrandName" if "BrandName" in cols else None
        threshold = settings.IMPORT_SMALL_FILE_THRESHOLD

        if deduped_total <= threshold:
            stage = "duckdb.group_by_address" if group_by_address else "duckdb.fetch_rows"
            with import_stage(stage, temp_dir=tmp_dir, **log_ctx) as metrics:
                if group_by_address:
                    _, rows = _duckdb_group_by_address(con, file_type)
                else:
                    _, rows = _duckdb_fetch_rows(con)
                metrics["output_row_count"] = len(rows)

            brand_groups = _group_inmemory_by_fruns(rows, fruns_col)
            con.close()
            con = None
            shutil.rmtree(tmp_dir, ignore_errors=True)
            tmp_dir = None

            logger.debug(
                "import.inmemory.ready",
                raw_total=raw_total,
                deduped_total=deduped_total,
                grouped_total=len(rows),
                threshold=threshold,
                **log_ctx,
            )
            return InMemoryImport(
                raw_total=raw_total,
                deduped_total=deduped_total,
                grouped_total=len(rows),
                columns=cols,
                fruns_col=fruns_col,
                brand_col=brand_col,
                rows=rows,
                brand_groups=brand_groups,
            )

        db_path = os.path.join(tmp_dir, "staging.duckdb")
        con.close()
        con = None

        staging = ImportStaging(
            tmp_dir=tmp_dir,
            db_path=db_path,
            raw_total=raw_total,
            deduped_total=deduped_total,
            columns=cols,
            fruns_col=fruns_col,
            brand_col=brand_col,
        )
        logger.debug(
            "import.staging.ready",
            raw_total=raw_total,
            deduped_total=deduped_total,
            threshold=threshold,
            fruns_col=fruns_col,
            **log_ctx,
        )
        return staging
    except Exception as exc:
        if con is not None:
            con.close()
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        wrapped = wrap_duckdb_error(
            exc, profile, stage="duckdb.import_parse",
            temp_dir=tmp_dir, project_id=project_id, task_id=task_id,
            file_path=file_path, file_type=str(file_type),
        )
        raise wrapped from exc


def _parse_file_to_staging(
    file_bytes: bytes,
    file_path: str,
    file_type: FileType,
    sheet_name: str | None = None,
    *,
    project_id: str | None = None,
    task_id: str | None = None,
) -> ImportStaging:
    """Legacy entry — always returns disk staging (raises if file is below threshold)."""
    source = _parse_file_for_import(
        file_bytes, file_path, file_type, sheet_name=sheet_name,
        project_id=project_id, task_id=task_id, group_by_address=True,
    )
    if isinstance(source, InMemoryImport):
        raise RuntimeError(
            "File is below IMPORT_SMALL_FILE_THRESHOLD; use _parse_file_for_import instead."
        )
    return source


def cleanup_staging(staging: ImportStaging | None) -> None:
    if staging and staging.tmp_dir:
        shutil.rmtree(staging.tmp_dir, ignore_errors=True)


def release_brand_memory(**log_ctx: Any) -> None:
    from app.services.duckdb_resources import get_host_snapshot

    gc.collect()
    host = get_host_snapshot()
    logger.debug(
        "import.brand.completed",
        process_rss_mb=host.get("process_rss_mb"),
        **log_ctx,
    )
    logger.debug(
        "import.brand_memory_released",
        host=host,
        **log_ctx,
    )


def import_progress_meta(
    current: int,
    grand_total: int,
    stage: str,
    *,
    complete: bool = False,
    **kwargs,
) -> dict:
    """Cumulative progress across all brands (never per-brand 100% until done)."""
    if complete:
        pct = 100
    elif grand_total <= 0:
        pct = 0
    else:
        pct = min(99, int((current / grand_total) * 100))
    res = {
        "current": current,
        "total": grand_total,
        "percent": pct,
        "stage": stage,
    }
    if kwargs:
        res.update(kwargs)
    return res
    


def iter_chunks(rows: list[dict], chunk_size: int) -> Iterator[list[dict]]:
    for i in range(0, len(rows), chunk_size):
        yield rows[i: i + chunk_size]
