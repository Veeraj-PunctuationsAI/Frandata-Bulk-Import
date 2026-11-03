"""app/api/v1/endpoints/brands.py"""
from __future__ import annotations
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.core.dependencies import get_current_user, require_reviewer, require_admin
from app.db import crud_brand
from app.db import crud_report
from app.db.session import get_db
from app.enums import FileType, MatchType, PartialUpdateSubType, ReviewStatus
from app.models.user import User
from app.db.id_maps import OUTCOME_LABELS, MATCH_TYPE_LABELS, REVIEW_STATUS_IDS, REVIEW_STATUS_LABELS, FILE_TYPE_IDS, _val
from app.schemas.brand import BrandListResponse, BrandResponse, BrandProjectResponse
from app.schemas.project import ApplyProjectResponse, RecordsListResponse, ApplyProjectRequest, ProjectResponse, RecordResponse

router = APIRouter(prefix="/brands", tags=["Brands"])


@router.get("/", response_model=BrandListResponse)
async def list_brands(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    file_type: FileType | None = Query(None),
    search: str | None = Query(None),
    sort_by: str = Query("BrandName"),
    sort_dir: str = Query("asc", pattern="^(asc|desc)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    db.execute(text("SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED"))
    brands, total = crud_brand.list_brands(
        db, skip=skip, limit=limit, file_type=file_type,
        search=search, sort_by=sort_by, sort_dir=sort_dir,
    )
    return BrandListResponse(Items=brands, Total=total, Skip=skip, Limit=limit)





@router.get("/{brand_name:path}/records", response_model=RecordsListResponse)
async def list_brand_records(
    brand_name: str,
    file_type: FileType | None = Query(None),
    sub_type: PartialUpdateSubType | None = Query(None),
    search: str | None = Query(None),
    search_field: str | None = Query(None, description="Field to search: company_name | contact_name | address"),
    match_type: str | None = Query(None),
    review_status: str | None = Query(None),
    exclude_approved: bool = Query(False),
    exclude_applied: bool = Query(False),
    outcome: str | None = Query(None),
    db_only: bool = Query(False),
    sort_by: str | None = Query(None, description="'address' to sort by incoming address1; omit for default outcome order"),
    sort_dir: str | None = Query(None, pattern="^(asc|desc)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    with_matched_franchisee_id: bool | None = Query(None, description="Filter existing_unit_new_franchisee by MatchedFranchiseeId presence"),
    score_filters: str | None = Query(None, description="Comma-separated '<signal>:<op>:<value>' score filters, e.g. 'addr:gte:90,contact:lt:50'"),
    skip_count: bool = Query(False, description="Skip COUNT query when total is not needed (e.g. export flows)"),
    db: Session = Depends(get_db),
    project_id: int | None = Query(None, description="Filter by project ID (for internal use)"),
    current_user: User = Depends(get_current_user),
):
    db.execute(text("SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED"))
    brand = crud_brand.get_brand(db, brand_name, file_type=file_type)
    if not brand:
        raise HTTPException(status_code=404, detail="Brand not found.")

    from app.db.crud_project import get_records_by_brand
    try:
        
        records, total = get_records_by_brand(
            db, brand_name=brand_name, file_type=file_type,
            sub_type=sub_type.value if sub_type else None,
            search=search, search_field=search_field,
            match_type=match_type, review_status=review_status, exclude_approved=exclude_approved, exclude_applied=exclude_applied,
            outcome=outcome, db_only=db_only, sort_by=sort_by, sort_dir=sort_dir, skip=skip, limit=limit,
            project_id=project_id,

            with_matched_franchisee_id=with_matched_franchisee_id,
            score_filters=score_filters,
            skip_count=skip_count,
            fruns=brand.Fruns,
            brand_id=brand.Id,
    )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    
    return RecordsListResponse(
        Items=[RecordResponse.model_validate(r) for r in records],
        Total=total,
        Skip=skip,
        Limit=limit,
    )


@router.delete("/{brand_name:path}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_brand(
    brand_name: str,
    file_type: FileType | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    deleted = crud_brand.delete_brand(db, brand_name, file_type=file_type)
    if not deleted:
        raise HTTPException(status_code=404, detail="Brand not found.")
    db.commit()


@router.post("/{brand_name:path}/complete")
async def complete_brand(
    brand_name: str,
    file_type: FileType | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
):
    brand = crud_brand.get_brand(db, brand_name, file_type=file_type)
    if not brand:
        raise HTTPException(status_code=404, detail="Brand not found.")

    try:
        completed_count = crud_brand.mark_brand_completed(db, brand_name, file_type=file_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"BrandName": brand_name, "FileType": file_type, "CompletedCount": completed_count}


@router.get("/{brand_name:path}/report")
async def download_brand_report(
    brand_name: str,
    file_type: FileType | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
):
    brand = crud_brand.get_brand(db, brand_name, file_type=file_type)
    if not brand:
        raise HTTPException(status_code=404, detail="Brand not found.")

    xlsx_bytes = crud_report.generate_brand_report(db, brand_name, file_type=file_type)
    safe = brand_name.replace("/", "_").replace("\\", "_")
    return StreamingResponse(
        iter([xlsx_bytes]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={safe}_report.xlsx"},
    )


@router.post("/{brand_name:path}/apply", response_model=ApplyProjectResponse)
async def apply_brand(
    brand_name: str,
    file_type: FileType | None = Query(None),
    body: Optional[ApplyProjectRequest] = None,
    sync: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
):
    brand = crud_brand.get_brand(db, brand_name, file_type=file_type)
    if not brand:
        raise HTTPException(status_code=404, detail="Brand not found.")

    record_ids = body.RecordIds if body else None
    outcomes = body.Outcomes if body else None
    match_types = body.MatchTypes if body else None
    score_filters = body.ScoreFilters if body else None
    from app.services.score_filters import parse_score_filters
    try:
        parse_score_filters(score_filters)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if sync:
        if not record_ids:
            raise HTTPException(
                status_code=400,
                detail="RecordIds must be provided when applying synchronously.",
            )

        from app.services.apply.batch import apply_brand_to_db
        summary = apply_brand_to_db(
            db, brand_name, current_user,
            file_type=file_type,
            record_ids=record_ids,
            outcomes=outcomes,
            match_types=match_types,
            score_filters=score_filters,
        )
        db.commit()
        return ApplyProjectResponse(
            ProjectId=brand_name,
            Message="Apply completed synchronously.",
            Summary=summary,
        )

    from app.tasks.import_tasks import apply_brand_task
    task = apply_brand_task.delay(
        brand_name=brand_name,
        triggered_by_id=current_user.Id,
        file_type_str=file_type.value if file_type else None,
        record_ids=record_ids,
        outcomes=outcomes,
        match_types=match_types,
        score_filters=score_filters,
    )
    return ApplyProjectResponse(
        ProjectId=brand_name, TaskId=task.id, Message="Brand apply job queued.",
    )


@router.get("/{brand_name:path}/outcome-stats")
async def get_brand_outcome_stats(
    brand_name: str,
    file_type: FileType | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.models.project import Record
    from sqlalchemy import select, func
    
    brand = crud_brand.get_brand(db, brand_name, file_type=file_type)
    if not brand:
        raise HTTPException(status_code=404, detail="Brand not found.")
        
    archived_id = REVIEW_STATUS_IDS[_val(ReviewStatus.archived)]
    stmt = (
        select(
            Record.OutcomeId,
            Record.MatchedFranchiseeId,
            Record.MatchTypeId,
            Record.ReviewStatusId,
            func.count(Record.Id)
        )
        .where(
            Record.BrandName == brand_name,
            Record.ReviewStatusId != archived_id,
        )
    )
    if file_type:
        stmt = stmt.where(Record.FileTypeId == FILE_TYPE_IDS.get(_val(file_type)))
        
    stmt = stmt.group_by(Record.OutcomeId, Record.MatchedFranchiseeId, Record.MatchTypeId, Record.ReviewStatusId)
    res = db.execute(stmt).all()
    
    stats = {}
    for outcome_id, matched_fid, match_type_id, review_status_id, count in res:
        outcome = OUTCOME_LABELS.get(outcome_id) if outcome_id else None
        match_type = MATCH_TYPE_LABELS.get(match_type_id) if match_type_id else None
        review_status = REVIEW_STATUS_LABELS.get(review_status_id) if review_status_id else None

        resolved_outcome = outcome
        if outcome == "existing_unit_new_franchisee" and matched_fid is not None:
            resolved_outcome = "existing_unit_transfer_franchisee"
        key = (resolved_outcome, match_type, review_status)
        stats[key] = stats.get(key, 0) + count

    return [
        {"Outcome": k[0], "MatchType": k[1], "ReviewStatus": k[2], "Count": count}
        for k, count in stats.items()
    ]


@router.get("/{brand_name:path}/projects", response_model=list[BrandProjectResponse])
async def get_brand_projects(
    brand_name: str,
    file_type: FileType | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    brand = crud_brand.get_brand(db, brand_name, file_type=file_type)
    if not brand:
        raise HTTPException(status_code=404, detail="Brand not found.")

    return crud_brand.get_brand_projects(db, brand_name=brand_name, file_type=file_type)


@router.get("/{brand_name:path}", response_model=BrandResponse)
async def get_brand(
    brand_name: str,
    file_type: FileType | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    db.execute(text("SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED"))
    brands, _ = crud_brand.list_brands(db, file_type=file_type, search=brand_name)
    brand = next((b for b in brands if b.BrandName == brand_name), None)
    if not brand:
        brand = crud_brand.get_brand(db, brand_name, file_type=file_type, with_counts=True)
    if not brand:
        raise HTTPException(status_code=404, detail="Brand not found.")
    return brand




