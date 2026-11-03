"""app/tasks/_task_apply.py"""
from __future__ import annotations
import structlog
from app.db.session import db_session
from app.db.crud_user import get_by_id
from app.db.crud_task import upsert_task, mark_task_terminal
from app.db.crud_brand import purge_expired_brands
from app.db.crud_project import purge_stale_projects
from app.services.db_apply import apply_batch_to_db, apply_brand_to_db
from app.enums import FileType

logger = structlog.get_logger(__name__)


def _apply(
    project_id: str,
    triggered_by_id: str,
    task_id: str | None = None,
    celery_task=None,
    record_ids: list[int] | None = None,
    outcomes: list[str] | None = None,
    match_types: list[str] | None = None,
    brands: list[str] | None = None,
    score_filters: list[str] | None = None,
) -> dict:
    with db_session() as db:
        user = get_by_id(db, triggered_by_id)
        if not user:
            raise ValueError(f"User {triggered_by_id} not found.")

        if task_id:
            upsert_task(
                db, task_id=task_id, user_id=triggered_by_id,
                task_type="apply", project_id=project_id, status="STARTED",
            )
            db.commit()

        result = apply_batch_to_db(
            db, project_id, user,
            record_ids=record_ids, outcomes=outcomes, match_types=match_types, brands=brands,
            score_filters=score_filters,
            celery_task=celery_task,
        )
        if task_id:
            mark_task_terminal(db, task_id, status="SUCCESS")
        return result


def _apply_brand(
    brand_name: str,
    triggered_by_id: str,
    file_type_str: str | None = None,
    task_id: str | None = None,
    celery_task=None,
    record_ids: list[int] | None = None,
    outcomes: list[str] | None = None,
    match_types: list[str] | None = None,
    score_filters: list[str] | None = None,
) -> dict:
    with db_session() as db:
        user = get_by_id(db, triggered_by_id)
        if not user:
            raise ValueError(f"User {triggered_by_id} not found.")

        if task_id:
            upsert_task(
                db, task_id=task_id, user_id=triggered_by_id,
                task_type="apply", brand_name=brand_name, status="STARTED",
            )
            db.commit()

        file_type = None
        if file_type_str:
            file_type = FileType(file_type_str)

        result = apply_brand_to_db(
            db, brand_name, user,
            file_type=file_type,
            record_ids=record_ids,
            outcomes=outcomes,
            match_types=match_types,
            score_filters=score_filters,
            celery_task=celery_task,
        )
        if task_id:
            mark_task_terminal(db, task_id, status="SUCCESS")
        return result


def _purge_brands() -> int:
    with db_session() as db:
        return purge_expired_brands(db)

def _purge_stale_projects() -> int:
    with db_session() as db:
        return purge_stale_projects(db)