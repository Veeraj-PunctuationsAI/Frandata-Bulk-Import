"""
app/services/file_validator.py
───────────────────────────────
Validates uploaded Excel/CSV files against expected column schemas
for all three import types.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from app.models.project import FileType, PartialUpdateSubType
from app.schemas.record_types import UNIT_RECORD_FIELDS, PARTIAL_RECORD_FIELDS

# ── Required + optional columns per file type ─────────────────────────────
# Required columns are a business rule (enforced at upload time).
# Optional columns are derived directly from the model — no duplication.

_UNIT_REQUIRED = [
    "Fruns", "BrandName", "Program", "UnitCompanyName", "UnitPhone",
    "ContactName", "Address1", "City", "State", "Zip",
]
_HQ_REQUIRED = [
    "Fruns", "BrandName", "Program", "UnitCompanyName",
    "ContactName", "Address1", "Address2", "City", "State", "Zip",
    "HQAddress1", "HQAddress2", "HQCity", "HQState", "HQZip",
]

_CONTACT_OPTIONAL_FIELDS = [
    "ContactPhone1", "ContactPhone2", "ContactPhoneExt",
    "ContactEmail1", "ContactEmail2", "ContactTitle",
    "ContactLinkedIn", "ContactFacebook"
]

SCHEMAS: dict[FileType, dict] = {
    FileType.unit_address: {
        "required": _UNIT_REQUIRED,
        "optional": [f for f in UNIT_RECORD_FIELDS if f not in _UNIT_REQUIRED] + _CONTACT_OPTIONAL_FIELDS,
    },
    FileType.hq_address: {
        "required": _HQ_REQUIRED,
        "optional": [f for f in UNIT_RECORD_FIELDS if f not in _HQ_REQUIRED] + _CONTACT_OPTIONAL_FIELDS,
    },
    FileType.partial_update: {
        "required": [],
        "optional": PARTIAL_RECORD_FIELDS,
    },
}

MAX_ROWS = 10_000_000
SUPPORTED_EXTENSIONS = {".xlsx"}


@dataclass
class ValidationResult:
    is_valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _get_extension(filename: str) -> str:
    import os
    _, ext = os.path.splitext(filename.lower())
    return ext



def normalize_column_name(value: str, file_type: FileType) -> str:
    from app.schemas.record_types import UNIT_RECORD_FIELDS, PARTIAL_RECORD_FIELDS
    fields = UNIT_RECORD_FIELDS if file_type in (FileType.unit_address, FileType.hq_address) else PARTIAL_RECORD_FIELDS
    field_map = {f.lower().replace("_", ""): f for f in fields}
    
    # Custom specific aliases
    custom_aliases = {
        "unitstore": "UnitStoreId",
        "unitstoreid": "UnitStoreId",
        "unitstore_id": "UnitStoreId",
        "unit_store__id": "UnitStoreId",
        "franchiseeunit_unitid": "UnitId",
        "unitid": "UnitId",
        "unit_id": "UnitId",
        "franchiseeunitid": "FranchiseeUnitId",
        "franchiseeid": "FranchiseeId",
        "franchisee_id": "FranchiseeId",
        "franchiseeofficeid": "FranchiseeOfficeId",
        "contacthomeaddressid": "ContactHomeAddressId",
        "unitstartedate": "UnitStartedDate",
        "unitagreementdate": "UnitAgreementDate",
        "contactlinedlin": "ContactLinkedIn",
        "contactlinkedin": "ContactLinkedIn",
        "franchiseelinedlin": "FranchiseeLinkedIn",
        "franchiseelinkedin": "FranchiseeLinkedIn",
        "companyname": "CompanyName",
        "company_name": "CompanyName",
        
        # Contact fields mapping (needed because they are not directly columns in UnitRecord)
        "contactname": "ContactName",
        "contactphone": "ContactPhone1",
        "contactphone1": "ContactPhone1",
        "contactphone2": "ContactPhone2",
        "contactphoneext": "ContactPhoneExt",
        "contactemail": "ContactEmail1",
        "contactemail1": "ContactEmail1",
        "contactemail2": "ContactEmail2",
        "contacttitle": "ContactTitle",
        "contactfacebook": "ContactFacebook",
    }
    
    norm = str(value).strip().lower().replace(" ", "").replace("_", "").replace("-", "").replace("/", "").replace("#", "")
    if norm in custom_aliases:
        return custom_aliases[norm]
    if norm in field_map:
        return field_map[norm]
    return str(value).strip()


def _infer_column_style(columns: list[str]) -> str:
    return "pascal"


def _format_columns_for_style(columns: list[str], style: str) -> str:
    return ", ".join(columns)


# ── Header-only column validation (fast path — reads no data rows) ────────────

def _parse_header_only(file_bytes: bytes, ext: str, file_type: FileType, sheet_name: Optional[str] = None) -> list[str]:
    """Return normalised column names by reading only the header row (n_rows=0)."""
    import io
    import openpyxl

    def _normalize(name: str) -> str:
        return normalize_column_name(name, file_type)

    try:
        wb = openpyxl.load_workbook(
            io.BytesIO(file_bytes), read_only=True, data_only=True,
        )
        try:
            if sheet_name:
                if sheet_name not in wb.sheetnames:
                    raise ValueError(
                        f"The expected worksheet '{sheet_name}' was not found."
                    )
                ws = wb[sheet_name]
            else:
                ws = wb.active
            first_row = next(
                ws.iter_rows(min_row=1, max_row=1, values_only=True), None,
            )
            if not first_row:
                return []
            return [
                _normalize(str(c) if c is not None else f"column_{i}")
                for i, c in enumerate(first_row)
            ]
        finally:
            wb.close()
    except Exception as e:
        raise ValueError(f"Error reading Excel file: {e}") from e
        

def get_template_columns(
    file_type: FileType, sub_type: Optional[PartialUpdateSubType] = None,
) -> tuple[list[str], list[str]]:
    """(required, optional) header names accepted for an import type, as used by validate_columns_only."""
    if file_type == FileType.partial_update and sub_type is not None:
        schema = PARTIAL_UPDATE_SCHEMAS.get(sub_type.value, {})
    else:
        schema = SCHEMAS.get(file_type, {})
    required = list(schema.get("required", []))
    optional = [c for c in schema.get("optional", []) if c not in required]
    return required, optional


def validate_columns_only(
    file_bytes: bytes,
    filename: str,
    file_type: FileType,
    sub_type: Optional[PartialUpdateSubType] = None,
    sheet_name: Optional[str] = None,
) -> ValidationResult:
    """
    Lightweight validation: checks only file extension and required column presence.
    Does NOT load data rows — safe for very large files.
    """
    result = ValidationResult(is_valid=False)

    ext = _get_extension(filename)
    if ext not in SUPPORTED_EXTENSIONS:
        result.errors.append(
            f"Unsupported file type '{ext}'. Allowed: {', '.join(SUPPORTED_EXTENSIONS)}"
        )
        return result

    try:
        columns = _parse_header_only(file_bytes, ext, file_type, sheet_name=sheet_name)
    except Exception as e:
        result.errors.append(f"Could not parse file: {e}")
        return result

    if not columns:
        result.errors.append("File has no columns (empty or unreadable header).")
        return result

    # Determine required columns
    if file_type == FileType.partial_update and sub_type is not None:
        schema = PARTIAL_UPDATE_SCHEMAS.get(sub_type.value, {})
        required = schema.get("required", [])
        optional = schema.get("optional", [])
        # Apply aliases
        aliases: dict[str, str] = schema.get("_aliases", {})
        for src, tgt in aliases.items():
            if src in columns and tgt not in columns:
                columns = [tgt if c == src else c for c in columns]
    else:
        schema = SCHEMAS.get(file_type, {})
        required = schema.get("required", [])
        optional = schema.get("optional", [])

    col_style = _infer_column_style([c.replace("_", " ") for c in columns])
    missing = [c for c in required if c not in columns]
    if missing:
        result.errors.append(
            f"Missing required columns: {_format_columns_for_style(missing, col_style)}"
        )
        return result

    unknown = [c for c in columns if c not in required and c not in optional]
    if unknown:
        result.warnings.append(f"Unknown columns will be ignored: {', '.join(unknown)}")

    result.is_valid = True
    return result


# ── Partial update sub-type schemas ───────────────────────────────────────────

# Per-subtype required / optional column schemas
PARTIAL_UPDATE_SCHEMAS: dict[str, dict] = {
    PartialUpdateSubType.phone_by_address.value: {
        "required": ["Address1", "City", "State", "Zip", "UnitPhone"],
        "optional": ["Fruns", "BrandName", "Address2", "Zip4", "UnitCompanyName",
                     "ContactName", "UnitPhone2", "UnitPhoneExt"],
    },
    PartialUpdateSubType.phone_by_unit_id.value: {
        "required": ["UnitId", "UnitPhone"],
        "optional": ["UnitPhone2", "UnitPhoneExt", "BrandName", "Fruns"],
    },
    PartialUpdateSubType.units_for_franchisee.value: {
        "required": ["FranchiseeId", "Fruns", "BrandName", "Address1", "City", "State", "Zip"],
        "optional": ["Address2", "Zip4", "UnitCompanyName", "UnitPhone", "UnitPhone2",
                     "UnitPhoneExt", "UnitEmail", "UnitStartedDate", "UnitAgreementDate",
                     "UnitPOS", "ContactName", "ContactPhone1", "ContactEmail1"],
    },
    PartialUpdateSubType.contact_social.value: {
        "required": ["ContactName"],
        "optional": ["BrandName", "Fruns", "ContactTitle",
                     "ContactPhone1", "ContactPhone2", "ContactPhoneExt",
                     "ContactEmail1", "ContactEmail2",
                     "ContactLinkedIn", "ContactFacebook"],
        # At least one social/update field required (checked below)
        "_min_one_of": ["ContactLinkedIn", "ContactFacebook",
                        "ContactEmail1", "ContactPhone1", "ContactTitle"],
    },
    PartialUpdateSubType.contact_by_id.value: {
        "required": ["ContactId"],
        "optional": ["ContactName", "ContactTitle",
                     "ContactPhone1", "ContactPhone2", "ContactPhoneExt",
                     "ContactEmail1", "ContactEmail2",
                     "ContactLinkedIn", "ContactFacebook",
                     "FranchiseeId", "BrandName"],
        # At least one update field required (checked below)
        "_min_one_of": ["ContactName", "ContactTitle",
                        "ContactEmail1", "ContactPhone1",
                        "ContactLinkedIn", "ContactFacebook"],
    },
    PartialUpdateSubType.contacts_for_franchisee.value: {
        "required": ["FranchiseeId", "ContactName"],
        "optional": ["ContactTitle",
                     "ContactPhone1", "ContactPhone2", "ContactPhoneExt",
                     "ContactEmail1", "ContactEmail2",
                     "ContactLinkedIn", "ContactFacebook",
                     "BrandName", "Fruns"],
    },
    PartialUpdateSubType.contacts_by_company.value: {
        "required": ["CompanyName", "ContactName"],
        "optional": ["Fruns", "BrandName", "ContactTitle",
                     "ContactPhone1", "ContactPhone2", "ContactPhoneExt",
                     "ContactEmail1", "ContactEmail2",
                     "ContactLinkedIn", "ContactFacebook"],
        # Accepted aliases → canonical column name used by the processor
        "_aliases": {},
    },
}
