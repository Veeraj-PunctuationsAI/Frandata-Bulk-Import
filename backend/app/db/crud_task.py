"""
app/db/crud_task.py
CRUD helpers for FitTasks – lightweight Celery job tracking.
"""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import select, update as sa_update
from sqlalchemy.orm import Session
from app.models.task import CeleryTask

ACTIVE_STATUSES = {"PENDING", "STARTED", "PROGRESS"}
TERMINAL_STATUSES = {"SUCCESS", "FAILURE"}


def upsert_task(
    db: Session,
    *,
    task_id: str,
    user_id: Optional[str],
    task_type: str,
    project_id: Optional[str] = None,
    brand_name: Optional[str] = None,
    file_name: Optional[str] = None,
    status: str = "PENDING",
    progress_current: int = 0,
    progress_total: int = 0,
    error_message: Optional[str] = None,
) -> CeleryTask:
    existing = db.get(CeleryTask, task_id)
    if existing:
        existing.Status = status
        existing.ProgressCurrent = progress_current
        existing.ProgressTotal = progress_total
        if error_message is not None:
            existing.ErrorMessage = error_message
        existing.UpdatedAt = datetime.now(timezone.utc)
        return existing

    task = CeleryTask(
        Id=task_id,
        UserId=user_id,
        TaskType=task_type,
        ProjectId=project_id,
        BrandName=brand_name,
        FileName=file_name,
        Status=status,
        ProgressCurrent=progress_current,
        ProgressTotal=progress_total,
        UpdatedAt=datetime.now(timezone.utc),
    )
    db.add(task)
    db.commit()
    return task


def update_task_progress(
    db: Session,
    task_id: str,
    current: int,
    total: int,
    status: str = "PROGRESS",
) -> None:
    db.execute(
        sa_update(CeleryTask)
        .where(CeleryTask.Id == task_id)
        .values(
            Status=status,
            ProgressCurrent=current,
            ProgressTotal=total,
            UpdatedAt=datetime.now(timezone.utc),
        )
    )


def touch_task(db: Session, task_id: str) -> None:
    db.execute(
        sa_update(CeleryTask)
        .where(CeleryTask.Id == task_id)
        .values(UpdatedAt=datetime.now(timezone.utc))
    )


def mark_task_terminal(
    db: Session,
    task_id: str,
    status: str,
    error_message: Optional[str] = None,
) -> None:
    values: dict = {
        "Status": status,
        "UpdatedAt": datetime.now(timezone.utc),
    }
    if error_message is not None:
        values["ErrorMessage"] = error_message

    db.execute(
        sa_update(CeleryTask).where(CeleryTask.Id == task_id).values(**values)
    )


def get_active_tasks_for_user(
    db: Session,
    user_id: str,
) -> list[CeleryTask]:
    result = db.execute(
        select(CeleryTask)
        .where(
            CeleryTask.UserId == user_id,
            CeleryTask.Status.in_(list(ACTIVE_STATUSES)),
        )
        .order_by(CeleryTask.CreatedAt.desc())
    )
    return list(result.scalars().all())


def get_task(db: Session, task_id: str) -> Optional[CeleryTask]:
    return db.get(CeleryTask, task_id)
