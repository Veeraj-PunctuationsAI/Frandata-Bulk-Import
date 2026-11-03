"""
app/models/task.py
FitTasks – one row per active Celery job (import or apply).
"""
from __future__ import annotations
from typing import Optional
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column
from app.core.config import settings
from app.db.session import Base

_P = settings.TABLE_PREFIX


class CeleryTask(Base):
    __tablename__ = f"{_P}Tasks"

    Id: Mapped[str] = mapped_column(String(255), primary_key=True)
    UserId: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey(f"{_P}Users.Id", ondelete="SET NULL"), nullable=True, index=True
    )
    TaskType: Mapped[str] = mapped_column(String(50), nullable=False, default="import")
    ProjectId: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    BrandName: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    FileName: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    Status: Mapped[str] = mapped_column(String(50), nullable=False, default="PENDING", index=True)
    ProgressCurrent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ProgressTotal: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ErrorMessage: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    CreatedAt: Mapped[DateTime] = mapped_column(DateTime, server_default=func.now())
    UpdatedAt: Mapped[DateTime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )
