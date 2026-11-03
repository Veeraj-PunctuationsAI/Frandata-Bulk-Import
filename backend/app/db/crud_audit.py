"""
app/db/crud_audit.py
Helpers for FitChangeLogs and FitSystemSettings.
"""
from __future__ import annotations
from typing import Any, Optional
from sqlalchemy import desc, select
from sqlalchemy.orm import Session
from app.models.audit import SystemSetting


def get_setting(db: Session, key: str) -> Optional[str]:
    result = db.execute(
        select(SystemSetting.SettingValue).where(SystemSetting.SettingKey == key)
    )
    return result.scalar_one_or_none()


def get_setting_typed(db: Session, key: str, default: Any = None) -> Any:
    result = db.execute(
        select(SystemSetting).where(SystemSetting.SettingKey == key)
    )
    setting = result.scalar_one_or_none()
    if not setting:
        return default
    val = setting.SettingValue
    if setting.DataType == "number":
        return float(val)
    if setting.DataType == "boolean":
        return val.lower() in ("true", "1", "yes")
    return val


def set_setting(
    db: Session, key: str, value: str, updated_by: Optional[str] = None
) -> None:
    result = db.execute(
        select(SystemSetting).where(SystemSetting.SettingKey == key)
    )
    setting = result.scalar_one_or_none()
    if setting:
        setting.SettingValue = value
        if updated_by:
            setting.UpdatedBy = updated_by
    else:
        db.add(SystemSetting(SettingKey=key, SettingValue=value, UpdatedBy=updated_by))
    db.commit()


def get_all_settings(db: Session) -> list[SystemSetting]:
    result = db.execute(select(SystemSetting).order_by(SystemSetting.SettingKey))
    return list(result.scalars().all())


def create_log(
    db: Session,
    *,
    action: str,
    user: Any,
    franchisee_id: Optional[int] = None,
    project_id: Optional[Any] = None,
    import_record_id: Optional[int] = None,
    trigger: str = "manual",
    changes: Optional[list] = None,
    entity_id: Optional[int] = None,
) -> Any:
    from app.models.project import Project, Record
    proj_db_id = None
    if project_id is not None:
        if isinstance(project_id, int):
            proj_db_id = project_id
        elif isinstance(project_id, str):
            if project_id.isdigit():
                proj_db_id = int(project_id)
            else:
                proj = db.execute(select(Project.Id).where(Project.ProjectId == project_id)).scalar()
                if proj:
                    proj_db_id = proj
            
    fruns = None
    brand_name = None
    if import_record_id:
        rec = db.execute(select(Record).where(Record.Id == import_record_id)).scalars().first()
        if rec:
            fruns = rec.Fruns
            brand_name = rec.BrandName
            if not proj_db_id:
                proj_db_id = rec.ProjectId

    # ── Redirect System Events to SystemLog ──
    from app.db.crud_logs import log_system_event, log_entity_change
    if action in ("review_matching", "refresh_matching", "setting_change"):
        return log_system_event(
            db,
            level="INFO",
            service="system.audit",
            event_type=action,
            message=f"System action: {action} by user {getattr(user, 'Name', user.Id) if user else 'System'}",
            details={"changes": changes, "entity_id": entity_id, "trigger": trigger},
            project_id=proj_db_id,
            user_id=user.Id if user else None
        )

    entity_type = "Record"
    if entity_id:
        from app.models.existing_data import Unit
        if db.execute(select(Unit.Id).where(Unit.Id == entity_id)).scalar():
            entity_type = "Unit"
        else:
            entity_type = "Contact"


    return log_entity_change(
        db,
        entity_type=entity_type,
        entity_id=entity_id or import_record_id or proj_db_id or 0,
        action=action.upper(),
        fruns=fruns,
        brand_name=brand_name,
        franchisee_id=franchisee_id,
        field_changes=changes,
        import_record_id=import_record_id,
        project_id=proj_db_id,
        trigger=trigger,
        user_id=user.Id if user else None,
        user_name=user.Name if user else None,
    )


def list_logs(
    db: Session,
    *,
    batch_id: Optional[Any] = None,
    limit: int = 100,
) -> list[Any]:
    from app.models.logs import EntityChangeLog
    from app.models.project import Project
    from sqlalchemy import and_
    conditions = []
    if batch_id is not None:
        if isinstance(batch_id, int):
            conditions.append(EntityChangeLog.ProjectId == batch_id)
        elif isinstance(batch_id, str):
            if batch_id.isdigit():
                conditions.append(EntityChangeLog.ProjectId == int(batch_id))
            else:
                proj = db.execute(select(Project.Id).where(Project.ProjectId == batch_id)).scalar()
                if proj:
                    conditions.append(EntityChangeLog.ProjectId == proj)
                else:
                    return []
    q = select(EntityChangeLog).order_by(desc(EntityChangeLog.Timestamp)).limit(limit)
    if conditions:
        q = q.where(and_(*conditions))
    return list(db.execute(q).scalars().all())
