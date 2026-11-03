"""app/schemas/user.py"""
from __future__ import annotations
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, EmailStr
from app.models.user import UserRole


class UserCreate(BaseModel):
    Email: EmailStr
    Name: str
    Role: UserRole
    Password: str


class UserUpdate(BaseModel):
    Name: Optional[str] = None
    Role: Optional[UserRole] = None
    IsActive: Optional[bool] = None
    Preferences: Optional[dict] = None


class PreferencesUpdate(BaseModel):
    preferences: dict


class UserResponse(BaseModel):
    Id: str
    Email: str
    Name: str
    Role: UserRole
    IsActive: bool
    Preferences: Optional[dict] = None
    CreatedAt: datetime

    model_config = {"from_attributes": True}
