"""
API, RBAC & Frontend sheet - role checks (app/core/dependencies.py) on the review and
imports endpoints: FE-013 .. FE-020.

Also hosts the imports-endpoint guards from the other sheets (no separate API file was
requested): Validation & Import VI-031 .. VI-035 (/imports/analyze) and
Apply & Standards AP-027 / AP-028 (/imports/{id}/apply).

Pattern follows tests/api/test_imports.py: TestClient + app.dependency_overrides.
"""
from __future__ import annotations

import io
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.core.dependencies import get_current_user
from app.db.session import get_db
from app.main import app
from app.models.project import FileType, PartialUpdateSubType, ProjectStatus
from app.models.user import UserRole

client = TestClient(app)
mock_db = MagicMock()


def _user(role: UserRole):
    return SimpleNamespace(Id=f"{role.value}-1", Name=role.value, Email=f"{role.value}@x.com",
                           Role=role, IsActive=True)


@pytest.fixture(autouse=True)
def _db_override():
    mock_db.reset_mock()
    app.dependency_overrides[get_db] = lambda: mock_db
    yield
    app.dependency_overrides.clear()


def as_role(role: UserRole | None):
    if role is None:
        app.dependency_overrides.pop(get_current_user, None)
    else:
        app.dependency_overrides[get_current_user] = lambda: _user(role)


def _record_obj(**kw):
    base = dict(
        FileTypeId=1, unit_record=None, unit_candidates=[], Id=5, project_uuid="PROJ-1",
        ProjectId=1, ProjectName=None, RowNumber=1, match_type_str="exact_match",
        outcome_str="existing_unit_existing_franchisee", ConfidenceScore=None,
        MatchedFranchiseeId=None, MatchedUnitId=None, MatchDetail=None, AiReasoning=None,
        review_status_str="approved", ReviewedBy=None, ReviewedAt=None, RejectionReason=None,
        EditedData=None, project=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _queue():
    return client.get("/api/v1/review/PROJ-1/queue")


def _patch_review(status="approved"):
    return client.patch("/api/v1/review/records/5", json={"ReviewStatus": status})


def _project(status=ProjectStatus.review):
    return SimpleNamespace(Id=1, ProjectId="PROJ-1", Status=status, FileName="f.xlsx",
                           FilePath="uploads/f.xlsx", FileType=FileType.unit_address,
                           SheetName=None)


# ═════════════════════════════════════════════════════════════════════════════
# Review queue / PATCH review
# ═════════════════════════════════════════════════════════════════════════════

def test_FE_013_uploader_cannot_get_review_queue():
    as_role(UserRole.uploader)
    with patch("app.db.crud_project.list_records_for_review") as lst:
        r = _queue()
    assert r.status_code == 403
    lst.assert_not_called()


def test_FE_013_uploader_cannot_patch_review():
    as_role(UserRole.uploader)
    with patch("app.db.crud_project.review_record") as rv:
        r = _patch_review()
    assert r.status_code == 403
    rv.assert_not_called()


@pytest.mark.parametrize("role", [UserRole.reviewer, UserRole.admin])
def test_FE_014_reviewer_and_admin_get_review_queue(role):
    as_role(role)
    with (
        patch("app.db.crud_project.list_records_for_review", return_value=([], 0)),
        patch("app.db.crud_project.get_pending_count", return_value=0),
    ):
        r = _queue()
    assert r.status_code == 200
    assert r.json() == {"Items": [], "Total": 0, "Pending": 0, "Skip": 0, "Limit": 50}


@pytest.mark.parametrize("role", [UserRole.reviewer, UserRole.admin])
def test_FE_014_reviewer_and_admin_patch_review(role):
    as_role(role)
    rec = _record_obj()
    with (
        patch("app.db.crud_project.get_record", return_value=rec),
        patch("app.db.crud_project.review_record", return_value=rec) as rv,
        patch("app.db.crud_project.recalculate_project_status"),
        patch("app.db.crud_logs.log_system_event"),
    ):
        r = _patch_review("approved")
    assert r.status_code == 200, r.text
    assert r.json()["Id"] == 5
    assert rv.call_args.kwargs["review_status"] == "approved"


# ═════════════════════════════════════════════════════════════════════════════
# Apply
# ═════════════════════════════════════════════════════════════════════════════

def test_FE_015_uploader_cannot_apply():
    as_role(UserRole.uploader)
    with patch("app.tasks.import_tasks.apply_project_task.delay") as delay:
        r = client.post("/api/v1/imports/PROJ-1/apply")
    assert r.status_code == 403
    delay.assert_not_called()


@pytest.mark.parametrize("role", [UserRole.reviewer, UserRole.admin])
def test_FE_016_reviewer_can_apply(role):
    as_role(role)
    with (
        patch("app.db.crud_project.get_project", return_value=_project()),
        patch("app.tasks.import_tasks.apply_project_task.delay",
              return_value=SimpleNamespace(id="task-1")) as delay,
    ):
        r = client.post("/api/v1/imports/PROJ-1/apply")
    assert r.status_code == 200, r.text
    assert r.json()["TaskId"] == "task-1"
    delay.assert_called_once()


# ═════════════════════════════════════════════════════════════════════════════
# Delete project
# ═════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("role", [UserRole.uploader, UserRole.reviewer])
def test_FE_017_non_admin_cannot_delete_project(role):
    as_role(role)
    with patch("app.tasks.import_tasks.delete_project_task.apply_async") as job:
        r = client.delete("/api/v1/imports/PROJ-1")
    assert r.status_code == 403
    job.assert_not_called()


def test_FE_018_admin_can_delete_project():
    """Workbook says 200; the endpoint is declared status_code=202 (Accepted, async delete)."""
    as_role(UserRole.admin)
    with (
        patch("app.db.crud_project.get_project", return_value=_project()),
        patch("app.db.crud_task.upsert_task"),
        patch("app.tasks.import_tasks.delete_project_task.apply_async") as job,
    ):
        r = client.delete("/api/v1/imports/PROJ-1")
    assert r.status_code == 202, r.text
    assert r.json()["ProjectId"] == "PROJ-1"
    job.assert_called_once()


# ═════════════════════════════════════════════════════════════════════════════
# Cancel / refresh (any logged-in user)
# ═════════════════════════════════════════════════════════════════════════════

def test_FE_019_uploader_can_cancel():
    as_role(UserRole.uploader)
    with (
        patch("app.db.crud_project.get_project", return_value=_project(ProjectStatus.processing)),
        patch("app.db.crud_project.update_project_status") as ups,
    ):
        r = client.post("/api/v1/imports/PROJ-1/cancel")
    assert r.status_code == 200, r.text
    assert ups.call_args[0][2] == ProjectStatus.failed


def test_FE_019_uploader_can_refresh_matching():
    as_role(UserRole.uploader)
    with (
        patch("app.db.crud_project.get_project", return_value=_project()),
        patch("app.db.crud_project.update_project_status"),
        patch("app.db.crud_audit.create_log"),
        patch("app.db.crud_audit.get_setting_typed", return_value=95.0),
        patch("app.tasks.import_tasks.process_project.delay",
              return_value=SimpleNamespace(id="t-2")),
    ):
        r = client.post("/api/v1/imports/PROJ-1/refresh-matching")
    assert r.status_code == 200, r.text
    assert r.json()["TaskId"] == "t-2"


# ═════════════════════════════════════════════════════════════════════════════
# Anonymous
# ═════════════════════════════════════════════════════════════════════════════

_ANON_ENDPOINTS = [
    ("get", "/api/v1/review/PROJ-1/queue"),
    ("patch", "/api/v1/review/records/5"),
    ("get", "/api/v1/review/records/5"),
    ("get", "/api/v1/imports/"),
    ("post", "/api/v1/imports/PROJ-1/apply"),
    ("delete", "/api/v1/imports/PROJ-1"),
    ("post", "/api/v1/imports/PROJ-1/cancel"),
    ("post", "/api/v1/imports/PROJ-1/refresh-matching"),
]


@pytest.mark.parametrize("method,url", _ANON_ENDPOINTS)
def test_FE_020_anonymous_gets_401(method, url):
    as_role(None)
    kwargs = {"json": {"ReviewStatus": "approved"}} if method == "patch" else {}
    r = getattr(client, method)(url, **kwargs)
    assert r.status_code == 401


def test_FE_020_invalid_token_gets_401():
    as_role(None)
    r = client.get("/api/v1/review/PROJ-1/queue", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401


# ═════════════════════════════════════════════════════════════════════════════
# Upload API guards (/imports/analyze) - Validation & Import sheet
# ═════════════════════════════════════════════════════════════════════════════

_UNIT_HEADER = ["Fruns", "BrandName", "Program", "UnitCompanyName", "UnitPhone",
                "ContactName", "Address1", "City", "State", "Zip"]
_HQ_HEADER = _UNIT_HEADER[:4] + ["ContactName", "Address1", "Address2", "City", "State", "Zip",
                                 "HQAddress1", "HQAddress2", "HQCity", "HQState", "HQZip"]


def _xlsx(header) -> bytes:
    wb = openpyxl.Workbook()
    wb.active.append(header)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _analyze(content: bytes, file_type: FileType, *, sub_type=None, hq_phone=False,
             exists=False, filename="data.xlsx"):
    as_role(UserRole.uploader)
    data = {"file_type": file_type.value}
    if sub_type:
        data["sub_type"] = sub_type.value
    if hq_phone:
        data["group_by_hq_phone"] = "true"
    with (
        patch("app.db.crud_project.check_file_exists_by_filetype_and_sub_type",
              return_value=exists) as chk,
        patch("app.db.crud_project.create_project") as create,
        patch("app.api.v1.endpoints.imports.save_file", return_value="uploads/x.xlsx"),
    ):
        r = client.post("/api/v1/imports/analyze", data=data,
                        files={"file": (filename, content, "application/octet-stream")})
    return r, chk, create


def test_VI_031_duplicate_filename_and_type_rejected():
    r, chk, create = _analyze(_xlsx(_UNIT_HEADER), FileType.unit_address, exists=True)
    assert r.status_code == 400
    assert "already exists" in r.json()["detail"]
    create.assert_not_called()


def test_VI_032_same_filename_different_type_accepted():
    r, chk, create = _analyze(_xlsx(_HQ_HEADER), FileType.hq_address, exists=False)
    assert r.status_code == 200, r.text
    assert chk.call_args[0][2] == FileType.hq_address
    create.assert_called_once()


def test_VI_032_duplicate_check_is_scoped_by_file_type():
    from app.db import crud_project
    from sqlalchemy.dialects import mssql
    db = MagicMock()
    db.execute.return_value.scalar_one_or_none.return_value = None
    assert crud_project.check_file_exists_by_filetype_and_sub_type(
        db, "data.xlsx", FileType.hq_address) is False
    compiled = db.execute.call_args[0][0].compile(dialect=mssql.dialect())
    params = list(compiled.params.values())
    assert "data.xlsx" in params
    assert any(getattr(p, "value", p) == "hq_address" for p in params)


def test_VI_033_empty_file_rejected():
    r, _, create = _analyze(b"", FileType.unit_address)
    assert r.status_code == 400
    assert r.json()["detail"] == "Uploaded file is empty."
    create.assert_not_called()


def test_VI_034_partial_update_without_subtype_rejected():
    r, _, create = _analyze(_xlsx(["ContactName"]), FileType.partial_update)
    assert r.status_code == 422
    assert "sub_type is required" in r.json()["detail"]["message"]
    create.assert_not_called()


def test_VI_035_hq_phone_toggle_ignored_for_hq_file():
    r, _, create = _analyze(_xlsx(_HQ_HEADER), FileType.hq_address, hq_phone=True)
    assert r.status_code == 200, r.text
    assert create.call_args.kwargs["project_settings"] is None


def test_VI_035_hq_phone_toggle_ignored_for_partial_file():
    r, _, create = _analyze(_xlsx(["UnitId", "UnitPhone"]), FileType.partial_update,
                            sub_type=PartialUpdateSubType.phone_by_unit_id, hq_phone=True)
    assert r.status_code == 200, r.text
    assert create.call_args.kwargs["project_settings"] is None


def test_VI_035_hq_phone_toggle_kept_for_unit_file():
    r, _, create = _analyze(_xlsx(_UNIT_HEADER), FileType.unit_address, hq_phone=True)
    assert r.status_code == 200, r.text
    assert create.call_args.kwargs["project_settings"] == {"group_by_hq_phone": True}


# ═════════════════════════════════════════════════════════════════════════════
# Apply guards - Apply & Standards sheet
# ═════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("status", [ProjectStatus.processing, ProjectStatus.uploaded,
                                    ProjectStatus.applying])
def test_AP_027_apply_rejected_unless_review_completed_failed(status):
    as_role(UserRole.reviewer)
    with (
        patch("app.db.crud_project.get_project", return_value=_project(status)),
        patch("app.tasks.import_tasks.apply_project_task.delay") as delay,
    ):
        r = client.post("/api/v1/imports/PROJ-1/apply")
    assert r.status_code == 400
    assert "Cannot apply yet" in r.json()["detail"]
    delay.assert_not_called()


@pytest.mark.parametrize("status", [ProjectStatus.review, ProjectStatus.completed,
                                    ProjectStatus.failed])
def test_AP_027_apply_allowed_in_review_completed_failed(status):
    as_role(UserRole.reviewer)
    with (
        patch("app.db.crud_project.get_project", return_value=_project(status)),
        patch("app.tasks.import_tasks.apply_project_task.delay",
              return_value=SimpleNamespace(id="t")),
    ):
        r = client.post("/api/v1/imports/PROJ-1/apply")
    assert r.status_code == 200


@pytest.mark.parametrize("body", [None, {}, {"RecordIds": []}])
def test_AP_028_sync_apply_requires_record_ids(body):
    as_role(UserRole.reviewer)
    with (
        patch("app.db.crud_project.get_project", return_value=_project()),
        patch("app.services.apply.batch.apply_batch_to_db") as run,
    ):
        kwargs = {"json": body} if body is not None else {}
        r = client.post("/api/v1/imports/PROJ-1/apply?sync=true", **kwargs)
    assert r.status_code == 400
    assert "RecordIds must be provided" in r.json()["detail"]
    run.assert_not_called()
