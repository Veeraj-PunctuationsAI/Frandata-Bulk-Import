"""
app/models/logs.py
──────────────────
Two logging tables:

  FitSystemLogs       – Operational / technical events (tasks, errors, config changes).
                        Can be purged periodically for INFO level.

  FitEntityChangeLogs – Business entity change history (Unit, Franchisee, Contact, etc.).
                        Permanent — source of truth for year-wise reports.
                        EventYear / EventMonth are SQL Server computed persisted columns
                        so GROUP BY year/month queries avoid scanning DateTime.
"""
from __future__ import annotations
from typing import Optional
from sqlalchemy import (
    BigInteger, DateTime, ForeignKey, Integer, JSON,
    SmallInteger, Text, String, func, FetchedValue,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.config import settings
from app.db.session import Base

_P = settings.TABLE_PREFIX


class SystemLog(Base):
    """
    Technical/operational event log.

    Written by: Celery tasks, upload endpoints, apply batch, migration scripts.
    Retention:  INFO rows can be purged after 90 days; ERROR/CRITICAL kept permanently.
    """
    __tablename__ = f"{_P}SystemLogs"

    Id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)

    # Severity
    Level: Mapped[str] = mapped_column(String(10), nullable=False, index=True)  # INFO/WARNING/ERROR/CRITICAL

    # Source identification
    Service: Mapped[str] = mapped_column(String(60), nullable=False, index=True)   # e.g. 'celery.import'
    EventType: Mapped[str] = mapped_column(String(80), nullable=False, index=True) # e.g. 'task_started'

    # Content
    Message: Mapped[str] = mapped_column(Text, nullable=False)
    Details: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)   # stack trace, params, etc.

    # Context links
    ProjectId: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey(f"{_P}UploadFiles.Id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    TaskId: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)  # Celery task ID
    UserId: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey(f"{_P}Users.Id", ondelete="SET NULL"),
        nullable=True,
    )

    # Performance
    DurationMs: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    Timestamp: Mapped[DateTime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False, index=True
    )

    project = relationship("Project")


class EntityChangeLog(Base):
    """
    Business-entity change history — permanent audit trail.

    Written by: apply service (writers.py), partial tasks, future delete endpoints.
    Used for:   Year-wise reports: units/franchisees added/removed per year per brand.
    """
    __tablename__ = f"{_P}EntityChangeLogs"

    Id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)

    # What changed
    EntityType: Mapped[str] = mapped_column(
        String(40), nullable=False, index=True,
    )  # 'Unit', 'Franchisee', 'Contact', 'Address', 'FranchiseeOffice', 'FranchiseeUnit', 'FranchiseeBrand'
    EntityId: Mapped[int] = mapped_column(Integer, nullable=False)   # live DB PK of changed entity
    Action: Mapped[str] = mapped_column(
        String(20), nullable=False, index=True,
    )  # 'INSERT', 'UPDATE', 'DELETE', 'LINK', 'UNLINK'

    # Brand context — denormalised for fast brand-scoped queries; survives brand renames
    Fruns: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    BrandName: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Entity context — foreign keys into live DB (not enforced — live entities may be deleted)
    FranchiseeId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    UnitId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    ContactId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # Change payload
    FieldChanges: Mapped[Optional[list]] = mapped_column(
        JSON, nullable=True,
    )  # [{field, old_value, new_value}, ...] — UPDATE only
    SnapshotBefore: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)  # for DELETE / major UPDATE
    SnapshotAfter: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)   # for INSERT / major UPDATE

    # Import context
    ImportRecordId: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey(f"{_P}Records.Id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    ProjectId: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey(f"{_P}UploadFiles.Id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Who / how
    Trigger: Mapped[str] = mapped_column(
        String(20), nullable=False, default="system",
    )  # 'system', 'manual', 'api'
    UserId: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey(f"{_P}Users.Id", ondelete="SET NULL"),
        nullable=True,
    )
    UserName: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # denormalised

    # Timestamp — indexed for range scans
    Timestamp: Mapped[DateTime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False, index=True,
    )


    project = relationship("Project")
    import_record = relationship("Record")
