"""
app/db/crud_logs.py
───────────────────
Write / query helpers for FitSystemLogs and FitEntityChangeLogs.

Design notes:
  - log_system_event() / log_entity_change() are fire-and-forget:
    they flush but do NOT commit — the caller's outer transaction commits.
  - For apply-batch use, collect EntityChangeLog objects in a list and
    call bulk_log_entity_changes() once at the end of the batch for
    minimal per-row overhead.
  - get_entity_report() returns aggregated counts suitable for the
    year-wise report API endpoint.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.logs import EntityChangeLog, SystemLog


# ─────────────────────────────────────────────────────────────────────────────
# SystemLog
# ─────────────────────────────────────────────────────────────────────────────

def log_system_event(
    db: Session,
    *,
    level: str,                            # 'INFO' | 'WARNING' | 'ERROR' | 'CRITICAL'
    service: str,                          # e.g. 'celery.import'
    event_type: str,                       # e.g. 'task_started'
    message: str,
    details: Optional[dict] = None,
    project_id: Optional[int] = None,
    task_id: Optional[str] = None,
    user_id: Optional[str] = None,
    duration_ms: Optional[int] = None,
) -> Optional[SystemLog]:
    """
    Write a single system event row.  Flushes to DB but does NOT commit —
    the caller's transaction commits (or use db.commit() explicitly).
    """
    if level.upper() in ("INFO", "DEBUG"):
        allowed_events = ("setting_change", "task_started", "task_completed", "review_matching", "refresh_matching")
        if event_type not in allowed_events and service != "system.audit":
            return None

    log = SystemLog(
        Level=level,
        Service=service,
        EventType=event_type,
        Message=message,
        Details=details,
        ProjectId=project_id,
        TaskId=task_id,
        UserId=user_id,
        DurationMs=duration_ms,
        Timestamp=datetime.now(timezone.utc),
    )
    db.add(log)
    db.flush()
    return log


# ─────────────────────────────────────────────────────────────────────────────
# EntityChangeLog — single write
# ─────────────────────────────────────────────────────────────────────────────

def log_entity_change(
    db: Session,
    *,
    entity_type: str,                      # 'Unit' | 'Franchisee' | 'Contact' | 'Address' | ...
    entity_id: int,                        # Live DB PK
    action: str,                           # 'INSERT' | 'UPDATE' | 'DELETE' | 'LINK' | 'UNLINK'
    fruns: Optional[int] = None,
    brand_name: Optional[str] = None,
    franchisee_id: Optional[int] = None,
    unit_id: Optional[int] = None,
    contact_id: Optional[int] = None,
    field_changes: Optional[list[dict]] = None,
    snapshot_before: Optional[dict] = None,
    snapshot_after: Optional[dict] = None,
    import_record_id: Optional[int] = None,
    project_id: Optional[int] = None,
    trigger: str = "system",
    user_id: Optional[str] = None,
    user_name: Optional[str] = None,
) -> Optional[EntityChangeLog]:
    """
    Write a single entity change row.  Flushes but does NOT commit.
    For high-volume batch writes prefer bulk_log_entity_changes().
    """
    if action.upper() not in ("INSERT", "UPDATE", "DELETE", "LINK", "UNLINK"):
        return None

    entry = EntityChangeLog(
        EntityType=entity_type,
        EntityId=entity_id,
        Action=action.upper(),
        Fruns=fruns,
        BrandName=brand_name,
        FranchiseeId=franchisee_id,
        UnitId=unit_id,
        ContactId=contact_id,
        FieldChanges=field_changes,
        SnapshotBefore=snapshot_before,
        SnapshotAfter=snapshot_after,
        ImportRecordId=import_record_id,
        ProjectId=project_id,
        Trigger=trigger,
        UserId=user_id,
        UserName=user_name,
        Timestamp=datetime.now(timezone.utc),
    )
    db.add(entry)
    db.flush()
    return entry


# ─────────────────────────────────────────────────────────────────────────────
# EntityChangeLog — bulk write (recommended for apply-batch loops)
# ─────────────────────────────────────────────────────────────────────────────

def bulk_log_entity_changes(db: Session, entries: list[dict]) -> None:
    """
    Bulk-insert a list of entity change dicts in a single INSERT statement.
    Each dict must have at minimum: entity_type, entity_id, action.
    All other fields are optional (default to None).
    """
    if not entries:
        return
    now = datetime.now(timezone.utc)
    rows = []
    for e in entries:
        action_val = e["action"].upper()
        if action_val not in ("INSERT", "UPDATE", "DELETE", "LINK", "UNLINK"):
            continue
        rows.append(EntityChangeLog(
            EntityType=e["entity_type"],
            EntityId=e["entity_id"],
            Action=action_val,
            Fruns=e.get("fruns"),
            BrandName=e.get("brand_name"),
            FranchiseeId=e.get("franchisee_id"),
            UnitId=e.get("unit_id"),
            ContactId=e.get("contact_id"),
            FieldChanges=e.get("field_changes"),
            SnapshotBefore=e.get("snapshot_before"),
            SnapshotAfter=e.get("snapshot_after"),
            ImportRecordId=e.get("import_record_id"),
            ProjectId=e.get("project_id"),
            Trigger=e.get("trigger", "system"),
            UserId=e.get("user_id"),
            UserName=e.get("user_name"),
            Timestamp=now,
        ))
    if rows:
        db.bulk_save_objects(rows)
        db.flush()


# ─────────────────────────────────────────────────────────────────────────────
# Reporting queries
# ─────────────────────────────────────────────────────────────────────────────

def get_entity_report(
    db: Session,
    *,
    entity_type: Optional[str] = None,
    action: Optional[str] = None,
    year: Optional[int] = None,
    fruns: Optional[int] = None,
    franchisee_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    """
    Return aggregated change counts grouped by (EntityType, Action, Year).
    All filters are optional — omit to get the full cross-entity summary.
    """
    event_year = func.year(EntityChangeLog.Timestamp).label("event_year")
    q = (
        select(
            EntityChangeLog.EntityType,
            EntityChangeLog.Action,
            event_year,
            func.count(EntityChangeLog.Id).label("count"),
        )
        .group_by(
            EntityChangeLog.EntityType,
            EntityChangeLog.Action,
            event_year,
        )
        .order_by(event_year, EntityChangeLog.EntityType, EntityChangeLog.Action)
    )

    if entity_type:
        q = q.where(EntityChangeLog.EntityType == entity_type)
    if action:
        q = q.where(EntityChangeLog.Action == action)
    if year is not None:
        q = q.where(func.year(EntityChangeLog.Timestamp) == year)
    if fruns is not None:
        q = q.where(EntityChangeLog.Fruns == fruns)
    if franchisee_id is not None:
        q = q.where(EntityChangeLog.FranchiseeId == franchisee_id)

    rows = db.execute(q).all()
    return [
        {
            "entity_type": r.EntityType,
            "action": r.Action,
            "event_year": r.event_year,
            "count": r.count,
        }
        for r in rows
    ]


def get_entity_history(
    db: Session,
    *,
    entity_type: str,
    entity_id: int,
    limit: int = 50,
) -> list[EntityChangeLog]:
    """Return all change log entries for a specific entity, newest first."""
    q = (
        select(EntityChangeLog)
        .where(
            EntityChangeLog.EntityType == entity_type,
            EntityChangeLog.EntityId == entity_id,
        )
        .order_by(EntityChangeLog.Timestamp.desc())
        .limit(limit)
    )
    return list(db.execute(q).scalars().all())


def list_system_logs(
    db: Session,
    *,
    level: Optional[str] = None,
    service: Optional[str] = None,
    project_id: Optional[int] = None,
    skip: int = 0,
    limit: int = 100,
) -> list[SystemLog]:
    """List system logs with optional filters."""
    q = select(SystemLog).order_by(SystemLog.Timestamp.desc())
    if level:
        q = q.where(SystemLog.Level == level)
    if service:
        q = q.where(SystemLog.Service == service)
    if project_id is not None:
        q = q.where(SystemLog.ProjectId == project_id)
    return list(db.execute(q.offset(skip).limit(limit)).scalars().all())
