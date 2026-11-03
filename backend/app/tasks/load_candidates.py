"""Load DB candidates for import matching — unit/HQ bulk snapshot, HQ x-brand narrow, contact per-row narrow."""
from __future__ import annotations

import re
import structlog
from collections import defaultdict
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import aliased

from app.enums import FileType, ContactField

logger = structlog.get_logger(__name__)

# Match _task_import: SQL Server parameter limit for IN clauses
_MAX_IN = 2000
_ACTIVE_FRANCHISEE_STATUS = "Active"

_SKIP_TOKENS = {"LLC", "INC", "CORP", "CO", "LTD", "GROUP", "THE", "AND", "OF"}


def first_alpha_token(s: str | None, min_len: int = 4) -> str:
    if not s:
        return ""
    for word in str(s).upper().split():
        clean = "".join(c for c in word if c.isalpha())
        if len(clean) >= min_len and clean not in _SKIP_TOKENS:
            return clean
    return ""


def _clean_incoming_str(val: any) -> str:
    if val is None:
        return ""
    # Check for pandas/float NaN
    if isinstance(val, float):
        import math
        if math.isnan(val):
            return ""
    s = str(val).strip()
    if s.lower() in ("nan", "none"):
        return ""
    return s





def _contact_candidate_row(r) -> dict:
    cid = getattr(r, ContactField.ID, None)
    return {
        ContactField.ID: cid,
        "FranchiseeId": getattr(r, "FranchiseeId", None),
        "FranchiseeCompany": getattr(r, "FranchiseeCompany", None) or "",
        "Fruns": getattr(r, "Fruns", None),
        "BrandName": getattr(r, "BrandName", None),
        ContactField.NAME: getattr(r, ContactField.NAME, None),
        ContactField.PHONE1: getattr(r, ContactField.PHONE1, None),
        ContactField.PHONE_EXT: getattr(r, ContactField.PHONE_EXT, None),
        ContactField.PHONE2: getattr(r, ContactField.PHONE2, None),
        ContactField.EMAIL1: getattr(r, ContactField.EMAIL1, None),
        ContactField.EMAIL2: getattr(r, ContactField.EMAIL2, None),
        ContactField.TITLE: getattr(r, ContactField.TITLE, None),
        "UnitCompanyName": getattr(r, "FranchiseeCompany", None) or "",
        ContactField.LINKEDIN: getattr(r, ContactField.LINKEDIN, None),
        ContactField.FACEBOOK: getattr(r, ContactField.FACEBOOK, None),
    }


def load_contact_candidates_by_ids(
    db, contact_ids: list[int], applied_unit_ids: set[int]
) -> dict[int, dict]:
    if not contact_ids:
        return {}
    from app.models.existing_data import (
        Brand,
        Contact,
        Franchisee,
        FranchiseeBrand,
        FranchiseeContact,
    )

    out: dict[int, dict] = {}
    for i in range(0, len(contact_ids), _MAX_IN):
        batch = contact_ids[i : i + _MAX_IN]
        stmt = (
            select(
                Contact.Id.label(ContactField.ID),
                Contact.Name.label(ContactField.NAME),
                Contact.Phone1.label(ContactField.PHONE1),
                Contact.Ext1.label(ContactField.PHONE_EXT),
                Contact.Phone2.label(ContactField.PHONE2),
                Contact.Email.label(ContactField.EMAIL1),
                Contact.Email2.label(ContactField.EMAIL2),
                Contact.LinkedIn.label(ContactField.LINKEDIN),
                Contact.Facebook.label(ContactField.FACEBOOK),
                Contact.Title.label(ContactField.TITLE),
                Franchisee.Id.label("FranchiseeId"),
                Franchisee.Name.label("FranchiseeCompany"),
                Brand.BrandName.label("BrandName"),
                Brand.FRUNS.label("Fruns"),
            )
            .outerjoin(FranchiseeContact, FranchiseeContact.ContactID == Contact.Id)
            .outerjoin(Franchisee, FranchiseeContact.FranchiseeID == Franchisee.Id)
            .outerjoin(FranchiseeBrand, FranchiseeBrand.FranchiseeID == Franchisee.Id)
            .outerjoin(Brand, FranchiseeBrand.FRUNS == Brand.FRUNS)
            .where(Contact.Id.in_(batch))
            .where(Franchisee.StatusID == 1)
        )
        rows = (db.execute(stmt)).all()
        seen: set[int] = set()
        for r in rows:
            cid = getattr(r, ContactField.ID)
            if cid in seen:
                continue
            seen.add(cid)
            if cid in applied_unit_ids:
                continue
            out[cid] = _contact_candidate_row(r)
    return out


def load_contacts_by_franchisee_ids(
    db, franchisee_ids: list[int], applied_unit_ids: set[int]
) -> dict[int, list[dict]]:
    if not franchisee_ids:
        return {}
    from app.models.existing_data import (
        Brand,
        Contact,
        Franchisee,
        FranchiseeBrand,
        FranchiseeContact,
    )

    grouped: dict[int, list[dict]] = defaultdict(list)
    for i in range(0, len(franchisee_ids), _MAX_IN):
        batch = franchisee_ids[i : i + _MAX_IN]
        stmt = (
            select(
                Contact.Id.label(ContactField.ID),
                Contact.Name.label(ContactField.NAME),
                Contact.Phone1.label(ContactField.PHONE1),
                Contact.Ext1.label(ContactField.PHONE_EXT),
                Contact.Phone2.label(ContactField.PHONE2),
                Contact.Email.label(ContactField.EMAIL1),
                Contact.Email2.label(ContactField.EMAIL2),
                Contact.Title.label(ContactField.TITLE),
                Contact.LinkedIn.label(ContactField.LINKEDIN),
                Contact.Facebook.label(ContactField.FACEBOOK),
                Franchisee.Id.label("FranchiseeId"),
                Franchisee.Name.label("FranchiseeCompany"),
                # Brand.BrandName.label("BrandName"),
                # Brand.FRUNS.label("Fruns"),
            )
            .outerjoin(FranchiseeContact, FranchiseeContact.ContactID == Contact.Id)
            .outerjoin(Franchisee, FranchiseeContact.FranchiseeID == Franchisee.Id)
            .outerjoin(FranchiseeBrand, FranchiseeBrand.FranchiseeID == Franchisee.Id)
            # .outerjoin(Brand, FranchiseeBrand.FRUNS == Brand.FRUNS)
            .where(FranchiseeContact.FranchiseeID.in_(batch))
            .where(Franchisee.StatusID == 1)
        )
        rows = (db.execute(stmt)).all()
        for r in rows:
            cid = getattr(r, ContactField.ID)
            if cid in applied_unit_ids:
                continue
            fid = getattr(r, "FranchiseeId", None)
            if fid is None:
                continue
            d = _contact_candidate_row(r)
            if not any(x[ContactField.ID] == d[ContactField.ID] for x in grouped[fid]):
                grouped[fid].append(d)
    return dict(grouped)


def load_contact_candidates_token_narrow(
    db,
    incoming: dict,
    brand_name_row: str | None,
    token_cache: dict[tuple, list[dict]],
    applied_unit_ids: set[int],
) -> list[dict]:
    """
    Narrow contact candidates using company/contact tokens + optional brand/fruns.
    Cached per import batch by signal tuple.
    """
    raw_company = (
        _clean_incoming_str(incoming.get("UnitCompanyName"))
        or _clean_incoming_str(incoming.get("FranchiseeCompany"))
    )
    raw_contact = _clean_incoming_str(incoming.get("ContactName"))
    co_tok = first_alpha_token(raw_company)
    ct_tok = first_alpha_token(raw_contact)
    brand_lower = _clean_incoming_str(brand_name_row or incoming.get("BrandName")).lower()
    fruns = _clean_incoming_str(incoming.get("Fruns"))
    city = _clean_incoming_str(incoming.get("City"))
    state = _clean_incoming_str(incoming.get("State")).upper()

    cache_key = (co_tok, ct_tok, brand_lower, fruns, city.lower(), state)
    if cache_key in token_cache:
        return token_cache[cache_key]

    if not co_tok and not ct_tok:
        token_cache[cache_key] = []
        return []

    from app.models.existing_data import (
        Brand,
        Contact,
        Franchisee,
        FranchiseeBrand,
        FranchiseeContact,
    )

    stmt = (
        select(
            Contact.Id.label(ContactField.ID),
            Contact.Name.label(ContactField.NAME),
            Contact.Phone1.label(ContactField.PHONE1),
            Contact.Ext1.label(ContactField.PHONE_EXT),
            Contact.Phone2.label(ContactField.PHONE2),
            Contact.Email.label(ContactField.EMAIL1),
            Contact.Email2.label(ContactField.EMAIL2),
            Contact.Title.label(ContactField.TITLE),
            Contact.LinkedIn.label(ContactField.LINKEDIN),
            Contact.Facebook.label(ContactField.FACEBOOK),
            Franchisee.Id.label("FranchiseeId"),
            Franchisee.Name.label("FranchiseeCompany"),
            Brand.BrandName.label("BrandName"),
            Brand.FRUNS.label("Fruns"),
        )
        .outerjoin(FranchiseeContact, FranchiseeContact.ContactID == Contact.Id)
        .outerjoin(Franchisee, FranchiseeContact.FranchiseeID == Franchisee.Id)
        .outerjoin(FranchiseeBrand, FranchiseeBrand.FranchiseeID == Franchisee.Id)
        .outerjoin(Brand, FranchiseeBrand.FRUNS == Brand.FRUNS)
        .where(Franchisee.StatusID == 1)
    )

    signal_clauses = []
    if ct_tok:
        signal_clauses.append(Contact.Name.like(f"{ct_tok}%"))
    if co_tok:
        like_pat = f"{co_tok}%"
        signal_clauses.append(Franchisee.Name.like(like_pat))

    if not signal_clauses:
        token_cache[cache_key] = []
        return []

    stmt = stmt.where(or_(*signal_clauses))

    brand_filter = _clean_incoming_str(brand_name_row or incoming.get("BrandName"))
    if brand_filter:
        stmt = stmt.where(Brand.BrandName == brand_filter)
    if fruns:
        try:
            stmt = stmt.where(Brand.FRUNS == int(fruns))
        except ValueError:
            pass

    stmt = stmt.limit(500)
    rows = (db.execute(stmt)).all()

    seen: set[int] = set()
    results: list[dict] = []
    for r in rows:
        if r.contact_id in seen or r.contact_id in applied_unit_ids:
            continue
        seen.add(r.contact_id)
        results.append(_contact_candidate_row(r))

    logger.debug(
        "load_candidates.contact_token_narrow",
        co_token=co_tok,
        ct_token=ct_tok,
        brand=brand_lower,
        candidates=len(results),
    )
    token_cache[cache_key] = results
    return results


def resolve_contact_row_candidates(
    db,
    incoming: dict,
    brand_name_group: str | None,
    by_contact_id: dict[int, dict],
    by_franchisee_id: dict[int, list[dict]],
    token_cache: dict[tuple, list[dict]],
    applied_unit_ids: set[int],
) -> list[dict]:
    """
    Small candidate list for one sanitized incoming row (contact_updates).
    """
    cid_raw = incoming.get("ContactId")
    if cid_raw:
        try:
            cid_int = int(cid_raw)
        except (TypeError, ValueError):
            cid_int = None
        if cid_int is not None:
            hit = by_contact_id.get(cid_int)
            if hit:
                return [hit]
            one = load_contact_candidates_by_ids(db, [cid_int], applied_unit_ids)
            if cid_int in one:
                return [one[cid_int]]
            return []

    fid_raw = incoming.get("FranchiseeId")
    if fid_raw:
        try:
            fid_int = int(fid_raw)
        except (TypeError, ValueError):
            fid_int = None
        if fid_int is not None:
            hits = by_franchisee_id.get(fid_int, [])
            if hits:
                return hits
            loaded = load_contacts_by_franchisee_ids(db, [fid_int], applied_unit_ids)
            return loaded.get(fid_int, [])

    brand_row = (
        brand_name_group
        if brand_name_group and brand_name_group not in ("__all__", "__unknown__")
        else None
    )
    return load_contact_candidates_token_narrow(
        db, incoming, brand_row, token_cache, applied_unit_ids
    )


def _norm_name(val) -> str:
    """Lowercase, alphanumerics only, single-spaced — for exact-name comparison."""
    return " ".join(re.findall(r"[a-z0-9]+", str(val or "").lower()))


def _xbrand_lookup_values(incoming: dict) -> list[str]:
    """Values to try, in priority order: unit company, franchisee company, contact names."""
    values: list[str] = []

    def _add(v):
        v = _clean_incoming_str(v)
        if v and v not in values:
            values.append(v)

    _add(incoming.get("UnitCompanyName"))
    _add(incoming.get("FranchiseeCompany"))

    contacts = incoming.get("Contacts")
    if isinstance(contacts, list) and contacts:
        for c in contacts:
            _add(c.get(ContactField.NAME) if isinstance(c, dict) else c)
    else:
        from app.matching.normalizer import split_contacts
        for name in split_contacts(incoming.get(ContactField.NAME) or ""):
            _add(name)
    return values


def load_candidates_xbrand(
    db,
    _file_type: FileType,
    incoming: dict,
    cache: dict,
) -> list[dict]:
    """
    Cross-brand lookup: exact franchisee-name match only (no fuzzy fallback).

    Tries, in order, and stops at the first value that has an exact hit:
      1. incoming UnitCompanyName
      2. incoming FranchiseeCompany
      3. each incoming contact name (last resort)
    "Exact" = equal to Franchisee.Name ignoring case, punctuation and spacing.
    `_file_type` kept for call-site compatibility.
    """
    values = _xbrand_lookup_values(incoming)
    cache_key = tuple(values)
    if cache_key in cache:
        return cache[cache_key]

    if not values:
        cache[cache_key] = []
        return []

    from app.models.existing_data import (
        Unit,
        Address,
        Brand,
        Franchisee,
        FranchiseeUnit,
        FranchiseeContact,
        Contact,
        FranchiseeOffice,
    )

    OfficeAddress = aliased(Address)

    base_stmt = (
        select(
            Unit.Id.label("UnitId"),
            Unit.UnitNumber.label("UnitStoreId"),
            Unit.FRUNS.label("Fruns"),
            Unit.UnitCompanyName.label("UnitCompanyName"),
            Unit.Phone1.label("UnitPhone"),
            Unit.Ext1.label("UnitPhoneExt"),
            Unit.Phone2.label("UnitPhone2"),
            Unit.Email.label("UnitEmail"),
            Unit.POS.label("UnitPOS"),
            Address.Address1.label("Address1"),
            Address.Address2.label("Address2"),
            Address.City.label("City"),
            Address.State.label("State"),
            Address.Zip.label("Zip"),
            Brand.BrandName.label("BrandName"),
            Franchisee.Id.label("FranchiseeId"),
            Franchisee.Name.label("FranchiseeCompany"),
            Contact.Id.label(ContactField.ID),
            Contact.Name.label(ContactField.NAME),
            Contact.Phone1.label(ContactField.PHONE1),
            Contact.Ext1.label(ContactField.PHONE_EXT),
            Contact.Phone2.label(ContactField.PHONE2),
            Contact.Email.label(ContactField.EMAIL1),
            Contact.Email2.label(ContactField.EMAIL2),
            Contact.LinkedIn.label(ContactField.LINKEDIN),
            Contact.Facebook.label(ContactField.FACEBOOK),
            OfficeAddress.Address1.label("HQAddress1"),
            OfficeAddress.Address2.label("HQAddress2"),
            OfficeAddress.City.label("HQCity"),
            OfficeAddress.State.label("HQState"),
            OfficeAddress.Zip.label("HQZip"),
            Franchisee.Phone1.label("HQPhone1"),
            Franchisee.Phone2.label("HQPhone2"),
            Franchisee.Email.label("HQEmail"),
            Franchisee.Website.label("HQWebsite"),
        )
        .outerjoin(Address, Unit.AddressID == Address.Id)
        .outerjoin(Brand, Unit.FRUNS == Brand.FRUNS)
        .outerjoin(FranchiseeUnit, FranchiseeUnit.UnitID == Unit.Id)
        .outerjoin(Franchisee, FranchiseeUnit.FranchiseeID == Franchisee.Id)
        .outerjoin(FranchiseeContact, FranchiseeContact.FranchiseeID == Franchisee.Id)
        .outerjoin(Contact, FranchiseeContact.ContactID == Contact.Id)
        .outerjoin(
            FranchiseeOffice,
            and_(FranchiseeOffice.FranchiseeID == Franchisee.Id, FranchiseeOffice.IsHQ == True),
        )
        .outerjoin(OfficeAddress, FranchiseeOffice.AddressID == OfficeAddress.Id)
    )
    rows = []
    for value in values:
        norm = _norm_name(value)
        tokens = norm.split()
        if not tokens:
            continue
        # Narrow in SQL by containing every word, then require exact normalized equality.
        stmt = base_stmt.where(
            and_(*[Franchisee.Name.ilike(f"%{t}%") for t in tokens[:6]])
        ).limit(500)
        hits = [r for r in db.execute(stmt).all() if _norm_name(r.FranchiseeCompany) == norm]
        if hits:
            rows = hits
            break

    seen_franchisees: set[int] = set()
    _all_rows: list[dict] = []
    for r in rows:
        fid = r.FranchiseeId
        if fid is None or fid in seen_franchisees:
            continue
        seen_franchisees.add(fid)
        # Unit-specific fields are blanked — one row represents the whole franchisee
        _all_rows.append(
            {
                "UnitId": None,
                "FranchiseeId": fid,
                ContactField.ID: getattr(r, ContactField.ID, None),
                "FranchiseeCompany": r.FranchiseeCompany or "",
                "Fruns": r.Fruns,
                "BrandName": r.BrandName,
                "UnitCompanyName": "",
                "Address1": "",
                "Address2": "",
                "City": "",
                "State": "",
                "Zip": "",
                "UnitPhone": "",
                "UnitPhoneExt": "",
                "UnitPhone2": "",
                "UnitEmail": "",
                "UnitPOS": "",
                ContactField.NAME: getattr(r, ContactField.NAME, None),
                ContactField.PHONE1: getattr(r, ContactField.PHONE1, None),
                ContactField.PHONE_EXT: getattr(r, ContactField.PHONE_EXT, None),
                ContactField.PHONE2: getattr(r, ContactField.PHONE2, None),
                ContactField.EMAIL1: getattr(r, ContactField.EMAIL1, None),
                ContactField.EMAIL2: getattr(r, ContactField.EMAIL2, None),
                "HQAddress1": r.HQAddress1,
                "HQAddress2": r.HQAddress2,
                "HQCity": r.HQCity,
                "HQState": r.HQState,
                "HQZip": r.HQZip,
                "HQPhone1": r.HQPhone1,
                "HQPhone2": r.HQPhone2,
                "HQEmail": r.HQEmail,
                "HQWebsite": r.HQWebsite,
            }
        )

    results = _all_rows[:5]

    logger.debug(
        "process_project.xbrand_narrowed",
        company=values[0] if values else "",
        candidates=len(results),
    )
    cache[cache_key] = results
    return results


def load_contact_candidates_by_names(
    db,
    contact_names: list[str],
    applied_unit_ids: set[int],
) -> list[dict]:
    """
    Batch-load Contact candidates by name for contact_social matching.
    Searches ONLY the Contact table (+ franchisee join for context).
    No unit / address tables involved.

    Uses LIKE '%token%' (contains) for all unique 3+ char tokens across the
    supplied name list so short first-names like 'CAM' still resolve.
    Batched in groups of 50 LIKE clauses to keep query plans manageable.
    """
    from app.models.existing_data import (
        Brand, Contact, Franchisee, FranchiseeBrand, FranchiseeContact,
    )

    # Collect unique tokens (3+ alpha chars) from all contact names
    tokens: set[str] = set()
    for name in contact_names:
        for part in str(name).upper().split():
            clean = "".join(c for c in part if c.isalpha())
            if len(clean) >= 2:
                tokens.add(clean)

    if not tokens:
        return []

    base_stmt = (
        select(
            Contact.Id.label(ContactField.ID),
            Contact.Name.label(ContactField.NAME),
            Contact.Phone1.label(ContactField.PHONE1),
            Contact.Ext1.label(ContactField.PHONE_EXT),
            Contact.Phone2.label(ContactField.PHONE2),
            Contact.Email.label(ContactField.EMAIL1),
            Contact.Email2.label(ContactField.EMAIL2),
            Contact.Title.label(ContactField.TITLE),
            Contact.LinkedIn.label(ContactField.LINKEDIN),
            Contact.Facebook.label(ContactField.FACEBOOK),
            Franchisee.Id.label("FranchiseeId"),
            Franchisee.Name.label("FranchiseeCompany"),
            # Brand.BrandName.label("BrandName"),
            # Brand.FRUNS.label("Fruns"),
        )
        .outerjoin(FranchiseeContact, FranchiseeContact.ContactID == Contact.Id)
        .outerjoin(Franchisee, FranchiseeContact.FranchiseeID == Franchisee.Id)
        # .outerjoin(FranchiseeBrand, FranchiseeBrand.FranchiseeID == Franchisee.Id)
        # .outerjoin(Brand, FranchiseeBrand.FRUNS == Brand.FRUNS)
        .where(Franchisee.StatusID == 1)
    )

    seen: set[int] = set()
    results: list[dict] = []
    token_list = sorted(tokens)
    _BATCH = 50  # max LIKE clauses per round-trip

    for i in range(0, len(token_list), _BATCH):
        batch = token_list[i : i + _BATCH]
        clauses = [Contact.Name.like(f"%{t}%") for t in batch]
        rows = (db.execute(base_stmt.where(or_(*clauses)).limit(2000))).all()
        for r in rows:
            cid = getattr(r, ContactField.ID)
            if cid in seen or cid in applied_unit_ids:
                continue
            seen.add(cid)
            results.append(_contact_candidate_row(r))

    logger.debug(
        "load_candidates.contact_by_names",
        tokens=len(token_list),
        candidates=len(results),
    )
    return results


def load_candidates(db, file_type: FileType, fruns_set: set[int] | None = None, project_id: str | None = None) -> list[dict]:
    """
    Full candidate snapshot for unit_address / hq_address only.
    partial_update uses per-row narrow loading in the import task.
    Raises on DB error — callers must handle and mark the project failed.
    """


    if file_type in (FileType.unit_address, FileType.hq_address):
        from app.models.existing_data import (
            Unit,
            Address,
            Brand,
            Franchisee,
            FranchiseeBrand,
            FranchiseeUnit,
            FranchiseeOffice,
        )

        OfficeAddress = aliased(Address)
        UnitAddress = aliased(Address)

        # Franchisee-centric query: start from Franchisee → FranchiseeBrand → Brand
        # so ALL franchisees for a brand are included, even those with no units yet.
        # Units are outer-joined, so franchisees without units still appear (unit_id=None).
        base_stmt = (
            select(
                Franchisee.Id.label("FranchiseeId"),
                Franchisee.Name.label("FranchiseeCompany"),
                FranchiseeBrand.FRUNS.label("Fruns"),
                Brand.BrandName.label("BrandName"),
                Unit.Id.label("UnitId"),
                Unit.UnitNumber.label("UnitStoreId"),
                Unit.UnitCompanyName.label("UnitCompanyName"),
                Unit.Phone1.label("UnitPhone"),
                Unit.Ext1.label("UnitPhoneExt"),
                Unit.Phone2.label("UnitPhone2"),
                Unit.Email.label("UnitEmail"),
                Unit.POS.label("UnitPOS"),
                UnitAddress.Address1.label("Address1"),
                UnitAddress.Address2.label("Address2"),
                UnitAddress.City.label("City"),
                UnitAddress.State.label("State"),
                UnitAddress.Zip.label("Zip"),
                UnitAddress.Zip4.label("Zip4"),
                UnitAddress.County.label("County"),
                UnitAddress.MSA.label("MSA"),
                UnitAddress.CBSA.label("CBSA"),
                UnitAddress.CSA.label("CSA"),
                UnitAddress.CBSA_MSA.label("CBSA_MSA"),
                OfficeAddress.Address1.label("HQAddress1"),
                OfficeAddress.Address2.label("HQAddress2"),
                OfficeAddress.City.label("HQCity"),
                OfficeAddress.State.label("HQState"),
                OfficeAddress.Zip.label("HQZip"),
                OfficeAddress.Zip4.label("HQZip4"),
                OfficeAddress.County.label("HQCounty"),
                OfficeAddress.MSA.label("HQMSA"),
                OfficeAddress.CBSA.label("HQCBSA"),
                OfficeAddress.CSA.label("HQCSA"),
                OfficeAddress.CBSA_MSA.label("HQCBSA_MSA"),
                Franchisee.Phone1.label("HQPhone1"),
                Franchisee.Phone2.label("HQPhone2"),
                Franchisee.Email.label("HQEmail"),
                Franchisee.Website.label("HQWebsite"),
            )
            .join(FranchiseeBrand, FranchiseeBrand.FranchiseeID == Franchisee.Id)
            .join(Brand, Brand.FRUNS == FranchiseeBrand.FRUNS)
            .outerjoin(FranchiseeUnit, FranchiseeUnit.FranchiseeID == Franchisee.Id)
            .outerjoin(Unit, and_(FranchiseeUnit.UnitID == Unit.Id, Unit.FRUNS == FranchiseeBrand.FRUNS))
            .outerjoin(UnitAddress, Unit.AddressID == UnitAddress.Id)
            .outerjoin(
                FranchiseeOffice,
                and_(
                    FranchiseeOffice.FranchiseeID == Franchisee.Id,
                    FranchiseeOffice.IsHQ == True,
                ),
            )
            .outerjoin(OfficeAddress, FranchiseeOffice.AddressID == OfficeAddress.Id)
            .where(Franchisee.StatusID == 1)
        )

        # Batch fruns_set into _MAX_IN chunks to stay under SQL Server's
        # 2100-parameter hard limit. If no filter, run once without WHERE.
        brand_batches: list[list[int] | None] = (
            [list(fruns_set)[i : i + _MAX_IN] for i in range(0, len(fruns_set), _MAX_IN)]
            if fruns_set
            else [None]
        )

        # Dedup by (UnitId, FranchiseeId) so all units are loaded.
        # Franchisees without units dedup by FranchiseeId.
        seen_units: set = set()
        results: list[dict] = []

        def _append_row(r, results: list[dict]) -> None:
            """Append a DB row to results using the shared column layout."""
            results.append({
                "UnitId": r.UnitId,
                "FranchiseeId": r.FranchiseeId,
                "FranchiseeCompany": r.FranchiseeCompany or "",
                "Fruns": r.Fruns,
                "BrandName": r.BrandName,
                "UnitCompanyName": r.UnitCompanyName,
                "Address1": r.Address1,
                "Address2": r.Address2,
                "City": r.City,
                "State": r.State,
                "Zip": r.Zip,
                "Zip4": r.Zip4,
                "County": r.County,
                "MSA": r.MSA,
                "CBSA": r.CBSA,
                "CSA": r.CSA,
                "CBSA_MSA": r.CBSA_MSA,
                "UnitPhone": r.UnitPhone,
                "UnitPhoneExt": r.UnitPhoneExt,
                "UnitPhone2": r.UnitPhone2,
                "UnitEmail": r.UnitEmail,
                "UnitPOS": r.UnitPOS,
                
                # Contact fields (will be populated during Python merge)
                ContactField.ID: None,
                ContactField.NAME: None,
                ContactField.PHONE1: None,
                ContactField.PHONE_EXT: None,
                ContactField.PHONE2: None,
                ContactField.EMAIL1: None,
                ContactField.EMAIL2: None,
                ContactField.LINKEDIN: None,
                ContactField.FACEBOOK: None,
                ContactField.TITLE: None,
                
                "HQAddress1": r.HQAddress1,
                "HQAddress2": r.HQAddress2,
                "HQCity": r.HQCity,
                "HQState": r.HQState,
                "HQZip": r.HQZip,
                "HQZip4": getattr(r, "HQZip4", None),
                "HQCounty": getattr(r, "HQCounty", None),
                "HQMSA": getattr(r, "HQMSA", None),
                "HQCBSA": getattr(r, "HQCBSA", None),
                "HQCSA": getattr(r, "HQCSA", None),
                "HQCBSA_MSA": getattr(r, "HQCBSA_MSA", None),
                "HQPhone1": r.HQPhone1,
                "HQPhone2": r.HQPhone2,
                "HQEmail": r.HQEmail,
                "HQWebsite": r.HQWebsite,
                "Contacts": [],
            })

        # ── Pass 1: franchisee-centric (via FranchiseeBrand) ─────────────────
        # Picks up all franchisees that have a FranchiseeBrand row for this FRUNS,
        # INCLUDING franchisees that have no units yet (unit_id = None).
        for batch in brand_batches:
            stmt = base_stmt.where(FranchiseeBrand.FRUNS.in_(batch)) if batch is not None else base_stmt
            for r in db.execute(stmt).all():
                dedup_key = (r.UnitId, r.FranchiseeId) if r.UnitId is not None else (f"fid:{r.FranchiseeId}", None)
                if dedup_key in seen_units:
                    continue
                seen_units.add(dedup_key)
                _append_row(r, results)

        # ── Pass 2: unit-centric supplemental (via Unit.FRUNS directly) ──────
        unit_centric_stmt = (
            select(
                Franchisee.Id.label("FranchiseeId"),
                Franchisee.Name.label("FranchiseeCompany"),
                Unit.FRUNS.label("Fruns"),
                Brand.BrandName.label("BrandName"),
                Unit.Id.label("UnitId"),
                Unit.UnitNumber.label("UnitStoreId"),
                Unit.UnitCompanyName.label("UnitCompanyName"),
                Unit.Phone1.label("UnitPhone"),
                Unit.Ext1.label("UnitPhoneExt"),
                Unit.Phone2.label("UnitPhone2"),
                Unit.Email.label("UnitEmail"),
                Unit.POS.label("UnitPOS"),
                UnitAddress.Address1.label("Address1"),
                UnitAddress.Address2.label("Address2"),
                UnitAddress.City.label("City"),
                UnitAddress.State.label("State"),
                UnitAddress.Zip.label("Zip"),
                UnitAddress.Zip4.label("Zip4"),
                UnitAddress.County.label("County"),
                UnitAddress.MSA.label("MSA"),
                UnitAddress.CBSA.label("CBSA"),
                UnitAddress.CSA.label("CSA"),
                UnitAddress.CBSA_MSA.label("CBSA_MSA"),
                OfficeAddress.Address1.label("HQAddress1"),
                OfficeAddress.Address2.label("HQAddress2"),
                OfficeAddress.City.label("HQCity"),
                OfficeAddress.State.label("HQState"),
                OfficeAddress.Zip.label("HQZip"),
                Franchisee.Phone1.label("HQPhone1"),
                Franchisee.Phone2.label("HQPhone2"),
                Franchisee.Email.label("HQEmail"),
                Franchisee.Website.label("HQWebsite"),
            )
            .join(Brand, Brand.FRUNS == Unit.FRUNS)
            .join(FranchiseeUnit, FranchiseeUnit.UnitID == Unit.Id)
            .join(Franchisee, Franchisee.Id == FranchiseeUnit.FranchiseeID)
            .outerjoin(UnitAddress, Unit.AddressID == UnitAddress.Id)
            .outerjoin(
                FranchiseeOffice,
                and_(
                    FranchiseeOffice.FranchiseeID == Franchisee.Id,
                    FranchiseeOffice.IsHQ == True,
                ),
            )
            .outerjoin(OfficeAddress, FranchiseeOffice.AddressID == OfficeAddress.Id)
            .where(Franchisee.StatusID == 1)
        )

        before_pass2 = len(results)
        for batch in brand_batches:
            stmt = (
                unit_centric_stmt.where(Unit.FRUNS.in_(batch))
                if batch is not None
                else unit_centric_stmt
            )
            for r in db.execute(stmt).all():
                dedup_key = (r.UnitId, r.FranchiseeId)
                if dedup_key in seen_units:
                    continue
                seen_units.add(dedup_key)
                _append_row(r, results)

        extra = len(results) - before_pass2
        if extra:
            logger.debug(
                "load_candidates.supplemental_unit_centric",
                extra_units=extra,
                note="units found via FranchiseeUnit but franchisee missing from FranchiseeBrand",
            )

        # ── Pass 3: load and merge contacts for all retrieved franchisees ───
        franchisee_ids = list({r["FranchiseeId"] for r in results if r["FranchiseeId"] is not None})
        contacts_by_fid = {}
        if franchisee_ids:
            from app.models.existing_data import Contact, FranchiseeContact

            for i in range(0, len(franchisee_ids), _MAX_IN):
                batch_fids = franchisee_ids[i : i + _MAX_IN]
                contact_stmt = (
                    select(
                        FranchiseeContact.FranchiseeID.label("FranchiseeId"),
                        Contact.Id.label(ContactField.ID),
                        Contact.Name.label(ContactField.NAME),
                        Contact.Phone1.label(ContactField.PHONE1),
                        Contact.Ext1.label(ContactField.PHONE_EXT),
                        Contact.Phone2.label(ContactField.PHONE2),
                        Contact.Email.label(ContactField.EMAIL1),
                        Contact.Email2.label(ContactField.EMAIL2),
                        Contact.LinkedIn.label(ContactField.LINKEDIN),
                        Contact.Facebook.label(ContactField.FACEBOOK),
                        Contact.Title.label(ContactField.TITLE),
                    )
                    .join(Contact, FranchiseeContact.ContactID == Contact.Id)
                    .where(FranchiseeContact.FranchiseeID.in_(batch_fids))
                )
                for cr in db.execute(contact_stmt).all():
                    fid = cr.FranchiseeId
                    if fid not in contacts_by_fid:
                        contacts_by_fid[fid] = []
                    contacts_by_fid[fid].append({
                        ContactField.ID: getattr(cr, ContactField.ID),
                        ContactField.NAME: getattr(cr, ContactField.NAME),
                        ContactField.PHONE1: getattr(cr, ContactField.PHONE1),
                        ContactField.PHONE_EXT: getattr(cr, ContactField.PHONE_EXT),
                        ContactField.PHONE2: getattr(cr, ContactField.PHONE2),
                        ContactField.EMAIL1: getattr(cr, ContactField.EMAIL1),
                        ContactField.EMAIL2: getattr(cr, ContactField.EMAIL2),
                        ContactField.LINKEDIN: getattr(cr, ContactField.LINKEDIN),
                        ContactField.FACEBOOK: getattr(cr, ContactField.FACEBOOK),
                        ContactField.TITLE: getattr(cr, ContactField.TITLE),
                    })

        for r in results:
            fid = r["FranchiseeId"]
            f_contacts = contacts_by_fid.get(fid, [])
            r["Contacts"] = f_contacts
            if f_contacts:
                first_c = f_contacts[0]
                r[ContactField.ID] = first_c[ContactField.ID]
                r[ContactField.NAME] = first_c[ContactField.NAME]
                r[ContactField.PHONE1] = first_c[ContactField.PHONE1]
                r[ContactField.PHONE_EXT] = first_c[ContactField.PHONE_EXT]
                r[ContactField.PHONE2] = first_c[ContactField.PHONE2]
                r[ContactField.EMAIL1] = first_c[ContactField.EMAIL1]
                r[ContactField.EMAIL2] = first_c[ContactField.EMAIL2]
                r[ContactField.LINKEDIN] = first_c[ContactField.LINKEDIN]
                r[ContactField.FACEBOOK] = first_c[ContactField.FACEBOOK]
                r[ContactField.TITLE] = first_c[ContactField.TITLE]

        return results

    if file_type == FileType.partial_update:
        # partial_update uses per-row narrow loading in the import task
        return []

    return []
