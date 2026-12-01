"""
Partial Update sheet - sub-type processors in app/tasks/partial/*.py
(PU-010 .. PU-028). The cu_* engine rows (PU-001..PU-009) are covered elsewhere.

Processors are called directly with in-memory rows; DB access is either a MagicMock
session (for the processors that run their own SELECT) or a patched loader.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.db.id_maps import MATCH_TYPE_IDS, OUTCOME_IDS, REVIEW_STATUS_IDS
from app.tasks.partial._contacts import (
    process_contact_by_id,
    process_contact_social,
    process_contacts_by_company,
    process_contacts_for_franchisee,
)
from app.tasks.partial._phone import process_phone_by_address, process_phone_by_unit_id
from app.tasks.partial._units import process_units_for_franchisee

ADDR_T = 92.0
COMPANY_T = 88.0
CONTACT_T = 85.0


@pytest.fixture(autouse=True)
def _not_cancelled():
    with patch("app.tasks.partial.is_project_cancelled", return_value=False):
        yield


def outcome(rec):
    return {v: k for k, v in OUTCOME_IDS.items()}[rec["OutcomeId"]]


def mtype(rec):
    return {v: k for k, v in MATCH_TYPE_IDS.items()}[rec["MatchTypeId"]]


def status(rec):
    return {v: k for k, v in REVIEW_STATUS_IDS.items()}[rec["ReviewStatusId"]]


def _rows_db(rows):
    db = MagicMock()
    db.execute.return_value.all.return_value = rows
    return db


# ═════════════════════════════════════════════════════════════════════════════
# phone_by_address
# ═════════════════════════════════════════════════════════════════════════════

def _unit_cand(uid, addr="100 MAIN ST", city="SPRINGFIELD", state="IL", zip_="62701", fid=8525):
    return {"UnitId": uid, "FranchiseeId": fid, "Address1": addr, "Address2": "",
            "City": city, "State": state, "Zip": zip_}


def _phone_row(**kw):
    row = {"_row_number": 1, "Address1": "100 Main Street", "City": "Springfield",
           "State": "IL", "Zip": "62701", "UnitPhone": "703-555-0100"}
    row.update(kw)
    return row


def _run_phone_by_address(rows, cands, threshold=ADDR_T):
    with patch("app.tasks.load_candidates.load_candidates", return_value=cands):
        return process_phone_by_address(MagicMock(), "PROJ-1", rows, "u1", threshold)


def test_PU_010_address_match_same_zip_updates_phone_approved():
    """Workbook expects Approved; code auto-approves (module comment 'always review' is stale)."""
    recs, counts = _run_phone_by_address([_phone_row()], [_unit_cand(11), _unit_cand(12, "900 PINE RD")])
    rec = recs[0]
    assert outcome(rec) == "updated_phone"
    assert status(rec) == "approved"
    assert rec["MatchDetail"]["rule"] == "phone_by_address_match"
    assert rec["MatchDetail"]["matched_unit_id"] == 11
    assert rec["MatchedFranchiseeId"] == 8525
    assert counts["auto_approved"] == 1


def test_PU_011_below_threshold_routes_to_review():
    recs, counts = _run_phone_by_address([_phone_row()], [_unit_cand(12, "900 PINE RD")])
    rec = recs[0]
    assert outcome(rec) == "review"
    assert status(rec) == "pending"
    assert rec["MatchDetail"]["rule"] == "phone_by_address_no_match"
    assert rec["MatchedFranchiseeId"] is None
    assert counts["need_review"] == 1


def test_PU_012_zip_not_in_any_candidate_searches_first_500_only():
    # Threshold lowered to 80 here only because the zip-less target cannot score 100
    # against an incoming row that carries Zip=99999.
    filler = [_unit_cand(i, f"{i} QQZX XYLO WAY", city="DENVER", state="CO", zip_="11111")
              for i in range(600)]
    target_late = _unit_cand(9999, zip_="")      # same street/city, but at position 600
    recs, _ = _run_phone_by_address([_phone_row(Zip="99999")], filler + [target_late], 80)
    assert outcome(recs[0]) == "review"          # not in the first-500 pool

    target_early = _unit_cand(8888, zip_="")
    recs, _ = _run_phone_by_address([_phone_row(Zip="99999")], [target_early] + filler, 80)
    assert outcome(recs[0]) == "updated_phone"
    assert recs[0]["MatchDetail"]["matched_unit_id"] == 8888


@pytest.mark.xfail(
    strict=True,
    reason="DEFECT: _base_record stores incoming_raw as IncomingData; the standardised phone "
           "is only used for matching, so apply writes '1 (703) 555 0100' to Unit.Phone1.",
)
def test_PU_013_phone_standardised_in_stored_record():
    recs, _ = _run_phone_by_address([_phone_row(UnitPhone="1 (703) 555 0100")], [_unit_cand(11)])
    assert recs[0]["IncomingData"]["UnitPhone"] == "703-555-0100"


# ═════════════════════════════════════════════════════════════════════════════
# phone_by_unit_id
# ═════════════════════════════════════════════════════════════════════════════

def _unit_row(uid, fid=300):
    return SimpleNamespace(Id=uid, Phone1="703-555-0000", Ext1=None, Phone2=None, FranchiseeID=fid)


def test_PU_014_unit_id_found_exact_approved():
    db = _rows_db([_unit_row(123)])
    recs, counts = process_phone_by_unit_id(
        db, "PROJ-1", [{"_row_number": 1, "UnitId": "123", "UnitPhone": "7035550199"}], "u1", ADDR_T)
    rec = recs[0]
    assert outcome(rec) == "updated_phone"
    assert mtype(rec) == "exact_match"
    assert status(rec) == "approved"
    assert rec["MatchDetail"] == {"rule": "phone_by_unit_id_match", "matched_unit_id": 123}
    assert rec["MatchedFranchiseeId"] == 300


@pytest.mark.parametrize("uid", ["abc", "", None])
def test_PU_015_unit_id_blank_or_non_numeric(uid):
    db = _rows_db([])
    recs, counts = process_phone_by_unit_id(
        db, "PROJ-1", [{"_row_number": 1, "UnitId": uid, "UnitPhone": "7035550199"}], "u1", ADDR_T)
    rec = recs[0]
    assert outcome(rec) == "review"
    assert status(rec) == "pending"
    assert rec["MatchDetail"]["rule"] == "phone_by_unit_id_no_id"
    db.execute.assert_not_called()


def test_PU_016_unit_id_not_in_db():
    db = _rows_db([])
    recs, _ = process_phone_by_unit_id(
        db, "PROJ-1", [{"_row_number": 1, "UnitId": "999999", "UnitPhone": "7035550199"}], "u1", ADDR_T)
    rec = recs[0]
    assert outcome(rec) == "review"
    assert status(rec) == "pending"
    assert rec["MatchDetail"] == {"rule": "phone_by_unit_id_not_found", "unit_id": 999999}


# ═════════════════════════════════════════════════════════════════════════════
# units_for_franchisee
# ═════════════════════════════════════════════════════════════════════════════

def _fr_unit_row(uid, fid, addr="100 MAIN ST"):
    return SimpleNamespace(Id=uid, UnitCompanyName="GRAHAM LLC", FranchiseeID=fid,
                           Name="GRAHAM LLC", Address1=addr, Address2=None,
                           City="SPRINGFIELD", State="IL", Zip="62701")


def _units_row(**kw):
    row = {"_row_number": 1, "FranchiseeId": "300", "Fruns": "1", "BrandName": "B",
           "Address1": "100 Main Street", "City": "Springfield", "State": "IL", "Zip": "62701"}
    row.update(kw)
    return row


def _run_units(rows, db_rows):
    return process_units_for_franchisee(_rows_db(db_rows), "PROJ-1", rows, "u1", ADDR_T)


@pytest.mark.parametrize("fid", [None, "", "abc"])
def test_PU_017_franchisee_id_missing(fid):
    recs, _ = _run_units([_units_row(FranchiseeId=fid)], [])
    assert outcome(recs[0]) == "review"
    assert status(recs[0]) == "pending"
    assert recs[0]["MatchDetail"]["rule"] == "units_for_franchisee_no_id"


def test_PU_018_address_matches_franchisee_unit():
    recs, _ = _run_units([_units_row()], [_fr_unit_row(11, 300), _fr_unit_row(12, 300, "900 PINE RD")])
    rec = recs[0]
    assert outcome(rec) == "existing_unit_existing_franchisee"
    assert status(rec) == "approved"
    assert rec["MatchedFranchiseeId"] == 300
    assert rec["ExistingData"][0]["UnitId"] == 11


@pytest.mark.xfail(
    strict=True,
    reason="DEFECT (workbook note): units_for_franchisee never stores the matched unit id "
           "(MatchedUnitId / MatchDetail.matched_unit_id), so _apply_one rejects it with "
           "'missing_unit_id'.",
)
def test_PU_018_matched_unit_id_is_stored_for_apply():
    recs, _ = _run_units([_units_row()], [_fr_unit_row(11, 300)])
    rec = recs[0]
    assert rec["MatchedUnitId"] == 11 or rec["MatchDetail"].get("matched_unit_id") == 11


def test_PU_019_no_address_match_creates_new_unit():
    recs, _ = _run_units([_units_row()], [_fr_unit_row(12, 300, "900 PINE RD")])
    rec = recs[0]
    assert outcome(rec) == "new_unit_existing_franchisee"
    assert mtype(rec) == "new_record"
    assert status(rec) == "approved"
    assert rec["MatchedFranchiseeId"] == 300


def test_PU_019_other_franchisees_units_not_considered():
    recs, _ = _run_units([_units_row()], [_fr_unit_row(11, 999)])
    assert outcome(recs[0]) == "new_unit_existing_franchisee"


# ═════════════════════════════════════════════════════════════════════════════
# contact_social
# ═════════════════════════════════════════════════════════════════════════════

def _contact(cid, name, fid=300):
    return {"ContactId": cid, "ContactName": name, "FranchiseeId": fid}


def _run_social(rows, cands):
    with patch("app.tasks.load_candidates.load_contact_candidates_by_names", return_value=cands):
        return process_contact_social(MagicMock(), "PROJ-1", rows, "u1", ADDR_T,
                                      fuzzy_contact_threshold=CONTACT_T)


_SOCIAL_ROW = {"_row_number": 1, "ContactName": "Brandon Graham",
               "ContactLinkedIn": "https://linkedin.com/in/bg"}


def test_PU_020_name_match_updates_contact():
    recs, counts = _run_social([dict(_SOCIAL_ROW)], [_contact(77, "BRANDON GRAHAM"), _contact(78, "PHIL GIBBIN")])
    rec = recs[0]
    assert outcome(rec) == "updated_contact"
    assert status(rec) == "approved"
    assert rec["MatchDetail"]["matched_contact_id"] == 77
    assert rec["MatchedFranchiseeId"] == 300


@pytest.mark.xfail(
    strict=True,
    reason="DEFECT (workbook note): contact_social stores MatchDetail.matched_contact_id, but "
           "_apply_one reads MatchedUnitId / matched_unit_id for updated_contact -> apply errors.",
)
def test_PU_020_matched_contact_id_readable_by_apply():
    recs, _ = _run_social([dict(_SOCIAL_ROW)], [_contact(77, "BRANDON GRAHAM")])
    rec = recs[0]
    assert rec["MatchedUnitId"] == 77 or rec["MatchDetail"].get("matched_unit_id") == 77


def test_PU_021_no_name_match_is_new_contact():
    recs, counts = _run_social([dict(_SOCIAL_ROW)], [_contact(78, "PHIL GIBBIN")])
    rec = recs[0]
    assert outcome(rec) == "new_contact"
    assert status(rec) == "pending"
    assert rec["MatchedFranchiseeId"] is None
    assert counts["new_record"] == 1


# ═════════════════════════════════════════════════════════════════════════════
# contact_by_id
# ═════════════════════════════════════════════════════════════════════════════

def _contact_row(cid, fid=300):
    return SimpleNamespace(Id=cid, Name="BRANDON GRAHAM", Phone1=None, Ext1=None, Phone2=None,
                           Email=None, Email2=None, Title=None, LinkedIn=None, Facebook=None,
                           FranchiseeID=fid)


def test_PU_022_contact_id_found_exact_approved():
    db = _rows_db([_contact_row(77)])
    recs, _ = process_contact_by_id(
        db, "PROJ-1", [{"_row_number": 1, "ContactId": "77", "ContactTitle": "Owner"}], "u1", ADDR_T)
    rec = recs[0]
    assert outcome(rec) == "updated_contact"
    assert mtype(rec) == "exact_match"
    assert status(rec) == "approved"
    assert rec["MatchDetail"]["matched_unit_id"] == 77
    assert rec["MatchedFranchiseeId"] == 300


@pytest.mark.parametrize("cid,rule", [(None, "contact_by_id_no_id"), ("x", "contact_by_id_no_id"),
                                      ("99999", "contact_by_id_not_found")])
def test_PU_023_contact_id_missing_or_not_found(cid, rule):
    db = _rows_db([])
    recs, _ = process_contact_by_id(
        db, "PROJ-1", [{"_row_number": 1, "ContactId": cid, "ContactTitle": "Owner"}], "u1", ADDR_T)
    rec = recs[0]
    assert outcome(rec) == "review"
    assert status(rec) == "pending"
    assert rec["MatchDetail"]["rule"] == rule


# ═════════════════════════════════════════════════════════════════════════════
# contacts_for_franchisee
# ═════════════════════════════════════════════════════════════════════════════

def _run_for_fr(rows, by_fid):
    with patch("app.tasks.load_candidates.load_contacts_by_franchisee_ids", return_value=by_fid):
        return process_contacts_for_franchisee(MagicMock(), "PROJ-1", rows, "u1", ADDR_T,
                                               fuzzy_contact_threshold=CONTACT_T)


def test_PU_024_name_matches_franchisee_contact_pending():
    recs, counts = _run_for_fr(
        [{"_row_number": 1, "FranchiseeId": "300", "ContactName": "Brandon Graham"}],
        {300: [_contact(77, "BRANDON GRAHAM")]})
    rec = recs[0]
    assert outcome(rec) == "existing_contact_updated"
    assert status(rec) == "pending"
    assert rec["MatchDetail"]["matched_unit_id"] == 77
    assert rec["MatchedFranchiseeId"] == 300


def test_PU_025_no_name_match_new_contact_pending():
    recs, _ = _run_for_fr(
        [{"_row_number": 1, "FranchiseeId": "300", "ContactName": "Dean Falk"}],
        {300: [_contact(77, "BRANDON GRAHAM")], 400: [_contact(88, "DEAN FALK")]})
    rec = recs[0]
    assert outcome(rec) == "new_contact"
    assert status(rec) == "pending"
    assert rec["MatchedFranchiseeId"] == 300


# ═════════════════════════════════════════════════════════════════════════════
# contacts_by_company
# ═════════════════════════════════════════════════════════════════════════════

def _run_by_co(rows, franchisees, by_fid):
    db = _rows_db([SimpleNamespace(Id=i, Name=n) for i, n in franchisees])
    with patch("app.tasks.load_candidates.load_contacts_by_franchisee_ids", return_value=by_fid):
        recs, counts = process_contacts_by_company(
            db, "PROJ-1", rows, "u1", ADDR_T,
            fuzzy_company_threshold=COMPANY_T, fuzzy_contact_threshold=CONTACT_T)
    return recs, counts, db


def test_PU_026_company_raw_exact_and_contact_exists():
    recs, _, _ = _run_by_co(
        [{"_row_number": 1, "CompanyName": "Graham Pizza LLC", "ContactName": "Brandon Graham"}],
        [(300, "GRAHAM PIZZA LLC")], {300: [_contact(77, "BRANDON GRAHAM")]})
    rec = recs[0]
    assert outcome(rec) == "existing_contact_updated"
    assert status(rec) == "pending"
    assert rec["MatchedFranchiseeId"] == 300
    assert rec["MatchDetail"]["company_match_type"] == "exact_match"
    assert rec["MatchDetail"]["matched_unit_id"] == 77


def test_PU_027_company_fuzzy_match_above_threshold():
    recs, _, _ = _run_by_co(
        [{"_row_number": 1, "CompanyName": "Grahams Pizzeria Group", "ContactName": "Dean Falk"}],
        [(300, "GRAHAM PIZZERIA GROUP")], {300: [_contact(77, "BRANDON GRAHAM")]})
    rec = recs[0]
    assert rec["MatchedFranchiseeId"] == 300
    assert rec["MatchDetail"]["company_match_type"] == "fuzzy_match"
    assert rec["MatchDetail"]["company_score"] >= COMPANY_T
    assert outcome(rec) == "new_contact"        # contact checked: Dean Falk not under 300
    assert status(rec) == "pending"


def test_PU_027_company_below_threshold_not_matched():
    recs, _, _ = _run_by_co(
        [{"_row_number": 1, "CompanyName": "Acme Pizza", "ContactName": "Dean Falk"}],
        [(300, "ZETA BURGERS")], {})
    rec = recs[0]
    assert outcome(rec) == "review"
    assert rec["MatchDetail"]["rule"] == "contacts_by_company_no_franchisee_match"


def test_PU_028_short_stopword_company_has_no_search_tokens():
    """Workbook expected new_contact; the code routes it to review
    (rule contacts_by_company_no_franchisee_match). Real behaviour tested."""
    recs, _, db = _run_by_co(
        [{"_row_number": 1, "CompanyName": "A & B CO", "ContactName": "Dean Falk"}], [], {})
    db.execute.assert_not_called()        # no LIKE tokens -> no franchisee query
    rec = recs[0]
    assert outcome(rec) == "review"
    assert status(rec) == "pending"
    assert rec["MatchedFranchiseeId"] is None
    assert rec["MatchDetail"]["rule"] == "contacts_by_company_no_franchisee_match"
