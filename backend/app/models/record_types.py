"""
app/models/record_types.py
──────────────────────────
Typed child tables for FitRecords.

Each row is linked to exactly one FitRecords row via RecordId (CASCADE DELETE).
All string columns use NVARCHAR(MAX) / Text — no length restriction.

Tables:
  FitUnitRecords          – IncomingData columns for unit_address + hq_address
  FitUnitCandidateRecords – ExistingData[] rows for unit_address + hq_address (one row per candidate)
  FitPartialRecords       – IncomingData columns for partial_update (all sub-types)
  FitPartialCandidateRecords – ExistingData[] rows for partial_update
"""
from __future__ import annotations
from typing import Optional
from sqlalchemy import (
    BigInteger, DateTime, ForeignKey, Integer, JSON,
    SmallInteger, Text, Numeric,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.config import settings
from app.db.session import Base

_P = settings.TABLE_PREFIX


# ── 1. FitUnitRecords ─────────────────────────────────────────────────────────

class UnitRecord(Base):
    """
    One row per FitRecords row where FileType IN ('unit_address', 'hq_address').
    Stores the IncomingData fields as real columns.
    Reviewer edits are written directly to these columns (no EditedData JSON).
    """
    __tablename__ = f"{_P}UnitRecords"

    Id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    RecordId: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(f"{_P}Records.Id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )

    # ── Brand / Program ───────────────────────────────────────────────────────
    Fruns: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    BrandName: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    Program: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Live DB identity (populated upon matching/approval) ───────────────────
    UnitId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    FranchiseeId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)

    # ── Unit identity ─────────────────────────────────────────────────────────
    UnitCompanyName: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitPhone: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitPhone2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitPhoneExt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitEmail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitStoreId: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitStartedDate: Mapped[Optional[DateTime]] = mapped_column(DateTime, nullable=True)
    UnitAgreementDate: Mapped[Optional[DateTime]] = mapped_column(DateTime, nullable=True)
    UnitPOS: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Unit address ──────────────────────────────────────────────────────────
    Address1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    Address2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    City: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    State: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    Zip: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── HQ address (nullable for unit_address, populated for hq_address) ──────
    HQAddress1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQAddress2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQCity: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQState: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQZip: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQPhone1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQPhone2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQPhoneExt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQEmail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQWebsite: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Misc ──────────────────────────────────────────────────────────────────
    VerifiedUnit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    SourceId: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    SourceDate: Mapped[Optional[DateTime]] = mapped_column(DateTime, nullable=True)

    # ── Contacts snapshot (JSON list of contact dicts) ────────────────────────
    Contacts: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)

    # ── Relationship back to parent ───────────────────────────────────────────
    record = relationship("Record", back_populates="unit_record")


# ── 2. FitUnitCandidateRecords ────────────────────────────────────────────────

class UnitCandidateRecord(Base):
    """
    One row per ExistingData candidate for unit_address / hq_address records.
    CandidateRank is 1-based; IsSelectedMatch=1 flags the candidate the engine chose.
    """
    __tablename__ = f"{_P}UnitCandidateRecords"

    Id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    RecordId: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(f"{_P}Records.Id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    CandidateRank: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    IsSelectedMatch: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)

    # ── Live DB identity (key columns — allow live joins without JSON parsing) ─
    UnitId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    FranchiseeId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    OfficeId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # ── Candidate snapshot fields ─────────────────────────────────────────────
    Fruns: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    BrandName: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeCompany: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitCompanyName: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitPhone: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitPhone2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitPhoneExt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitEmail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitPOS: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitStoreId: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Unit address snapshot ─────────────────────────────────────────────────
    Address1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    Address2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    City: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    State: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    Zip: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    Zip4: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    County: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    MSA: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    CBSA: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── HQ address snapshot ───────────────────────────────────────────────────
    HQAddress1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQAddress2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQCity: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQState: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQZip: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQPhone1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQPhone2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQEmail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQWebsite: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Contacts snapshot ─────────────────────────────────────────────────────
    Contacts: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)

    record = relationship("Record", back_populates="unit_candidates")


# ── 3. FitPartialRecords ──────────────────────────────────────────────────────

class PartialRecord(Base):
    """
    One row per FitRecords row where FileType = 'partial_update'.
    Covers all 7 sub-types (phone_by_address, contact_social, etc.) in a single table.
    Mutually-exclusive fields are NULL when not applicable; SubType identifies the variant.
    """
    __tablename__ = f"{_P}PartialRecords"

    Id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    RecordId: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(f"{_P}Records.Id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )

    # ── Sub-type label ────────────────────────────────────────────────────────
    SubType: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Brand ─────────────────────────────────────────────────────────────────
    Fruns: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    BrandName: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Entity IDs (identity pointers into live DB) ───────────────────────────
    ContactId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    FranchiseeId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    FranchiseeOfficeId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    UnitId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # ── Name / company ────────────────────────────────────────────────────────
    ContactName: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitCompanyName: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    CompanyName: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Unit address ──────────────────────────────────────────────────────────
    Address1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    Address2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    City: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    State: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    Zip: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    Zip4: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Contact fields ────────────────────────────────────────────────────────
    ContactPhone1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ContactPhone2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ContactPhoneExt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ContactEmail1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ContactEmail2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ContactTitle: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ContactLinkedIn: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ContactFacebook: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ContactHomeAddressId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # ── Franchisee / HQ fields ────────────────────────────────────────────────
    FranchiseePhone1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseePhone2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeExt1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeEmail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeWebsite: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeDescription: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeLinkedIn: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeFacebook: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeGeneralNotes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeCompanyNotes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── HQ address ────────────────────────────────────────────────────────────
    HQAddress1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQAddress2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQCity: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQState: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQZip: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQPhone1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQPhone2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQPhoneExt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQEmail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQWebsite: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Unit fields (for partial sub-types that carry unit data) ──────────────
    UnitPhone: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitPhone2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitPhoneExt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitEmail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitStartedDate: Mapped[Optional[DateTime]] = mapped_column(DateTime, nullable=True)
    UnitAgreementDate: Mapped[Optional[DateTime]] = mapped_column(DateTime, nullable=True)
    UnitPOS: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitStoreId: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Misc ──────────────────────────────────────────────────────────────────
    Program: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    VerifiedUnit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    SourceId: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    SourceDate: Mapped[Optional[DateTime]] = mapped_column(DateTime, nullable=True)

    # ── Contacts snapshot ─────────────────────────────────────────────────────
    Contacts: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)

    record = relationship("Record", back_populates="partial_record")


# ── 4. FitPartialCandidateRecords ─────────────────────────────────────────────

class PartialCandidateRecord(Base):
    """
    One row per ExistingData candidate for partial_update records.
    Candidates may be Contact rows (contact_social sub-type) or Unit rows (phone_by_address etc.)
    Contains all columns present in PartialRecord plus candidate ranking metadata.
    """
    __tablename__ = f"{_P}PartialCandidateRecords"

    Id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    RecordId: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(f"{_P}Records.Id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    CandidateRank: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    IsSelectedMatch: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)

    # ── Sub-type label ────────────────────────────────────────────────────────
    SubType: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Live DB identity ──────────────────────────────────────────────────────
    ContactId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    UnitId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    FranchiseeId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    FranchiseeOfficeId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # ── Candidate snapshot ────────────────────────────────────────────────────
    Fruns: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    BrandName: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeCompany: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    CompanyName: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Unit address ──────────────────────────────────────────────────────────
    UnitCompanyName: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    Address1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    Address2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    City: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    State: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    Zip: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    Zip4: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Contact fields ────────────────────────────────────────────────────────
    ContactName: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ContactPhone1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ContactPhone2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ContactPhoneExt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ContactEmail1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ContactEmail2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ContactTitle: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ContactLinkedIn: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ContactFacebook: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ContactHomeAddressId: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # ── Franchisee / HQ fields ────────────────────────────────────────────────
    FranchiseePhone1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseePhone2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeExt1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeEmail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeWebsite: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeDescription: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeLinkedIn: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeFacebook: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeGeneralNotes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    FranchiseeCompanyNotes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── HQ address ────────────────────────────────────────────────────────────
    HQAddress1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQAddress2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQCity: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQState: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQZip: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQPhone1: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQPhone2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQPhoneExt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQEmail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    HQWebsite: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Unit fields (for partial sub-types that carry unit data) ──────────────
    UnitPhone: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitPhone2: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitPhoneExt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitEmail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitStartedDate: Mapped[Optional[DateTime]] = mapped_column(DateTime, nullable=True)
    UnitAgreementDate: Mapped[Optional[DateTime]] = mapped_column(DateTime, nullable=True)
    UnitPOS: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    UnitStoreId: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Misc ──────────────────────────────────────────────────────────────────
    Program: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    VerifiedUnit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    SourceId: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    SourceDate: Mapped[Optional[DateTime]] = mapped_column(DateTime, nullable=True)

    # ── Contacts snapshot ─────────────────────────────────────────────────────
    Contacts: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)

    record = relationship("Record", back_populates="partial_candidates")

