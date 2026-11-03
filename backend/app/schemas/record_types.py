"""
app/schemas/record_types.py
────────────────────────────
Pydantic read/write schemas for the four child record tables.

All fields come directly from the SQLAlchemy models — no hardcoding.
The `_build_schema` helper inspects each model at import time and emits a
Pydantic model with Optional[<type>] for every non-PK column.

These schemas are also the **single source of truth** for the file-validator
column lists — `UNIT_RECORD_FIELDS`, `PARTIAL_RECORD_FIELDS`, etc.
are derived automatically from the same inspection.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict


# ─────────────────────────────────────────────────────────────────────────────
# 1.  Auto-build Pydantic models from SQLAlchemy mapper inspection
# ─────────────────────────────────────────────────────────────────────────────

_SA_TO_PY: dict[str, type] = {
    "integer":    int,
    "biginteger": int,
    "smallinteger": int,
    "numeric":    float,
    "float":      float,
    "text":       str,
    "string":     str,
    "varchar":    str,
    "nvarchar":   str,
    "boolean":    bool,
    "datetime":   datetime,
    "date":       datetime,
    "json":       Any,
}

_SKIP_COLS = frozenset({"Id", "RecordId"})


def _py_type_for_col(col) -> type:
    """Map a SQLAlchemy column type to a Python type."""
    type_name = type(col.type).__name__.lower()
    for key, py in _SA_TO_PY.items():
        if key in type_name:
            return py
    return Any


def _build_pydantic(model_cls, name: str) -> type[BaseModel]:
    """
    Dynamically build a Pydantic BaseModel from a SQLAlchemy mapped class.
    Every non-PK column becomes an Optional field defaulting to None.
    Relationship attributes are skipped.
    """
    from sqlalchemy import inspect as sa_inspect
    from sqlalchemy.orm import RelationshipProperty

    annotations: dict[str, Any] = {}
    defaults: dict[str, Any] = {}

    mapper = sa_inspect(model_cls)
    for attr in mapper.attrs:
        if isinstance(attr, RelationshipProperty):
            continue
        col_name = attr.key
        if col_name in _SKIP_COLS:
            continue
        col = attr.columns[0]
        py = _py_type_for_col(col)
        annotations[col_name] = Optional[py]
        defaults[col_name] = None

    ns = {
        "__annotations__": annotations,
        "model_config": ConfigDict(from_attributes=True, populate_by_name=True),
        **defaults,
    }
    return type(name, (BaseModel,), ns)


# ─────────────────────────────────────────────────────────────────────────────
# 2.  Concrete schema classes (auto-generated, zero hardcoding)
# ─────────────────────────────────────────────────────────────────────────────

from app.models.record_types import (  # noqa: E402
    UnitRecord as _UnitRecord,
    UnitCandidateRecord as _UnitCandidateRecord,
    PartialRecord as _PartialRecord,
    PartialCandidateRecord as _PartialCandidateRecord,
)

UnitRecordSchema: type[BaseModel] = _build_pydantic(_UnitRecord, "UnitRecordSchema")
UnitCandidateRecordSchema: type[BaseModel] = _build_pydantic(
    _UnitCandidateRecord, "UnitCandidateRecordSchema"
)
PartialRecordSchema: type[BaseModel] = _build_pydantic(_PartialRecord, "PartialRecordSchema")
PartialCandidateRecordSchema: type[BaseModel] = _build_pydantic(
    _PartialCandidateRecord, "PartialCandidateRecordSchema"
)


# ─────────────────────────────────────────────────────────────────────────────
# 3.  Field-name sets for file validation  (snake_case — derived dynamically)
#
#   The file-validator works with snake_case keys from the uploaded spreadsheet.
#   We normalise PascalCase column names to snake_case once here so the
#   validator never has to maintain a separate list.
# ─────────────────────────────────────────────────────────────────────────────

import re  # noqa: E402

# Known special-case overrides where simple CamelCase→snake_case algorithm
# does not match the actual spreadsheet header name.
_COL_KEY_OVERRIDES: dict[str, str] = {
    "UnitStoreId":        "unit_store__id",     # double underscore intentional
    "UnitStartedDate":    "unit_startedate",
    "UnitAgreementDate":  "unit_agreementdate",
    "SourceDate":         "source_date",
    "HQCity":             "hqcity",
    "HQState":            "hqstate",
    "HQZip":              "hqzip",
    "HQPhone1":           "hqphone1",
    "HQPhone2":           "hqphone2",
    "HQPhoneExt":         "hqphone_ext",
    "HQEmail":            "hqemail",
    "HQWebsite":          "hqwebsite",
    "HQAddress1":         "hq_address1",
    "HQAddress2":         "hq_address2",
    "ContactLinkedIn":    "contact_linedlin",
    "FranchiseeLinkedIn": "franchisee_linedlin",
    "VerifiedUnit":       "verifiedunit",
    "SourceId":           "sourceid",
    "BrandName":          "brandname",
    "FranchiseeExt1":     "franchisee_ext1",
    "CompanyName":        "company_name",
}


def col_to_file_key(col_name: str) -> str:
    """Convert a PascalCase model column name to the snake_case spreadsheet key."""
    if col_name in _COL_KEY_OVERRIDES:
        return _COL_KEY_OVERRIDES[col_name]
    # Generic: CamelCase → snake_case
    s = re.sub(r"(?<!^)(?=[A-Z])", "_", col_name).lower()
    return s.replace("__", "_")


def _field_keys_from_model(model_cls, skip: frozenset = _SKIP_COLS) -> list[str]:
    """Return the PascalCase column name for every non-PK column."""
    from sqlalchemy import inspect as sa_inspect
    from sqlalchemy.orm import RelationshipProperty

    keys = []
    for attr in sa_inspect(model_cls).attrs:
        if isinstance(attr, RelationshipProperty):
            continue
        if attr.key in skip:
            continue
        keys.append(attr.key)
    return keys


# Public field-key lists (used by file_validator to build SCHEMAS dynamically)
UNIT_RECORD_FIELDS: list[str] = _field_keys_from_model(_UnitRecord)
UNIT_CANDIDATE_FIELDS: list[str] = _field_keys_from_model(_UnitCandidateRecord)
PARTIAL_RECORD_FIELDS: list[str] = _field_keys_from_model(_PartialRecord)
PARTIAL_CANDIDATE_FIELDS: list[str] = _field_keys_from_model(_PartialCandidateRecord)


# ─────────────────────────────────────────────────────────────────────────────
# 4.  Convenience: validate an incoming dict against the right Pydantic schema
# ─────────────────────────────────────────────────────────────────────────────

def validate_incoming(data: dict, file_type_id: int) -> tuple[bool, list[str]]:
    """
    Validate a flat incoming-data dict against the appropriate Pydantic schema.

    Returns (is_valid, list_of_error_strings).
    Extra keys that do not map to any column are silently ignored.
    file_type_id: 1=unit_address, 2=hq_address, 3=partial_update
    """
    schema_cls = UnitRecordSchema if file_type_id in (1, 2) else PartialRecordSchema

    # Build a PascalCase-keyed dict to match the schema field names by
    # normalising both sides (strip underscores + lowercase).
    def _norm(s: str) -> str:
        return s.replace("_", "").lower()

    col_map = {_norm(f): f for f in schema_cls.model_fields}
    translated: dict[str, Any] = {}
    for k, v in data.items():
        col_name = col_map.get(_norm(k))
        if col_name:
            translated[col_name] = v

    try:
        schema_cls(**translated)
        return True, []
    except Exception as exc:
        errs = []
        for e in getattr(exc, "errors", lambda: [])():
            errs.append(f"{' -> '.join(str(x) for x in e['loc'])}: {e['msg']}")
        return False, errs or [str(exc)]
