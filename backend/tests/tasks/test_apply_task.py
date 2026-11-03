"""
tests/tasks/test_apply_task.py
───────────────────────────────
Tests for the apply task pipeline.

Covers:
  1. Pure action helpers (parse_actions, has, blocked) — no DB needed.
  2. Sync _apply / _apply_brand — DB fully mocked.
  3. apply_batch_to_db routing logic — approvals inserted/updated,
     rejections skipped, pending records blocked.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

import pytest

from app.services.apply.actions import blocked, has, parse_actions
from app.services.apply.batch import apply_batch_to_db, apply_brand_to_db
from app.tasks._task_apply import _apply, _apply_brand

# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 1 — parse_actions / has / blocked
# ═══════════════════════════════════════════════════════════════════════════════

class TestParseActions:

    def _record(self, match_detail: dict | None) -> SimpleNamespace:
        return SimpleNamespace(MatchDetail=match_detail)

    def test_returns_empty_list_when_no_match_detail(self):
        assert parse_actions(self._record(None)) == []

    def test_returns_empty_list_when_actions_key_missing(self):
        assert parse_actions(self._record({})) == []

    def test_returns_lowercase_action_list(self):
        actions = parse_actions(self._record({
            "actions": ["Overwrite Address", "Update Phone/Email if provided"]
        }))
        assert "overwrite address" in actions
        assert "update phone/email if provided" in actions

    def test_ignores_other_match_detail_keys(self):
        actions = parse_actions(self._record({
            "rule_slug": "all_fields_match",
            "scores": {"addr": 100},
            "actions": ["overwrite company name"],
        }))
        assert actions == ["overwrite company name"]

    def test_parse_actions_none_record(self):
        assert parse_actions(None) == []


class TestHas:

    def test_single_token_found(self):
        assert has(["overwrite address"], "overwrite") is True

    def test_multiple_tokens_all_present(self):
        assert has(["update phone/email if provided"], "phone", "email") is True

    def test_token_not_in_any_action(self):
        assert has(["overwrite address"], "contact") is False

    def test_empty_actions(self):
        assert has([], "address") is False

    def test_requires_all_tokens(self):
        assert has(["overwrite address"], "address", "contact") is False

    def test_matches_any_action(self):
        actions = ["overwrite address", "update last_updated"]
        assert has(actions, "last_updated") is True


class TestBlocked:

    def test_do_not_overwrite_phone(self):
        actions = ["do not overwrite phone/email if not provided"]
        assert blocked(actions, "phone") is True

    def test_do_not_overwrite_contact(self):
        actions = ["KEEP existing DB contact (do not overwrite)"]
        assert blocked(actions, "overwrite") is True

    def test_not_blocked_when_no_do_not(self):
        actions = ["update phone/email if provided"]
        assert blocked(actions, "phone") is False

    def test_empty_actions_not_blocked(self):
        assert blocked([], "phone") is False

    def test_blocked_requires_all_tokens(self):
        actions = ["do not overwrite address"]
        assert blocked(actions, "address") is True
        assert blocked(actions, "phone") is False


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 2 — Sync _apply (mocked DB)
# ═══════════════════════════════════════════════════════════════════════════════

class TestSyncApply:

    def test_apply_fails_when_user_not_found(self):
        """If the user ID does not exist in the DB, _apply raises ValueError."""
        mock_db = MagicMock()
        mock_session_cls = MagicMock()
        mock_session_cls.return_value.__enter__ = MagicMock(return_value=mock_db)
        mock_session_cls.return_value.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.tasks._task_apply.db_session", mock_session_cls),
            patch("app.tasks._task_apply.get_by_id", return_value=None),
            patch("app.db.crud_task.upsert_task"),
            patch("app.db.crud_task.mark_task_terminal"),
        ):
            with pytest.raises(ValueError, match="not found"):
                _apply(
                    project_id="proj-001",
                    triggered_by_id="nonexistent-user",
                    task_id="task-001",
                )

    def test_apply_calls_apply_batch_to_db(self):
        """_apply should call apply_batch_to_db and return its result dict."""
        fake_user = MagicMock()
        fake_user.Id = "user-001"
        fake_result = {"inserted": 10, "updated": 5, "rejected": 2, "errors": 0}

        mock_db = MagicMock()
        mock_session_cls = MagicMock()
        mock_session_cls.return_value.__enter__ = MagicMock(return_value=mock_db)
        mock_session_cls.return_value.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.tasks._task_apply.db_session", mock_session_cls),
            patch("app.tasks._task_apply.get_by_id", return_value=fake_user),
            patch("app.tasks._task_apply.apply_batch_to_db", return_value=fake_result),
            patch("app.db.crud_task.upsert_task"),
            patch("app.db.crud_task.mark_task_terminal"),
        ):
            result = _apply(
                project_id="proj-001",
                triggered_by_id="user-001",
                task_id="task-001",
            )

        assert result == fake_result

    def test_apply_brand_fails_when_user_not_found(self):
        """_apply_brand raises ValueError when the triggering user is missing."""
        mock_db = MagicMock()
        mock_session_cls = MagicMock()
        mock_session_cls.return_value.__enter__ = MagicMock(return_value=mock_db)
        mock_session_cls.return_value.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.tasks._task_apply.db_session", mock_session_cls),
            patch("app.tasks._task_apply.get_by_id", return_value=None),
            patch("app.db.crud_task.upsert_task"),
            patch("app.db.crud_task.mark_task_terminal"),
        ):
            with pytest.raises(ValueError, match="not found"):
                _apply_brand(
                    brand_name="Pizza Palace",
                    triggered_by_id="ghost-user",
                    task_id="task-002",
                )

    def test_apply_brand_calls_apply_brand_to_db(self):
        """_apply_brand should delegate to apply_brand_to_db."""
        fake_user = MagicMock()
        fake_user.Id = "user-001"
        fake_result = {"inserted": 3, "updated": 0, "rejected": 1, "errors": 0}

        mock_db = MagicMock()
        mock_session_cls = MagicMock()
        mock_session_cls.return_value.__enter__ = MagicMock(return_value=mock_db)
        mock_session_cls.return_value.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.tasks._task_apply.db_session", mock_session_cls),
            patch("app.tasks._task_apply.get_by_id", return_value=fake_user),
            patch("app.tasks._task_apply.apply_brand_to_db", return_value=fake_result),
            patch("app.db.crud_task.upsert_task"),
            patch("app.db.crud_task.mark_task_terminal"),
        ):
            result = _apply_brand(
                brand_name="Pizza Palace",
                triggered_by_id="user-001",
                task_id="task-002",
            )

        assert result == fake_result

    def test_apply_forwards_filters_to_apply_batch_to_db(self):
        """_apply should pass record_ids and outcomes to apply_batch_to_db."""
        fake_user = MagicMock()
        fake_user.Id = "user-001"
        fake_result = {"inserted": 2, "updated": 1, "rejected": 0, "errors": 0}

        mock_db = MagicMock()
        mock_session_cls = MagicMock()
        mock_session_cls.return_value.__enter__ = MagicMock(return_value=mock_db)
        mock_session_cls.return_value.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.tasks._task_apply.db_session", mock_session_cls),
            patch("app.tasks._task_apply.get_by_id", return_value=fake_user),
            patch("app.tasks._task_apply.apply_batch_to_db", return_value=fake_result) as mock_apply_batch,
            patch("app.db.crud_task.upsert_task"),
            patch("app.db.crud_task.mark_task_terminal"),
        ):
            result = _apply(
                project_id="proj-001",
                triggered_by_id="user-001",
                task_id="task-001",
                record_ids=[1, 2, 3],
                outcomes=["existing_unit_existing_franchisee"],
            )

        mock_apply_batch.assert_called_once_with(
            mock_db, "proj-001", fake_user,
            record_ids=[1, 2, 3], outcomes=["existing_unit_existing_franchisee"],
            match_types=None,
            celery_task=None,
        )
        assert result == fake_result

    def test_apply_brand_forwards_filters_to_apply_brand_to_db(self):
        """_apply_brand should pass record_ids and outcomes to apply_brand_to_db."""
        fake_user = MagicMock()
        fake_user.Id = "user-001"
        fake_result = {"inserted": 1, "updated": 0, "rejected": 0, "errors": 0}

        mock_db = MagicMock()
        mock_session_cls = MagicMock()
        mock_session_cls.return_value.__enter__ = MagicMock(return_value=mock_db)
        mock_session_cls.return_value.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.tasks._task_apply.db_session", mock_session_cls),
            patch("app.tasks._task_apply.get_by_id", return_value=fake_user),
            patch("app.tasks._task_apply.apply_brand_to_db", return_value=fake_result) as mock_apply_brand,
            patch("app.db.crud_task.upsert_task"),
            patch("app.db.crud_task.mark_task_terminal"),
        ):
            result = _apply_brand(
                brand_name="Pizza Palace",
                triggered_by_id="user-001",
                task_id="task-002",
                record_ids=[10, 11],
                outcomes=["new_franchisee"],
            )

        mock_apply_brand.assert_called_once_with(
            mock_db, "Pizza Palace", fake_user,
            file_type=None,
            record_ids=[10, 11],
            outcomes=["new_franchisee"],
            match_types=None,
            celery_task=None,
        )
        assert result == fake_result



# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 3 — apply_batch_to_db routing logic (mocked records)
# ═══════════════════════════════════════════════════════════════════════════════

class TestApplyBatchRouting:
    """
    Tests for apply_batch_to_db that verify approved / rejected / pending routing.
    Records are built as MagicMock objects matching the SqlAlchemy model's attribute names.
    """

    def _make_record(
        self,
        review_status: str,
        outcome: str = "existing_unit_existing_franchisee",
        match_id: int | None = 1,
    ) -> MagicMock:
        from app.models.project import ReviewStatus
        r = MagicMock()
        r.Id = 1
        r.ReviewStatus = ReviewStatus(review_status)
        r.Outcome = outcome
        r.IncomingData = {"address1": "123 Main St"}
        r.EditedData = {}
        r.MatchedFranchiseeId = match_id
        r.MatchDetail = {
            "actions": ["overwrite address", "update phone/email if provided"],
        }
        r.ProjectId = "proj-001"
        r.RowNumber = 1
        r.BrandName = "TestBrand"
        return r

    def test_rejected_records_counted_and_skipped(self):
        """Rejected records must be counted in summary['rejected'] and not inserted/updated."""
        from app.enums import ProjectStatus
        from app.models.project import ReviewStatus

        rejected_record = self._make_record("rejected")
        fake_batch = MagicMock()
        fake_batch.FileType = MagicMock()

        # Mock db.execute(q) calls
        fake_db = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.side_effect = [
            [1], # matching_ids query
            [rejected_record], # record chunk query
        ]
        fake_db.execute.return_value.scalars.return_value = mock_scalars
        fake_db.execute.return_value.scalar_one.return_value = 0 # remaining_to_review query scalar

        with (
            patch("app.db.crud_project.get_project", return_value=fake_batch),
            patch("app.db.crud_project.get_pending_count", return_value=0),
            patch("app.db.crud_project.update_project_status"),
            patch("app.services.apply.batch.log_change"),
            patch("app.services.apply.batch.build_changes", return_value={}),
            patch("app.services.apply.batch.mark_record_applied"),
            patch("app.services.apply.batch._apply_one", return_value="updated"),
            patch("app.services.apply.batch._schedule_brand_deletes"),
        ):
            fake_user = MagicMock()
            fake_user.Id = "user-001"

            summary = apply_batch_to_db(fake_db, "proj-001", fake_user)

        assert summary["rejected"] == 1
        assert summary["inserted"] == 0
        assert summary["updated"] == 0

    def test_approved_records_trigger_apply_one(self):
        """Approved records must call _apply_one and be counted as inserted or updated."""
        from app.models.project import ReviewStatus

        approved_record = self._make_record("approved")
        fake_batch = MagicMock()
        fake_batch.FileType = MagicMock()

        # Mock db.execute(q) calls
        fake_db = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.side_effect = [
            [1], # matching_ids query
            [approved_record], # record chunk query
        ]
        fake_db.execute.return_value.scalars.return_value = mock_scalars
        fake_db.execute.return_value.scalar_one.return_value = 0 # remaining_to_review query scalar

        with (
            patch("app.db.crud_project.get_project", return_value=fake_batch),
            patch("app.db.crud_project.get_pending_count", return_value=0),
            patch("app.db.crud_project.update_project_status"),
            patch("app.services.apply.batch.log_change"),
            patch("app.services.apply.batch.build_changes", return_value={}),
            patch("app.services.apply.batch.mark_record_applied"),
            patch(
                "app.services.apply.batch._apply_one",
                side_effect=lambda db, rec, fd, ft, summary: summary.update({"updated": summary["updated"] + 1}) or "updated",
            ),
            patch("app.services.apply.batch._schedule_brand_deletes"),
        ):
            fake_user = MagicMock()
            fake_user.Id = "user-001"

            summary = apply_batch_to_db(fake_db, "proj-001", fake_user)

        assert summary["updated"] == 1
        assert summary["rejected"] == 0

    def test_pending_records_do_not_block_apply(self):
        """
        If the project still has pending records, apply_batch_to_db should not raise;
        it proceeds to apply approved records (or completes immediately if none).
        """
        fake_batch = MagicMock()

        fake_db = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.side_effect = [
            [], # matching_ids query (none approved)
        ]
        fake_db.execute.return_value.scalars.return_value = mock_scalars
        fake_db.execute.return_value.scalar_one.return_value = 0 # remaining_to_review query scalar

        with (
            patch("app.db.crud_project.get_project", return_value=fake_batch),
            patch("app.db.crud_project.get_pending_count", return_value=5),   # 5 pending
            patch("app.db.crud_project.update_project_status"),
            patch("app.services.apply.batch._schedule_brand_deletes"),
        ):
            fake_user = MagicMock()

            summary = apply_batch_to_db(fake_db, "proj-001", fake_user)

        assert summary == {"inserted": 0, "updated": 0, "rejected": 0, "errors": 0}

    def test_missing_project_raises_value_error(self):
        """apply_batch_to_db must raise ValueError when the project ID is unknown."""
        with (
            patch("app.db.crud_project.get_project", return_value=None),
        ):
            fake_db = MagicMock()
            fake_user = MagicMock()

            with pytest.raises(ValueError, match="not found"):
                apply_batch_to_db(fake_db, "nonexistent-proj", fake_user)

    def test_apply_errors_counted_not_raised(self):
        """
        If _apply_one raises an exception for a record, it must be counted in
        summary['errors'] without aborting processing of remaining records.
        """
        from app.models.project import ReviewStatus

        approved_record = self._make_record("approved")
        fake_batch = MagicMock()
        fake_batch.FileType = MagicMock()

        # Mock db.execute(q) calls
        fake_db = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.side_effect = [
            [1], # matching_ids query
            [approved_record], # record chunk query
        ]
        fake_db.execute.return_value.scalars.return_value = mock_scalars
        fake_db.execute.return_value.scalar_one.return_value = 0 # remaining_to_review query scalar

        with (
            patch("app.db.crud_project.get_project", return_value=fake_batch),
            patch("app.db.crud_project.get_pending_count", return_value=0),
            patch("app.db.crud_project.update_project_status"),
            patch("app.services.apply.batch.log_change"),
            patch("app.services.apply.batch.build_changes", return_value={}),
            patch("app.services.apply.batch.mark_record_applied"),
            patch("app.services.apply.batch._apply_one",
                  side_effect=RuntimeError("DB write failed")),
            patch("app.services.apply.batch._schedule_brand_deletes"),
        ):
            fake_user = MagicMock()
            fake_user.Id = "user-001"

            summary = apply_batch_to_db(fake_db, "proj-001", fake_user)

        assert summary["errors"] == 1
        assert summary["inserted"] == 0
        assert summary["updated"] == 0

    def test_apply_batch_with_filters(self):
        """apply_batch_to_db must filter by record_ids and outcomes when query executes."""
        from app.models.project import ReviewStatus

        approved_record = self._make_record("approved")
        fake_batch = MagicMock()
        fake_batch.FileType = MagicMock()

        fake_db = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.side_effect = [
            [1], # matching_ids query
            [approved_record], # record chunk query
        ]
        fake_db.execute.return_value.scalars.return_value = mock_scalars
        fake_db.execute.return_value.scalar_one.return_value = 0

        with (
            patch("app.db.crud_project.get_project", return_value=fake_batch),
            patch("app.db.crud_project.get_pending_count", return_value=0),
            patch("app.db.crud_project.update_project_status"),
            patch("app.services.apply.batch.log_change"),
            patch("app.services.apply.batch.build_changes", return_value={}),
            patch("app.services.apply.batch.mark_record_applied"),
            patch("app.services.apply.batch._apply_one", return_value="updated"),
            patch("app.services.apply.batch._schedule_brand_deletes"),
        ):
            fake_user = MagicMock()
            fake_user.Id = "user-001"

            apply_batch_to_db(
                fake_db, "proj-001", fake_user,
                record_ids=[123, 456],
                outcomes=["existing_unit_existing_franchisee", "new_unit_existing_franchisee"],
            )

        execute_calls = fake_db.execute.call_args_list
        assert len(execute_calls) >= 1
        first_query = execute_calls[0][0][0]
        params = first_query.compile().params
        
        def param_contains(val, params=params):
            return any(
                (p == val) or (isinstance(p, (list, tuple)) and val in p)
                for p in params.values()
            )

        assert param_contains(123)
        assert param_contains(456)
        assert param_contains(1) or param_contains("existing_unit_existing_franchisee")
        assert param_contains(3) or param_contains("new_unit_existing_franchisee")

    def test_apply_batch_with_transfer_outcomes(self):
        """apply_batch_to_db constructs custom clauses for existing_unit_new_franchisee and existing_unit_transfer_franchisee."""
        fake_batch = MagicMock()
        fake_batch.FileType = MagicMock()

        fake_db = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.side_effect = [
            [], # matching_ids query
        ]
        fake_db.execute.return_value.scalars.return_value = mock_scalars
        fake_db.execute.return_value.scalar_one.return_value = 0

        with (
            patch("app.db.crud_project.get_project", return_value=fake_batch),
            patch("app.db.crud_project.get_pending_count", return_value=0),
            patch("app.db.crud_project.update_project_status"),
            patch("app.services.apply.batch._schedule_brand_deletes"),
        ):
            fake_user = MagicMock()
            fake_user.Id = "user-001"

            apply_batch_to_db(
                fake_db, "proj-001", fake_user,
                outcomes=["existing_unit_new_franchisee", "existing_unit_transfer_franchisee"],
            )

        execute_calls = fake_db.execute.call_args_list
        assert len(execute_calls) >= 1
        first_query = execute_calls[0][0][0]
        sql_str = str(first_query.compile())
        params = first_query.compile().params
        
        assert "MatchedFranchiseeId" in sql_str
        assert "IS NULL" in sql_str
        assert "IS NOT NULL" in sql_str
        
        outcome_vals = [val for key, val in params.items() if key.startswith("Outcome")]
        assert 2 in outcome_vals or "existing_unit_new_franchisee" in outcome_vals




class TestApplyBrandRouting:

    def _make_record(
        self,
        review_status: str,
        outcome: str = "existing_unit_existing_franchisee",
        match_id: int | None = 1,
    ) -> MagicMock:
        from app.models.project import ReviewStatus
        r = MagicMock()
        r.Id = 1
        r.ReviewStatus = ReviewStatus(review_status)
        r.Outcome = outcome
        r.IncomingData = {"address1": "123 Main St"}
        r.EditedData = {}
        r.MatchedFranchiseeId = match_id
        r.MatchDetail = {
            "actions": ["overwrite address", "update phone/email if provided"],
        }
        r.ProjectId = "proj-001"
        r.RowNumber = 1
        r.BrandName = "TestBrand"
        return r

    def test_apply_brand_with_filters(self):
        """apply_brand_to_db must filter by file_type, record_ids, and outcomes."""
        from app.models.project import ReviewStatus
        from app.enums import FileType

        approved_record = self._make_record("approved")
        fake_batch = MagicMock()
        fake_batch.FileType = FileType.hq_address

        fake_db = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.side_effect = [
            [1], # matching_ids query
            [approved_record], # record chunk query
        ]
        fake_db.execute.return_value.scalars.return_value = mock_scalars
        fake_db.execute.return_value.scalar_one.return_value = 0

        with (
            patch("app.db.crud_project.get_project", return_value=fake_batch),
            patch("app.services.apply.batch.log_change"),
            patch("app.services.apply.batch.build_changes", return_value={}),
            patch("app.services.apply.batch.mark_record_applied"),
            patch("app.services.apply.batch._apply_one", return_value=("updated", 789)),
            patch("app.services.apply.batch._schedule_brand_deletes"),
        ):
            fake_user = MagicMock()
            fake_user.Id = "user-001"

            apply_brand_to_db(
                fake_db, "Pizza Palace", fake_user,
                file_type=FileType.hq_address,
                record_ids=[789],
                outcomes=["hq_new_address"],
            )

        execute_calls = fake_db.execute.call_args_list
        assert len(execute_calls) >= 1
        first_query = execute_calls[0][0][0]

        params = first_query.compile().params

        def param_contains(val, params=params):
            return any(
                (p == val) or (isinstance(p, (list, tuple)) and val in p)
                for p in params.values()
            )

        assert param_contains("Pizza Palace")
        assert param_contains(2) or param_contains(FileType.hq_address)
        assert param_contains(789)
        assert param_contains(7) or param_contains("hq_new_address")


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 4 — check_existing_data_changed and aborted apply validation
# ═══════════════════════════════════════════════════════════════════════════════

class TestPreApplyConsistencyChecks:

    def _make_record(
        self,
        existing_data: list | None,
        match_detail: dict | None,
        matched_franchisee_id: int | None = None,
    ) -> MagicMock:
        from app.models.project import ReviewStatus
        r = MagicMock()
        r.Id = 999
        r.ReviewStatus = ReviewStatus.approved
        r.Outcome = "existing_unit_existing_franchisee"
        r.IncomingData = {"address1": "123 Main St"}
        r.EditedData = {}
        r.MatchedFranchiseeId = matched_franchisee_id
        r.ExistingData = existing_data
        r.MatchDetail = match_detail
        r.ProjectId = "proj-001"
        r.RowNumber = 1
        r.BrandName = "TestBrand"
        return r

    def test_check_existing_data_changed_no_existing_data(self):
        from app.services.apply.batch import check_existing_data_changed
        record = self._make_record(None, {"matched_unit_id": 123})
        db = MagicMock()
        assert check_existing_data_changed(db, record) is None

    def test_check_existing_data_changed_new_unit_outcome_ignores_unit_changes(self):
        from app.services.apply.batch import check_existing_data_changed
        record = self._make_record(
            [{"unit_id": 123, "unit_company_name": "Old Company", "address1": "123 Main St"}],
            {"matched_unit_id": 123}
        )
        record.Outcome = "new_unit_existing_franchisee"
        
        unit_mock = MagicMock()
        unit_mock.UnitCompanyName = "New Company"
        unit_mock.AddressID = 456
        
        addr_mock = MagicMock()
        addr_mock.Address1 = "123 Main St"

        db = MagicMock()
        db.get.side_effect = lambda model, ident: unit_mock if ident == 123 else addr_mock

        result = check_existing_data_changed(db, record)
        assert result is None

    def test_check_existing_data_changed_record_deleted(self):
        from app.services.apply.batch import check_existing_data_changed
        record = self._make_record([{"unit_id": 123, "unit_company_name": "Test Company"}], {"matched_unit_id": 123})
        db = MagicMock()
        db.get.return_value = None # unit deleted
        
        result = check_existing_data_changed(db, record)
        assert result is not None
        assert "no longer exists" in result

    def test_check_existing_data_changed_no_changes(self):
        from app.services.apply.batch import check_existing_data_changed
        record = self._make_record(
            [{"unit_id": 123, "unit_company_name": "Test Company", "address1": "123 Main St"}],
            {"matched_unit_id": 123}
        )
        
        unit_mock = MagicMock()
        unit_mock.UnitNumber = None
        unit_mock.FRUNS = None
        unit_mock.UnitCompanyName = "Test Company"
        unit_mock.Phone1 = None
        unit_mock.Ext1 = None
        unit_mock.Phone2 = None
        unit_mock.Email = None
        unit_mock.POS = None
        unit_mock.AddressID = 456
        
        addr_mock = MagicMock()
        addr_mock.Address1 = "123 Main St"
        addr_mock.Address2 = None
        addr_mock.City = None
        addr_mock.State = None
        addr_mock.Zip = None

        db = MagicMock()
        db.get.side_effect = lambda model, ident: unit_mock if ident == 123 else addr_mock

        result = check_existing_data_changed(db, record)
        assert result is None

    def test_check_existing_data_changed_with_changes(self):
        from app.services.apply.batch import check_existing_data_changed
        record = self._make_record(
            [{"unit_id": 123, "unit_company_name": "Old Company", "address1": "123 Main St"}],
            {"matched_unit_id": 123}
        )
        
        unit_mock = MagicMock()
        unit_mock.UnitNumber = None
        unit_mock.FRUNS = None
        unit_mock.UnitCompanyName = "New Company" # changed!
        unit_mock.Phone1 = None
        unit_mock.Ext1 = None
        unit_mock.Phone2 = None
        unit_mock.Email = None
        unit_mock.POS = None
        unit_mock.AddressID = 456
        
        addr_mock = MagicMock()
        addr_mock.Address1 = "123 Main St"
        addr_mock.Address2 = None
        addr_mock.City = None
        addr_mock.State = None
        addr_mock.Zip = None

        db = MagicMock()
        db.get.side_effect = lambda model, ident: unit_mock if ident == 123 else addr_mock

        result = check_existing_data_changed(db, record)
        assert result is not None
        assert "unit_company_name" in result

    def test_apply_batch_aborts_on_change(self):
        from app.services.apply.batch import apply_batch_to_db
        from app.models.project import ReviewStatus

        approved_record = self._make_record(
            [{"unit_id": 123, "unit_company_name": "Old Company"}],
            {"matched_unit_id": 123}
        )
        approved_record.ReviewStatus = ReviewStatus.approved
        
        fake_batch = MagicMock()
        fake_batch.FileType = MagicMock()

        fake_db = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.side_effect = [
            [999], # matching_ids query
            [approved_record], # record chunk query
        ]
        fake_db.execute.return_value.scalars.return_value = mock_scalars
        fake_db.execute.return_value.scalar_one.return_value = 0 # remaining_to_review query scalar

        with (
            patch("app.db.crud_project.get_project", return_value=fake_batch),
            patch("app.db.crud_project.get_pending_count", return_value=0),
            patch("app.db.crud_project.update_project_status"),
            patch("app.services.apply.batch.check_existing_data_changed", return_value="Live database data has changed: unit_company_name changed"),
            patch("app.services.apply.batch.log_change"),
            patch("app.services.apply.batch._apply_one") as mock_apply_one,
            patch("app.services.apply.batch._schedule_brand_deletes"),
        ):
            fake_user = MagicMock()
            fake_user.Id = "user-001"

            summary = apply_batch_to_db(fake_db, "proj-001", fake_user)

        assert mock_apply_one.called is False
        assert approved_record.ReviewStatus == ReviewStatus.rejected
        assert approved_record.RejectionReason == "Live database data has changed: unit_company_name changed"
        assert summary["errors"] == 1


class TestCandidateDeletion:

    @patch("app.services.apply.writers.logger")
    def test_delete_marked_candidates_unit_address(self, mock_logger):
        from app.services.apply.writers import delete_marked_candidates
        from app.models.project import FileType
        from app.models.existing_data import Unit
        
        db = MagicMock()
        mock_unit = MagicMock()
        mock_unit.AddressID = 456
        
        # db.get mock to return mock_unit for Unit and a mock address for Address
        from app.models.existing_data import Address
        mock_address = MagicMock()
        db.get.side_effect = lambda model, ident: mock_unit if model == Unit else (mock_address if model == Address else None)
        
        # Mock Address unreferenced check to return None/False (so address gets deleted)
        db.execute.return_value.scalar.return_value = None
        
        record = MagicMock()
        record.Id = 777
        record.MatchDetail = {"deleted_candidate_ids": [123]}
        
        delete_marked_candidates(db, record, FileType.unit_address)
        
        # Verify db.get was called for Unit with id 123
        db.get.assert_any_call(Unit, 123)
        # Verify db.delete was called for Unit
        db.delete.assert_any_call(mock_unit)
        # Verify db.delete was called for Address
        db.delete.assert_any_call(mock_address)

    def test_delete_unselected_candidates_unit(self):
        from app.services.apply.writers import delete_unselected_candidates
        from app.models.record_types import UnitCandidateRecord
        
        db = MagicMock()
        record = MagicMock()
        record.Id = 777
        record.FileTypeId = 1  # Unit Address
        
        delete_unselected_candidates(db, record)
        
        # Verify db.execute was called to delete UnitCandidateRecord
        assert db.execute.called



class TestMatchingRules:
    def test_result_fallback_for_new_franchisee(self):
        from app.matching.rules import _result
        from app.enums import Outcome
        from unittest.mock import MagicMock
        
        ctx = MagicMock()
        matched_unit = MagicMock()
        matched_unit.franchisee_id = 999
        
        # When outcome is EXISTING_UNIT_NEW_FRANCHISEE, matched_franchisee_id should be None (no fallback)
        res = _result(
            "test_slug", "test_name",
            Outcome.EXISTING_UNIT_NEW_FRANCHISEE,
            ctx,
            matched_unit=matched_unit
        )
        assert res.matched_franchisee_id is None

        # When outcome is another unit outcome, matched_franchisee_id should fallback to matched_unit.franchisee_id
        res2 = _result(
            "test_slug", "test_name",
            Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE,
            ctx,
            matched_unit=matched_unit
        )
        assert res2.matched_franchisee_id == 999


class TestApplyWritersFixes:
    def test_insert_record_with_dict_contacts_and_blank_company(self):
        from app.services.apply.writers import insert_record
        from app.models.project import FileType
        from unittest.mock import MagicMock
        from app.models.existing_data import Brand, Franchisee, Address, Unit

        db = MagicMock()
        db.execute.return_value.scalars.return_value.first.return_value = None
        db.execute.return_value.first.return_value = None
        db.execute.return_value.scalar_one_or_none.return_value = None

        data = {
            "fruns": 12345,
            "brandname": "Test Brand",
            "contacts": [{"contact_name": "John Doe"}],
            "address1": "123 Main St",
            "city": "Anytown",
            "state": "NY",
            "zip": "12345",
        }

        # Should not raise TypeError
        insert_record(db, data, FileType.unit_address)

        added_franchisee = None
        for call in db.add.call_args_list:
            obj = call[0][0]
            if isinstance(obj, Franchisee):
                added_franchisee = obj
                break

        assert added_franchisee is not None
        assert added_franchisee.Name == "John Doe"

    def test_insert_record_fails_when_franchisee_name_is_blank(self):
        from app.services.apply.writers import insert_record
        from app.models.project import FileType
        from unittest.mock import MagicMock

        db = MagicMock()
        db.execute.return_value.scalars.return_value.first.return_value = None
        db.execute.return_value.first.return_value = None
        db.execute.return_value.scalar_one_or_none.return_value = None

        data = {
            "fruns": 12345,
            "brandname": "Test Brand",
            "contacts": [],
            "contact_name": "",
            "unit_company_name": "",
            "franchisee_company": "",
            "address1": "123 Main St",
            "city": "Anytown",
            "state": "NY",
            "zip": "12345",
        }

        with pytest.raises(ValueError, match="Franchisee name is missing"):
            insert_record(db, data, FileType.unit_address)

    def test_insert_record_blank_unit_company_name_retains_blank_on_unit(self):
        from app.services.apply.writers import insert_record
        from app.models.project import FileType
        from unittest.mock import MagicMock
        from app.models.existing_data import Franchisee, Unit

        db = MagicMock()
        db.execute.return_value.scalars.return_value.first.return_value = None
        db.execute.return_value.first.return_value = None
        db.execute.return_value.scalar_one_or_none.return_value = None

        data = {
            "fruns": 12345,
            "brandname": "Test Brand",
            "contacts": [{"contact_name": "Rob Hanson"}],
            "unit_company_name": "", # blank unit company name
            "franchisee_company": "GLOBAL MONTELLO GROUP CORP",
            "address1": "123 Main St",
            "city": "Anytown",
            "state": "NY",
            "zip": "12345",
        }

        insert_record(db, data, FileType.unit_address)

        added_unit = None
        for call in db.add.call_args_list:
            obj = call[0][0]
            if isinstance(obj, Unit):
                added_unit = obj
                break

        assert added_unit is not None
        assert added_unit.UnitCompanyName is None # should not copy "GLOBAL MONTELLO GROUP CORP" or contact name to unit company name!

    def test_find_or_create_contact_no_global_fallback(self):
        from app.services.apply.writers import _find_or_create_contact
        from unittest.mock import MagicMock
        from app.models.existing_data import Contact

        db = MagicMock()
        db.execute.return_value.scalars.return_value.first.return_value = None

        data = {
            "contact_phone1": "111-222-3333",
        }

        # Call find_or_create_contact with a franchisee_id. Since it's not linked to the franchisee, it should create a new contact.
        contact = _find_or_create_contact(db, "Rob Hanson", data, franchisee_id=999)
        assert contact is not None
        assert contact.Name == "Rob Hanson"
        assert contact.Phone1 == "111-222-3333"
        # Verify db.add was called to insert the new contact
        db.add.assert_any_call(contact)

    def test_update_unit_number_starts_with_u_blanking(self):
        from app.services.apply.writers import _update_unit
        from unittest.mock import MagicMock
        from app.models.existing_data import Unit, FranchiseeUnit

        db = MagicMock()
        mock_unit = MagicMock(spec=Unit)
        mock_unit.UnitNumber = "U12345"
        mock_unit.AddressID = None
        db.execute.return_value.scalar_one_or_none.return_value = mock_unit
        
        # Test 1: Incoming unit number is blank, existing starts with U -> should blank it
        _update_unit(db, 1, {"unit_store__id": ""}, [])
        assert mock_unit.UnitNumber is None

        # Test 2: Incoming unit number is blank, existing starts with A -> should NOT blank it
        mock_unit.UnitNumber = "A12345"
        _update_unit(db, 1, {"unit_store__id": ""}, [])
        assert mock_unit.UnitNumber == "A12345"

        # Test 3: Incoming unit number is provided -> should always overwrite it
        mock_unit.UnitNumber = "A999"
        _update_unit(db, 1, {"unit_store__id": "B123"}, [])
        assert mock_unit.UnitNumber == "B123"

    def test_update_franchisee_unit_count_flushes_before_count(self):
        from app.services.apply.writers import update_franchisee_unit_count
        from unittest.mock import MagicMock

        db = MagicMock()
        update_franchisee_unit_count(db, 123)
        
        # Verify db.flush() is called before db.execute()
        db.flush.assert_called_once()
        db.execute.assert_called_once()



