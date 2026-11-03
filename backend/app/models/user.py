"""
app/models/user.py
FitUsers ORM model + UserRole enum.
"""
from __future__ import annotations
import enum
import uuid
from typing import Optional
from sqlalchemy import Boolean, DateTime, Enum, JSON, String, func
from sqlalchemy.orm import Mapped, mapped_column
from app.core.config import settings
from app.db.session import Base
from app.models.base import TimestampMixin

_P = settings.TABLE_PREFIX  # "Fit"


class UserRole(str, enum.Enum):
    uploader = "uploader"
    reviewer = "reviewer"
    admin = "admin"


class User(Base, TimestampMixin):
    __tablename__ = f"{_P}Users"

    Id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    Email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    Name: Mapped[str] = mapped_column(String(255), nullable=False)
    Role: Mapped[UserRole] = mapped_column(Enum(UserRole), nullable=False, index=True)
    PasswordHash: Mapped[str] = mapped_column(String(255), nullable=False)
    IsActive: Mapped[bool] = mapped_column(Boolean, default=True)
    Preferences: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    CreatedAt: Mapped[DateTime] = mapped_column(DateTime, server_default=func.now())
    UpdatedAt: Mapped[DateTime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )
