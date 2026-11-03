"""
app/models/audit.py
FitChangeLogs    – full audit trail
FitSystemSettings – global key/value config
"""
from __future__ import annotations
from typing import Optional
from sqlalchemy import (
    BigInteger, Boolean, DateTime, ForeignKey,
    Integer, JSON, Numeric, String, Text, func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.config import settings
from app.db.session import Base

_P = settings.TABLE_PREFIX





class SystemSetting(Base):
    __tablename__ = f"{_P}SystemSettings"

    Id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    SettingKey: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    SettingValue: Mapped[str] = mapped_column(Text, nullable=False)
    DataType: Mapped[str] = mapped_column(String(20), default="string")
    Description: Mapped[Optional[str]] = mapped_column(Text)
    UpdatedBy: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey(f"{_P}Users.Id", ondelete="SET NULL")
    )
    UpdatedAt: Mapped[DateTime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )
