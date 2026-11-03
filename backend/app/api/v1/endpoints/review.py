"""app/api/v1/endpoints/review.py"""
from __future__ import annotations
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from sqlalchemy import and_, func, select, update
from app.core.dependencies import get_current_user, require_reviewer
from app.db import crud_project
from app.db.session import get_db
from app.models.project import Record, MatchType, ReviewStatus
from app.models.user import User
from app.schemas.project import (
    BulkReviewRequest, RecordResponse, ReviewQueueResponse, ReviewRecordRequest,
)
from app.db.id_maps import MATCH_TYPE_IDS, REVIEW_STATUS_IDS, _val

router = APIRouter(prefix="/review", tags=["Review Queue"])


@router.get("/{project_id}/queue", response_model=ReviewQueueResponse)
async def get_review_queue(
    project_id: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    match_type: MatchType | None = None,
    review_status: ReviewStatus | None = ReviewStatus.pending,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
):
    records, total = crud_project.list_records_for_review(
        db, project_id=project_id, match_type=match_type,
        review_status=review_status, skip=skip, limit=limit,
    )
    pending = crud_project.get_pending_count(db, project_id)
    return ReviewQueueResponse(
        Items=[RecordResponse.model_validate(r) for r in records],
        Total=total,
        Pending=pending,
        Skip=skip,
        Limit=limit,
    )


@router.get("/records/{record_id}", response_model=RecordResponse)
async def get_record(
    record_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    record = crud_project.get_record(db, record_id)
    if not record:
        raise HTTPException(status_code=404, detail="Record not found.")
    return RecordResponse.model_validate(record)


@router.patch("/records/{record_id}", response_model=RecordResponse)
async def review_record(
    record_id: int,
    payload: ReviewRecordRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
):
    if record_id < 0:
        updated = crud_project.review_db_only_record(
            db=db,
            record_id=record_id,
            reviewer_id=current_user.Id,
            review_status=payload.ReviewStatus,
            deleted_candidate_ids=payload.DeletedCandidateIds,
            user=current_user,
        )
        if updated and updated.ProjectId:
            crud_project.recalculate_project_status(db, updated.ProjectId)
        db.commit()
        return RecordResponse.model_validate(updated)

    record = crud_project.get_record(db, record_id)
    if not record:
        raise HTTPException(status_code=404, detail="Record not found.")

    updated = crud_project.review_record(
        db, record_id=record_id, reviewer_id=current_user.Id,
        review_status=payload.ReviewStatus, edited_data=payload.EditedData,
        rejection_reason=payload.RejectionReason,
        new_outcome=payload.NewOutcome,
        new_matched_franchisee_id=payload.NewMatchedFranchiseeId,
        clear_franchisee_id=(
            "NewMatchedFranchiseeId" in payload.model_fields_set
            and payload.NewMatchedFranchiseeId is None
        ),
        selected_candidate_unit_id=payload.SelectedCandidateUnitId,
        deleted_candidate_ids=payload.DeletedCandidateIds,
    )

    action = "rejected" if payload.ReviewStatus == ReviewStatus.rejected else (
        "edited-approved" if payload.EditedData else "approved"
    )
    from app.db.crud_logs import log_system_event
    log_system_event(
        db,
        level="INFO",
        service="web.review",
        event_type="human_review",
        message=f"Reviewer {current_user.Name} reviewed record {updated.Id} (action: {action})",
        details={
            "record_id": updated.Id,
            "action": action,
            "match_type": updated.match_type_str,
            "outcome": updated.outcome_str,
            "matched_unit_id": updated.MatchedUnitId,
            "matched_franchisee_id": updated.MatchedFranchiseeId,
        },
        user_id=current_user.Id
    )
    crud_project.recalculate_project_status(db, updated.ProjectId)
    db.commit()

    return RecordResponse.model_validate(updated)


