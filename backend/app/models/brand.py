"""
app/models/brand.py
FitLocalBrands – one row per unique brand name.
"""
from __future__ import annotations
from typing import Optional
from sqlalchemy import BigInteger, DateTime, Enum, Integer, SmallInteger, String, UniqueConstraint, func, select
from sqlalchemy.orm import Mapped, mapped_column, column_property
from app.core.config import settings
from app.db.session import Base
from app.enums import FileType as _FileType, ProjectStatus as _ProjectStatus
from app.models.base import TimestampMixin
from app.db.id_maps import MATCH_TYPE_IDS, REVIEW_STATUS_IDS, FILE_TYPE_IDS, FILE_TYPE_LABELS, _val

_P = settings.TABLE_PREFIX

# Re-export so other modules can still do: from app.models.brand import FileType
FileType = _FileType
ProjectStatus = _ProjectStatus


class LocalBrand(Base, TimestampMixin):
    __tablename__ = f"{_P}LocalBrands"
    __table_args__ = (
        UniqueConstraint("Fruns", "FileTypeId", name="uq_LocalBrands_Fruns_FileTypeId"),
    )

    Id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    BrandName: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    Fruns: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    FileTypeId: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True, index=True)
    ScheduledDeleteAt: Mapped[Optional[DateTime]] = mapped_column(DateTime, index=True)

    @property
    def FileType(self) -> Optional[_FileType]:
        """Return the FileType enum value derived from FileTypeId."""
        name = FILE_TYPE_LABELS.get(self.FileTypeId)
        return _FileType(name) if name else None


# ── Live counts derived from Records table ────────────────────────────────────
# Counts correlate on BrandName + FileType, which is always populated.
# After the fit_Records.Fruns migration is applied this can be extended to also
# match on Fruns for cross-brand-rename safety, but BrandName is sufficient.

from app.models.project import Record as _Rec  # noqa: E402
from app.enums import MatchType as _MT, ReviewStatus as _RS  # noqa: E402


def _brand_count(extra_where=None):
    q = (
        select(func.count(_Rec.Id))
        .select_from(_Rec)
        .with_hint(_Rec, "WITH (NOLOCK)")
        .where(
            _Rec.BrandId == LocalBrand.Id,
            _Rec.FileTypeId == LocalBrand.FileTypeId,
        )
        .correlate(LocalBrand)
    )
    if extra_where is not None:
        q = q.where(extra_where)
    return q.scalar_subquery()


def _brand_count_distinct_projects():
    return (
        select(func.count(_Rec.ProjectId.distinct()))
        .select_from(_Rec)
        .with_hint(_Rec, "WITH (NOLOCK)")
        .where(
            _Rec.BrandId == LocalBrand.Id,
            _Rec.FileTypeId == LocalBrand.FileTypeId,
        )
        .correlate(LocalBrand)
        .scalar_subquery()
    )

# outcomes should not match with db_only record
_db_only_id     = MATCH_TYPE_IDS[_val(_MT.db_only)]
db_only_filter  = (_Rec.MatchTypeId != _db_only_id)

LocalBrand.TotalRows         = column_property(_brand_count(db_only_filter), deferred=True)
LocalBrand.ExactMatches      = column_property(_brand_count((_Rec.MatchTypeId == MATCH_TYPE_IDS[_val(_MT.exact_match)]) & db_only_filter), deferred=True)
LocalBrand.NormalizedMatches = column_property(_brand_count((_Rec.MatchTypeId == MATCH_TYPE_IDS[_val(_MT.normalized_match)]) & db_only_filter), deferred=True)
LocalBrand.FuzzyMatches      = column_property(_brand_count((_Rec.MatchTypeId == MATCH_TYPE_IDS[_val(_MT.fuzzy_match)]) & db_only_filter), deferred=True)
LocalBrand.AiResolved        = column_property(_brand_count((_Rec.MatchTypeId == MATCH_TYPE_IDS[_val(_MT.ai_resolved)]) & db_only_filter), deferred=True)
LocalBrand.NeedReview        = column_property(_brand_count((_Rec.MatchTypeId == MATCH_TYPE_IDS[_val(_MT.need_review)]) & db_only_filter), deferred=True)
LocalBrand.NewRecords        = column_property(_brand_count((_Rec.MatchTypeId == MATCH_TYPE_IDS[_val(_MT.new_record)]) & db_only_filter), deferred=True)
LocalBrand.ApprovedCount     = column_property(_brand_count((_Rec.ReviewStatusId == REVIEW_STATUS_IDS[_val(_RS.approved)]) & db_only_filter), deferred=True)
LocalBrand.PendingCount      = column_property(_brand_count((_Rec.ReviewStatusId == REVIEW_STATUS_IDS[_val(_RS.pending)]) & db_only_filter), deferred=True)
LocalBrand.RejectedCount     = column_property(_brand_count((_Rec.ReviewStatusId == REVIEW_STATUS_IDS[_val(_RS.rejected)]) & db_only_filter), deferred=True)
LocalBrand.AppliedCount      = column_property(_brand_count((_Rec.ReviewStatusId == REVIEW_STATUS_IDS[_val(_RS.applied)]) & db_only_filter), deferred=True)
LocalBrand.EditedCount       = column_property(
    _brand_count(
        (_Rec.ReviewStatusId.in_([
            REVIEW_STATUS_IDS[_val(_RS.approved)],
            REVIEW_STATUS_IDS[_val(_RS.applied)],
        ]))
        & (_Rec.EditedData.isnot(None))
        & db_only_filter
    ),
    deferred=True,
)
LocalBrand.ImportCount       = column_property(_brand_count_distinct_projects(), deferred=True)
