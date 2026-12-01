"""
API, RBAC & Frontend sheet - review API behaviour (app/api/v1/endpoints/review.py,
app/schemas/project.py). FE-021 (free-form review status defect) plus FE-014 functional
checks on what the reviewer endpoints pass to the CRUD layer.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.dependencies import get_current_user
from app.db.session import get_db
from app.main import app
from app.models.project import ReviewStatus
from app.models.user import UserRole
from app.schemas.project import BulkReviewRequest, ReviewRecordRequest

client = TestClient(app)
mock_db = MagicMock()
reviewer = SimpleNamespace(Id="rev-1", Name="Rita", Email="r@x.com", Role=UserRole.reviewer,
                           IsActive=True)


@pytest.fixture(autouse=True)
def _overrides():
    mock_db.reset_mock()
    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_current_user] = lambda: reviewer
    yield
    app.dependency_overrides.clear()


def _record_obj(**kw):
    base = dict(
        FileTypeId=1, unit_record=None, unit_candidates=[], Id=5, project_uuid="PROJ-1",
        ProjectId=1, ProjectName=None, RowNumber=1, match_type_str="exact_match",
        outcome_str="existing_unit_existing_franchisee", ConfidenceScore=None,
        MatchedFranchiseeId=None, MatchedUnitId=None, MatchDetail=None, AiReasoning=None,
        review_status_str="pending", ReviewedBy=None, ReviewedAt=None, RejectionReason=None,
        EditedData=None, project=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _patch(payload: dict):
    rec = _record_obj()
    with (
        patch("app.db.crud_project.get_record", return_value=rec),
        patch("app.db.crud_project.review_record", return_value=rec) as rv,
        patch("app.db.crud_project.recalculate_project_status"),
        patch("app.db.crud_logs.log_system_event"),
    ):
        r = client.patch("/api/v1/review/records/5", json=payload)
    return r, rv


# ── FE-021: free-form ReviewStatus ───────────────────────────────────────────

@pytest.mark.parametrize("status", ["approved", "rejected", "pending"])
def test_FE_021_allowed_statuses_accepted(status):
    r, rv = _patch({"ReviewStatus": status})
    assert r.status_code == 200, r.text
    assert rv.call_args.kwargs["review_status"] == status


@pytest.mark.xfail(strict=True,
                   reason="DEFECT: ReviewRecordRequest.ReviewStatus is a free-form str; "
                          "'applied'/'skipped' are accepted by the schema.")
@pytest.mark.parametrize("status", ["applied", "skipped"])
def test_FE_021_schema_rejects_applied_and_skipped(status):
    with pytest.raises(ValidationError):
        ReviewRecordRequest(ReviewStatus=status)


@pytest.mark.xfail(strict=True,
                   reason="DEFECT: PATCH /review/records/{id} forwards ReviewStatus='applied'/"
                          "'skipped' to crud_project.review_record instead of returning 422.")
@pytest.mark.parametrize("status", ["applied", "skipped"])
def test_FE_021_patch_rejects_applied_and_skipped(status):
    r, rv = _patch({"ReviewStatus": status})
    assert r.status_code == 422
    rv.assert_not_called()


@pytest.mark.xfail(strict=True,
                   reason="DEFECT: BulkReviewRequest.ReviewStatus is also a free-form str.")
def test_FE_021_bulk_schema_rejects_applied():
    with pytest.raises(ValidationError):
        BulkReviewRequest(RecordIds=[1], ReviewStatus="applied")


def test_FE_021_garbage_status_accepted_by_schema_documented():
    """Documents the root cause: any string passes validation today."""
    assert ReviewRecordRequest(ReviewStatus="banana").ReviewStatus == "banana"


# ── FE-014 functional checks ─────────────────────────────────────────────────

def test_FE_014_queue_defaults_to_pending_and_forwards_paging():
    with (
        patch("app.db.crud_project.list_records_for_review", return_value=([], 0)) as lst,
        patch("app.db.crud_project.get_pending_count", return_value=7),
    ):
        r = client.get("/api/v1/review/PROJ-1/queue?skip=10&limit=20")
    assert r.status_code == 200
    assert r.json()["Pending"] == 7
    kw = lst.call_args.kwargs
    assert kw["project_id"] == "PROJ-1"
    assert kw["review_status"] == ReviewStatus.pending
    assert (kw["skip"], kw["limit"]) == (10, 20)


def test_FE_014_queue_limit_capped_at_200():
    r = client.get("/api/v1/review/PROJ-1/queue?limit=201")
    assert r.status_code == 422


def test_FE_014_patch_unknown_record_404():
    with patch("app.db.crud_project.get_record", return_value=None):
        r = client.patch("/api/v1/review/records/999", json={"ReviewStatus": "approved"})
    assert r.status_code == 404


def test_FE_014_patch_forwards_reviewer_and_edits():
    r, rv = _patch({"ReviewStatus": "approved", "EditedData": {"UnitPhone": "703-555-0100"},
                    "NewMatchedFranchiseeId": None})
    assert r.status_code == 200, r.text
    kw = rv.call_args.kwargs
    assert kw["reviewer_id"] == "rev-1"
    assert kw["edited_data"] == {"UnitPhone": "703-555-0100"}
    assert kw["clear_franchisee_id"] is True
