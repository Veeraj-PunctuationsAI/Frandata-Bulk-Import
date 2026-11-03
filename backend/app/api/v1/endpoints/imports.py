"""app/api/v1/endpoints/imports.py"""
from __future__ import annotations
import sys
import structlog
logger = structlog.get_logger(__name__)
import io
from typing import Optional
import uuid
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from celery.result import AsyncResult

from app.core.dependencies import get_current_user, require_uploader, require_admin
from app.db import crud_project
from app.db.crud_task import get_active_tasks_for_user, get_task, mark_task_terminal, touch_task
from app.db.session import get_db
from app.models.project import FileType, Project as ProjectModel, ProjectStatus, MatchType, ReviewStatus
from app.models.user import User
from app.db.id_maps import REVIEW_STATUS_IDS, MATCH_TYPE_IDS, OUTCOME_IDS, REVIEW_STATUS_LABELS, MATCH_TYPE_LABELS, OUTCOME_LABELS, _val
from app.schemas.project import (
    AnalyzeResponse, ApplyProjectResponse, ProcessRequest, ApplyProjectRequest,
    ProjectListResponse, ProjectResponse, RecordsListResponse, RecordResponse,
    TaskStatusResponse, ActiveTaskResponse, TaskProgressMeta,
)
from app.services.file_validator import get_template_columns, validate_columns_only
from app.services.storage import save_file
from app.enums import PartialUpdateSubType
from app.tasks.celery_app import celery_app

router = APIRouter(prefix="/imports", tags=["Imports"])


def is_task_actively_running(task_id: str) -> bool:
    """Helper to check if a task is actively running on any worker."""
    try:
        inspect = celery_app.control.inspect(timeout=1.0)
        active = inspect.active()
        if active:
            for worker, tasks in active.items():
                for t in tasks:
                    if t.get("id") == task_id:
                        return True
    except Exception as exc:
        logger.error("is_task_actively_running.failed", error=str(exc))
    return False


@router.post("/analyze", response_model=AnalyzeResponse, status_code=status.HTTP_200_OK)
async def analyze_file(
    file: UploadFile = File(...),
    file_type: FileType = Form(...),
    sheet_name: str | None = Form(None),
    sub_type: PartialUpdateSubType | None = Form(None),
    group_by_hq_phone: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_uploader),
):
    
    is_exists = crud_project.check_file_exists_by_filetype_and_sub_type(db, file.filename, file_type, sub_type=sub_type)
    if is_exists:
        raise HTTPException(status_code=400, detail=f"File with name '{file.filename}' and type '{file_type.value}' already exists. Please rename the file or choose a different type.")
    
    
    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    

    if file_type == FileType.partial_update and sub_type is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "sub_type is required for partial-update file type.",
                    "errors": ["Provide sub_type (e.g. list1_phone_by_address, list2_phone_by_unit_id, …)"],
                    "warnings": []},
        )

    validation = validate_columns_only(
        file_bytes, file.filename, file_type,
        sub_type=sub_type, sheet_name=sheet_name,
    )

    if not validation.is_valid:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "File validation failed.", "errors": validation.errors, "warnings": validation.warnings},
        )

    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    project_id = f"PROJ-{ts}-{uuid.uuid4().hex[:6].upper()}"
    safe_name = f"{project_id}_{file.filename}"
    file_path = save_file(file_bytes, safe_name)

    sub_type_value = sub_type.value if sub_type else None
    crud_project.create_project(
        db, project_id=project_id, file_name=file.filename, file_type=file_type,
        uploaded_by=current_user.Id, file_path=file_path, status=ProjectStatus.uploaded,
        sub_type=sub_type_value, sheet_name=sheet_name,
        # HQ-phone grouping only applies to unit_address files; ignored otherwise.
        project_settings=(
            {"group_by_hq_phone": True}
            if group_by_hq_phone and file_type == FileType.unit_address else None
        ),
    )
    db.commit()

    return AnalyzeResponse(
        ProjectId=project_id,
        FileName=file.filename,
        FileType=file_type,
        SubType=sub_type_value,
        SheetName=sheet_name,
        Warnings=validation.warnings,
    )


@router.get("/template")
def download_import_template(
    file_type: FileType = Query(...),
    sub_type: PartialUpdateSubType | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    """Empty .xlsx with the header row accepted for the import type (Fruns, BrandName first, then required, then optional)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    if file_type == FileType.partial_update and sub_type is None:
        raise HTTPException(status_code=422, detail="sub_type is required for partial-update templates.")

    required, optional = get_template_columns(file_type, sub_type)
    wb = Workbook()
    ws = wb.active
    ws.title = "Template"
    req_fill = PatternFill("solid", fgColor="105395")
    opt_fill = PatternFill("solid", fgColor="E5E7EB")
    columns = required + optional
    # Fruns then BrandName lead every sheet that accepts them; the rest keep required-then-optional order.
    lead = [c for c in ("Fruns", "BrandName") if c in columns]
    columns = lead + [c for c in columns if c not in lead]
    for i, name in enumerate(columns, start=1):
        is_req = name in required
        cell = ws.cell(row=1, column=i, value=name)
        cell.fill = req_fill if is_req else opt_fill
        cell.font = Font(bold=True, color="FFFFFF" if is_req else "111827")
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = max(14, len(name) + 4)
    ws.freeze_panes = "A2"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    name = f"{file_type.value}{'_' + sub_type.value if sub_type else ''}_template.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/process", status_code=status.HTTP_202_ACCEPTED)
async def process_import(
    body: ProcessRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_uploader),
):
    project = crud_project.get_project(db, body.ProjectId)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")
    if project.Status != ProjectStatus.uploaded:
        raise HTTPException(status_code=400, detail=f"Project is in '{project.Status.value}' state. Expected 'uploaded'.")

    from app.db.crud_audit import get_setting_typed
    fuzzy_threshold = get_setting_typed(db, "fuzzy_match_threshold", 95.0)

    if body.SheetName:
        project.SheetName = body.SheetName
    crud_project.update_project_status(db, project.Id, ProjectStatus.processing)
    db.commit()

    from app.tasks.import_tasks import process_project
    task = process_project.delay(
        project_id=body.ProjectId,
        file_path=project.FilePath,
        file_type_str=project.FileType.value,
        uploaded_by_id=current_user.Id,
        fuzzy_threshold=float(fuzzy_threshold),
        sheet_name=body.SheetName,
    )

    return {"Message": "Import started", "TaskId": task.id, "ProjectId": body.ProjectId}


@router.get("/tasks/active", response_model=list[ActiveTaskResponse])
async def get_active_tasks(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tasks = get_active_tasks_for_user(db, current_user.Id)
    active_tasks = []
    
    for t in tasks:
        result = AsyncResult(t.Id, app=celery_app)
        if t.Status in ("STARTED", "PROGRESS") and result.status in ("STARTED", "PROGRESS"):
            t.UpdatedAt = datetime.now(timezone.utc)
            db.commit()

        updated_at = t.UpdatedAt
        if updated_at.tzinfo is None:
            updated_at = updated_at.replace(tzinfo=timezone.utc)
        is_timed_out = False
        if t.Status in ("STARTED", "PROGRESS"):
            if result.status in ("STARTED", "PROGRESS"):
                is_timed_out = False
            else:
                time_timed_out = updated_at < datetime.now(timezone.utc) - timedelta(minutes=30)
                if time_timed_out:
                    if is_task_actively_running(t.Id):
                        touch_task(db, t.Id)
                        db.commit()
                        is_timed_out = False
                    else:
                        is_timed_out = True

        if result.status in ("SUCCESS", "FAILURE", "REVOKED"):
            status_map = {
                "SUCCESS": "SUCCESS",
                "FAILURE": "FAILURE",
                "REVOKED": "FAILURE"
            }
            db_status = status_map.get(result.status, "FAILURE")
            err_msg = str(result.info) if result.failed() else None
            mark_task_terminal(db, t.Id, status=db_status, error_message=err_msg)
            if t.ProjectId and db_status == "FAILURE":
                project = crud_project.get_project(db, t.ProjectId)
                if project and project.Status == ProjectStatus.processing:
                    crud_project.update_project_status(
                        db, project.Id, ProjectStatus.failed,
                        error_message=err_msg or "Background task failed."
                    )
            db.commit()
        elif is_timed_out and t.Status in ("STARTED", "PROGRESS"):
            # Self-healing for orphaned tasks
            logger.warning(
                "import.task_timeout_self_healing",
                task_id=t.Id,
                project_id=t.ProjectId,
                last_updated_at=str(t.UpdatedAt),
                timeout_minutes=30,
            )
            try:
                sig = "SIGTERM" if sys.platform == "win32" else "SIGKILL"
                celery_app.control.revoke(t.Id, terminate=True, signal=sig)
            except Exception:
                pass
            mark_task_terminal(db, t.Id, status="FAILURE", error_message="Task orphaned (worker restarted or crashed or timed out).")
            if t.ProjectId:
                project = crud_project.get_project(db, t.ProjectId)
                if project and project.Status == ProjectStatus.processing:
                    crud_project.update_project_status(
                        db, project.Id, ProjectStatus.failed,
                        error_message="Import task orphaned (worker restarted or crashed or timed out)."
                    )
            db.commit()
        else:
            active_tasks.append(t)
            
    return active_tasks


@router.get("/tasks/{task_id}/status", response_model=TaskStatusResponse)
async def get_task_status(
    task_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = AsyncResult(task_id, app=celery_app)
    progress = None
    
    # Priority 1: Use Celery's result backend (Redis) for active tasks
    # This avoids hitting SQL Server during high-frequency polling
    if result.status in ("STARTED", "PROGRESS") and isinstance(result.info, dict):
        try:
            progress = TaskProgressMeta.model_validate(result.info)
            if progress:
                # If we have valid progress from Redis, return immediately
                return TaskStatusResponse(
                    TaskId=task_id,
                    Status=result.status,
                    Progress=progress,
                )
        except Exception:
            pass

    # Priority 2: Fallback to SQL Server for terminal records or if Redis is empty
    db_task = get_task(db, task_id)
    if progress is None and db_task is not None:
        try:
            percent = 0
            if db_task.ProgressTotal > 0:
                percent = int((db_task.ProgressCurrent / db_task.ProgressTotal) * 100)
            progress = TaskProgressMeta(
                Current=db_task.ProgressCurrent,
                Total=db_task.ProgressTotal,
                Percent=percent,
                Stage=db_task.Status if db_task.Status not in ("PENDING", "STARTED", "SUCCESS", "FAILURE", "PROGRESS") else None
            )
        except Exception:
            pass

    # Optimization: Only commit update to SQL Server if it's really needed
    # Check for timeout on active tasks (e.g., 10 minutes)
    is_timed_out = False
    if db_task and db_task.Status in ("STARTED", "PROGRESS"):
        if result.status in ("STARTED", "PROGRESS"):
            is_timed_out = False
        else:
            updated_at = db_task.UpdatedAt
            if updated_at.tzinfo is None:
                updated_at = updated_at.replace(tzinfo=timezone.utc)
            time_timed_out = updated_at < datetime.now(timezone.utc) - timedelta(minutes=10)
            if time_timed_out:
                if is_task_actively_running(task_id):
                    touch_task(db, task_id)
                    db.commit()
                    is_timed_out = False
                else:
                    is_timed_out = True

    # Self-healing: if the task is terminal in Celery, but active in DB, mark it terminal in DB
    if result.status in ("SUCCESS", "FAILURE", "REVOKED"):
        if db_task and db_task.Status in ("PENDING", "STARTED", "PROGRESS"):
            status_map = {
                "SUCCESS": "SUCCESS",
                "FAILURE": "FAILURE",
                "REVOKED": "FAILURE"
            }
            db_status = status_map.get(result.status, "FAILURE")
            err_msg = str(result.info) if result.failed() else None
            mark_task_terminal(db, task_id, status=db_status, error_message=err_msg)
            if db_task.ProjectId and db_status == "FAILURE":
                project = crud_project.get_project(db, db_task.ProjectId)
                if project and project.Status == ProjectStatus.processing:
                    crud_project.update_project_status(
                        db, project.Id, ProjectStatus.failed,
                        error_message=err_msg or "Background task failed."
                    )
            db.commit()
            db_task = get_task(db, task_id)
    elif is_timed_out:
        if db_task and db_task.Status in ("STARTED", "PROGRESS"):
            logger.warning(
                "import.task_timeout_self_healing",
                task_id=task_id,
                project_id=db_task.ProjectId,
                last_updated_at=str(db_task.UpdatedAt),
                timeout_minutes=10,
            )
            try:
                sig = "SIGTERM" if sys.platform == "win32" else "SIGKILL"
                celery_app.control.revoke(task_id, terminate=True, signal=sig)
            except Exception:
                pass
            mark_task_terminal(db, task_id, status="FAILURE", error_message="Task orphaned (worker restarted or crashed or timed out).")
            if db_task.ProjectId:
                project = crud_project.get_project(db, db_task.ProjectId)
                if project and project.Status == ProjectStatus.processing:
                    crud_project.update_project_status(
                        db, project.Id, ProjectStatus.failed,
                        error_message="Import task orphaned (worker restarted or crashed or timed out)."
                    )
            db.commit()
            db_task = get_task(db, task_id)

    task_status = db_task.Status if db_task else result.status

    return TaskStatusResponse(
        TaskId=task_id,
        Status=task_status,
        Progress=progress,
        Result=result.result if result.successful() else None,
        Error=str(result.info) if result.failed() else None,
    )


@router.get("/", response_model=ProjectListResponse)
async def list_projects(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    status_filter: ProjectStatus | None = Query(None, alias="status"),
    file_type: FileType | None = Query(None),
    search: str | None = Query(None),
    sort_by: str | None = Query(None),
    sort_dir: str | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.models.user import UserRole
    uploaded_by = None
    if current_user.Role == UserRole.uploader:
        uploaded_by = current_user.Id

    projects, total = crud_project.list_projects(
        db, skip=skip, limit=limit, uploaded_by=uploaded_by,
        status=status_filter, file_type=file_type, search=search,
        sort_by=sort_by, sort_dir=sort_dir,
    )
    return ProjectListResponse(Items=projects, Total=total, Skip=skip, Limit=limit)


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = crud_project.get_project_with_counts(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")
    return project


@router.delete("/{project_id}", status_code=status.HTTP_202_ACCEPTED)
async def delete_project(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """
    Kick off a background deletion of the project and all its records.

    Returns 202 Accepted immediately with a TaskId that the caller can use
    to stream progress via GET /{project_id}/delete-progress?task_id=<TaskId>.
    """
    from app.tasks.import_tasks import delete_project_task
    from app.db.crud_task import upsert_task

    project = crud_project.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")
    task_id = str(uuid.uuid4())
    upsert_task(
        db,
        task_id=task_id,
        user_id=current_user.Id,
        task_type="delete",
        project_id=project_id,
        file_name=project.FileName,
        status="PENDING",
    )
    db.commit()

    delete_project_task.apply_async(
        kwargs={
            "project_id": project_id,
            "triggered_by_id": current_user.Id,
        },
        task_id=task_id,
        queue="import",
    )

    logger.info(
        "delete_project.dispatched",
        project_id=project_id,
        task_id=task_id,
        triggered_by=current_user.Id,
    )
    return {"TaskId": task_id, "ProjectId": project_id, "Message": "Delete task started."}



@router.post("/{project_id}/cancel")
async def cancel_project_import(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = crud_project.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")

    from app.models.task import CeleryTask
    from app.db.crud_task import mark_task_terminal
    from sqlalchemy import select
    import sys

    # Fetch active tasks for this project
    stmt = select(CeleryTask).where(
        CeleryTask.ProjectId == project_id,
        CeleryTask.Status.in_(["PENDING", "STARTED", "PROGRESS"])
    )
    tasks = db.execute(stmt).scalars().all()

    sig = "SIGTERM" if sys.platform == "win32" else "SIGKILL"
    for t in tasks:
        try:
            celery_app.control.revoke(t.Id, terminate=True, signal=sig)
        except Exception as exc:
            logger.error("cancel_project_import.revoke_failed", task_id=t.Id, error=str(exc))
        mark_task_terminal(db, t.Id, status="FAILURE", error_message="Stopped by user")

    crud_project.update_project_status(db, project.Id, ProjectStatus.failed, error_message="Stopped by user", updated_by=current_user.Id)
    db.commit()
    return {"message": "Project import process has been stopped and marked as failed."}


def _validate_score_filters(raw) -> None:
    from app.services.score_filters import parse_score_filters
    try:
        parse_score_filters(raw)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{project_id}/records", response_model=RecordsListResponse)
async def list_project_records(
    project_id: str,
    search: str | None = Query(None),
    search_field: str | None = Query(None, description="Field to search: brand_name | company_name | contact_name | address"),
    match_type: str | None = Query(None),
    review_status: str | None = Query(None),
    exclude_approved: bool = Query(False),
    exclude_applied: bool = Query(False),
    outcome: str | None = Query(None),
    db_only: bool = Query(False),
    brand_name: str | None = Query(None),
    fruns: int | None = Query(None),
    sort_by: str | None = Query(None),
    sort_dir: str | None = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1),
    with_matched_franchisee_id: bool | None = Query(None, description="Filter existing_unit_new_franchisee by MatchedFranchiseeId presence"),
    score_filters: str | None = Query(None, description="Comma-separated '<signal>:<op>:<value>' score filters, e.g. 'addr:gte:90,contact:lt:50'"),
    skip_count: bool = Query(False, description="Skip COUNT query when total is not needed (e.g. export flows)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = crud_project.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")
    _validate_score_filters(score_filters)

    records, total = crud_project.get_records(
        db, project_id=project_id, search=search, search_field=search_field,
        match_type=match_type, review_status=review_status, exclude_approved=exclude_approved, exclude_applied=exclude_applied,
        outcome=outcome,
        db_only=db_only, file_type=project.FileType, sort_by=sort_by, sort_dir=sort_dir, skip=skip, limit=limit,
        brand_name=brand_name, fruns=fruns, with_matched_franchisee_id=with_matched_franchisee_id,
        project=project,
        skip_count=skip_count,
        score_filters=score_filters,
    )
    return RecordsListResponse(
        Items=[RecordResponse.model_validate(r) for r in records],
        Total=total,
        Skip=skip,
        Limit=limit,
    )


@router.post("/{project_id}/apply", response_model=ApplyProjectResponse)
async def apply_project(
    project_id: str,
    body: Optional[ApplyProjectRequest] = None,
    sync: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_uploader),
):
    from app.models.user import UserRole
    if current_user.Role == UserRole.uploader:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Uploaders cannot apply projects.")

    project = crud_project.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")
    if project.Status not in (ProjectStatus.review, ProjectStatus.completed, ProjectStatus.failed):
        raise HTTPException(status_code=400, detail=f"Project is in '{project.Status.value}' state. Cannot apply yet.")
    
    record_ids = body.RecordIds if body else None
    outcomes = body.Outcomes if body else None
    match_types = body.MatchTypes if body else None
    brands = body.Brands if body else None
    score_filters = body.ScoreFilters if body else None
    _validate_score_filters(score_filters)

    if sync:
        if not record_ids:
            raise HTTPException(
                status_code=400,
                detail="RecordIds must be provided when applying synchronously.",
            )

        from app.services.apply.batch import apply_batch_to_db
        summary = apply_batch_to_db(
            db, project_id, current_user,
            record_ids=record_ids, outcomes=outcomes, match_types=match_types, brands=brands,
            score_filters=score_filters,
        )
        db.commit()
        return ApplyProjectResponse(
            ProjectId=project_id,
            Message="Apply completed synchronously.",
            Summary=summary,
        )

    from app.tasks.import_tasks import apply_project_task
    task = apply_project_task.delay(
        project_id=project_id,
        triggered_by_id=current_user.Id,
        record_ids=record_ids,
        outcomes=outcomes,
        match_types=match_types,
        brands=brands,
        score_filters=score_filters,
    )
    return ApplyProjectResponse(ProjectId=project_id, TaskId=task.id, Message="Apply job queued.")


@router.get("/{project_id}/download")
async def download_project_file(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = crud_project.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")
    if not project.FilePath:
        raise HTTPException(status_code=404, detail="File path not found for this project.")

    from app.services.storage import read_file
    from fastapi.responses import StreamingResponse
    import io

    try:
        file_bytes = read_file(project.FilePath)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read file: {str(exc)}")

    filename = project.FileName
    media_type = "application/octet-stream"
    if filename.endswith(".xlsx"):
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif filename.endswith(".xls"):
        media_type = "application/vnd.ms-excel"
    elif filename.endswith(".csv"):
        media_type = "text/csv"

    return StreamingResponse(
        io.BytesIO(file_bytes),
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/{project_id}/download-url")
async def get_download_url(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return a presigned URL the frontend can use to download the uploaded file."""
    project = crud_project.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")
    if not project.FilePath:
        raise HTTPException(status_code=404, detail="File path not found for this project.")

    from app.services.storage import generate_download_url
    try:
        url = generate_download_url(project.FilePath, project.FileName)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to generate download URL: {str(exc)}")

    return {"url": url, "filename": project.FileName}


@router.post("/{project_id}/refresh-matching")
async def refresh_matching(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = crud_project.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")
    
    if project.Status == ProjectStatus.processing:
        raise HTTPException(
            status_code=409,
            detail="A matching refresh task is already in progress for this project.",
        )

    # Reset project status to processing
    crud_project.update_project_status(db, project.Id, ProjectStatus.processing)
    
    # Log matching refresh
    from app.db import crud_audit
    crud_audit.create_log(
        db,
        action="refresh_matching",
        user=current_user,
        project_id=project.Id,
    )
    
    db.commit()
    
    # Run the processing task in Celery
    from app.tasks.import_tasks import process_project
    from app.db.crud_audit import get_setting_typed
    fuzzy_threshold = get_setting_typed(db, "fuzzy_match_threshold", 95.0)
    
    task = process_project.delay(
        project_id=project_id,
        file_path=project.FilePath,
        file_type_str=project.FileType.value,
        uploaded_by_id=current_user.Id,
        fuzzy_threshold=float(fuzzy_threshold),
        sheet_name=project.SheetName,
        is_refreshing_matching=True
    )
    
    return {"Message": "Matching refresh started", "TaskId": task.id, "ProjectId": project_id}


@router.get("/{project_id}/outcome-stats")
async def get_project_outcome_stats(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.models.project import Record
    from sqlalchemy import select, func
    
    project = crud_project.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")
        
    stmt = (
        select(
            Record.OutcomeId,
            Record.MatchedFranchiseeId,
            Record.MatchTypeId,
            Record.ReviewStatusId,
            func.count(Record.Id)
        )
        .with_hint(Record, "WITH (INDEX(ix_fit_Records_ProjectId), NOLOCK)")
        .where(Record.ProjectId == project.Id)
        .group_by(Record.OutcomeId, Record.MatchedFranchiseeId, Record.MatchTypeId, Record.ReviewStatusId)
    )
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


@router.get("/{project_id}/brands")
async def list_project_brands(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.models.project import Record
    from sqlalchemy import select, func
    
    project = crud_project.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")
        
    stmt = (
        select(Record.BrandName, Record.Fruns, func.count(Record.Id))
        .with_hint(Record, "WITH (INDEX(ix_fit_Records_ProjectId), NOLOCK)")
        .where(
            Record.ProjectId == project.Id
        )
        .group_by(Record.BrandName, Record.Fruns)
        .order_by(Record.BrandName)
    )
    res = db.execute(stmt).all()
    return [{"BrandName": r[0], "Fruns": r[1], "Count": r[2]} for r in res]


# ── Project-level export ──────────────────────────────────────────────────────

@router.get("/{project_id}/export")
async def export_project_records(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Export all records for a project as a two-sheet Excel file.
    Sheet 1 — Incoming Records  (MatchType != db_only)
    Sheet 2 — DB-Only Records   (MatchType == db_only, one row per ExistingData candidate)
    Uses openpyxl write-only mode + 1k-row DB chunking for flat memory on 50k+ row projects.
    """
    import openpyxl
    from openpyxl import Workbook
    from app.db.crud_project import stream_records_for_export

    project = crud_project.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")

    wb = Workbook(write_only=True)
    
    header_name_mapping = {
        "fruns": "FRUNS",
        "brandname": "BRANDNAME",
        "program": "PROGRAM",
        "unit_store__id": "UNIT/STORE #",
        "unit_company_name": "UNIT COMPANY NAME",
        "address1": "ADDRESS1",
        "address2": "ADDRESS2",
        "city": "CITY",
        "state": "STATE",
        "zip": "ZIP",
        "unit_phone": "Unit PHONE",
        "unit_phone2": "Unit PHONE2",
        "unit_startedate": "UNIT START DATE",
        "unit_phone_ext": "UNIT PHONE EXT",
        "contact_name": "CONTACT NAME",
        "contact_phone1": "CONTACT PHONE1",
        "contact_phone2": "CONTACT PHONE2",
        "contact_email1": "CONTACT EMAIL1",
        "contact_email2": "CONTACT EMAIL2",
        "contact_phone_ext": "CONTACT PHONE EXT",
        "unit_email": "UNIT EMAIL",
        "sourceid": "SOURCEID",
        "source_date": "SOURCE DATE",
        "hq_address1": "HQ ADDRESS1",
        "hq_address2": "HQ ADDRESS2",
        "hqcity": "HQCITY",
        "hqstate": "HQSTATE",
        "hqzip": "HQZIP",
        "hqphone1": "HQPHONE1",
        "hqphone2": "HQPHONE2",
        "hqemail": "HQEMAIL",
        "hqwebsite": "HQWEBSITE"
    }

    match_type_labels = {
        "exact_match": "Exact Match",
        "normalized_match": "Normalized Match",
        "fuzzy_match": "Fuzzy Match",
        "ai_resolved": "AI Resolved",
        "need_review": "Needs Review",
        "new_record": "New Record",
        "db_only": "Not In File (DB Only)",
    }

    review_status_labels = {
        "pending": "Pending",
        "approved": "Approved",
        "rejected": "Rejected",
        "skipped": "Skipped",
        "applied": "Applied",
    }

    outcome_labels = {
        "existing_unit_existing_franchisee": "Existing Unit – Existing Franchisee",
        "existing_unit_new_franchisee": "Existing Unit – New Franchisee",
        "existing_unit_transfer_franchisee": "Existing Unit – Transfer Franchisee",
        "new_unit_existing_franchisee": "New Unit – Existing Franchisee",
        "new_unit_new_franchisee": "New Unit – New Franchisee",
        "hq_existing_address": "HQ – Existing Address",
        "hq_new_address": "HQ – New Address",
        "updated_phone": "Phone Updated",
        "updated_contact": "Contact Updated",
        "new_contact": "New Contact",
        "existing_contact_updated": "Existing Contact Updated",
        "review": "Needs Review",
        "db_only": "Not In File (DB Only)",
    }

    # ── Sheet 1: Incoming Records ────────────────────────────────────────────
    ws1 = wb.create_sheet(title="Incoming Records")

    # Define exact keys to export from the mapping (in the specified order)
    export_field_keys = list(header_name_mapping.keys())
    
    # Map key to friendly header name
    incoming_headers = [header_name_mapping[k] for k in export_field_keys] + [
        "MatchType", "Outcome", "ReviewStatus",
        "MatchedFranchiseeId", "MatchedUnitId",
    ]
    ws1.append(incoming_headers)

    import json as _json

    def _serialize_cell(v):
        if v is None:
            return None

        # Handle strings that look like datetimes
        if isinstance(v, str):
            try:
                return datetime.strptime(v, "%Y-%m-%d %H:%M:%S").date().isoformat()
            except ValueError:
                return v

        if isinstance(v, (int, float, bool)):
            return v

        try:
            iso = getattr(v, "isoformat", None)
            if callable(iso):
                if hasattr(v, "date"):  # datetime
                    return v.date().isoformat()
                return iso()            # date
        except Exception:
            pass

        if isinstance(v, (dict, list, tuple)):
            try:
                return _json.dumps(v, ensure_ascii=False)
            except Exception:
                return str(v)

        return str(v)

    for rec in stream_records_for_export(db, project_id, sheet="incoming"):
        incoming_data: dict = rec.IncomingData or {}
        contacts_list = incoming_data.get("contacts") if isinstance(incoming_data.get("contacts"), list) else []
        if not contacts_list:
            contacts_list = [None]

        # Case-normalize incoming data keys for lookup
        incoming_lower = {k.lower(): v for k, v in incoming_data.items()}

        for contact in contacts_list:
            contact_is_dict = isinstance(contact, dict)
            contact_lower = {k.lower(): v for k, v in contact.items()} if contact_is_dict else {}

            row_values = []
            for k in export_field_keys:
                # Get value from contact dict first, then from top level incoming data
                val = contact_lower.get(k) if k in contact_lower else incoming_lower.get(k)
                row_values.append(_serialize_cell(val))
            
            # Retrieve MatchedUnitId from MatchDetail JSON if present
            match_detail = rec.MatchDetail or {}
            matched_unit_id = match_detail.get("matched_unit_id") or match_detail.get("MatchedUnitId")

            # Match values to readable display names
            match_type_str = match_type_labels.get(rec.match_type_str or "", None)
            
            outcome_val = rec.outcome_str
            if outcome_val == "existing_unit_new_franchisee" and rec.MatchedFranchiseeId is not None:
                outcome_str = outcome_labels.get("existing_unit_transfer_franchisee")
            else:
                outcome_str = outcome_labels.get(outcome_val, outcome_val)
                
            review_status_str = review_status_labels.get(rec.review_status_str or "", None)

            # Append metadata columns at the end (MatchType etc.)
            meta = [
                match_type_str or rec.match_type_str,
                outcome_str,
                review_status_str or rec.review_status_str,
                rec.MatchedFranchiseeId,
                matched_unit_id,
            ]
            ws1.append(row_values + meta)

    # ── Sheet 2: DB-Only Records ─────────────────────────────────────────────
    ws2 = wb.create_sheet(title="DB-Only Records")

    db_only_headers = [
        "MatchType", "Fruns", "MatchedFranchiseeId", "MatchedUnitId",
    ] + [header_name_mapping[k] for k in export_field_keys]
    ws2.append(db_only_headers)

    for rec in stream_records_for_export(db, project_id, sheet="db_only"):
        existing_list = rec.ExistingData
        if not isinstance(existing_list, list):
            existing_list = [existing_list] if existing_list else []

        for candidate in existing_list:
            candidate_dict: dict = candidate if isinstance(candidate, dict) else {}
            candidate_lower = {k.lower(): v for k, v in candidate_dict.items()}

            matched_franchisee_id = (
                rec.MatchedFranchiseeId
                or candidate_dict.get("FranchiseeId")
                or candidate_dict.get("franchisee_id")
                or candidate_dict.get("FranchiseeID")
                or candidate_dict.get("MatchedFranchiseeId")
                or candidate_dict.get("matched_franchisee_id")
                or (rec.MatchDetail or {}).get("franchisee_id")
                or (rec.MatchDetail or {}).get("MatchedFranchiseeId")
                or None
            )

            matched_unit_id = (
                rec.MatchedUnitId
                or candidate_dict.get("UnitId")
                or candidate_dict.get("unit_id")
                or candidate_dict.get("MatchedUnitId")
                or candidate_dict.get("matched_unit_id")
                or candidate_dict.get("Id")
                or candidate_dict.get("id")
                or (rec.MatchDetail or {}).get("unit_id")
                or (rec.MatchDetail or {}).get("MatchedUnitId")
                or None
            )
            
            match_type_str = match_type_labels.get(rec.match_type_str or "", None)

            row = [
                match_type_str or rec.match_type_str,
                rec.Fruns,
                matched_franchisee_id,
                matched_unit_id,
            ] + [_serialize_cell(candidate_lower.get(k)) for k in export_field_keys]
            ws2.append(row)

    # ── Serialize and stream ─────────────────────────────────────────────────
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"{project.FileName.split('.')[0]}_export_{ts}.xlsx"

    logger.info(
        "export.project_records",
        project_id=project_id,
        user_id=current_user.Id,
    )

    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
