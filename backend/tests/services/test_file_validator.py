"""
Validation & Import sheet - upload validation (app/services/file_validator.py).
TC IDs VI-001 .. VI-030. Workbooks are built in memory with openpyxl.
"""
from __future__ import annotations

import io

import openpyxl
import pytest

from app.models.project import FileType, PartialUpdateSubType
from app.services.file_validator import (
    PARTIAL_UPDATE_SCHEMAS,
    _HQ_REQUIRED,
    _UNIT_REQUIRED,
    validate_columns_only,
)


def _xlsx(header: list | None, rows: list[list] | None = None) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    if header is not None:
        ws.append(header)
    for r in rows or []:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _validate(header, file_type=FileType.unit_address, sub_type=None, filename="data.xlsx"):
    return validate_columns_only(_xlsx(header), filename, file_type, sub_type=sub_type)


# ── Extension / parse / header ───────────────────────────────────────────────

@pytest.mark.parametrize("filename", ["data.csv", "data.xls"])
def test_VI_001_unsupported_extension_rejected(filename):
    res = validate_columns_only(_xlsx(_UNIT_REQUIRED), filename, FileType.unit_address)
    assert not res.is_valid
    assert res.errors and res.errors[0].startswith("Unsupported file type")
    assert "Allowed: .xlsx" in res.errors[0]


def test_VI_002_xlsx_accepted():
    res = _validate(list(_UNIT_REQUIRED))
    assert res.is_valid, res.errors
    assert res.errors == []


def test_VI_002_extension_case_insensitive():
    res = _validate(list(_UNIT_REQUIRED), filename="DATA.XLSX")
    assert res.is_valid


def test_VI_003_corrupt_xlsx():
    res = validate_columns_only(b"this is not a zip file", "data.xlsx", FileType.unit_address)
    assert not res.is_valid
    assert res.errors[0].startswith("Could not parse file")


def test_VI_004_empty_header_row():
    res = _validate(None)
    assert not res.is_valid
    assert res.errors[0].startswith("File has no columns")


# ── Unit required columns ────────────────────────────────────────────────────

_UNIT_CASES = [
    ("VI-005", "Fruns"), ("VI-006", "BrandName"), ("VI-007", "Program"),
    ("VI-008", "UnitCompanyName"), ("VI-009", "UnitPhone"), ("VI-010", "ContactName"),
    ("VI-011", "Address1"), ("VI-012", "City"), ("VI-013", "State"), ("VI-014", "Zip"),
]


@pytest.mark.parametrize("tc,missing", _UNIT_CASES, ids=[c[0] for c in _UNIT_CASES])
def test_VI_005_to_014_unit_missing_required_column(tc, missing):
    header = [c for c in _UNIT_REQUIRED if c != missing]
    res = _validate(header)
    assert not res.is_valid
    assert res.errors == [f"Missing required columns: {missing}"]


# ── HQ required columns ──────────────────────────────────────────────────────

_HQ_CASES = [
    ("VI-015", "Address2"), ("VI-016", "HQAddress1"), ("VI-017", "HQAddress2"),
    ("VI-018", "HQCity"), ("VI-019", "HQState"), ("VI-020", "HQZip"),
]


@pytest.mark.parametrize("tc,missing", _HQ_CASES, ids=[c[0] for c in _HQ_CASES])
def test_VI_015_to_020_hq_missing_required_column(tc, missing):
    header = [c for c in _HQ_REQUIRED if c != missing]
    res = _validate(header, file_type=FileType.hq_address)
    assert not res.is_valid
    assert res.errors == [f"Missing required columns: {missing}"]


def test_VI_015_to_020_hq_all_required_present_is_valid():
    assert _validate(list(_HQ_REQUIRED), file_type=FileType.hq_address).is_valid


def test_VI_021_unknown_column_is_warning_only():
    res = _validate(list(_UNIT_REQUIRED) + ["Foo"])
    assert res.is_valid
    assert res.errors == []
    assert res.warnings == ["Unknown columns will be ignored: Foo"]


# ── Partial-update sub-type schemas ──────────────────────────────────────────

_PARTIAL_CASES = [
    ("VI-022", PartialUpdateSubType.phone_by_address),
    ("VI-023", PartialUpdateSubType.phone_by_unit_id),
    ("VI-024", PartialUpdateSubType.units_for_franchisee),
    ("VI-025", PartialUpdateSubType.contact_social),
    ("VI-026", PartialUpdateSubType.contact_by_id),
    ("VI-027", PartialUpdateSubType.contacts_for_franchisee),
    ("VI-028", PartialUpdateSubType.contacts_by_company),
]


def _partial_cases_expanded():
    out = []
    for tc, sub in _PARTIAL_CASES:
        for missing in PARTIAL_UPDATE_SCHEMAS[sub.value]["required"]:
            out.append(pytest.param(sub, missing, id=f"{tc}-{sub.value}-no-{missing}"))
    return out


@pytest.mark.parametrize("sub_type,missing", _partial_cases_expanded())
def test_VI_022_to_028_partial_missing_required_column(sub_type, missing):
    schema = PARTIAL_UPDATE_SCHEMAS[sub_type.value]
    header = [c for c in schema["required"] if c != missing] + schema["optional"][:1]
    res = _validate(header, file_type=FileType.partial_update, sub_type=sub_type)
    assert not res.is_valid
    assert res.errors == [f"Missing required columns: {missing}"]


@pytest.mark.parametrize("tc,sub_type", _PARTIAL_CASES, ids=[c[0] for c in _PARTIAL_CASES])
def test_VI_022_to_028_partial_all_required_present_is_valid(tc, sub_type):
    schema = PARTIAL_UPDATE_SCHEMAS[sub_type.value]
    header = list(schema["required"]) + list(schema.get("_min_one_of", [])[:1])
    res = _validate(header, file_type=FileType.partial_update, sub_type=sub_type)
    assert res.is_valid, res.errors


@pytest.mark.xfail(
    strict=True,
    reason="DEFECT: PARTIAL_UPDATE_SCHEMAS declares _min_one_of for contact_social, but "
           "validate_columns_only never checks it - ContactName alone is accepted.",
)
def test_VI_029_contact_social_requires_one_update_field():
    res = _validate(["ContactName"], file_type=FileType.partial_update,
                    sub_type=PartialUpdateSubType.contact_social)
    assert not res.is_valid


@pytest.mark.xfail(
    strict=True,
    reason="DEFECT: PARTIAL_UPDATE_SCHEMAS declares _min_one_of for contact_by_id, but "
           "validate_columns_only never checks it - ContactId alone is accepted.",
)
def test_VI_030_contact_by_id_requires_one_update_field():
    res = _validate(["ContactId"], file_type=FileType.partial_update,
                    sub_type=PartialUpdateSubType.contact_by_id)
    assert not res.is_valid
