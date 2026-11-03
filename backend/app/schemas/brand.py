"""app/schemas/brand.py"""
from __future__ import annotations
from datetime import datetime
from typing import Optional
from pydantic import BaseModel
from app.enums import FileType as _FileType, ProjectStatus


class BrandResponse(BaseModel):
    Id: int
    BrandName: str
    Fruns: Optional[int] = None
    FileType: Optional[_FileType] = None
    ProjectId: Optional[str] = None
    ProjectName: Optional[str] = None

    TotalRows: int
    ExactMatches: int
    NormalizedMatches: int
    FuzzyMatches: int
    AiResolved: int
    NeedReview: int
    NewRecords: int

    ApprovedCount: int
    PendingCount: int
    RejectedCount: int
    AppliedCount: int = 0
    EditedCount: int

    ImportCount: int

    ScheduledDeleteAt: Optional[datetime] = None
    CreatedAt: datetime
    UpdatedAt: datetime

    model_config = {"from_attributes": True}


class BrandListResponse(BaseModel):
    Items: Optional[list[BrandResponse]]= []
    Total: int
    Skip: int
    Limit: int


class BrandProjectResponse(BaseModel):
    Id: int
    ProjectId: str
    FileName: Optional[str] = None
    Count: int

