"""app/schemas/project.py"""
from __future__ import annotations
from datetime import datetime
from typing import Any, Optional, Union
from pydantic import BaseModel, Field
from app.models.project import FileType, PartialUpdateSubType, ProjectStatus
from app.enums import ContactField
from app.schemas.record_types import (
    UnitRecordSchema, PartialRecordSchema,
    UnitCandidateRecordSchema, PartialCandidateRecordSchema,
)


class AnalyzeResponse(BaseModel):
    ProjectId:  str
    FileName:   str
    FileType:   Any
    SubType:    Optional[str] = None
    SheetName:  Optional[str] = None
    Warnings:   list[str] = []


class ProcessRequest(BaseModel):
    ProjectId:  str
    SheetName:  Optional[str] = None


class ProjectResponse(BaseModel):
    Id: int
    ProjectId: str
    TaskId: Optional[str] = None
    FileName: str
    FileType: FileType
    SubType: Optional[str] = None
    Status: ProjectStatus
    TotalRows: int
    ProcessedRows: int
    ApprovedCount: int
    PendingCount: int
    RejectedCount: int
    AppliedCount: int = 0
    ArchivedCount: int = 0
    EditedCount: int
    NeedReview: int = 0
    NewRecords: int = 0
    ErrorMessage: Optional[str]
    SheetName: Optional[str] = None
    CreatedAt: datetime
    CompletedAt: Optional[datetime]
    totalRecords: Optional[int] = None

    model_config = {"from_attributes": True}


class ProjectListResponse(BaseModel):
    Items: list[ProjectResponse]
    Total: int
    Skip: int
    Limit: int


class RecordResponse(BaseModel):
    Id: int
    ProjectId: str = Field(validation_alias="project_uuid")
    ProjectName: Optional[str] = None
    RowNumber: int
    MatchType: Optional[str] = Field(None, validation_alias="match_type_str")
    Outcome: Optional[str] = Field(None, validation_alias="outcome_str")
    ConfidenceScore: Optional[float]
    MatchedFranchiseeId: Optional[int]
    MatchedUnitId: Optional[int] = None
    IncomingData: Optional[Any] = None
    ExistingData: Optional[Any] = None
    MatchDetail: Optional[dict[str, Any]] = None
    AiReasoning: Optional[list] = None
    ReviewStatus: Optional[str] = Field(None, validation_alias="review_status_str")
    ReviewedBy: Optional[str]
    ReviewedAt: Optional[datetime]
    RejectionReason: Optional[str]
    EditedData: Optional[dict[str, Any]]
    SubType: Optional[str] = None

    model_config = {"from_attributes": True, "populate_by_name": True}

    @classmethod
    def model_validate(cls, obj, **kwargs):
        if not isinstance(obj, dict) and hasattr(obj, "FileTypeId"):
            ft_id = obj.FileTypeId

            # ── IncomingData: validate child ORM row through typed schema ──
            incoming = None
            if ft_id in (1, 2):
                ur = getattr(obj, "unit_record", None)
                if ur:
                    incoming = UnitRecordSchema.model_validate(ur)
            elif ft_id == 3:
                pr = getattr(obj, "partial_record", None)
                if pr:
                    incoming = PartialRecordSchema.model_validate(pr)

            # ── ExistingData ──────────────────────────────────────────────────────────────
            existing = []
            if ft_id in (1, 2):
                cands = getattr(obj, "unit_candidates", None) or []
                if cands:
                    existing = [
                        c if isinstance(c, dict) else {
                            k: getattr(c, k, None)
                            for k in c.__table__.columns.keys()
                            if k not in ("Id", "RecordId")
                        }
                        for c in cands
                    ]
            elif ft_id == 3:
                cands = getattr(obj, "partial_candidates", None) or []
                if cands:
                    existing = [
                        c if isinstance(c, dict) else {
                            k: getattr(c, k, None)
                            for k in c.__table__.columns.keys()
                            if k not in ("Id", "RecordId")
                        }
                        for c in cands
                    ]

            res = {
                "Id": obj.Id,
                "ProjectId": obj.project_uuid,
                "ProjectName": obj.ProjectName,
                "RowNumber": obj.RowNumber,
                "MatchType": obj.match_type_str,
                "Outcome": obj.outcome_str,
                "ConfidenceScore": obj.ConfidenceScore,
                "MatchedFranchiseeId": obj.MatchedFranchiseeId,
                "MatchedUnitId": obj.MatchedUnitId,
                "IncomingData": incoming,
                "ExistingData": existing,
                "MatchDetail": obj.MatchDetail,
                "AiReasoning": obj.AiReasoning,
                "ReviewStatus": obj.review_status_str,
                "ReviewedBy": obj.ReviewedBy,
                "ReviewedAt": obj.ReviewedAt,
                "RejectionReason": obj.RejectionReason,
                "EditedData": getattr(obj, "EditedData", None),
                "SubType": getattr(obj.project, "SubType", None) if hasattr(obj, "project") and obj.project else None,
            }
            return super().model_validate(res, **kwargs)
        return super().model_validate(obj, **kwargs)





def serialize_orm_to_dict(obj, columns_to_skip=("Id", "RecordId")) -> dict[str, Any]:
    """Serialize any ORM record dynamically into a dict keeping original keys."""
    if not obj:
        return {}
    from sqlalchemy import inspect
    mapper = inspect(obj.__class__)
    res = {}
    for col in mapper.attrs.keys():
        if col in columns_to_skip:
            continue
        val = getattr(obj, col)
        if val is not None:
            if isinstance(val, datetime):
                res[col] = val.isoformat()
            else:
                res[col] = val
    return res


def serialize_candidates_to_list(candidates) -> list[dict[str, Any]]:
    """Serialize a list of candidate ORM records dynamically."""
    res = []
    for c in candidates:
        cand_dict = serialize_orm_to_dict(c, columns_to_skip=("Id", "RecordId", "CandidateRank", "IsSelectedMatch"))
        if getattr(c, "IsSelectedMatch", 0) == 1 and getattr(c, "UnitId", None) is not None:
            cand_dict["_matched_unit_id"] = c.UnitId
        res.append(cand_dict)
    return res


def extract_dict_to_orm_attrs(incoming: dict, model) -> dict[str, Any]:
    """Dynamically map an incoming JSON dict to camelCase SQLAlchemy columns."""
    from sqlalchemy import inspect
    mapper = inspect(model)
    res = {}
    col_map = {col.lower().replace("_", ""): col for col in mapper.attrs.keys()}
    for k, v in incoming.items():
        norm_key = k.lower().replace("_", "")
        col_name = col_map.get(norm_key)
        if col_name and col_name not in ("Id", "RecordId"):
            res[col_name] = v
    return res



class ReviewQueueResponse(BaseModel):
    Items: list[RecordResponse]
    Total: int
    Pending: int
    Skip: int
    Limit: int


class RecordsListResponse(BaseModel):
    Items: list[RecordResponse]
    Total: int
    Skip: int
    Limit: int


class ReviewRecordRequest(BaseModel):
    ReviewStatus: str
    EditedData: Optional[dict] = None
    RejectionReason: Optional[str] = None
    NewOutcome: Optional[str] = None
    NewMatchedFranchiseeId: Optional[int] = None
    SelectedCandidateUnitId: Optional[int] = None
    DeletedCandidateIds: Optional[list[int]] = None


class BulkReviewRequest(BaseModel):
    RecordIds: list[int]
    ReviewStatus: str
    RejectionReason: Optional[str] = None


class ApplyProjectRequest(BaseModel):
    RecordIds: Optional[list[int]] = None
    Outcomes: Optional[list[str]] = None
    MatchTypes: Optional[list[str]] = None
    Brands: Optional[list[str]] = None
    ScoreFilters: Optional[list[str]] = None  # "<signal>:<op>:<value>"


class ApplyProjectResponse(BaseModel):
    ProjectId: str
    TaskId: Optional[str] = None
    Message: str
    Summary: Optional[dict] = None


class TaskProgressMeta(BaseModel):
    Current: int = 0
    Total: int = 0
    Percent: int = 0
    Stage: Optional[str] = None

    model_config = {"populate_by_name": True}

    @classmethod
    def model_validate(cls, obj, **kwargs):
        if isinstance(obj, dict):
            obj = {k.capitalize(): v for k, v in obj.items()}
        return super().model_validate(obj, **kwargs)


class TaskStatusResponse(BaseModel):
    TaskId: str
    Status: str
    Progress: Optional[TaskProgressMeta] = None
    Result: Optional[Any] = None
    Error: Optional[str] = None


class ActiveTaskResponse(BaseModel):
    Id: str
    TaskType: str
    ProjectId: Optional[str] = None
    BrandName: Optional[str] = None
    FileName: Optional[str] = None
    Status: str
    ProgressCurrent: int
    ProgressTotal: int

    model_config = {"from_attributes": True}
