"""Franchisee-centric candidate snapshot for HQ-address import — flat format."""
from __future__ import annotations

import structlog
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import aliased

from app.matching.normalizer import raw_prep, normalize_address
from app.tasks.load_candidates import first_alpha_token
from app.enums import ContactField

logger = structlog.get_logger(__name__)
_ACTIVE_FRANCHISEE_STATUS = "Active"


def _row_to_candidate(r) -> dict:
    _hq_full = ", ".join(
        p for p in [
            r.HQAddress1 or "", r.HQAddress2 or "",
            r.HQCity or "", r.HQState or "", r.HQZip or "",
        ] if p
    ).strip()
    return {
        "FranchiseeId":       r.FranchiseeId,
        "FranchiseeCompany":  r.FranchiseeCompany or "",
        "Fruns":              r.Fruns,
        "BrandName":          r.BrandName,
        ContactField.ID:      getattr(r, ContactField.ID, None),
        ContactField.NAME:    getattr(r, ContactField.NAME, None) or "",
        "OfficeId":           r.OfficeId,
        "HQAddress1":         r.HQAddress1,
        "HQAddress2":         r.HQAddress2,
        "HQCity":             r.HQCity,
        "HQState":            r.HQState,
        "HQZip":              r.HQZip,
        "HQPhone1":           r.HQPhone1,
        "HQPhone2":           r.HQPhone2,
        "HQEmail":            r.HQEmail,
        "HQWebsite":          r.HQWebsite,
        # Pre-normalised HQ address — consumed by HqMatchContext._compute() to avoid
        # re-normalizing the same candidate address for every incoming row.
        "_r_hq_addr":         raw_prep(_hq_full),
        "_n_hq_addr":         normalize_address(_hq_full),
        # Unit address fields — set to None/empty since unit joins are removed
        "UnitId":             None,
        "UnitStoreId":        None,
        "UnitCompanyName":    "",
        "UnitPhone":          None,
        "UnitPhoneExt":       None,
        "UnitPhone2":         None,
        "UnitEmail":          None,
        "UnitPOS":            None,
        "Address1":           None,
        "Address2":           None,
        "City":               None,
        "State":              None,
        "Zip":                None,
    }


def _build_base_stmt(hq_city: str | None = None, hq_state: str | None = None):
    from app.models.existing_data import (
        Address, Brand, Contact, Franchisee,
        FranchiseeBrand, FranchiseeContact, FranchiseeOffice,
    )
    OfficeAddress = aliased(Address)
    stmt = (
        select(
            Franchisee.Id.label("FranchiseeId"),
            Franchisee.Name.label("FranchiseeCompany"),
            Brand.FRUNS.label("Fruns"),
            Brand.BrandName.label("BrandName"),
            Contact.Id.label(ContactField.ID),
            Contact.Name.label(ContactField.NAME),
            FranchiseeOffice.Id.label("OfficeId"),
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
        .join(FranchiseeBrand, FranchiseeBrand.FranchiseeID == Franchisee.Id)
        .join(Brand, Brand.FRUNS == FranchiseeBrand.FRUNS)
        .outerjoin(FranchiseeContact, FranchiseeContact.FranchiseeID == Franchisee.Id)
        .outerjoin(Contact, FranchiseeContact.ContactID == Contact.Id)
        .outerjoin(
            FranchiseeOffice,
            and_(FranchiseeOffice.FranchiseeID == Franchisee.Id, FranchiseeOffice.IsHQ == True),  # noqa: E712
        )
        .outerjoin(OfficeAddress, FranchiseeOffice.AddressID == OfficeAddress.Id)
        .where(Franchisee.StatusID == 1)
    )
    if hq_city:
        stmt = stmt.where(OfficeAddress.City.ilike(f"%{hq_city}%"))
    if hq_state:
        stmt = stmt.where(OfficeAddress.State.ilike(hq_state))
    return stmt


def _merge_unit_details(db, results: list[dict]) -> None:
    franchisee_ids = list({r["FranchiseeId"] for r in results if r["FranchiseeId"] is not None})
    if not franchisee_ids:
        return
    from sqlalchemy import func
    from app.models.existing_data import FranchiseeUnit, Unit, Address
    
    _MAX_IN = 2000
    units_by_fid = {}
    for i in range(0, len(franchisee_ids), _MAX_IN):
        batch_fids = franchisee_ids[i : i + _MAX_IN]
        
        subq = (
            select(
                FranchiseeUnit.FranchiseeID.label("FranchiseeId"),
                Unit.Id.label("UnitId"),
                Unit.UnitNumber.label("UnitStoreId"),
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
                func.row_number().over(
                    partition_by=FranchiseeUnit.FranchiseeID,
                    order_by=Unit.Id
                ).label("rn")
            )
            .join(Unit, FranchiseeUnit.UnitID == Unit.Id)
            .outerjoin(Address, Unit.AddressID == Address.Id)
            .where(FranchiseeUnit.FranchiseeID.in_(batch_fids))
        ).subquery()
        
        unit_stmt = select(subq).where(subq.c.rn == 1)
        for ur in db.execute(unit_stmt).all():
            units_by_fid[ur.FranchiseeId] = {
                "UnitId":            ur.UnitId,
                "UnitStoreId":       ur.UnitStoreId,
                "UnitCompanyName":   ur.UnitCompanyName or "",
                "UnitPhone":         ur.UnitPhone,
                "UnitPhoneExt":      ur.UnitPhoneExt,
                "UnitPhone2":        ur.UnitPhone2,
                "UnitEmail":         ur.UnitEmail,
                "UnitPOS":           ur.UnitPOS,
                "Address1":          ur.Address1,
                "Address2":          ur.Address2,
                "City":              ur.City,
                "State":             ur.State,
                "Zip":               ur.Zip,
            }
            
    for r in results:
        fid = r["FranchiseeId"]
        u_data = units_by_fid.get(fid)
        if u_data:
            r.update(u_data)
            if not r.get("HQAddress1") and u_data.get("Address1"):
                r["HQAddress1"] = u_data.get("Address1")
                r["HQAddress2"] = u_data.get("Address2")
                r["HQCity"]     = u_data.get("City")
                r["HQState"]    = u_data.get("State")
                r["HQZip"]      = u_data.get("Zip")
                _hq_full = ", ".join(
                    p for p in [
                        r["HQAddress1"] or "", r["HQAddress2"] or "",
                        r["HQCity"] or "", r["HQState"] or "", r["HQZip"] or "",
                    ] if p
                ).strip()
                r["_r_hq_addr"] = raw_prep(_hq_full)
                r["_n_hq_addr"] = normalize_address(_hq_full)



def load_hq_candidates(db, fruns_set: set[int] | None) -> list[dict]:
    """
    One flat dict per franchisee (deduped by franchisee_id, first contact wins).
    Same spirit as load_candidates but keyed on franchisee instead of unit.
    """
    stmt = _build_base_stmt()
    if fruns_set:
        from app.models.existing_data import Brand
        stmt = stmt.where(Brand.FRUNS.in_(list(fruns_set)))

    rows = (db.execute(stmt)).all()
    seen: set[tuple] = set()
    results: list[dict] = []
    for r in rows:
        fid = r.FranchiseeId
        if fid is None:
            continue
        cid = getattr(r, ContactField.ID, None)
        dedup_key = (fid, cid)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        results.append(_row_to_candidate(r))
    
    _merge_unit_details(db, results)
    logger.debug("load_hq_candidates.loaded", count=len(results))
    return results


def load_hq_candidates_xbrand(
    db,
    incoming: dict,
    cache: dict[tuple, list[dict]],
    applied_unit_ids: set[int],
) -> list[dict]:
    """
    When brand-scoped pool is empty: narrow by company / contact token.
    Returns flat dicts in same format as load_hq_candidates.
    """
    raw_company = (incoming.get("UnitCompanyName") or "")
    raw_contact = incoming.get(ContactField.NAME) or ""
    co_tok = first_alpha_token(raw_company)
    ct_tok = first_alpha_token(raw_contact)
    hq_city  = (incoming.get("HQCity")  or "").strip()
    hq_state = (incoming.get("HQState") or "").strip()

    cache_key = (co_tok, ct_tok, hq_city, hq_state)
    if cache_key in cache:
        return cache[cache_key]

    if not co_tok and not ct_tok:
        cache[cache_key] = []
        return []

    from app.models.existing_data import Contact, Franchisee

    stmt = _build_base_stmt(hq_city=hq_city or None, hq_state=hq_state or None)
    signal_clauses = []
    if co_tok:
        signal_clauses.append(Franchisee.Name.like(f"{co_tok}%"))
    if ct_tok:
        like_ct = f"{ct_tok}%"
        signal_clauses.append(Contact.Name.like(like_ct))
        signal_clauses.append(Franchisee.Name.like(like_ct))
    stmt = stmt.where(or_(*signal_clauses)).limit(500)

    rows = (db.execute(stmt)).all()
    seen: set[tuple] = set()
    _all_rows: list[dict] = []
    for r in rows:
        fid = r.FranchiseeId
        if fid is None:
            continue
        cid = getattr(r, ContactField.ID, None)
        dedup_key = (fid, cid)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        _all_rows.append(_row_to_candidate(r))

    # Strict: every token that is present must match — no partial/fuzzy fallback.
    def _co_match(c: dict) -> bool:
        if not co_tok:
            return False
        co_upper = co_tok.upper()
        return (c.get("FranchiseeCompany") or "").upper().startswith(co_upper)

    def _ct_match(c: dict) -> bool:
        if not ct_tok:
            return False
        ct_upper = ct_tok.upper()
        return (
            (c.get(ContactField.NAME) or "").upper().startswith(ct_upper)
            or (c.get("FranchiseeCompany") or "").upper().startswith(ct_upper)
        )

    def _is_match(c: dict) -> bool:
        co_ok = _co_match(c) if co_tok else True
        ct_ok = _ct_match(c) if ct_tok else True
        return co_ok and ct_ok

    results = [c for c in _all_rows if _is_match(c)]
    _merge_unit_details(db, results)
    results = results[:5]

    logger.debug("load_hq_candidates.xbrand", total_raw=len(_all_rows), candidates=len(results), co_tok=co_tok, ct_tok=ct_tok)
    cache[cache_key] = results
    return results
