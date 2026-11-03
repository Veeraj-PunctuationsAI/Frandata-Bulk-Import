"""
app/tasks/celery_app.py
────────────────────────
Celery application instance and configuration.
"""
from __future__ import annotations

from celery import Celery
from celery.signals import worker_process_init
from app.core.config import settings
from app.core.logging import configure_logging
from celery.signals import worker_process_init

# Ensure structured logging is configured for Celery worker processes
configure_logging()

celery_app = Celery(
    "franchisee_import_tool",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=["app.tasks.import_tasks"],
)
celery_app.conf.update(
    # Serialisation
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    # Timezone
    timezone="UTC",
    enable_utc=True,
    # Task behaviour
    task_acks_late=True,            # re-queue on worker crash
    task_reject_on_worker_lost=False,
    worker_prefetch_multiplier=1,   # one task at a time per worker (large tasks)
    task_track_started=True,        # publish STARTED state to result backend immediately
    # Result expiry
    result_expires=86400,           # 24 hours
    # Broker transport options
    broker_transport_options={
        "visibility_timeout": 86400,  # 24 hours — prevents Redis from re-delivering active tasks
    },
    # Retries
    task_max_retries=3,
    task_default_retry_delay=30,
    # Routing
    task_routes={
        "app.tasks.import_tasks.process_project":     {"queue": "import"},
        "app.tasks.import_tasks.apply_project_task":  {"queue": "apply"},
        "app.tasks.import_tasks.apply_brand_task":    {"queue": "apply"},
        "app.tasks.import_tasks.delete_project_task": {"queue": "import"},
    },
)


from celery.signals import task_failure

@task_failure.connect
def handle_task_failure(sender, task_id, exception, args, kwargs, traceback, einfo, **extra):
    """
    Handle task failure signals. Specifically helps clean up database states when
    a Celery worker dies / is killed (SIGKILL) resulting in WorkerLostError, or
    fails for other reasons.
    """
    from app.db.session import SessionLocal
    from app.enums import ProjectStatus
    from app.db.crud_project import update_project_status
    from app.db.crud_task import mark_task_terminal
    import structlog

    logger = structlog.get_logger(__name__)
    task_name = sender.name if sender else ""
    logger.error(
        "celery_app.task_failure",
        task_id=task_id,
        task_name=task_name,
        exception=str(exception),
    )

    # We want to handle app.tasks.import_tasks.process_project
    # and app.tasks.import_tasks.apply_project_task
    # to clean up their DB statuses on crash.
    if task_name in (
        "app.tasks.import_tasks.process_project",
        "app.tasks.import_tasks.apply_project_task",
        "app.tasks.import_tasks.delete_project_task",
    ):
        project_id = None
        if args:
            project_id = args[0]
        elif kwargs:
            project_id = kwargs.get("project_id")

        if project_id:
            logger.warning("celery_app.task_failure.cleaning_up_project", task_name=task_name, project_id=project_id)
            db = SessionLocal()
            try:
                err_msg = str(exception)
                if "WorkerLostError" in err_msg or "Worker exited prematurely" in err_msg:
                    err_msg = "Background worker process exited prematurely (possibly out of memory/SIGKILL)."

                from app.db.crud_project import get_project
                project = get_project(db, project_id)
                pid_int = project.Id if project else None
                if pid_int:
                    # For import tasks specifically: purge any partially-written records
                    # so the project is left in a clean, empty state on failure.
                    if task_name == "app.tasks.import_tasks.process_project":
                        from sqlalchemy import delete as sa_delete
                        from app.models.project import Record
                        from app.enums import ReviewStatus
                        from app.db.crud_project import _REVIEW_STATUS_IDS, _val
                        applied_id = _REVIEW_STATUS_IDS.get(_val(ReviewStatus.applied))
                        archived_id = _REVIEW_STATUS_IDS.get(_val(ReviewStatus.archived))
                        stmt = sa_delete(Record).where(Record.ProjectId == pid_int)
                        if applied_id is not None:
                            stmt = stmt.where(Record.ReviewStatusId != applied_id)
                        if archived_id is not None:
                            stmt = stmt.where(Record.ReviewStatusId != archived_id)
                        db.execute(stmt)
                    update_project_status(db, pid_int, ProjectStatus.failed, err_msg)
                mark_task_terminal(db, task_id, status="FAILURE", error_message=err_msg)
                db.commit()
            except Exception as exc:
                db.rollback()
                logger.error("celery_app.task_failure.cleanup_failed", error=str(exc))
            finally:
                db.close()


    elif task_name == "app.tasks.import_tasks.apply_brand_task":
        db = SessionLocal()
        try:
            err_msg = str(exception)
            if "WorkerLostError" in err_msg or "Worker exited prematurely" in err_msg:
                err_msg = "Background worker process exited prematurely (possibly out of memory/SIGKILL)."
            mark_task_terminal(db, task_id, status="FAILURE", error_message=err_msg)
            db.commit()
        except Exception as exc:
            db.rollback()
            logger.error("celery_app.task_failure.cleanup_brand_failed", error=str(exc))
        finally:
            db.close()



@worker_process_init.connect
def configure_worker_db_pool(sender, **kwargs):
    """
    Reconfigure the SQLAlchemy engine with smaller pool settings for Celery
    worker processes. Each worker process runs tasks sequentially, so it only
    ever needs 1 connection at a time. This prevents Celery workers from
    exhausting Azure SQL S0's 30-connection limit.
    """
    from sqlalchemy import create_engine, event
    from app.core.config import settings
    from app.db.session import _is_retryable_db_error
    import app.db.session as db_session_module

    worker_engine = create_engine(
        settings.DATABASE_URL,
        pool_size=2,
        max_overflow=0,
        pool_pre_ping=True,
        pool_recycle=1800,
        pool_timeout=30,
        echo=not settings.IS_PRODUCTION,
    )
    db_session_module.engine = worker_engine
    db_session_module.SessionLocal.configure(bind=worker_engine)

    @event.listens_for(worker_engine, "handle_error")
    def handle_stale_connection(context):
        if context.original_exception and _is_retryable_db_error(context.original_exception):
            context.is_disconnect = True

# ── Periodic schedule ──────────────────────────────────────────────────────
from celery.schedules import crontab

# celery_app.conf.beat_schedule = {
#     # Run every night at 02:00 UTC — hard-delete brands past 20-day grace window
#     "purge-scheduled-brands-nightly": {
#         "task": "app.tasks.import_tasks.purge_scheduled_brands",
#         "schedule": crontab(hour=2, minute=0),
#     },
# }

celery_app.conf.beat_schedule = {
    # Run every night at 02:00 UTC — hard-delete project which stay on uploaded state for more than 2 days
    "purge-stale-projects-nightly": {
        "task": "app.tasks.import_tasks.purge_stale_projects",
        "schedule": crontab(hour=2, minute=0),
    },
}