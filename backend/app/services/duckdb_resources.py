"""
Dynamic DuckDB resource limits for import file staging.

Detects available RAM and disk space, applies conservative limits so Celery
workers share the machine with matching/DB work, and surfaces clear errors
instead of failing silently on OOM or disk exhaustion.
"""
from __future__ import annotations

import os
import platform
import shutil
import structlog
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Iterator

if TYPE_CHECKING:
    import duckdb

logger = structlog.get_logger(__name__)

_MB = 1024 * 1024


class DuckDBResourceError(RuntimeError):
    """Raised when DuckDB cannot be configured or run within available resources."""


@dataclass(frozen=True)
class DuckDBResourceProfile:
    memory_limit_mb: int
    threads: int
    temp_directory: str
    temp_max_mb: int | None
    available_memory_mb: int | None
    free_disk_mb: int | None
    file_size_mb: float
    warnings: tuple[str, ...]


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(value, high))


def get_available_memory_bytes() -> int | None:
    """Best-effort available physical memory (bytes). Returns None if unknown."""
    try:
        import psutil  # type: ignore[import-untyped]

        return int(psutil.virtual_memory().available)
    except Exception:
        pass

    if platform.system() == "Windows":
        try:
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return int(stat.ullAvailPhys)
        except Exception:
            pass
        return None

    try:
        pages = os.sysconf("SC_AVPHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        if pages > 0 and page_size > 0:
            return int(pages * page_size)
    except (AttributeError, OSError, ValueError):
        pass
    return None


def get_free_disk_bytes(path: str) -> int | None:
    try:
        return int(shutil.disk_usage(path).free)
    except OSError:
        return None


def get_process_rss_mb() -> int | None:
    """Current worker process resident set size (MB), if detectable."""
    try:
        import psutil  # type: ignore[import-untyped]

        return int(psutil.Process(os.getpid()).memory_info().rss / _MB)
    except Exception:
        pass

    if platform.system() == "Windows":
        try:
            import ctypes
            from ctypes import wintypes

            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
            proc = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(
                proc, ctypes.byref(counters), counters.cb
            ):
                return int(counters.WorkingSetSize / _MB)
        except Exception:
            pass
        return None

    try:
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF)
        # Linux: ru_maxrss in KB; macOS: bytes
        rss = usage.ru_maxrss
        if platform.system() == "Darwin":
            return int(rss / _MB)
        return int(rss / 1024)
    except Exception:
        return None


def get_host_snapshot(temp_dir: str | None = None) -> dict[str, Any]:
    """Point-in-time host + process metrics for import diagnostics."""
    avail = get_available_memory_bytes()
    disk_path = temp_dir or os.getcwd()
    free_disk = get_free_disk_bytes(disk_path)
    return {
        "pid": os.getpid(),
        "cpu_count": os.cpu_count(),
        "available_memory_mb": int(avail / _MB) if avail is not None else None,
        "process_rss_mb": get_process_rss_mb(),
        "free_disk_mb": int(free_disk / _MB) if free_disk is not None else None,
        "disk_path": disk_path,
        "platform": platform.system(),
    }


def is_duckdb_exception(exc: BaseException) -> bool:
    if isinstance(exc, DuckDBResourceError):
        return True
    mod = getattr(type(exc), "__module__", "") or ""
    name = type(exc).__name__
    return "duckdb" in mod.lower() or name.endswith("Exception") and "duckdb" in str(exc).lower()


def log_import_failure(
    exc: BaseException,
    *,
    stage: str,
    project_id: str | None = None,
    file_path: str | None = None,
    file_type: str | None = None,
    task_id: str | None = None,
    temp_dir: str | None = None,
    profile: DuckDBResourceProfile | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    """Single structured error line — makes it obvious if DuckDB killed the task."""
    host = get_host_snapshot(temp_dir)
    payload: dict[str, Any] = {
        "stage": stage,
        "project_id": project_id,
        "task_id": task_id,
        "file_path": file_path,
        "file_type": file_type,
        "error": str(exc),
        "error_type": type(exc).__name__,
        "is_duckdb_failure": is_duckdb_exception(exc),
        "likely_cause": (
            "duckdb_or_resources"
            if is_duckdb_exception(exc) or isinstance(exc, DuckDBResourceError)
            else "other"
        ),
        "host": host,
    }
    if profile is not None:
        payload["duckdb_profile"] = {
            "memory_limit_mb": profile.memory_limit_mb,
            "threads": profile.threads,
            "temp_max_mb": profile.temp_max_mb,
            "file_size_mb": profile.file_size_mb,
        }
    if extra:
        payload.update(extra)
    logger.error("import.task_failed", **payload)


@contextmanager
def import_stage(
    stage: str,
    *,
    temp_dir: str | None = None,
    **context: Any,
) -> Iterator[dict[str, Any]]:
    """
    Log start/done/failed for a pipeline step with timing + host snapshots.
    Yields a mutable dict so callers can attach row_count, etc. before exit.
    """
    metrics: dict[str, Any] = {}
    host_start = get_host_snapshot(temp_dir)
    t0 = time.perf_counter()
    logger.debug(
        "import.stage.start",
        stage=stage,
        host=host_start,
        **context,
    )
    try:
        yield metrics
    except Exception as exc:
        host_end = get_host_snapshot(temp_dir)
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        rss_start = host_start.get("process_rss_mb")
        rss_end = host_end.get("process_rss_mb")
        logger.error(
            "import.stage.failed",
            stage=stage,
            elapsed_ms=elapsed_ms,
            error=str(exc),
            error_type=type(exc).__name__,
            is_duckdb_failure=is_duckdb_exception(exc),
            likely_cause=(
                "duckdb_or_resources"
                if is_duckdb_exception(exc) or isinstance(exc, DuckDBResourceError)
                else "other"
            ),
            host_start=host_start,
            host_end=host_end,
            process_rss_delta_mb=(
                (rss_end - rss_start)
                if rss_start is not None and rss_end is not None
                else None
            ),
            **metrics,
            **context,
        )
        raise
    else:
        host_end = get_host_snapshot(temp_dir)
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        rss_start = host_start.get("process_rss_mb")
        rss_end = host_end.get("process_rss_mb")
        logger.debug(
            "import.stage.done",
            stage=stage,
            elapsed_ms=elapsed_ms,
            host_start=host_start,
            host_end=host_end,
            process_rss_delta_mb=(
                (rss_end - rss_start)
                if rss_start is not None and rss_end is not None
                else None
            ),
            **metrics,
            **context,
        )


def build_duckdb_profile(
    temp_dir: str,
    *,
    file_size_bytes: int = 0,
) -> DuckDBResourceProfile:
    from app.core.config import settings

    warnings: list[str] = []
    file_size_mb = file_size_bytes / _MB

    # Use local constants for less-used tuning knobs to simplify config.
    mem_fraction = settings.DUCKDB_MEMORY_FRACTION
    mem_max_mb = settings.DUCKDB_MEMORY_MAX_MB
    threads_override = None
    try:
        from app.tasks._import_staging import effective_low_memory_mode

        low_memory = effective_low_memory_mode()
    except Exception:
        low_memory = settings.LOW_MEMORY_MODE
    if low_memory:
        mem_fraction = 0.20
        mem_max_mb = min(mem_max_mb, 1024)
        if threads_override is None:
            threads_override = 2
        warnings.append(
            "Import low-memory profile: DuckDB memory fraction 0.20, "
            f"memory cap {mem_max_mb} MB, threads {threads_override or 'auto'}."
        )

    available_bytes = get_available_memory_bytes()
    available_memory_mb = (
        int(available_bytes / _MB) if available_bytes is not None else None
    )

    free_disk_bytes = get_free_disk_bytes(temp_dir)
    free_disk_mb = int(free_disk_bytes / _MB) if free_disk_bytes is not None else None

    # Hardcoded safety defaults to reduce exposed config surface.
    MIN_FREE_DISK_MB = 512
    DUCKDB_FILE_MEMORY_FACTOR = 1.5
    DUCKDB_TEMP_DISK_FRACTION = 0.4
    DUCKDB_TEMP_MIN_MB = 256
    DUCKDB_TEMP_MAX_CAP_MB = 4096

    min_free_disk_mb = MIN_FREE_DISK_MB
    if free_disk_mb is not None and free_disk_mb < min_free_disk_mb:
        raise DuckDBResourceError(
            f"Not enough free disk space for import staging "
            f"({free_disk_mb} MB free, need at least {min_free_disk_mb} MB). "
            f"Free disk space on the worker and try again."
        )
    if free_disk_mb is None:
        warnings.append("Could not detect free disk space for temp directory.")

    # ── memory_limit ────────────────────────────────────────────────────────
    if settings.DUCKDB_MEMORY_LIMIT_MB is not None:
        memory_mb = int(settings.DUCKDB_MEMORY_LIMIT_MB)
    elif available_memory_mb is not None:
        memory_mb = int(available_memory_mb * mem_fraction)
    else:
        memory_mb = settings.DUCKDB_MEMORY_FALLBACK_MB
        warnings.append(
            f"Could not detect system memory; using fallback DuckDB limit "
            f"of {memory_mb} MB."
        )

    # Heuristic: very large files need more headroom for transforms.
    if file_size_mb > 0:
        file_based_mb = int(file_size_mb * DUCKDB_FILE_MEMORY_FACTOR) + 64
        if file_based_mb > memory_mb:
            memory_mb = file_based_mb
            warnings.append(
                f"Raised DuckDB memory limit to {memory_mb} MB based on "
                f"file size ({file_size_mb:.1f} MB)."
            )

    memory_mb = _clamp(
        memory_mb,
        settings.DUCKDB_MEMORY_MIN_MB,
        mem_max_mb,
    )

    if available_memory_mb is not None and memory_mb > available_memory_mb:
        capped = max(settings.DUCKDB_MEMORY_MIN_MB, int(available_memory_mb * 0.9))
        if capped < memory_mb:
            warnings.append(
                f"Capped DuckDB memory from {memory_mb} MB to {capped} MB "
                f"(only {available_memory_mb} MB available)."
            )
            memory_mb = capped

    # ── threads ─────────────────────────────────────────────────────────────
    cpu = os.cpu_count() or 1
    if threads_override is not None:
        threads = max(1, int(threads_override))
    else:
        # Fewer threads on memory-constrained hosts reduces peak RAM.
        threads = _clamp(cpu, 1, max(1, memory_mb // 256))
        threads = min(threads, cpu)

    # ── temp spill cap ────────────────────────────────────────────────────────
    temp_max_mb: int | None
    if free_disk_mb is not None:
        # Leave headroom on the volume; never claim more than half of free space.
        reserve_mb = min_free_disk_mb
        spill_budget = max(0, free_disk_mb - reserve_mb)
        temp_max_mb = _clamp(
            int(spill_budget * DUCKDB_TEMP_DISK_FRACTION),
            DUCKDB_TEMP_MIN_MB,
            DUCKDB_TEMP_MAX_CAP_MB,
        )
    else:
        temp_max_mb = DUCKDB_TEMP_MAX_CAP_MB
        warnings.append(
            f"Using default temp spill cap of {temp_max_mb} MB "
            f"(free disk space unknown)."
        )

    if temp_max_mb is not None and temp_max_mb < 64:
        raise DuckDBResourceError(
            f"Insufficient disk space for DuckDB temp files "
            f"(spill budget {temp_max_mb} MB). Free disk space and try again."
        )

    return DuckDBResourceProfile(
        memory_limit_mb=memory_mb,
        threads=threads,
        temp_directory=temp_dir,
        temp_max_mb=temp_max_mb,
        available_memory_mb=available_memory_mb,
        free_disk_mb=free_disk_mb,
        file_size_mb=round(file_size_mb, 2),
        warnings=tuple(warnings),
    )


def _duckdb_set(con: "duckdb.DuckDBPyConnection", key: str, value: str | int) -> None:
    try:
        if isinstance(value, int):
            con.execute(f"SET {key} = {value}")
        else:
            safe = str(value).replace("'", "''")
            con.execute(f"SET {key} = '{safe}'")
    except Exception as exc:
        raise DuckDBResourceError(
            f"Failed to apply DuckDB setting {key}={value!r}: {exc}"
        ) from exc


def configure_duckdb_connection(
    con: "duckdb.DuckDBPyConnection",
    temp_dir: str,
    *,
    file_size_bytes: int = 0,
) -> DuckDBResourceProfile:
    """Apply temp path, memory, thread, and spill limits. Logs profile + warnings."""
    profile = build_duckdb_profile(temp_dir, file_size_bytes=file_size_bytes)
    safe_tmp = temp_dir.replace("\\", "/")

    _duckdb_set(con, "temp_directory", safe_tmp)
    _duckdb_set(con, "memory_limit", f"{profile.memory_limit_mb}MB")
    _duckdb_set(con, "threads", profile.threads)
    if profile.temp_max_mb is not None:
        _duckdb_set(con, "max_temp_directory_size", f"{profile.temp_max_mb}MB")

    for warning in profile.warnings:
        logger.warning("duckdb.resource_warning", message=warning)

    logger.debug(
        "duckdb.resources_configured",
        memory_limit_mb=profile.memory_limit_mb,
        threads=profile.threads,
        temp_max_mb=profile.temp_max_mb,
        available_memory_mb=profile.available_memory_mb,
        free_disk_mb=profile.free_disk_mb,
        file_size_mb=profile.file_size_mb,
        warning_count=len(profile.warnings),
    )
    return profile


def humanize_duckdb_error(exc: Exception) -> str | None:
    """Return a user-facing message for DuckDB resource failures, or None."""
    if isinstance(exc, DuckDBResourceError):
        return str(exc)

    exc_type = type(exc).__name__
    msg = str(exc)
    msg_lower = msg.lower()

    if exc_type in ("OutOfMemoryException",) or "out of memory" in msg_lower:
        return (
            "The import ran out of memory while parsing the file. "
            "Try a smaller file, split the upload into parts, or ask support "
            "to increase worker memory."
        )

    if any(
        phrase in msg_lower
        for phrase in (
            "could not allocate",
            "memory allocation",
            "failed to allocate",
            "exceeded memory limit",
        )
    ):
        return (
            "The import exceeded the available memory limit while parsing the file. "
            "Try a smaller file or contact support."
        )

    if any(
        phrase in msg_lower
        for phrase in (
            "no space left on device",
            "disk full",
            "not enough space",
            "insufficient disk",
            "max_temp_directory_size",
        )
    ):
        return (
            "The server ran out of temporary disk space while parsing the file. "
            "Free disk space on the worker and try again, or upload a smaller file."
        )

    if "temp_directory" in msg_lower and "permission" in msg_lower:
        return (
            "The import could not write temporary files (permission denied). "
            "Please contact support."
        )

    if any(
        phrase in msg_lower
        for phrase in (
            "parallel scanner",
            "quoted new lines",
            "quoted newlines",
            "csv error on line",
        )
    ):
        return (
            "The file contains special characters (such as line breaks inside a cell) "
            "that could not be parsed. Please clean those cells in Excel and re-upload, "
            "or contact support if the issue persists."
        )

    return None


def wrap_duckdb_error(
    exc: Exception,
    profile: DuckDBResourceProfile | None = None,
    *,
    stage: str | None = None,
    **context: Any,
) -> Exception:
    """Enrich DuckDB failures with context; never swallow the original error."""
    is_duck = is_duckdb_exception(exc)
    user_msg = humanize_duckdb_error(exc)

    if is_duck or user_msg:
        log_import_failure(
            exc,
            stage=stage or "duckdb_unknown",
            profile=profile,
            temp_dir=context.get("temp_dir"),
            project_id=context.get("project_id"),
            file_path=context.get("file_path"),
            file_type=context.get("file_type"),
            task_id=context.get("task_id"),
            extra={"humanized": user_msg},
        )

    if not is_duck or user_msg is None:
        return exc

    return DuckDBResourceError(user_msg)
