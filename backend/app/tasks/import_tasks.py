"""
app/tasks/import_tasks.py
--------------------------
Celery task registrations only.

Implementation lives in focused sub-modules:
  _task_helpers.py  — pure stateless utils (parsing, scoring)
  _task_import.py   — sync import pipeline + candidate loader
  _task_apply.py    — sync apply-to-DB (project and brand)
"""
from __future__ import annotations

import structlog

from app.tasks.celery_app import celery_app
import traceback
logger = structlog.get_logger(__name__)


# -- Import task -----------------------------------------------------------

@celery_app.task(
    bind=True,
    name="app.tasks.import_tasks.process_project",
    max_retries=3,
    default_retry_delay=60,
)
def process_project(
    self,
    project_id: str,
    file_path: str,
    file_type_str: str,
    uploaded_by_id: str,
    fuzzy_threshold: float = 85.0,
    sheet_name: str | None = None,
    is_refreshing_matching: bool = False,
) -> dict:
    """Parse file, run matching pipeline via RuleEngine, save results to fit_records."""
    from app.enums import FileType
    from app.tasks._task_import import _process, _mark_failed
    from app.services.duckdb_resources import (
        get_host_snapshot,
        is_duckdb_exception,
        log_import_failure,
    )
    from app.db.session import db_session
    from app.db.crud_project import get_project, delete_old_project_records
    from app.db.crud_logs import log_system_event

    task_id = self.request.id
    logger.info(
        "process_project.started",
        project_id=project_id,
        task_id=task_id,
        file_type=file_type_str,
        file_path=file_path,
        host=get_host_snapshot(),
    )
    
    # Log task start
    with db_session() as db:
        proj = get_project(db, project_id)
        proj_db_id = proj.Id if proj else None

        if is_refreshing_matching:
            self.update_state(
                state="DELETING",
                meta={
                    "project_id": proj_db_id,
                    "task_type": "import",
                    "task_id": task_id,
                }
            )
            delete_old_project_records(db, proj_db_id)
            self.update_state(
                state="DELETE_COMPLETE",
                meta={
                    "project_id": proj_db_id,
                    "task_type": "import",
                    "task_id": task_id,
                }
            )
        log_system_event(
            db,
            level="INFO",
            service="celery.import",
            event_type="task_started",
            message=f"Import task started for project {project_id}",
            project_id=proj_db_id,
            task_id=task_id,
            user_id=uploaded_by_id,
        )

    try:
        res = _process(
            project_id=project_id,
            file_path=file_path,
            file_type=FileType(file_type_str),
            uploaded_by_id=uploaded_by_id,
            fuzzy_threshold=fuzzy_threshold,
            sheet_name=sheet_name,
            task=self,
        )
        
        # Log task success
        with db_session() as db:
            proj = get_project(db, project_id)
            proj_db_id = proj.Id if proj else None
            log_system_event(
                db,
                level="INFO",
                service="celery.import",
                event_type="task_completed",
                message=f"Import task completed successfully: {res.get('status', 'success')}",
                project_id=proj_db_id,
                task_id=task_id,
                user_id=uploaded_by_id,
            )
        return res
    except Exception as exc:
        from app.tasks._task_helpers import _humanize_error
        user_msg = _humanize_error(exc)
        log_import_failure(
            exc,
            stage="process_project",
            project_id=project_id,
            task_id=task_id,
            file_path=file_path,
            file_type=file_type_str,
            extra={
                "user_message": user_msg,
                "is_duckdb_failure": is_duckdb_exception(exc),
                "likely_cause": (
                    "duckdb_or_resources" if is_duckdb_exception(exc) else "post_parse_or_other"
                ),
            },
        )
        logger.error(
            "process_project.failed",
            project_id=project_id,
            task_id=task_id,
            error=str(exc),
            error_type=type(exc).__name__,
            user_message=user_msg,
            is_duckdb_failure=is_duckdb_exception(exc),
            host=get_host_snapshot(),
        )
        
        # Log task failure
        with db_session() as db:
            proj = get_project(db, project_id)
            proj_db_id = proj.Id if proj else None
            log_system_event(
                db,
                level="ERROR",
                service="celery.import",
                event_type="task_failed",
                message=f"Import task failed: {user_msg}",
                details={"error": str(exc), "traceback": traceback.format_exc()},
                project_id=proj_db_id,
                task_id=task_id,
                user_id=uploaded_by_id,
            )
            
        traceback.print_exc()
        _mark_failed(project_id, user_msg, task_id=task_id)
        raise


# -- Apply-to-DB task (full project) --------------------------------------

@celery_app.task(
    bind=True,
    name="app.tasks.import_tasks.apply_project_task",
    max_retries=2,
    default_retry_delay=30,
)
def apply_project_task(
    self,
    project_id: str,
    triggered_by_id: str,
    record_ids: list[int] | None = None,
    outcomes: list[str] | None = None,
    match_types: list[str] | None = None,
    brands: list[str] | None = None,
    score_filters: list[str] | None = None,
) -> dict:
    """Apply all approved records for a project to the live database."""
    from app.tasks._task_apply import _apply
    from app.db.session import db_session
    from app.db.crud_project import get_project
    from app.db.crud_logs import log_system_event

    task_id = self.request.id
    logger.info("apply_project.started", project_id=project_id, record_ids_count=len(record_ids) if record_ids else None, outcomes=outcomes, brands=brands)
    
    # Log task start
    with db_session() as db:
        proj = get_project(db, project_id)
        proj_db_id = proj.Id if proj else None
        log_system_event(
            db,
            level="INFO",
            service="celery.apply",
            event_type="task_started",
            message=f"Apply project task started for Project {project_id}",
            project_id=proj_db_id,
            task_id=task_id,
            user_id=triggered_by_id,
        )

    try:
        res = _apply(
            project_id, triggered_by_id,
            task_id=task_id, celery_task=self,
            record_ids=record_ids, outcomes=outcomes, match_types=match_types, brands=brands,
            score_filters=score_filters,
        )
        
        # Log task success
        with db_session() as db:
            proj = get_project(db, project_id)
            proj_db_id = proj.Id if proj else None
            log_system_event(
                db,
                level="INFO",
                service="celery.apply",
                event_type="task_completed",
                message=f"Apply project task completed successfully: {res.get('Message', 'success')}",
                project_id=proj_db_id,
                task_id=task_id,
                user_id=triggered_by_id,
            )
        return res
    except Exception as exc:
        traceback.print_exc()
        from app.tasks._task_helpers import _humanize_error
        from app.tasks._task_import import _mark_failed
        from sqlalchemy.exc import DataError, IntegrityError, PendingRollbackError
        user_msg = _humanize_error(exc)
        logger.error("apply_project.failed", project_id=project_id, error=str(exc), user_message=user_msg)

        # Log task failure
        with db_session() as db:
            proj = get_project(db, project_id)
            proj_db_id = proj.Id if proj else None
            log_system_event(
                db,
                level="ERROR",
                service="celery.apply",
                event_type="task_failed",
                message=f"Apply project task failed: {user_msg}",
                details={"error": str(exc), "traceback": traceback.format_exc()},
                project_id=proj_db_id,
                task_id=task_id,
                user_id=triggered_by_id,
            )

        is_db_err = False
        curr_exc = exc
        while curr_exc:
            if isinstance(curr_exc, (DataError, IntegrityError, PendingRollbackError)) or "pyodbc.DataError" in str(curr_exc) or "pyodbc.IntegrityError" in str(curr_exc):
                is_db_err = True
                break
            curr_exc = curr_exc.__cause__ or curr_exc.__context__

        if is_db_err:
            _mark_failed(project_id, user_msg, task_id=self.request.id)
            raise exc

        try:
            raise self.retry(exc=exc)
        except self.MaxRetriesExceededError:
            _mark_failed(project_id, user_msg, task_id=self.request.id)
            raise



# -- Apply-by-brand task ---------------------------------------------------

@celery_app.task(
    bind=True,
    name="app.tasks.import_tasks.apply_brand_task",
    max_retries=2,
    default_retry_delay=30,
)
def apply_brand_task(
    self,
    brand_name: str,
    triggered_by_id: str,
    file_type_str: str | None = None,
    record_ids: list[int] | None = None,
    outcomes: list[str] | None = None,
    match_types: list[str] | None = None,
    score_filters: list[str] | None = None,
) -> dict:
    """Apply all approved records for a brand (and optionally file_type) to the live database."""
    from app.tasks._task_apply import _apply_brand

    logger.info("apply_brand.started", brand=brand_name, file_type=file_type_str, record_ids_count=len(record_ids) if record_ids else None, outcomes=outcomes)
    try:
        return _apply_brand(
            brand_name, triggered_by_id,
            file_type_str=file_type_str,
            task_id=self.request.id,
            celery_task=self,
            record_ids=record_ids,
            outcomes=outcomes,
            match_types=match_types,
            score_filters=score_filters,
        )
    except Exception as exc:
        traceback.print_exc()
        from app.tasks._task_helpers import _humanize_error
        from sqlalchemy.exc import DataError, IntegrityError, PendingRollbackError
        user_msg = _humanize_error(exc)
        logger.error("apply_brand.failed", brand=brand_name, error=str(exc), user_message=user_msg)

        is_db_err = False
        curr_exc = exc
        while curr_exc:
            if isinstance(curr_exc, (DataError, IntegrityError, PendingRollbackError)) or "pyodbc.DataError" in str(curr_exc) or "pyodbc.IntegrityError" in str(curr_exc):
                is_db_err = True
                break
            curr_exc = curr_exc.__cause__ or curr_exc.__context__

        def _mark_task_failed():
            from app.db.session import SessionLocal
            from app.db.crud_task import mark_task_terminal
            db = SessionLocal()
            try:
                mark_task_terminal(db, self.request.id, status="FAILURE", error_message=user_msg)
                db.commit()
            except Exception:
                db.rollback()
            finally:
                db.close()

        if is_db_err:
            _mark_task_failed()
            raise exc

        try:
            raise self.retry(exc=exc)
        except self.MaxRetriesExceededError:
            _mark_task_failed()
            raise


# -- Nightly brand purge task ----------------------------------------------

@celery_app.task(
    name="app.tasks.import_tasks.purge_scheduled_brands",
    ignore_result=True,
)
def purge_scheduled_brands() -> None:
    """Hard-delete brand rows whose scheduled_delete_at has passed (20-day window)."""
    from app.tasks._task_apply import _purge_brands

    logger.info("purge_scheduled_brands.started")
    deleted = _purge_brands()
    logger.info("purge_scheduled_brands.completed", deleted=deleted)
    
    
@celery_app.task(
    name="app.tasks.import_tasks.purge_stale_projects",
    ignore_result=True,
)
def purge_stale_projects() -> None:
    """Hard-delete project rows which stay on uploaded state for more than 2 days."""
    from app.tasks._task_apply import _purge_stale_projects

    logger.info("purge_stale_projects.started")
    deleted = _purge_stale_projects()
    logger.info("purge_stale_projects.completed", deleted=deleted)


# -- Delete-project background task ----------------------------------------

@celery_app.task(
    bind=True,
    name="app.tasks.import_tasks.delete_project_task",
    max_retries=0,          # deletion is not idempotent; do not retry automatically
)
def delete_project_task(
    self,
    project_id: str,
    triggered_by_id: str,
    chunk_size: int = 500,
) -> dict:
    """
    Delete a project and ALL its records in the background.

    Records are removed in batches of `chunk_size` rows so that the DB
    is never locked for a long time.  After every batch this task publishes a
    PROGRESS event to the Celery result backend (Redis) so the frontend can
    stream real-time progress via the SSE endpoint.
    """
    from app.db.session import db_session
    from app.db.crud_project import get_project, delete_project_records_in_chunks
    from app.db.crud_task import upsert_task, mark_task_terminal
    from app.db.crud_logs import log_system_event

    task_id = self.request.id
    logger.info(
        "delete_project_task.started",
        project_id=project_id,
        task_id=task_id,
        chunk_size=chunk_size,
    )

    # ── 1. Validate project & register task row ──────────────────────────────
    with db_session() as db:
        project = get_project(db, project_id)
        if not project:
            logger.warning("delete_project_task.project_not_found", project_id=project_id)
            return {"status": "skipped", "reason": "project_not_found"}

        project_int_id = project.Id
        file_name = project.FileName

        upsert_task(
            db,
            task_id=task_id,
            user_id=triggered_by_id,
            task_type="delete",
            project_id=project_id,
            file_name=file_name,
            status="STARTED",
        )
        db.commit()

        log_system_event(
            db,
            level="INFO",
            service="celery.delete",
            event_type="task_started",
            message=f"Delete project task started for project {project_id}",
            project_id=project_int_id,
            task_id=task_id,
            user_id=triggered_by_id,
        )

    # ── 2. Emit initial PROGRESS so the SSE endpoint has something to show ──
    self.update_state(
        state="PROGRESS",
        meta={"current": 0, "total": 0, "percent": 0, "stage": "deleting_records"},
    )

    try:
        # ── 3. Chunk-delete records ──────────────────────────────────────────
        with db_session() as db:
            def _on_chunk(deleted: int, total: int) -> None:
                pct = int(deleted / total * 100) if total else 100
                self.update_state(
                    state="PROGRESS",
                    meta={
                        "current": deleted,
                        "total": total,
                        "percent": pct,
                        "stage": "deleting_records",
                    },
                )

            total_deleted = delete_project_records_in_chunks(
                db,
                project_id=project_int_id,
                chunk_size=chunk_size,
                on_chunk=_on_chunk,
            )

            # ── 4. Delete the project row itself ─────────────────────────────
            project = get_project(db, project_id)
            if project:
                db.delete(project)
                db.commit()

        # ── 5. Mark task SUCCESS ─────────────────────────────────────────────
        with db_session() as db:
            mark_task_terminal(db, task_id, status="SUCCESS")
            log_system_event(
                db,
                level="INFO",
                service="celery.delete",
                event_type="task_completed",
                message=f"Delete project task completed — {total_deleted} records removed",
                task_id=task_id,
                user_id=triggered_by_id,
            )

        logger.info(
            "delete_project_task.completed",
            project_id=project_id,
            task_id=task_id,
            total_deleted=total_deleted,
        )
        return {"status": "success", "project_id": project_id, "records_deleted": total_deleted}

    except Exception as exc:
        import traceback
        from app.tasks._task_helpers import _humanize_error
        user_msg = _humanize_error(exc)

        logger.error(
            "delete_project_task.failed",
            project_id=project_id,
            task_id=task_id,
            error=str(exc),
            error_type=type(exc).__name__,
        )
        traceback.print_exc()

        with db_session() as db:
            mark_task_terminal(db, task_id, status="FAILURE", error_message=user_msg)
            log_system_event(
                db,
                level="ERROR",
                service="celery.delete",
                event_type="task_failed",
                message=f"Delete project task failed: {user_msg}",
                details={"error": str(exc), "traceback": traceback.format_exc()},
                task_id=task_id,
                user_id=triggered_by_id,
            )
        raise