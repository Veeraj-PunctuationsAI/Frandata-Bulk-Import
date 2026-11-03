"""app/api/v1/endpoints/settings.py"""
from __future__ import annotations
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.dependencies import require_admin
from app.db import crud_audit
from app.db.session import get_db
from app.models.audit import SystemSetting
from app.models.user import User
from app.schemas.audit import SystemSettingResponse, SystemSettingUpdate

router = APIRouter(prefix="/settings", tags=["Settings & Configuration"])


@router.get("/", response_model=list[SystemSettingResponse])
async def list_settings(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    return crud_audit.get_all_settings(db)


@router.patch("/{key}", response_model=SystemSettingResponse)
async def update_setting(
    key: str,
    payload: SystemSettingUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    result = db.execute(
        select(SystemSetting).where(SystemSetting.SettingKey == key)
    )
    setting = result.scalar_one_or_none()
    if not setting:
        raise HTTPException(status_code=404, detail=f"Setting '{key}' not found.")
    
    old_value = setting.SettingValue
    new_value = payload.SettingValue
    if old_value != new_value:
        setting.SettingValue = new_value
        setting.UpdatedBy = current_user.Id
        crud_audit.create_log(
            db,
            entity_id=setting.Id,
            action="setting_change",
            user=current_user,
            changes=[{"field": "SettingValue", "old_value": old_value, "new_value": new_value}],
        )
        db.commit()
        db.refresh(setting)
    return setting

