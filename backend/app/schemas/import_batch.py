"""
app/schemas/import_batch.py
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel

from app.models.import_batch import BatchStatus, FileType, MatchType, ReviewStatus


class BatchResponse(BaseModel):
    id: int
    batch_id: str
    file_name: str
    file_type: FileType
    status: BatchStatus
    total_rows: int
    processed_rows: int
    exact_matches: int
    normalized_matches: int
    fuzzy_matches: int
    ai_resolved: int
    need_review: int
    new_records: int
    approved_count: int
    rejected_count: int
    edited_count: int
    error_message: Optional[str]
    created_at: datetime
    completed_at: Optional[datetime]

    model_config = {"from_attributes": True}


class BatchListResponse(BaseModel):
    items: list[BatchResponse]
    total: int
    skip: int
    limit: int


class ImportRecordResponse(BaseModel):
    id: int
    batch_id: str
    row_number: int
    match_type: MatchType
    confidence_score: Optional[float]
    matched_franchisee_id: Optional[int]
    incoming_data: dict[str, Any]
    existing_data: Optional[dict[str, Any]]
    ai_reasoning: Optional[list]
    differences: Optional[list]
    review_status: ReviewStatus
    reviewed_by: Optional[str]
    reviewed_at: Optional[datetime]
    rejection_reason: Optional[str]
    edited_data: Optional[dict[str, Any]]
    is_locked: bool
    locked_by: Optional[str]

    model_config = {"from_attributes": True}


class ReviewRecordRequest(BaseModel):
    review_status: ReviewStatus            # approved | rejected
    edited_data: Optional[dict] = None    # only changed fields
    rejection_reason: Optional[str] = None


class BulkReviewRequest(BaseModel):
    """Approve or reject multiple record IDs at once."""
    record_ids: list[int]
    review_status: ReviewStatus
    rejection_reason: Optional[str] = None


class ReviewQueueResponse(BaseModel):
    items: list[ImportRecordResponse]
    total: int
    pending: int
    skip: int
    limit: int


class ApplyBatchResponse(BaseModel):
    batch_id: str
    task_id: str
    message: str


class TaskStatusResponse(BaseModel):
    task_id: str
    status: str            # PENDING | STARTED | SUCCESS | FAILURE | RETRY
    result: Optional[Any] = None
    error: Optional[str] = None
