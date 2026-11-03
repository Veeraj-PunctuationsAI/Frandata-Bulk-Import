"""app/schemas/audit.py"""
from __future__ import annotations
from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, Field


class ChangeLogResponse(BaseModel):
    Id: int
    RecordId: str = ""
    FranchiseeId: Optional[int] = None
    ProjectId: Optional[str] = Field(None, validation_alias="project_uuid")
    Action: str
    EntityType: Optional[str] = None
    EntityId: Optional[int] = None
    BrandName: Optional[str] = None
    Fruns: Optional[int] = None
    Address: Optional[str] = None
    MatchType: Optional[str] = None
    ConfidenceScore: Optional[float] = None
    Trigger: str = "manual"
    UserId: Optional[str] = None
    UserEmail: Optional[str] = None
    UserName: Optional[str] = None
    UserRole: Optional[str] = None
    Changes: Optional[list] = None
    EditsMade: bool = False
    RejectionReason: Optional[str] = None
    SnapshotBefore: Optional[dict] = None
    SnapshotAfter: Optional[dict] = None
    Timestamp: datetime

    model_config = {"from_attributes": True}


class ChangeLogListResponse(BaseModel):
    Items: list[ChangeLogResponse]
    Total: int
    Skip: int
    Limit: int


class SystemSettingResponse(BaseModel):
    Id: int
    SettingKey: str
    SettingValue: str
    DataType: str
    Description: Optional[str]
    UpdatedAt: datetime

    model_config = {"from_attributes": True}


class SystemSettingUpdate(BaseModel):
    SettingValue: str


class DashboardStats(BaseModel):
    TotalBatches: int
    OpenProjects: int
    RangeFrom: Optional[str] = None
    RangeTo: Optional[str] = None
    RecentBatches: list[Any]
    
class LiveUnitContactRow(BaseModel):
    BrandName: str
    Fruns: int
    UnitEmailCount: int
    UnitPhoneCount: int


class LiveUnitContactListResponse(BaseModel):
    Items: list[LiveUnitContactRow]
    Total: int
    Skip: int
    Limit: int


class MatchTypeBreakdown(BaseModel):
    MatchType: str
    Count: int


class OutcomeBreakdown(BaseModel):
    Outcome: str
    Count: int


class WeeklyThroughput(BaseModel):
    Week: str
    Submitted: int
    Approved: int
    Rejected: int
    Pending: int


class HardFallbackRow(BaseModel):
    BrandName: str
    FallbackCount: int
    Total: int


class ReportData(BaseModel):
    LiveUnitContacts: list[LiveUnitContactRow]
    MatchTypeBreakdown: list[MatchTypeBreakdown]
    OutcomeBreakdown: list[OutcomeBreakdown]
    WeeklyThroughput: list[WeeklyThroughput]
    HardFallbackRows: list[HardFallbackRow]
    TotalBrands: int
    TotalRecords: int
    TotalPending: int
    TotalApproved: int
    TotalRejected: int
    TotalProjects: int


class YearWiseReportRow(BaseModel):
    EntityType: str
    Action: str
    EventYear: int
    Count: int


class YearWiseReportResponse(BaseModel):
    Items: list[YearWiseReportRow]


class SystemLogResponse(BaseModel):
    Id: int
    Level: str
    Service: str
    EventType: str
    Message: str
    Details: Optional[dict] = None
    ProjectId: Optional[int] = None
    TaskId: Optional[str] = None
    UserId: Optional[str] = None
    DurationMs: Optional[int] = None
    Timestamp: datetime

    model_config = {"from_attributes": True}


class SystemLogListResponse(BaseModel):
    Items: list[SystemLogResponse]
    Total: int
    Skip: int
    Limit: int

