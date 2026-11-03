"""
app/models/project.py
FitUploadFiles – one row per uploaded file
FitRecords     – one row per data row inside the file
"""
from __future__ import annotations
from typing import Optional
from sqlalchemy import (
    BigInteger, DateTime, Enum, ForeignKey,
    Integer, JSON, Numeric, SmallInteger, String, Text, func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.ext.hybrid import hybrid_property
from app.core.config import settings
from app.db.session import Base
from app.models.base import TimestampMixin
from app.enums import (
    FileType as _FileType,
    MatchType as _MatchType,
    PartialUpdateSubType as _PartialUpdateSubType,
    ProjectStatus as _ProjectStatus,
    ReviewStatus as _ReviewStatus,
)
from app.db.id_maps import (
    MATCH_TYPE_LABELS,
    OUTCOME_LABELS,
    REVIEW_STATUS_LABELS,
    FILE_TYPE_LABELS,
)
_P = settings.TABLE_PREFIX

# Re-export enums so existing imports still work
FileType = _FileType
MatchType = _MatchType
PartialUpdateSubType = _PartialUpdateSubType
ProjectStatus = _ProjectStatus
ReviewStatus = _ReviewStatus


class Project(Base, TimestampMixin):
    __tablename__ = f"{_P}UploadFiles"

    Id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ProjectId: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    FileName: Mapped[str] = mapped_column(String(500), nullable=False)
    FilePath: Mapped[Optional[str]] = mapped_column(String(1000))
    FileType: Mapped[_FileType] = mapped_column(Enum(_FileType), nullable=False)
    SubType: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    UploadedBy: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey(f"{_P}Users.Id", ondelete="NO ACTION")
    )
    Status: Mapped[_ProjectStatus] = mapped_column(
        Enum(_ProjectStatus), default=_ProjectStatus.uploading, index=True
    )
    ErrorMessage: Mapped[Optional[str]] = mapped_column(Text)
    ValidationErrors: Mapped[Optional[dict]] = mapped_column(JSON)
    SheetName: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    CompletedAt: Mapped[Optional[DateTime]] = mapped_column(DateTime)
    CreatedBy: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey(f"{_P}Users.Id", ondelete="NO ACTION")
    )
    UpdatedBy: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey(f"{_P}Users.Id", ondelete="NO ACTION")
    )
    totalRecords: Mapped[Optional[int]] = mapped_column(Integer, nullable=True) # full count of records in the file
    # Per-project processing options chosen at upload (e.g. {"group_by_hq_phone": true}).
    ProjectSettings: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    records = relationship("Record", back_populates="project", cascade="all, delete-orphan")


class MatchTypeLookup(Base):
    __tablename__ = f"{_P}MatchTypes"
    Id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    Name: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)


class OutcomeLookup(Base):
    __tablename__ = f"{_P}Outcomes"
    Id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    Name: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)


class ReviewStatusLookup(Base):
    __tablename__ = f"{_P}ReviewStatuses"
    Id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    Name: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)


class FileTypeLookup(Base):
    __tablename__ = f"{_P}FileTypes"
    Id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    Name: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)


class Record(Base):
    __tablename__ = f"{_P}Records"

    Id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ProjectId: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{_P}UploadFiles.Id", ondelete="NO ACTION"),
        nullable=False, index=True,
    )
    RowNumber: Mapped[int] = mapped_column(Integer, nullable=False)

    ConfidenceScore: Mapped[Optional[float]] = mapped_column(Numeric(5, 2))
    MatchedFranchiseeId: Mapped[Optional[int]] = mapped_column(BigInteger)
    MatchedUnitId: Mapped[Optional[int]] = mapped_column(BigInteger)

    @property
    def IncomingData(self) -> dict:
        child = self.unit_record or self.partial_record
        if not child:
            return {}
        from sqlalchemy import inspect
        mapper = inspect(child.__class__)
        d = {}
        for col in mapper.columns:
            if col.key in ("Id", "RecordId"):
                continue
            val = getattr(child, col.key)
            if val is not None:
                if hasattr(val, "isoformat"):
                    d[col.key] = val.isoformat()
                else:
                    d[col.key] = val
        return d

    @IncomingData.setter
    def IncomingData(self, value: dict):
        if not value:
            return
        child = self.unit_record or self.partial_record
        if not child:
            if self.FileTypeId in (1, 2):
                from app.models.record_types import UnitRecord
                self.unit_record = UnitRecord(RecordId=self.Id)
                child = self.unit_record
            elif self.FileTypeId == 3:
                from app.models.record_types import PartialRecord
                self.partial_record = PartialRecord(RecordId=self.Id)
                child = self.partial_record
        if child and value:
            from sqlalchemy import inspect
            mapper = inspect(child.__class__)
            for k, v in value.items():
                for col in mapper.columns:
                    if col.key.lower() == k.lower():
                        setattr(child, col.key, v)

    @property
    def ExistingData(self) -> list:
        cands = self.unit_candidates or self.partial_candidates or []
        res = []
        for c in cands:
            from sqlalchemy import inspect
            mapper = inspect(c.__class__)
            d = {}
            for col in mapper.columns:
                if col.key in ("Id", "RecordId"):
                    continue
                val = getattr(c, col.key)
                if val is not None:
                    if hasattr(val, "isoformat"):
                        d[col.key] = val.isoformat()
                    else:
                        d[col.key] = val
            if hasattr(c, "IsSelectedMatch") and c.IsSelectedMatch == 1 and self.MatchDetail:
                d["_matched_unit_id"] = self.MatchDetail.get("MatchedUnitId") or self.MatchDetail.get("matched_unit_id")
            res.append(d)
        return res

    MatchDetail: Mapped[Optional[dict]] = mapped_column(JSON)
    AiReasoning: Mapped[Optional[list]] = mapped_column(JSON)

    DataHash: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    BrandName: Mapped[Optional[str]] = mapped_column(String(255), index=True)
    Fruns: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)

    # ── Integer ID columns — single source of truth for type/status/outcome ──
    MatchTypeId: Mapped[Optional[int]] = mapped_column(
        SmallInteger, ForeignKey(f"{_P}MatchTypes.Id", ondelete="NO ACTION"),
        nullable=True, index=True
    )
    OutcomeId: Mapped[Optional[int]] = mapped_column(
        SmallInteger, ForeignKey(f"{_P}Outcomes.Id", ondelete="NO ACTION"),
        nullable=True, index=True
    )
    ReviewStatusId: Mapped[Optional[int]] = mapped_column(
        SmallInteger, ForeignKey(f"{_P}ReviewStatuses.Id", ondelete="NO ACTION"),
        nullable=True, index=True
    )
    FileTypeId: Mapped[Optional[int]] = mapped_column(
        SmallInteger, ForeignKey(f"{_P}FileTypes.Id", ondelete="NO ACTION"),
        nullable=True, index=True
    )
    BrandId: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey(f"{_P}LocalBrands.Id", ondelete="NO ACTION"),
        nullable=True, index=True
    )

    ReviewedBy: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey(f"{_P}Users.Id", ondelete="NO ACTION")
    )
    ReviewedAt: Mapped[Optional[DateTime]] = mapped_column(DateTime)
    RejectionReason: Mapped[Optional[str]] = mapped_column(String(500))
    # EditedData — TRANSITIONAL: will be removed once all callers write directly
    # to UnitRecord/PartialRecord child columns. Do not add new usages of this field.
    EditedData: Mapped[Optional[dict]] = mapped_column(JSON)

    CreatedAt: Mapped[DateTime] = mapped_column(DateTime, server_default=func.now())
    UpdatedAt: Mapped[Optional[DateTime]] = mapped_column(DateTime)
    CreatedBy: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey(f"{_P}Users.Id", ondelete="NO ACTION")
    )
    UpdatedBy: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey(f"{_P}Users.Id", ondelete="NO ACTION")
    )
    project = relationship("Project", back_populates="records")
    match_type_lookup = relationship("MatchTypeLookup")
    outcome_lookup = relationship("OutcomeLookup")
    review_status_lookup = relationship("ReviewStatusLookup")
    file_type_lookup = relationship("FileTypeLookup")
    brand = relationship("LocalBrand")

    # ── Child typed rows (unit / hq / partial) ───────────────────────────────
    unit_record = relationship(
        "UnitRecord",
        back_populates="record",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    unit_candidates = relationship(
        "UnitCandidateRecord",
        back_populates="record",
        order_by="UnitCandidateRecord.CandidateRank",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    partial_record = relationship(
        "PartialRecord",
        back_populates="record",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    partial_candidates = relationship(
        "PartialCandidateRecord",
        back_populates="record",
        order_by="PartialCandidateRecord.CandidateRank",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    # ── Read-only string properties (for API serialisation / Python-side logic) ──

    @property
    def match_type_str(self) -> Optional[str]:
        """Return the MatchType string value derived from MatchTypeId."""
        return MATCH_TYPE_LABELS.get(self.MatchTypeId)

    @property
    def outcome_str(self) -> Optional[str]:
        """Return the Outcome string value derived from OutcomeId."""
        return OUTCOME_LABELS.get(self.OutcomeId)

    @property
    def review_status_str(self) -> Optional[str]:
        """Return the ReviewStatus string value derived from ReviewStatusId."""
        return REVIEW_STATUS_LABELS.get(self.ReviewStatusId)

    @property
    def file_type_str(self) -> Optional[str]:
        """Return the FileType string value derived from FileTypeId."""
        return FILE_TYPE_LABELS.get(self.FileTypeId)

    @hybrid_property
    def ProjectName(self):
        return self.project.FileName if self.project else None

    @property
    def project_uuid(self) -> str:
        return self.project.ProjectId if self.project else ""
