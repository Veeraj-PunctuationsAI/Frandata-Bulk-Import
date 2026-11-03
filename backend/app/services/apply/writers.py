"""
app/services/apply/writers.py
Low-level ORM writers that apply a single approved record to the production tables.
"""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Optional
import structlog
import math
from sqlalchemy.orm import Session
from sqlalchemy import select, func
from app.models.project import FileType
from app.enums import ContactField
from app.services.apply.actions import parse_actions, has
from app.matching.models import A

logger = structlog.get_logger(__name__)


def _none_if_nan(val):
    """Convert NaN-like numeric/float values to None to avoid DB type errors.

    Accepts floats (including float('nan')), numpy.nan (if present), and
    string literal 'nan' (case-insensitive). Returns None for those,
    otherwise returns the original value.
    """
    if val is None:
        return None
    # Handle numeric NaN
    try:
        if isinstance(val, float) and math.isnan(val):
            return None
    except Exception:
        pass
    # Handle numpy.nan (numpy may not be installed in this runtime)
    try:
        import numpy as _np  # type: ignore
        if isinstance(val, _np.floating) and _np.isnan(val):
            return None
    except Exception:
        pass
    # Handle string 'nan'
    try:
        if isinstance(val, str) and val.strip().lower() == "nan":
            return None
    except Exception:
        pass
    return val


def _clean_str(val, max_len: int | None = None) -> str | None:
    """Sanitise a value destined for a String/Text column.

    * Converts NaN (float or numpy) and the literal string 'nan' to None.
    * Strips leading/trailing whitespace.
    * Returns None for blank strings.
    * Truncates to *max_len* characters when provided (avoids column-width
      violations that would abort the transaction).
    """
    val = _none_if_nan(val)
    if val is None:
        return None
    text = str(val).strip()
    if not text or text.lower() == "nan":
        return None
    if max_len and len(text) > max_len:
        text = text[:max_len]
    return text


def _clean_int(val) -> int | None:
    """Sanitise a value destined for an Integer column.

    * Converts NaN/None to None.
    * Safely casts to int (truncates floats such as 1.0 → 1).
    * Returns None if the value cannot be converted.
    """
    val = _none_if_nan(val)
    if val is None:
        return None
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return None


def _clean_date(val) -> datetime | None:
    """Sanitise a value destined for a DateTime column.

    * Converts NaN/None to None.
    * Returns the value as-is if it is already a datetime.
    * Attempts common string formats; returns None on parse failure.
    """
    val = _none_if_nan(val)
    if val is None:
        return None
    if isinstance(val, datetime):
        return val
    # Attempt to parse common date string formats
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m-%d-%Y", "%Y/%m/%d",
                "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(str(val).strip(), fmt)
        except (ValueError, TypeError):
            continue
    # Last-resort: try dateutil if available
    try:
        from dateutil import parser as _du  # type: ignore
        return _du.parse(str(val).strip())
    except Exception:
        pass
    logger.warning("writers._clean_date_failed", raw_value=str(val))
    return None


def _find_franchisee_by_name_in_brand(
    db,
    company_name: str,
    fruns: "int | None",
) -> "Franchisee | None":
    """
    Look up an active Franchisee by exact name (case-insensitive), cross-brand.

    A manually-entered/edited franchisee name is treated as an intentional
    reference to a specific franchisee entity, so lookup matches on name alone
    regardless of brand — the same company can legitimately operate multiple
    brands under one Franchisee record. `fruns` is accepted for logging only
    and no longer used to scope or gate the lookup.
    Returns the matching Franchisee ORM object, or None.
    """
    from app.models.existing_data import Franchisee as _Fr
    from sqlalchemy import select as _sel, func as _func

    if not company_name or not company_name.strip():
        return None

    name_lower = company_name.strip().lower()

    match = (
        db.execute(
            _sel(_Fr).where(
                _func.lower(_func.trim(_Fr.Name)) == name_lower,
                _Fr.StatusID == 1,
            )
        )
    ).scalars().first()

    if match:
        logger.debug(
            "db_apply.franchisee_name_match.cross_brand",
            name=company_name, fruns=fruns, franchisee_id=match.Id,
        )
    return match


def _ensure_pascal_keys(data: dict) -> None:
    """Ensure the common candidate/contact keys exist in both PascalCase
    and snake_case forms on the same dict so callers can migrate to
    PascalCase without breaking older code paths.
    This mutates `data` in-place.
    """
    if not isinstance(data, dict):
        return
    mapping = [
        ("UnitCompanyName", "unit_company_name"),
        ("FranchiseeCompany", "franchisee_company"),
        ("HQPhone1", "hqphone1"),
        ("HQPhone2", "hqphone2"),
        ("HQPhoneExt", "hqphone_ext"),
        ("HQEmail", "hqemail"),
        ("HQWebsite", "hqwebsite"),
        ("HQAddress1", "hq_address1"),
        ("HQAddress2", "hq_address2"),
        ("HQCity", "hqcity"),
        ("HQState", "hqstate"),
        ("HQZip", "hqzip"),
        ("BrandName", "brandname"),
        ("Fruns", "fruns"),
        ("UnitPhone", "unit_phone"),
        ("UnitPhone2", "unit_phone2"),
        ("UnitPhoneExt", "unit_phone_ext"),
        ("UnitEmail", "unit_email"),
        ("Address1", "address1"),
        ("Address2", "address2"),
        ("City", "city"),
        ("State", "state"),
        ("Zip", "zip"),
        ("ContactName", "contact_name"),
        ("ContactPhone1", "contact_phone1"),
        ("ContactPhone2", "contact_phone2"),
        ("ContactPhoneExt", "contact_phone_ext"),
        ("ContactEmail1", "contact_email1"),
        ("ContactEmail2", "contact_email2"),
        ("ContactTitle", "contact_title"),
        ("ContactLinkedIn", "contact_linedlin"),
        ("ContactFacebook", "contact_facebook"),
        ("ContactId", "contact_id"),
        ("UnitId", "unit_id"),
        ("FranchiseeId", "franchisee_id"),
        ("OfficeId", "office_id"),
        ("Program", "program"),
        ("VerifiedUnit", "verifiedunit"),
        ("SourceId", "sourceid"),
        ("SourceDate", "source_date"),
        ("UnitStartedDate", "unit_startedate"),
        ("UnitAgreementDate", "unit_agreementdate"),
        ("UnitStoreId", "unit_store__id"),
        ("UnitPOS", "unit_pos"),
    ]
    for pascal, snake in mapping:
        if pascal not in data and snake in data:
            data[pascal] = data[snake]
        if snake not in data and pascal in data:
            data[snake] = data[pascal]
    # Normalize contacts list entries to PascalCase keys
    contacts_raw = data.get("Contacts") or data.get("contacts")
    if isinstance(contacts_raw, list):
        data["Contacts"] = _normalize_contact_list(contacts_raw)
        data["contacts"] = data["Contacts"]


def _normalize_contact_list(raw_list: list) -> list:
    """Normalize contact dicts to PascalCase ContactField keys.
    Keeps minimal fields required by writers.
    """
    out = []
    if not raw_list:
        return []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        c = {}
        # Id
        if item.get(ContactField.ID.value) is not None:
            c[ContactField.ID.value] = _clean_int(item.get(ContactField.ID.value))
        elif item.get("contact_id") is not None:
            c[ContactField.ID.value] = _clean_int(item.get("contact_id"))
        # Name
        c[ContactField.NAME.value] = _clean_str(item.get(ContactField.NAME.value) or item.get("contact_name") or item.get("name"))
        # Phones / emails
        c[ContactField.PHONE1.value] = _clean_str(item.get(ContactField.PHONE1.value) or item.get("contact_phone1") or item.get("phone1") or item.get("phone"))
        c[ContactField.PHONE2.value] = _clean_str(item.get(ContactField.PHONE2.value) or item.get("contact_phone2"))
        c[ContactField.PHONE_EXT.value] = _clean_str(item.get(ContactField.PHONE_EXT.value) or item.get("contact_phone_ext"))
        c[ContactField.EMAIL1.value] = _clean_str(item.get(ContactField.EMAIL1.value) or item.get("contact_email1") or item.get("email"))
        c[ContactField.EMAIL2.value] = _clean_str(item.get(ContactField.EMAIL2.value) or item.get("contact_email2"))
        c[ContactField.TITLE.value] = _clean_str(item.get(ContactField.TITLE.value) or item.get("contact_title"))
        c[ContactField.LINKEDIN.value] = _clean_str(item.get(ContactField.LINKEDIN.value) or item.get("contact_linedlin") or item.get("linkedin"))
        c[ContactField.FACEBOOK.value] = _clean_str(item.get(ContactField.FACEBOOK.value) or item.get("contact_facebook") or item.get("facebook"))
        out.append({k: v for k, v in c.items() if v is not None})
    return out


# ── Phone / email deduplication guards ───────────────────────────────────────

def _dedupe_phone(
    incoming_p1: str | None,
    db_p2: str | None,
) -> tuple[str | None, bool]:
    """
    Write phone1 and dedup phone2.
    If incoming_p1 equals existing DB Phone2, write Phone1 AND clear Phone2 (set null).
    Returns (new_phone1_value_or_None, should_clear_phone2).
    """
    val = (incoming_p1 or "").strip()
    if not val:
        return None, False
    if (db_p2 or "").strip() and val == (db_p2 or "").strip():
        return val, True   # same as phone2 → write phone1, clear phone2
    return val, False


def _dedupe_email(
    incoming_e1: str | None,
    db_e2: str | None,
) -> tuple[str | None, bool]:
    """
    Write email1 and dedup email2.
    If incoming_e1 equals existing DB Email2, write Email AND clear Email2 (set null).
    Returns (new_email_value_or_None, should_clear_email2).
    """
    val = (incoming_e1 or "").strip()
    if not val:
        return None, False
    if (db_e2 or "").strip() and val == (db_e2 or "").strip():
        return val, True   # same as email2 → write email, clear email2
    return val, False


def _apply_franchisee_fields(fr, data: dict) -> None:
    """Apply incoming data onto a Franchisee ORM row (non-empty fields only).

    Reads both ``hq*`` and ``franchisee_*`` key variants with an or-fallback so the
    same helper works across unit_address, hq_address, and partial_update paths.
    Sets ``fr.UpdatedAt`` only when at least one field is written.
    """
    _changed = False

    # ── Franchisee Name ──────────────────────────────────────────────────────
    # Update Franchisee Name ONLY if incoming FranchiseeCompany is present.
    # We do NOT fallback to UnitCompanyName or Contact Name here for updates.
    _co_name = _clean_str(data.get("FranchiseeCompany"), 255)
    if _co_name:
        if not fr.Name or fr.Name != _co_name:
            fr.Name = _co_name
            _changed = True

    # ── HQ Phone1 / Phone2 ──────────────────────────────────────────────────
    # Rule: if an existing Phone1 is present and the incoming phone is different,
    # retain Phone1 and place the new number in Phone2 (don't overwrite).
    # If Phone1 is empty, write directly to Phone1 as before.
    _incoming_p1 = _clean_str(data.get("HQPhone1") or data.get("FranchiseePhone1"), 50)
    if _incoming_p1:
        _existing_p1 = (fr.Phone1 or "").strip()
        _existing_p2 = (fr.Phone2 or "").strip()
        if not _existing_p1:
            # Phone1 is empty → write directly
            fr.Phone1 = _incoming_p1
            _changed = True
        elif _incoming_p1 == _existing_p1:
            # Same as existing Phone1 → no-op
            pass
        elif _incoming_p1 == _existing_p2:
            # New phone already in Phone2 → promote: Phone1=new, clear Phone2
            fr.Phone1 = _incoming_p1
            fr.Phone2 = None
            _changed = True
        else:
            # Different from Phone1 → preserve Phone1, put new in Phone2
            if not _existing_p2 or _incoming_p1 != _existing_p2:
                fr.Phone2 = _incoming_p1
                _changed = True
    else:
        # No incoming Phone1 — check for explicit Phone2 field
        _fp2 = _clean_str(data.get("HQPhone2") or data.get("FranchiseePhone2"), 50)
        if _fp2:
            fr.Phone2 = _fp2
            _changed = True

    _ext = _clean_str(data.get("HQPhoneExt") or data.get("FranchiseeExt1"), 50)
    if _ext:
        fr.Ext1 = _ext
        _changed = True

    # ── HQ Email ────────────────────────────────────────────────────────────
    # Rule: if an existing Email is present and the incoming email is different,
    # retain the existing Email (Franchisee has no Email2 column).
    _em = _clean_str(data.get("HQEmail") or data.get("FranchiseeEmail"), 255)
    if _em:
        _existing_em = (fr.Email or "").strip()
        if not _existing_em:
            # Email is empty → write directly
            fr.Email = _em
            _changed = True
        elif _em.lower() != _existing_em.lower():
            # Different email → preserve existing (no Email2 on Franchisee)
            logger.debug(
                "writers._apply_franchisee_fields.email_skipped_existing_preserved",
                existing_email=_existing_em,
                incoming_email=_em,
            )
        # else: same email → no-op
    _web = _clean_str(data.get("HQWebsite") or data.get("FranchiseeWebsite"), 255)
    if _web:
        fr.Website = _web
        _changed = True
    _desc = _clean_str(data.get("FranchiseeDescription"))
    if _desc:
        fr.Description = _desc
        _changed = True
    _li = _clean_str(data.get("FranchiseeLinkedIn"), 255)
    if _li:
        fr.LinkedIn = _li
        _changed = True
    _fb = _clean_str(data.get("FranchiseeFacebook"), 255)
    if _fb:
        fr.Facebook = _fb
        _changed = True
    _gn = _clean_str(data.get("FranchiseeGeneralNotes"))
    if _gn:
        fr.GeneralNotes = _gn
        _changed = True
    _cn = _clean_str(data.get("FranchiseeCompanyNotes"))
    if _cn:
        fr.CompanyNotes = _cn
        _changed = True
    _v = _clean_int(data.get("VerifiedUnit") or data.get("Verified_Unit"))
    if _v is not None:
        fr.VerifiedUnits = _v
        _changed = True
    if _changed:
        fr.UpdatedAt = datetime.now(timezone.utc)

def _is_different_hq_address(addr_obj, hq_addr1, hq_addr2, hq_city, hq_state, hq_zip) -> bool:
    from app.matching.normalizer import normalize_address, normalize_address_base
    from app.matching.matchers import FieldMatcher
    
    incoming_full = " ".join([s for s in (hq_addr1, hq_addr2) if s])
    existing_full = " ".join([s for s in (addr_obj.Address1, addr_obj.Address2) if s])

    fm = FieldMatcher(normalize_address, threshold=95, base_normalizer=normalize_address_base)
    matched, _, _ = fm.match(incoming_full, existing_full)
    if not matched:
        return True
        
    from app.matching.normalizer import raw_prep, normalize_zip

    if raw_prep(hq_city) != raw_prep(addr_obj.City):
        return True
        
    if raw_prep(hq_state) != raw_prep(addr_obj.State):
        return True
        
    if normalize_zip(hq_zip) != normalize_zip(addr_obj.Zip):
        return True
        
    return False


def _upsert_hq_office(
    db: Session,
    franchisee_id: int,
    data: dict,
    *,
    existing_franchisee_id: Optional[int] = None,
    create_if_missing: bool = True,
) -> Optional[int]:
    """Create or update the IsHQ=True FranchiseeOffice + backing Address for *franchisee_id*.

    - When *existing_franchisee_id* is given, looks for existing HQ offices.
      - If an existing HQ matches the incoming HQ address, updates it in place.
      - If no existing HQ matches, and there are existing HQs, inserts a new different HQ.
    - When no existing office is found and *create_if_missing* is True, inserts a new
      Address + FranchiseeOffice(IsHQ=True).
    - No-ops when no HQ address fields are present in *data*.
    """
    from sqlalchemy import select
    from app.models.existing_data import Address, FranchiseeOffice

    hq_addr1 = _clean_str(data.get("HQAddress1") or data.get("HQAddress"), 500)
    hq_zip   = _clean_str(data.get("HQZip") or data.get("HQZip"), 15)
    if not (hq_addr1 or hq_zip):
        return None

    hq_addr2 = _clean_str(data.get("HQAddress2"), 500)
    hq_city  = _clean_str(data.get("HQCity"), 150)
    hq_state = _clean_str(data.get("HQState"), 5)

    existing_offices = []
    if existing_franchisee_id:
        existing_offices = (
            db.execute(
                select(FranchiseeOffice).where(
                    FranchiseeOffice.FranchiseeID == franchisee_id,
                )
            )
        ).scalars().all()

    matching_office = None
    for office in existing_offices:
        if office.AddressID:
            addr = (
                db.execute(select(Address).where(Address.Id == office.AddressID))
            ).scalar_one_or_none()
            if addr and not _is_different_hq_address(addr, hq_addr1, hq_addr2, hq_city, hq_state, hq_zip):
                matching_office = office
                break

    if matching_office and matching_office.AddressID:
        hq_upd = (
            db.execute(select(Address).where(Address.Id == matching_office.AddressID))
        ).scalar_one_or_none()
        if hq_upd:
            if hq_addr1: hq_upd.Address1 = hq_addr1
            if hq_addr2 is not None: hq_upd.Address2 = hq_addr2
            if hq_city: hq_upd.City = hq_city
            if hq_state: hq_upd.State = hq_state
            if hq_zip: hq_upd.Zip = hq_zip
            hq_upd.UpdatedAt = datetime.now(timezone.utc)
            logger.debug("db_apply.updated", table="Address", record_id=hq_upd.Id, context="hq_existing_franchisee")
        if not matching_office.IsHQ:
            matching_office.IsHQ = True
        return matching_office.Id
    elif len(existing_offices) > 0 or create_if_missing:
        # Create a new address + FranchiseeOffice because either:
        # 1. An existing franchisee has offices, but the incoming HQ is different.
        # 2. Or, the franchisee has no office, and create_if_missing is True.
        hq_addr = Address(
            Address1=hq_addr1 or "",
            Address2=hq_addr2,
            City=hq_city,
            State=hq_state,
            Zip=hq_zip,
            CreatedAt=datetime.now(timezone.utc),
            UpdatedAt=datetime.now(timezone.utc),
        )
        db.add(hq_addr)
        db.commit()
        new_office = FranchiseeOffice(
            FranchiseeID=franchisee_id,
            AddressID=hq_addr.Id,
            IsHQ=True,
        )
        db.add(new_office)
        db.commit()
        logger.debug("db_apply.inserted", table="FranchiseeOffice", franchisee_id=franchisee_id, context="hq_upsert_new")
        return new_office.Id

    return None



def insert_record(
    db: Session,
    data: dict,
    file_type: FileType,
    existing_franchisee_id: Optional[int] = None,
) -> dict:
    from sqlalchemy import select
    from app.models.existing_data import (
        Unit, Address, Brand, Franchisee, Contact,
        FranchiseeOffice, FranchiseeBrand, FranchiseeContact, FranchiseeUnit,
    )

    # Normalize keys so both PascalCase and snake_case are available.
    _ensure_pascal_keys(data)

    if file_type == FileType.hq_address:
        # hq_address: only add/update a FranchiseeOffice+Address for an existing franchisee.
        # Prefer caller-supplied franchisee_id (new_unit_existing_franchisee outcome),
        # fall back to fruns → FranchiseeBrand lookup. Never create Unit or new Franchisee.
        fruns = _none_if_nan(data.get("fruns"))
        franchisee_id: Optional[int] = existing_franchisee_id  # respect caller-supplied ID

        if not franchisee_id and fruns:
            fb_row = (
                db.execute(
                    select(FranchiseeBrand).where(FranchiseeBrand.FRUNS == fruns)
                )
            ).scalars().first()
            if fb_row:
                franchisee_id = fb_row.FranchiseeID

        if not franchisee_id:
            logger.warning("db_apply.hq_insert_skipped", reason="no_franchisee_for_fruns", fruns=fruns)
            return

        _hq_fields_present = [
            k for k, v in {
                "Email": data.get("HQEmail"),
                "Phone1": data.get("HQPhone1"),
                "Phone2": data.get("HQPhone2"),
                "Website": data.get("HQWebsite"),
                "LinkedIn": data.get("FranchiseeLinkedIn"),
                "Facebook": data.get("FranchiseeFacebook"),
                "Address1": data.get("HQAddress1"),
                "City": data.get("HQCity"),
                "State": data.get("HQState"),
                "Zip": data.get("HQZip"),
            }.items() if _clean_str(str(v) if v is not None else None, 1)
        ]
        logger.debug(
            "db_apply.insert_plan",
            file_type="hq_address",
            fruns=fruns,
            franchisee_id=franchisee_id,
            operations=["insert:Address", "insert:FranchiseeOffice", "update:Franchisee"],
            franchisee_fields=_hq_fields_present,
        )

        hq_addr = Address(
            Address1=_clean_str(data.get("HQAddress1"), 500) or "",
            Address2=_clean_str(data.get("HQAddress2"), 500),
            City=_clean_str(data.get("HQCity"), 150),
            State=_clean_str(data.get("HQState"), 5),
            Zip=_clean_str(data.get("HQZip"), 15),
            CreatedAt=datetime.now(timezone.utc),
            UpdatedAt=datetime.now(timezone.utc),
        )
        db.add(hq_addr)
        db.commit()
        logger.debug("db_apply.inserted", table="Address", record_id=hq_addr.Id, context="hq")

        db.add(FranchiseeOffice(FranchiseeID=franchisee_id, AddressID=hq_addr.Id, IsHQ=True))
        db.commit()
        logger.debug("db_apply.inserted", table="FranchiseeOffice", franchisee_id=franchisee_id)

        # Also update Franchisee-level fields if present in the data (email, phone, website, etc.)
        fr_hq = (db.execute(select(Franchisee).where(Franchisee.Id == franchisee_id))).scalar_one_or_none()
        if fr_hq:
            _apply_franchisee_fields(fr_hq, data)
            db.commit()
        return {"OfficeId": hq_addr.Id, "FranchiseeId": franchisee_id}

    if file_type == FileType.unit_address:
        fruns = _none_if_nan(data.get("Fruns"))
        franchisee_id: Optional[int] = None

        _ua_contacts_list = data.get("Contacts") or []
        _ua_contact_names = [
            c.get(ContactField.NAME) or c.get("Name") or ""
            for c in _ua_contacts_list
            if isinstance(c, dict)
        ]
        _ua_contact_names = [n for n in _ua_contact_names if n]
        if not _ua_contact_names and data.get(ContactField.NAME):
            _ua_contact_names = [data[ContactField.NAME]]
        _ua_hq_present = bool(
            _clean_str(data.get("HQAddress1") or data.get("HQAddress"), 500)
            or _clean_str(data.get("HQZip"), 15)
        )
        _ua_outcome = "new_unit_existing_franchisee" if existing_franchisee_id else "new_unit_new_franchisee"
        _ua_ops = ["upsert:Brand", "insert:Address(unit)", "insert:Unit"]
        if existing_franchisee_id:
            _ua_ops.append("update:Franchisee")
        else:
            _ua_ops.append("insert:Franchisee")
        if _ua_contact_names:
            _ua_ops.append(f"insert:Contact(x{len(_ua_contact_names)})")
            _ua_ops.append("link:FranchiseeContact")
        if _ua_hq_present:
            _ua_ops.append("upsert:Address(hq)+FranchiseeOffice")
        _ua_ops += ["link:FranchiseeBrand", "link:FranchiseeUnit"]
        logger.debug(
            "db_apply.insert_plan",
            file_type="unit_address",
            fruns=fruns,
            outcome=_ua_outcome,
            existing_franchisee_id=existing_franchisee_id,
            contact_count=len(_ua_contact_names),
            hq_data_present=_ua_hq_present,
            operations=_ua_ops,
        )

        if fruns:
            brand = (db.execute(select(Brand).where(Brand.FRUNS == fruns))).scalars().first()
            if not brand:
                brand_name = data.get("BrandName") or data.get("brandname") or ""
                brand = Brand(BrandName=brand_name, FRUNS=fruns)
                db.add(brand)
                db.commit()
                logger.debug("db_apply.inserted", table="Brand", record_id=brand.Id, fruns=fruns)

        # Resolve the franchisee display name.
        # For genuinely NEW franchisees, we allow fallback: UnitCompanyName -> Contact Name.
        company_name = _clean_str(data.get("FranchiseeCompany"), 255) or ""

        if not company_name and not existing_franchisee_id:
            # Fallback for brand-new franchisee resolution
            company_name = _clean_str(data.get("UnitCompanyName"), 255) or ""
            if not company_name:
                _raw_contacts = data.get("Contacts") or data.get("contacts") or []
                if isinstance(_raw_contacts, str):
                    import json
                    try:
                        _raw_contacts = json.loads(_raw_contacts)
                    except Exception:
                        _raw_contacts = []
                _contact_names = []
                if isinstance(_raw_contacts, list):
                    for c in _raw_contacts:
                        if isinstance(c, dict):
                            name = c.get("ContactName")
                            if name: _contact_names.append(name)
                        elif isinstance(c, str) and c:
                            _contact_names.append(c)

                # Check flat contact name keys
                flat_contact_name = data.get("ContactName")
                if not _contact_names and flat_contact_name:
                    _contact_names = [flat_contact_name]

                # Fallback to ContactField name
                val_key = ContactField.NAME.value if 'ContactField' in globals() else "ContactName"
                if not _contact_names and data.get(val_key):
                    _contact_names = [data[val_key]]

                if _contact_names:
                    company_name = " / ".join(_contact_names).strip()

        # 2. Check if a franchisee with this exact name already exists for this brand
        fr_existing_by_name = _find_franchisee_by_name_in_brand(db, company_name, fruns)

        # 3. Choose the franchisee to use / update
        if fr_existing_by_name:
            # Transfer to / reuse this existing franchisee found by exact name match
            franchisee_id = fr_existing_by_name.Id
            _apply_franchisee_fields(fr_existing_by_name, data)
            logger.debug("db_apply.reusing_franchisee_by_name", franchisee_id=franchisee_id, name=company_name)
        elif existing_franchisee_id:
            # No name match, but caller supplied an ID -> use/update it
            franchisee_id = existing_franchisee_id
            logger.debug("db_apply.reusing_franchisee", franchisee_id=franchisee_id)
            fr_existing = (db.execute(select(Franchisee).where(Franchisee.Id == franchisee_id, Franchisee.StatusID == 1))).scalar_one_or_none()
            if fr_existing:
                _apply_franchisee_fields(fr_existing, data)
                logger.debug("db_apply.updated", table="Franchisee", record_id=franchisee_id, context="new_unit_existing_franchisee")
        else:
            # Create a brand new franchisee
            if not company_name:
                raise ValueError("Franchisee name is missing - cannot create franchisee")
            
            franchisee = Franchisee(
                Name=company_name,
                Phone1=_clean_str(data.get("HQPhone1") or data.get("FranchiseePhone1"), 50),
                Phone2=_clean_str(data.get("HQPhone2") or data.get("FranchiseePhone2"), 50),
                Ext1=_clean_str(data.get("HQPhoneExt") or data.get("FranchiseeExt1"), 50),
                Email=_clean_str(data.get("HQEmail") or data.get("FranchiseeEmail"), 255),
                Website=_clean_str(data.get("HQWebsite") or data.get("FranchiseeWebsite"), 255),
                Description=_clean_str(data.get("FranchiseeDescription")),
                LinkedIn=_clean_str(data.get("FranchiseeLinkedIn"), 255),
                Facebook=_clean_str(data.get("FranchiseeFacebook"), 255),
                GeneralNotes=_clean_str(data.get("FranchiseeGeneralNotes")),
                CompanyNotes=_clean_str(data.get("FranchiseeCompanyNotes")),
                VerifiedUnits=_clean_int(data.get("VerifiedUnit") or data.get("Verified_Unit")),
                CreatedAt=datetime.now(timezone.utc),
                UpdatedAt=datetime.now(timezone.utc),
            )
            db.add(franchisee)
            db.commit()
            franchisee_id = franchisee.Id
            logger.debug("db_apply.inserted", table="Franchisee", record_id=franchisee_id)

        contact_id: Optional[int] = None
        contacts_data = data.get("Contacts") or []
        first_name = ""
        merged_data = data
        if contacts_data and isinstance(contacts_data[0], dict):
            first_c = contacts_data[0]
            first_name = first_c.get(ContactField.NAME) or first_c.get("Name") or ""
            # Merge contact details with main record data as fallback
            merged_data = {**data, **first_c}
        elif data.get(ContactField.NAME):
            first_name = data[ContactField.NAME]
            merged_data = data

        if first_name:
            contact = _find_or_create_contact(
                db, first_name, merged_data, franchisee_id=franchisee_id,
            )
            contact_id = contact.Id

        addr = Address(
            Address1=_clean_str(data.get("Address1"), 500) or "",
            Address2=_clean_str(data.get("Address2"), 500),
            City=_clean_str(data.get("City"), 150),
            State=_clean_str(data.get("State"), 5),
            Zip=_clean_str(data.get("Zip"), 15),
            CreatedAt=datetime.now(timezone.utc),
            UpdatedAt=datetime.now(timezone.utc),
        )
        db.add(addr)
        db.commit()
        logger.debug("db_apply.inserted", table="Address", record_id=addr.Id)

        unit = Unit(
            FRUNS=_clean_int(fruns),
            AddressID=addr.Id,
            UnitCompanyName=_clean_str(data.get("UnitCompanyName"), 255),
            Program=_clean_str(data.get("Program"), 50),
            UnitNumber=_clean_str(data.get("UnitStoreId"), 25),
            Email=_clean_str(data.get("UnitEmail"), 255),
            Phone1=_clean_str(data.get("UnitPhone"), 50),
            Ext1=_clean_str(data.get("UnitPhoneExt"), 50),
            Phone2=_clean_str(data.get("UnitPhone2"), 50),
            StartedDate=_clean_date(data.get("UnitStartedDate")),
            AgreementDate=_clean_date(data.get("UnitAgreementDate")),
            POS=_clean_str(data.get("UnitPOS"), 255),
            SourceId=_clean_str(data.get("SourceId"), 255),
            SourceDate=_clean_date(data.get("SourceDate")),
            CreatedAt=datetime.now(timezone.utc),
            UpdatedAt=datetime.now(timezone.utc),
        )
        db.add(unit)
        db.commit()
        logger.debug("db_apply.inserted", table="Unit", record_id=unit.Id)

        if fruns and franchisee_id:
            existing_fb = (
                db.execute(
                    select(FranchiseeBrand).where(
                        FranchiseeBrand.FranchiseeID == franchisee_id,
                        FranchiseeBrand.FRUNS == fruns,
                    )
                )
            ).scalars().first()
            if not existing_fb:
                db.add(FranchiseeBrand(FranchiseeID=franchisee_id, FRUNS=fruns))

        db.add(FranchiseeUnit(FranchiseeID=franchisee_id, UnitID=unit.Id))

        if contact_id and franchisee_id:
            existing_fc = (
                db.execute(
                    select(FranchiseeContact).where(
                        FranchiseeContact.FranchiseeID == franchisee_id,
                        FranchiseeContact.ContactID == contact_id,
                    )
                )
            ).scalars().first()
            if not existing_fc:
                db.add(FranchiseeContact(FranchiseeID=franchisee_id, ContactID=contact_id))

        if len(contacts_data) > 1:
            _add_contacts(db, franchisee_id, contacts_data[1:], data)

        if franchisee_id:
            _upsert_hq_office(db, franchisee_id, data, existing_franchisee_id=existing_franchisee_id)
            update_franchisee_unit_count(db, franchisee_id)
        return {"UnitId": unit.Id, "FranchiseeId": franchisee_id}

    elif file_type == FileType.partial_update:
        _pu_franchisee_id = _none_if_nan(data.get("FranchiseeId"))
        _pu_fields_present = [
            k for k, v in {
                "Name": data.get(ContactField.NAME),
                "Email": data.get(ContactField.EMAIL1),
                "Email2": data.get(ContactField.EMAIL2),
                "Phone1": data.get(ContactField.PHONE1),
                "Phone2": data.get(ContactField.PHONE2),
                "Title": data.get(ContactField.TITLE),
                "LinkedIn": data.get(ContactField.LINKEDIN),
                "Facebook": data.get(ContactField.FACEBOOK),
            }.items() if _clean_str(str(v) if v is not None else None, 1)
        ]
        logger.debug(
            "db_apply.insert_plan",
            file_type="partial_update",
            franchisee_id=_pu_franchisee_id,
            operations=["insert:Contact", "link:FranchiseeContact"] if _pu_franchisee_id else ["insert:Contact"],
            contact_fields=_pu_fields_present,
        )

        _pu_fid = _clean_int(_none_if_nan(data.get("FranchiseeId")))
        contact = _find_or_create_contact(
            db, data.get(ContactField.NAME) or "Unknown", data,
            franchisee_id=_pu_fid,
        )

        # Link to franchisee if ID is known
        fid_raw = _none_if_nan(data.get("FranchiseeId"))
        if fid_raw is not None:
            try:
                existing_link = db.execute(
                    select(FranchiseeContact).where(
                        FranchiseeContact.FranchiseeID == int(fid_raw),
                        FranchiseeContact.ContactID == contact.Id,
                    )
                ).scalars().first()
                if not existing_link:
                    db.add(FranchiseeContact(FranchiseeID=int(fid_raw), ContactID=contact.Id))
            except Exception:
                logger.warning("db_apply.link_franchisee_contact_failed", franchisee_id=fid_raw, contact_id=contact.Id)
        return {"ContactId": contact.Id, "FranchiseeId": _pu_fid}


def update_record(
    db: Session,
    record_id: Optional[int],
    data: dict,
    file_type: FileType,
    record=None,
) -> dict:
    if not record_id:
        return {}
    actions = parse_actions(record)
    # Ensure incoming data has both PascalCase and snake_case forms
    _ensure_pascal_keys(data)
    if file_type == FileType.unit_address:
        franchisee_id = _update_unit(db, record_id, data, actions, record=record)
        return {"UnitId": record_id, "FranchiseeId": franchisee_id}
    elif file_type == FileType.hq_address:
        franchisee_id, office_id = _update_hq(db, record_id, data, actions, record=record)
        return {"OfficeId": office_id, "FranchiseeId": franchisee_id}
    elif file_type == FileType.partial_update:
        franchisee_id = _update_contact(db, record_id, data, actions, record=record)
        return {"ContactId": record_id, "FranchiseeId": franchisee_id}
    return {}


def _update_unit(db: Session, unit_id: int, data: dict, actions: list[str], record=None) -> None:
    from sqlalchemy import select
    from app.models.existing_data import Unit, Address, FranchiseeUnit, Contact, FranchiseeContact

    unit = (db.execute(select(Unit).where(Unit.Id == unit_id))).scalar_one_or_none()
    if not unit:
        return None

    if has(actions, A.OVERWRITE_ADDRESS) and unit.AddressID:
        addr = (db.execute(select(Address).where(Address.Id == unit.AddressID))).scalar_one_or_none()
        if addr:
            if data.get("Address1"): addr.Address1 = data["Address1"]
            # if Address2 is explicitly None, we want to clear it; otherwise, update if present
            if data.get("Address2") is not None: addr.Address2 = data["Address2"]
            elif "Address2" in data: addr.Address2 = None
            
            if data.get("City"): addr.City = data["City"]
            if data.get("State"): addr.State = data["State"]
            if data.get("Zip"): addr.Zip = data["Zip"]
            addr.UpdatedAt = datetime.now(timezone.utc)

    if has(actions, A.OVERWRITE_COMPANY):
        if data.get("UnitCompanyName"):
            unit.UnitCompanyName = data["UnitCompanyName"]

    _do_phone = has(actions, A.UPDATE_PHONE_EMAIL)
    _do_email = has(actions, A.UPDATE_PHONE_EMAIL)

    if _do_phone:
        _p1, _clr_p2 = _dedupe_phone(data.get("UnitPhone"), unit.Phone2)
        if _p1:
            unit.Phone1 = _p1
        if _clr_p2:
            unit.Phone2 = None
    if _do_email:
        if "UnitEmail" in data:
            _email = _clean_str(data.get("UnitEmail"), 255)
            unit.Email = _email or None

    _src_id = _clean_str(data.get("SourceId"), 255)
    if _src_id is not None: unit.SourceId = _src_id
    _sd = _clean_date(data.get("SourceDate"))
    if _sd is not None: unit.SourceDate = _sd
    _prog = _clean_str(data.get("Program"), 50)
    if _prog: unit.Program = _prog
    _ext1 = _clean_str(data.get("UnitPhoneExt"), 50)
    if _ext1: unit.Ext1 = _ext1
    
    # overwrite whatever value present in source
    _unum = _clean_str(data.get("UnitStoreId"), 25) or None
    if _unum is not None:
        unit.UnitNumber = _unum
    else:
        existing_unum = unit.UnitNumber
        if existing_unum and existing_unum.strip().upper().startswith("U"):
            unit.UnitNumber = None
    
    _ph2 = _clean_str(data.get("UnitPhone2"), 50)
    if _ph2 and not _do_phone: unit.Phone2 = _ph2
    _started = _clean_date(data.get("UnitStartedDate"))
    if _started is not None: unit.StartedDate = _started
    _agreed = _clean_date(data.get("UnitAgreementDate"))
    if _agreed is not None: unit.AgreementDate = _agreed
    _pos = _clean_str(data.get("UnitPOS"), 255)
    if _pos: unit.POS = _pos
    unit.UpdatedAt = datetime.now(timezone.utc)
    if not unit.CreatedAt: unit.CreatedAt = datetime.now(timezone.utc)

    if not actions:
        if data.get("UnitCompanyName"): unit.UnitCompanyName = data["UnitCompanyName"]
        if data.get("UnitPhone"): unit.Phone1 = data["UnitPhone"]
        if data.get("UnitEmail"): unit.Email = data["UnitEmail"]

    # Fetch FranchiseeUnit first — needed for both franchisee update and transfer
    # Use .first() instead of scalar_one_or_none() because a unit can appear in
    # multiple FranchiseeUnit rows in dirty legacy data.
    fu_row = db.execute(select(FranchiseeUnit).where(FranchiseeUnit.UnitID == unit_id)).scalars().first()

    if has(actions, A.TRANSFER_UNIT) and data.get("MatchedFranchiseeId") and fu_row:
        from app.models.existing_data import FranchiseeBrand
        old_fid = fu_row.FranchiseeID
        new_fid = data["MatchedFranchiseeId"]
        fu_row.FranchiseeID = new_fid
        if unit.FRUNS:
            existing_fb = (
                db.execute(
                    select(FranchiseeBrand).where(
                        FranchiseeBrand.FranchiseeID == new_fid,
                        FranchiseeBrand.FRUNS == unit.FRUNS,
                    )
                )
            ).scalars().first()
            if not existing_fb:
                db.add(FranchiseeBrand(FranchiseeID=new_fid, FRUNS=unit.FRUNS))
        db.commit()
        update_franchisee_unit_count(db, old_fid)
        if new_fid != old_fid:
            update_franchisee_unit_count(db, new_fid)

    # Update associated Franchisee with any HQ / franchisee-level fields
    # NOTE: unit_address files do not carry hqphone1/hqemail columns — this block
    # only has effect when a unit_address schema is extended with HQ fields.
    if fu_row and fu_row.FranchiseeID:
        from app.models.existing_data import Franchisee as _Fr, FranchiseeBrand
        fr = (db.execute(select(_Fr).where(_Fr.Id == fu_row.FranchiseeID))).scalar_one_or_none()
        if fr:
            _incoming_co_name = _clean_str(data.get("FranchiseeCompany"), 255)
            if _incoming_co_name and _incoming_co_name.lower() != (fr.Name or "").strip().lower():
                # Incoming name differs from current franchisee — check if it already
                # exists as another franchisee. If so, auto-transfer instead of rename.
                _name_match = (
                    db.execute(
                        select(_Fr).where(
                            func.lower(func.trim(_Fr.Name)) == _incoming_co_name.strip().lower(),
                            _Fr.StatusID == 1,
                            _Fr.Id != fr.Id,
                        )
                    )
                ).scalars().first()
                if _name_match:
                    # Transfer the FranchiseeUnit to the existing franchisee
                    old_fid = fu_row.FranchiseeID
                    new_fid = _name_match.Id
                    fu_row.FranchiseeID = new_fid
                    # Maintain FranchiseeBrand link if FRUNS present
                    if unit.FRUNS:
                        existing_fb = (
                            db.execute(
                                select(FranchiseeBrand).where(
                                    FranchiseeBrand.FranchiseeID == new_fid,
                                    FranchiseeBrand.FRUNS == unit.FRUNS,
                                )
                            )
                        ).scalars().first()
                        if not existing_fb:
                            db.add(FranchiseeBrand(FranchiseeID=new_fid, FRUNS=unit.FRUNS))
                    db.commit()
                    update_franchisee_unit_count(db, old_fid)
                    update_franchisee_unit_count(db, new_fid)
                    logger.info(
                        "writers.update_record.auto_transfer_franchisee_name_match",
                        unit_id=unit_id,
                        old_franchisee_id=old_fid,
                        new_franchisee_id=new_fid,
                        name=_incoming_co_name,
                    )
                    # Apply any other HQ fields (phone, email, etc.) to the target franchisee
                    # but skip FranchiseeCompany so we don't rename the target
                    _data_without_name = {k: v for k, v in data.items() if k != "FranchiseeCompany"}
                    _apply_franchisee_fields(_name_match, _data_without_name)
                    _upsert_hq_office(db, new_fid, data, existing_franchisee_id=new_fid)
                else:
                    # No conflict — safe to rename the current franchisee
                    _apply_franchisee_fields(fr, data)
                    _upsert_hq_office(db, fu_row.FranchiseeID, data, existing_franchisee_id=fu_row.FranchiseeID)
            else:
                _apply_franchisee_fields(fr, data)
                _upsert_hq_office(db, fu_row.FranchiseeID, data, existing_franchisee_id=fu_row.FranchiseeID)

    if has(actions, A.KEEP_CONTACT):
        return franchisee_id

    franchisee_id: Optional[int] = fu_row.FranchiseeID if fu_row else None
    if franchisee_id:
        incoming_contacts = [c for c in (data.get("contacts") or []) if isinstance(c, dict)]

        if has(actions, A.OVERWRITE_CONTACT) and incoming_contacts:
            existing_links = (
                db.execute(select(FranchiseeContact).where(FranchiseeContact.FranchiseeID == franchisee_id))
            ).scalars().all()

            if existing_links:
                # Load all existing contact objects keyed by normalised name
                existing_contact_objs = {}
                for link in existing_links:
                    c_obj = db.execute(select(Contact).where(Contact.Id == link.ContactID)).scalar_one_or_none()
                    if c_obj:
                        existing_contact_objs[c_obj.Name.strip().upper()] = c_obj

                # Match each incoming contact to an existing contact by name; fall back to
                # creating a new contact when no name match is found.
                edited_fields = record.EditedData if record else None
                for inc_idx, inc_c in enumerate(incoming_contacts):
                    if not isinstance(inc_c, dict):
                        continue
                    # Allow edited flat fields to override the first contact's fields
                    if inc_idx == 0 and edited_fields:
                        inc_c = dict(inc_c)
                        for k in [ContactField.PHONE1, ContactField.PHONE2, ContactField.PHONE_EXT,
                                  ContactField.EMAIL1, ContactField.EMAIL2, ContactField.TITLE,
                                  ContactField.LINKEDIN, ContactField.FACEBOOK]:
                            if k in edited_fields:
                                inc_c[k] = edited_fields[k]

                    inc_name = (inc_c.get(ContactField.NAME) or "").strip()
                    if not inc_name:
                        continue

                    matched_obj = existing_contact_objs.get(inc_name.upper())
                    if matched_obj:
                        # Update in-place — name matches, just refresh other fields
                        merged = {**data, **inc_c}
                        _cp1, _clr_cp2 = _dedupe_phone(merged.get(ContactField.PHONE1), matched_obj.Phone2)
                        if _cp1:                              matched_obj.Phone1 = _cp1
                        if _clr_cp2:                         matched_obj.Phone2 = None
                        elif merged.get(ContactField.PHONE2):   matched_obj.Phone2 = merged[ContactField.PHONE2]
                        if merged.get(ContactField.PHONE_EXT):  matched_obj.Ext1   = merged[ContactField.PHONE_EXT]
                        _raw_e1 = merged.get(ContactField.EMAIL1) or merged.get("unit_email")
                        _ce1, _clr_ce2 = _dedupe_email(_raw_e1, matched_obj.Email2)
                        if _ce1:                              matched_obj.Email  = _ce1
                        if _clr_ce2:                         matched_obj.Email2 = None
                        elif merged.get(ContactField.EMAIL2):   matched_obj.Email2 = merged[ContactField.EMAIL2]
                        if merged.get(ContactField.TITLE):      matched_obj.Title    = merged[ContactField.TITLE]
                        if merged.get(ContactField.LINKEDIN):   matched_obj.LinkedIn = merged[ContactField.LINKEDIN]
                        if merged.get(ContactField.FACEBOOK):   matched_obj.Facebook = merged[ContactField.FACEBOOK]
                        matched_obj.UpdatedAt = datetime.now(timezone.utc)
                    else:
                        # No existing contact with this name — add as new
                        _add_contacts(db, franchisee_id, [inc_c], data)
            else:
                # No existing contacts — insert all incoming
                _add_contacts(db, franchisee_id, incoming_contacts, data)
        elif (has(actions, A.ADD_INCOMING_CONTACT) or has(actions, A.ADD_NEW_CONTACT)) and incoming_contacts:
            _add_contacts(db, franchisee_id, incoming_contacts, data)
    return franchisee_id


def _find_or_create_contact(
    db: Session, name: str, data: dict, franchisee_id: Optional[int] = None,
) -> "Contact":
    """Return the franchisee's own Contact with a matching name (case-insensitive) or create a new one.

    Client requirement: the lookup NEVER goes outside *franchisee_id*. The same person can
    legitimately exist as a separate contact (with its own brand/title/phone/email) under two
    different franchisees, so a same-named contact of another franchisee must not be reused,
    updated or re-linked. That also applies when no franchisee is known: a new contact is created.
    """
    from app.models.existing_data import Contact, FranchiseeContact
    from sqlalchemy import select

    lookup_name = _clean_str(name, 255) or "Unknown"
    lower_name = lookup_name.strip().lower()

    existing = None
    source = None

    # Only the franchisee's existing contacts are searched
    if franchisee_id:
        existing = db.execute(
            select(Contact)
            .join(FranchiseeContact, FranchiseeContact.ContactID == Contact.Id)
            .where(
                FranchiseeContact.FranchiseeID == franchisee_id,
                func.lower(func.trim(Contact.Name)) == lower_name,
            )
        ).scalars().first()
        if existing:
            source = "franchisee_contact"

    if existing:
        logger.debug("db_apply.contact_reused", contact_id=existing.Id, name=lookup_name, source=source)
        # Check and update fields if new values are provided in data
        changed = False
        _p1, _clr_p2 = _dedupe_phone(_clean_str(data.get(ContactField.PHONE1), 255), existing.Phone2)
        if _p1 and existing.Phone1 != _p1:
            existing.Phone1 = _p1
            changed = True
        if _clr_p2 and existing.Phone2 is not None:
            existing.Phone2 = None
            changed = True
        else:
            _p2 = _clean_str(data.get(ContactField.PHONE2), 255)
            if _p2 and existing.Phone2 != _p2:
                existing.Phone2 = _p2
                changed = True
        _ext = _clean_str(data.get(ContactField.PHONE_EXT), 50)
        if _ext and existing.Ext1 != _ext:
            existing.Ext1 = _ext
            changed = True
        _e1 = _clean_str(data.get(ContactField.EMAIL1) or data.get("unit_email"), 150)
        _ce1, _clr_ce2 = _dedupe_email(_e1, existing.Email2)
        if _ce1 and existing.Email != _ce1:
            existing.Email = _ce1
            changed = True
        if _clr_ce2 and existing.Email2 is not None:
            existing.Email2 = None
            changed = True
        else:
            _e2 = _clean_str(data.get(ContactField.EMAIL2), 150)
            if _e2 and existing.Email2 != _e2:
                existing.Email2 = _e2
                changed = True
        _title = _clean_str(data.get(ContactField.TITLE), 255)
        if _title and existing.Title != _title:
            existing.Title = _title
            changed = True
        _li = _clean_str(data.get(ContactField.LINKEDIN), 255)
        if _li and existing.LinkedIn != _li:
            existing.LinkedIn = _li
            changed = True
        _fb = _clean_str(data.get(ContactField.FACEBOOK), 255)
        if _fb and existing.Facebook != _fb:
            existing.Facebook = _fb
            changed = True
        _haid = _clean_int(data.get("contact_home_address_id"))
        if _haid is not None and existing.HomeAddressID != _haid:
            existing.HomeAddressID = _haid
            changed = True
        if changed:
            existing.UpdatedAt = datetime.now(timezone.utc)
            db.add(existing)
            db.commit()
            logger.debug("db_apply.contact_updated", contact_id=existing.Id, name=lookup_name)
        return existing

    new_contact = Contact(
        Name=lookup_name,
        Phone1=_clean_str(data.get(ContactField.PHONE1), 255),
        Ext1=_clean_str(data.get(ContactField.PHONE_EXT), 50),
        Phone2=_clean_str(data.get(ContactField.PHONE2), 255),
        Email=_clean_str(data.get(ContactField.EMAIL1) or data.get("UnitEmail"), 150),
        Email2=_clean_str(data.get(ContactField.EMAIL2), 150),
        Title=_clean_str(data.get(ContactField.TITLE), 255),
        LinkedIn=_clean_str(data.get(ContactField.LINKEDIN), 255),
        Facebook=_clean_str(data.get(ContactField.FACEBOOK), 255),
        HomeAddressID=_clean_int(data.get("ContactHomeAddressId")),
        CreatedAt=datetime.now(timezone.utc),
        UpdatedAt=datetime.now(timezone.utc),
    )
    db.add(new_contact)
    db.commit()
    logger.debug("db_apply.inserted", table="Contact", record_id=new_contact.Id)
    return new_contact


def _add_contacts(db: Session, franchisee_id: int, contacts_list: list, data: dict) -> None:
    from app.models.existing_data import FranchiseeContact

    for item in contacts_list:
        if isinstance(item, dict):
            name = item.get(ContactField.NAME) or item.get("Name") or ""
            merged_data = {**data, **item}
            if not name:
                continue

            contact = _find_or_create_contact(
                db, name, merged_data, franchisee_id=franchisee_id,
            )
            # Only link if not already linked to this franchisee
            existing_link = db.execute(
                select(FranchiseeContact).where(
                    FranchiseeContact.FranchiseeID == franchisee_id,
                    FranchiseeContact.ContactID == contact.Id,
                )
            ).scalars().first()
            if not existing_link:
                db.add(FranchiseeContact(FranchiseeID=franchisee_id, ContactID=contact.Id))
    db.commit()


def _update_hq(db: Session, unit_id: int, data: dict, actions: list[str], record=None) -> tuple[Optional[int], Optional[int]]:
    """
    hq_address update path.
    record_id is a Unit.Id (from the matching engine — same as _update_unit).
    Walk: Unit → FranchiseeUnit → Franchisee → FranchiseeOffice(IsHQ=True).
    Only touches the HQ Address + Franchisee row; never touches the Unit itself.
    """
    from sqlalchemy import select
    from app.models.existing_data import (
        Unit, FranchiseeUnit, Franchisee as _Fr,
    )

    unit = (db.execute(select(Unit).where(Unit.Id == unit_id))).scalar_one_or_none()
    if not unit:
        return None, None

    fu_row = (
        db.execute(select(FranchiseeUnit).where(FranchiseeUnit.UnitID == unit_id))
    ).scalars().first()
    if not fu_row or not fu_row.FranchiseeID:
        logger.warning("db_apply.hq_update_skipped", reason="no_franchisee_unit", unit_id=unit_id)
        return None, None

    franchisee_id = fu_row.FranchiseeID

    # Delegate to _upsert_hq_office
    office_id = _upsert_hq_office(db, franchisee_id, data, existing_franchisee_id=franchisee_id, create_if_missing=True)

    # Update Franchisee HQ-level fields
    fr = (db.execute(select(_Fr).where(_Fr.Id == franchisee_id))).scalar_one_or_none()
    if fr:
        _apply_franchisee_fields(fr, data)
        db.commit()

    return franchisee_id, office_id


def _update_contact(db: Session, contact_id: int, data: dict, actions: list[str], record=None) -> None:
    from sqlalchemy import select
    from app.models.existing_data import (
        Contact, FranchiseeContact, Franchisee as _Fr,
        FranchiseeOffice, Address,
    )

    contact = (db.execute(select(Contact).where(Contact.Id == contact_id))).scalar_one_or_none()
    if not contact:
        return None

    if has(actions, A.OVERWRITE_CONTACT) or not actions:
        _cname = _clean_str(data.get(ContactField.NAME), 255)
        if _cname:
            contact.Name = _cname
        _ce1, _clr_ce2 = _dedupe_email(_clean_str(data.get(ContactField.EMAIL1), 150), contact.Email2)
        if _ce1:
            contact.Email = _ce1
        if _clr_ce2:
            contact.Email2 = None
        else:
            _ce2 = _clean_str(data.get(ContactField.EMAIL2), 150)
            if _ce2: contact.Email2 = _ce2
        _cp1, _clr_cp2 = _dedupe_phone(_clean_str(data.get(ContactField.PHONE1), 255), contact.Phone2)
        if _cp1:
            contact.Phone1 = _cp1
        if _clr_cp2:
            contact.Phone2 = None
        else:
            _cp2 = _clean_str(data.get(ContactField.PHONE2), 255)
            if _cp2: contact.Phone2 = _cp2
        _cext = _clean_str(data.get(ContactField.PHONE_EXT), 50)
        if _cext: contact.Ext1 = _cext
        _ctitle = _clean_str(data.get(ContactField.TITLE), 255)
        if _ctitle: contact.Title = _ctitle
        _cli = _clean_str(data.get(ContactField.LINKEDIN), 255)
        if _cli: contact.LinkedIn = _cli
        _cfb = _clean_str(data.get(ContactField.FACEBOOK), 255)
        if _cfb: contact.Facebook = _cfb
        _haid = _clean_int(data.get("contact_home_address_id"))
        if _haid is not None:
            contact.HomeAddressID = _haid
        contact.UpdatedAt = datetime.now(timezone.utc)
        if not contact.CreatedAt: contact.CreatedAt = datetime.now(timezone.utc)

    # Resolve franchisee: prefer explicit franchisee_id in data, else look up via FranchiseeContact
    franchisee_id: Optional[int] = None
    fid_raw = _none_if_nan(data.get("FranchiseeId"))
    if fid_raw is not None:
        try:
            franchisee_id = int(fid_raw)
        except Exception:
            franchisee_id = None
    else:
        fc_row = (
            db.execute(
                select(FranchiseeContact).where(FranchiseeContact.ContactID == contact_id)
            )
        ).scalars().first()
        if fc_row:
            franchisee_id = fc_row.FranchiseeID

    # Update Franchisee-level fields if present
    if franchisee_id:
        fr = (db.execute(select(_Fr).where(_Fr.Id == franchisee_id))).scalar_one_or_none()
        if fr:
            _apply_franchisee_fields(fr, data)
        _upsert_hq_office(db, franchisee_id, data, existing_franchisee_id=franchisee_id, create_if_missing=False)
    return franchisee_id


def mark_office_as_hq(db: Session, office_id: int, data: dict) -> dict:
    """
    Ensure this FranchiseeOffice is the sole IsHQ=True for its franchisee and
    refresh its Address + Franchisee HQ fields from incoming ``data``.
    """
    from sqlalchemy import select, update as sa_update
    from app.models.existing_data import Address, Franchisee, FranchiseeOffice

    office = (
        db.execute(select(FranchiseeOffice).where(FranchiseeOffice.Id == office_id))
    ).scalar_one_or_none()
    if not office:
        logger.warning("db_apply.mark_hq_skipped", reason="office_not_found", office_id=office_id)
        return

    fid = office.FranchiseeID
    db.execute(
        sa_update(FranchiseeOffice)
        .where(FranchiseeOffice.FranchiseeID == fid)
        .values(IsHQ=False)
    )
    office.IsHQ = True

    hq_addr1 = _clean_str(data.get("hq_address1") or data.get("hq_address"), 500)
    hq_zip = _clean_str(data.get("hqzip"), 15)
    if office.AddressID and (hq_addr1 or hq_zip or data.get("hqcity") or data.get("hqstate")):
        addr = (
            db.execute(select(Address).where(Address.Id == office.AddressID))
        ).scalar_one_or_none()
        if addr:
            if hq_addr1:
                addr.Address1 = hq_addr1
            _a2 = _clean_str(data.get("hq_address2"), 500)
            if _a2 is not None:
                addr.Address2 = _a2
            _city = _clean_str(data.get("hqcity"), 150)
            if _city:
                addr.City = _city
            _state = _clean_str(data.get("hqstate"), 5)
            if _state:
                addr.State = _state
            if hq_zip:
                addr.Zip = hq_zip
            addr.UpdatedAt = datetime.now(timezone.utc)

    fr = (db.execute(select(Franchisee).where(Franchisee.Id == fid))).scalar_one_or_none()
    if fr:
        _fp1, _clr_fp2 = _dedupe_phone(_clean_str(data.get("hqphone1"), 50), fr.Phone2)
        if _fp1:
            fr.Phone1 = _fp1
        if _clr_fp2:
            fr.Phone2 = None
        else:
            _ph2 = _clean_str(data.get("hqphone2"), 50)
            if _ph2: fr.Phone2 = _ph2
        _ext = _clean_str(data.get("hqphone_ext"), 50)
        if _ext: fr.Ext1 = _ext
        _em = _clean_str(data.get("hqemail"), 255)
        if _em: fr.Email = _em
        _web = _clean_str(data.get("hqwebsite"), 255)
        if _web: fr.Website = _web
        fr.UpdatedAt = datetime.now(timezone.utc)

    db.commit()
    logger.debug("db_apply.marked_hq_office", OfficeId=office_id, FranchiseeId=fid)
    return {"OfficeId": office_id, "FranchiseeId": fid}


def create_hq_office(db: Session, franchisee_id: int, data: dict) -> dict:
    """Insert Address + FranchiseeOffice(IsHQ=True) for an existing franchisee."""
    from sqlalchemy import update as sa_update
    from app.models.existing_data import Address, FranchiseeOffice

    db.execute(
        sa_update(FranchiseeOffice)
        .where(FranchiseeOffice.FranchiseeID == franchisee_id)
        .values(IsHQ=False)
    )

    hq_addr = Address(
        Address1=_clean_str(data.get("hq_address1") or data.get("hq_address"), 500) or "",
        Address2=_clean_str(data.get("hq_address2"), 500),
        City=_clean_str(data.get("hqcity"), 150),
        State=_clean_str(data.get("hqstate"), 5),
        Zip=_clean_str(data.get("hqzip"), 15),
        CreatedAt=datetime.now(timezone.utc),
        UpdatedAt=datetime.now(timezone.utc),
    )
    db.add(hq_addr)
    db.commit()
    db.add(FranchiseeOffice(FranchiseeID=franchisee_id, AddressID=hq_addr.Id, IsHQ=True))
    db.commit()
    logger.debug("db_apply.created_hq_office", FranchiseeId=franchisee_id, AddressId=hq_addr.Id)
    # Fetch office ID
    from sqlalchemy import select
    office = db.execute(
        select(FranchiseeOffice).where(
            FranchiseeOffice.FranchiseeID == franchisee_id,
            FranchiseeOffice.AddressID == hq_addr.Id
        )
    ).scalars().first()
    return {"OfficeId": office.Id if office else None, "FranchiseeId": franchisee_id}


def archive_record(db: Session, unit_id: Optional[int], file_type: FileType) -> None:
    if not unit_id:
        return

    if file_type == FileType.unit_address:
        _delete_unit_and_relations(db, unit_id)
    elif file_type == FileType.hq_address:
        _delete_office_and_relations(db, unit_id)
    elif file_type == FileType.partial_update:
        _delete_contact_and_relations(db, unit_id)


def delete_unselected_candidates(db: Session, record) -> None:
    """Delete all candidate rows for this RecordId EXCEPT the selected matches (IsSelectedMatch = 1)."""
    from sqlalchemy import delete, select
    outcome_str = getattr(record, "Outcome", None) or getattr(record, "outcome_str", None) or ""

    if record.FileTypeId in (1, 2):
        from app.models.record_types import UnitCandidateRecord
        cands = db.execute(
            select(UnitCandidateRecord).where(UnitCandidateRecord.RecordId == record.Id)
        ).scalars().all()
        if cands:
            selected_count = 0
            for c in cands:
                if c.IsSelectedMatch == 1:
                    if selected_count == 0:
                        selected_count += 1
                    else:
                        c.IsSelectedMatch = 0

            if selected_count == 0:
                match_detail = record.MatchDetail or {}
                munit = record.MatchedUnitId or match_detail.get("matched_unit_id") or match_detail.get("MatchedUnitId")
                mfid = record.MatchedFranchiseeId
                flagged = False
                if munit:
                    for c in cands:
                        if c.UnitId == munit:
                            c.IsSelectedMatch = 1
                            flagged = True
                            break
                if not flagged and mfid:
                    for c in cands:
                        if c.FranchiseeId == mfid:
                            c.IsSelectedMatch = 1
                            flagged = True
                            break
                if not flagged:
                    cands[0].IsSelectedMatch = 1
            db.flush()

            if outcome_str == "new_unit_existing_franchisee" or (not record.MatchedUnitId and record.MatchedFranchiseeId):
                from app.db.crud_project import _clear_candidate_unit_details
                for c in cands:
                    if c.IsSelectedMatch == 1:
                        _clear_candidate_unit_details(c)
                db.flush()

        db.execute(
            delete(UnitCandidateRecord)
            .where(
                UnitCandidateRecord.RecordId == record.Id,
                UnitCandidateRecord.IsSelectedMatch != 1
            )
        )
        db.commit()
        logger.debug("db_apply.delete_unselected_candidates.unit_candidates", record_id=record.Id, matched_unit_id=record.MatchedUnitId, matched_franchisee_id=record.MatchedFranchiseeId, outcome=outcome_str)
    elif record.FileTypeId == 3:
        from app.models.record_types import PartialCandidateRecord
        cands = db.execute(
            select(PartialCandidateRecord).where(PartialCandidateRecord.RecordId == record.Id)
        ).scalars().all()
        if cands:
            has_selected = any(c.IsSelectedMatch == 1 for c in cands)
            if not has_selected:
                match_detail = record.MatchDetail or {}
                munit = record.MatchedUnitId or match_detail.get("matched_unit_id") or match_detail.get("MatchedUnitId")
                mcontact = match_detail.get("matched_contact_id") or match_detail.get("MatchedContactId")
                mfid = record.MatchedFranchiseeId

                if not mcontact and hasattr(record, "partial_record") and record.partial_record:
                    mcontact = record.partial_record.ContactId
                if not munit and hasattr(record, "partial_record") and record.partial_record:
                    munit = record.partial_record.UnitId
                if not mfid and hasattr(record, "partial_record") and record.partial_record:
                    mfid = record.partial_record.FranchiseeId

                flagged = False
                if mcontact:
                    for c in cands:
                        if c.ContactId == mcontact:
                            c.IsSelectedMatch = 1
                            flagged = True
                            break
                if not flagged and munit:
                    for c in cands:
                        if c.UnitId == munit:
                            c.IsSelectedMatch = 1
                            flagged = True
                            break
                if not flagged and mfid:
                    for c in cands:
                        if c.FranchiseeId == mfid:
                            c.IsSelectedMatch = 1
                            flagged = True
                            break
                if not flagged:
                    cands[0].IsSelectedMatch = 1
                db.flush()

        db.execute(
            delete(PartialCandidateRecord)
            .where(
                PartialCandidateRecord.RecordId == record.Id,
                PartialCandidateRecord.IsSelectedMatch != 1
            )
        )
        db.commit()
        logger.debug("db_apply.delete_unselected_candidates.partial_candidates", record_id=record.Id)


def delete_marked_candidates(db: Session, record, file_type: FileType, user=None) -> None:
    """Delete database candidates that were marked for deletion during review."""
    match_detail = record.MatchDetail or {}
    deleted_candidate_ids = match_detail.get("deleted_candidate_ids")
    if not deleted_candidate_ids or not isinstance(deleted_candidate_ids, list):
        return

    project_sub_type = record.project.SubType if (record and record.project) else None
    if file_type == FileType.partial_update and project_sub_type == "units_for_franchisee":
        file_type = FileType.unit_address

    matched_unit_id = match_detail.get("MatchedUnitId") or match_detail.get("matched_unit_id")
    matched_office_id = match_detail.get("MatchedOfficeId") or match_detail.get("matched_office_id")
    matched_ids = {
        int(matched_unit_id) if matched_unit_id else None,
        int(matched_office_id) if matched_office_id else None,
        int(record.MatchedFranchiseeId) if record.MatchedFranchiseeId else None,
    }
    matched_ids.discard(None)

    logger.debug("db_apply.delete_marked_candidates.started", record_id=record.Id, count=len(deleted_candidate_ids))
    for cid_val in deleted_candidate_ids:
        try:
            cid = int(cid_val)
        except (ValueError, TypeError):
            logger.warning("db_apply.delete_marked_candidates.invalid_id", record_id=record.Id, candidate_id=cid_val)
            continue

        if cid in matched_ids:
            logger.info("db_apply.delete_marked_candidates.skip_matched", record_id=record.Id, candidate_id=cid)
            continue

        if file_type == FileType.unit_address:
            from app.db.crud_project import review_db_only_record
            class SystemUser:
                Id = "system"
                Name = "System"
            
            review_db_only_record(
                db=db,
                record_id=-cid,
                reviewer_id=(user.Id if user else "system"),
                review_status="approved",
                deleted_candidate_ids=None,
                user=(user if user else SystemUser())
            )
        elif file_type == FileType.hq_address:
            _delete_office_and_relations(db, cid)
        elif file_type == FileType.partial_update:
            _delete_contact_and_relations(db, cid)


def _delete_address_if_unreferenced(db: Session, address_id: int) -> None:
    from app.models.existing_data import Address, Unit, FranchiseeOffice, Contact
    from sqlalchemy import select

    # Check if the address is still referenced by any other row
    has_unit = db.execute(select(Unit.Id).where(Unit.AddressID == address_id).limit(1)).scalar()
    has_office = db.execute(select(FranchiseeOffice.Id).where(FranchiseeOffice.AddressID == address_id).limit(1)).scalar()
    has_contact = db.execute(select(Contact.Id).where(Contact.HomeAddressID == address_id).limit(1)).scalar()

    if not has_unit and not has_office and not has_contact:
        addr = db.get(Address, address_id)
        if addr:
            db.delete(addr)
            db.commit()
            logger.debug("db_apply.delete_address.unreferenced_deleted", address_id=address_id)


def _delete_unit_and_relations(db: Session, unit_id: int) -> None:
    from app.models.existing_data import Unit, FranchiseeUnit
    from sqlalchemy import delete, select

    unit = db.get(Unit, unit_id)
    if not unit:
        logger.debug("db_apply.delete_unit.not_found", unit_id=unit_id)
        return

    address_id = unit.AddressID

    # Capture franchisee before removing the junction
    fu_row = db.execute(select(FranchiseeUnit).where(FranchiseeUnit.UnitID == unit_id)).scalars().first()
    franchisee_id: Optional[int] = fu_row.FranchiseeID if fu_row else None

    # Delete junction rows
    db.execute(delete(FranchiseeUnit).where(FranchiseeUnit.UnitID == unit_id))

    # Delete the Unit itself
    db.delete(unit)
    db.commit()
    logger.debug("db_apply.delete_unit.deleted_unit", unit_id=unit_id)

    if franchisee_id:
        update_franchisee_unit_count(db, franchisee_id)

    # Clean up address if unreferenced
    if address_id:
        _delete_address_if_unreferenced(db, address_id)


def _delete_office_and_relations(db: Session, office_id: int) -> None:
    from app.models.existing_data import FranchiseeOffice

    office = db.get(FranchiseeOffice, office_id)
    if not office:
        logger.debug("db_apply.delete_office.not_found", office_id=office_id)
        return

    address_id = office.AddressID

    # Delete the FranchiseeOffice row itself
    db.delete(office)
    db.commit()
    logger.debug("db_apply.delete_office.deleted_office", office_id=office_id)

    # Clean up address if unreferenced
    if address_id:
        _delete_address_if_unreferenced(db, address_id)


def _delete_contact_and_relations(db: Session, contact_id: int) -> None:
    from app.models.existing_data import Contact, FranchiseeContact, ContactBrand
    from sqlalchemy import delete

    contact = db.get(Contact, contact_id)
    if not contact:
        logger.debug("db_apply.delete_contact.not_found", contact_id=contact_id)
        return

    address_id = contact.HomeAddressID

    # Delete junctions
    db.execute(delete(FranchiseeContact).where(FranchiseeContact.ContactID == contact_id))
    db.execute(delete(ContactBrand).where(ContactBrand.ContactID == contact_id))

    # Delete Contact itself
    db.delete(contact)
    db.commit()
    logger.debug("db_apply.delete_contact.deleted_contact", contact_id=contact_id)

    # Clean up address if unreferenced
    if address_id:
        _delete_address_if_unreferenced(db, address_id)


def update_franchisee_unit_count(db: Session, franchisee_id: Optional[int]) -> None:
    if not franchisee_id:
        return
    db.flush()
    from app.models.existing_data import Franchisee, FranchiseeUnit
    from sqlalchemy import select, func
    from datetime import datetime, timezone

    count = db.execute(
        select(func.count(FranchiseeUnit.UnitID)).where(FranchiseeUnit.FranchiseeID == franchisee_id)
    ).scalar() or 0

    franchisee = db.get(Franchisee, franchisee_id)
    if franchisee:
        franchisee.CalculatedUnits = count
        if count == 0:
            if franchisee.StatusID != 3:
                from app.db.crud_logs import log_entity_change
                log_entity_change(
                    db,
                    entity_type="Franchisee",
                    entity_id=franchisee.Id,
                    action="UPDATE",
                    franchisee_id=franchisee.Id,
                    field_changes=[{
                        "field": "StatusID",
                        "old_value": franchisee.StatusID,
                        "new_value": 3
                    }],
                    trigger="system"
                )
            franchisee.StatusID = 3  # Franchisee marked as deleted
            franchisee.UpdatedAt = datetime.now(timezone.utc)
            logger.debug("db_apply.updated_franchisee_unit_count.marked_deleted", franchisee_id=franchisee_id)
        db.add(franchisee)
        db.commit()
        logger.debug("db_apply.updated_franchisee_unit_count", franchisee_id=franchisee_id, calculated_units=count)

