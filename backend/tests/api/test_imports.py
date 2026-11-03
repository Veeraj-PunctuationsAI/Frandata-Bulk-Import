"""tests/api/test_imports.py"""
from __future__ import annotations
from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import get_db
from app.core.dependencies import get_current_user
from app.models.project import FileType, ProjectStatus

# Create mocks for get_db and get_current_user
mock_db = MagicMock()
mock_user = MagicMock()
mock_user.Id = "user-123"

@pytest.fixture(autouse=True)
def override_dependencies():
    mock_db.reset_mock()
    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_current_user] = lambda: mock_user
    yield
    app.dependency_overrides.clear()

client = TestClient(app)

class TestDownloadEndpoint:
    @patch("app.db.crud_project.get_project")
    @patch("app.services.storage.read_file")
    def test_download_success(self, mock_read_file, mock_get_project):
        mock_proj = MagicMock()
        mock_proj.FilePath = "uploads/test.xlsx"
        mock_proj.FileName = "test.xlsx"
        mock_get_project.return_value = mock_proj
        mock_read_file.return_value = b"fake excel file bytes"

        response = client.get("/api/v1/imports/proj-abc/download")
        assert response.status_code == 200
        assert response.content == b"fake excel file bytes"
        assert response.headers["content-disposition"] == "attachment; filename=test.xlsx"
        assert response.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        mock_get_project.assert_called_once_with(mock_db, "proj-abc")
        mock_read_file.assert_called_once_with("uploads/test.xlsx")

    @patch("app.db.crud_project.get_project")
    def test_download_project_not_found(self, mock_get_project):
        mock_get_project.return_value = None
        response = client.get("/api/v1/imports/proj-missing/download")
        assert response.status_code == 404
        assert "Project not found" in response.json()["detail"]

    @patch("app.db.crud_project.get_project")
    def test_download_filepath_not_found(self, mock_get_project):
        mock_proj = MagicMock()
        mock_proj.FilePath = None
        mock_get_project.return_value = mock_proj
        response = client.get("/api/v1/imports/proj-abc/download")
        assert response.status_code == 404
        assert "File path not found" in response.json()["detail"]

    @patch("app.db.crud_project.get_project")
    @patch("app.services.storage.read_file")
    def test_download_storage_error(self, mock_read_file, mock_get_project):
        mock_proj = MagicMock()
        mock_proj.FilePath = "uploads/test.xlsx"
        mock_proj.FileName = "test.xlsx"
        mock_get_project.return_value = mock_proj
        mock_read_file.side_effect = RuntimeError("Storage connection failed")

        response = client.get("/api/v1/imports/proj-abc/download")
        assert response.status_code == 500
        assert "Failed to read file" in response.json()["detail"]


class TestRefreshMatchingEndpoint:
    @patch("app.db.crud_project.get_project")
    def test_refresh_project_not_found(self, mock_get_project):
        mock_get_project.return_value = None
        response = client.post("/api/v1/imports/proj-missing/refresh-matching")
        assert response.status_code == 404
        assert "Project not found" in response.json()["detail"]

    @patch("app.db.crud_project.get_project")
    @patch("app.db.crud_project.update_project_status")
    @patch("app.tasks.import_tasks.process_project.delay")
    @patch("app.db.crud_audit.get_setting_typed")
    @patch("app.db.crud_audit.create_log")
    def test_refresh_already_applied(self, mock_create_log, mock_get_setting, mock_process_project_delay, mock_update_status, mock_get_project):
        from app.models.project import FileType
        mock_proj = MagicMock()
        mock_proj.Id = "proj-abc"
        mock_proj.FilePath = "uploads/test.xlsx"
        mock_proj.FileType = FileType.unit_address
        mock_proj.SheetName = "Sheet1"
        mock_get_project.return_value = mock_proj

        mock_get_setting.return_value = 95.0
        mock_task = MagicMock()
        mock_task.id = "celery-task-123"
        mock_process_project_delay.return_value = mock_task

        response = client.post("/api/v1/imports/proj-abc/refresh-matching")
        assert response.status_code == 200
        data = response.json()
        assert data["Message"] == "Matching refresh started"
        assert data["TaskId"] == "celery-task-123"
        assert data["ProjectId"] == "proj-abc"

    @patch("app.db.crud_project.get_project")
    @patch("app.db.crud_project.update_project_status")
    @patch("app.tasks.import_tasks.process_project.delay")
    @patch("app.db.crud_audit.get_setting_typed")
    @patch("app.db.crud_audit.create_log")
    def test_refresh_success(self, mock_create_log, mock_get_setting, mock_process_project_delay, mock_update_status, mock_get_project):
        from app.models.project import FileType
        mock_proj = MagicMock()
        mock_proj.Id = "proj-abc"
        mock_proj.FilePath = "uploads/test.xlsx"
        mock_proj.FileType = FileType.unit_address
        mock_proj.SheetName = "Sheet1"
        mock_get_project.return_value = mock_proj

        mock_get_setting.return_value = 95.0

        mock_task = MagicMock()
        mock_task.id = "celery-task-123"
        mock_process_project_delay.return_value = mock_task

        response = client.post("/api/v1/imports/proj-abc/refresh-matching")
        assert response.status_code == 200
        data = response.json()
        assert data["Message"] == "Matching refresh started"
        assert data["TaskId"] == "celery-task-123"
        assert data["ProjectId"] == "proj-abc"

        mock_update_status.assert_called_once_with(mock_db, "proj-abc", ProjectStatus.processing)
        mock_create_log.assert_called_once_with(
            mock_db,
            action="refresh_matching",
            user=mock_user,
            project_id="proj-abc",
        )
        mock_db.commit.assert_called_once()
        mock_process_project_delay.assert_called_once_with(
            project_id="proj-abc",
            file_path="uploads/test.xlsx",
            file_type_str="unit_address",
            uploaded_by_id="user-123",
            fuzzy_threshold=95.0,
            sheet_name="Sheet1",
            is_refreshing_matching=True,
        )
