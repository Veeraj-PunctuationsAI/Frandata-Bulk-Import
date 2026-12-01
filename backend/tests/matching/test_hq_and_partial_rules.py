"""
HQ address rules ("HQ Rules" sheet) and partial-update cu_* rules ("Partial Update" sheet, rows 1-9).
"""
from __future__ import annotations

import pytest

from app.enums import FileType, Outcome
from app.matching import engine as engine_mod
from app.matching import rules
from app.matching.context import HqMatchContext
from app.matching import rules_hq

from tests.matching.builders import ADDR_X, ADDR_Y, ADDR_Z, FakeCtx, incoming, ns_unit, unit
from tests.matching.conftest import thresholds

HQ_A = {"HQAddress1": "1 CORPORATE DR", "HQCity": "RESTON", "HQState": "VA", "HQZip": "20190"}
HQ_B = {"HQAddress1": "9 COMMERCE WAY", "HQCity": "DALLAS", "HQState": "TX", "HQZip": "75201"}


def hq_in(company="", contact="", hq=HQ_A):
    row = {"UnitCompanyName": company, **hq}
    if contact:
        row["Contacts"] = [{"ContactName": contact}]
    return row


def fr(fid, company, hq=None, office_id=None, contact=""):
    row = {"FranchiseeId": fid, "FranchiseeCompany": company, "OfficeId": office_id, "ContactName": contact,
           "BrandName": "B", "Fruns": 1}
    row.update(hq or {})
    return row


def eval_hq(engine, inc, cands):
    return engine.evaluate_hq(inc, cands)


# ── HQ rules ────────────────────────────────────────────────────────────────

def test_HQ_001_single_franchisee_office_matches(engine):
    res = eval_hq(engine, hq_in("ACME LLC"), [fr(300, "ACME LLC", HQ_A, office_id=9001)])
    assert res.rule_slug == "hq_unique_franchisee_with_office_match"
    assert res.outcome == Outcome.HQ_EXISTING_ADDRESS
    assert res.matched_office_id == 9001 and res.matched_franchisee_id == 300


def test_HQ_002_single_franchisee_no_office(engine):
    res = eval_hq(engine, hq_in("ACME LLC"), [fr(300, "ACME LLC", HQ_B, office_id=9001)])
    assert res.rule_slug == "hq_unique_franchisee_new_office"
    assert res.outcome == Outcome.HQ_NEW_ADDRESS and res.matched_office_id is None


def test_HQ_003_address_matches_but_no_office_id(engine):
    res = eval_hq(engine, hq_in("ACME LLC"), [fr(300, "ACME LLC", HQ_A, office_id=None)])
    assert res.rule_slug == "hq_unique_franchisee_new_office"


def test_HQ_004_two_franchisees_narrowed_by_office(engine):
    res = eval_hq(engine, hq_in("ACME LLC"),
                  [fr(300, "ACME LLC", HQ_B, office_id=1), fr(301, "ACME LLC", HQ_A, office_id=2)])
    assert res.rule_slug == "hq_multi_franchisee_office_narrow"
    assert res.matched_franchisee_id == 301 and res.outcome == Outcome.HQ_EXISTING_ADDRESS


def test_HQ_005_two_franchisees_no_office_match_review(engine):
    res = eval_hq(engine, hq_in("ACME LLC"),
                  [fr(300, "ACME LLC", HQ_B, office_id=1), fr(301, "ACME LLC", HQ_B, office_id=2)])
    assert res.rule_slug == "hq_multi_unresolved" and res.outcome == Outcome.REVIEW


def test_HQ_006_two_franchisees_both_offices_match_review(engine):
    res = eval_hq(engine, hq_in("ACME LLC"),
                  [fr(300, "ACME LLC", HQ_A, office_id=1), fr(301, "ACME LLC", HQ_A, office_id=2)])
    assert res.rule_slug == "hq_multi_unresolved"


def test_HQ_007_review_candidates_capped_at_8(engine):
    res = eval_hq(engine, hq_in("ACME LLC"), [fr(300 + i, "ACME LLC", HQ_B, office_id=i) for i in range(12)])
    assert len(res.hq_franchisee_candidates) == 8


def test_HQ_008_address_only_match_review(engine):
    res = eval_hq(engine, hq_in("UNKNOWN CO"), [fr(300, "ACME LLC", HQ_A, office_id=1)])
    assert res.rule_slug == "hq_addr_only_match" and res.outcome == Outcome.REVIEW
    assert [c["FranchiseeId"] for c in res.hq_franchisee_candidates] == [300]


def test_HQ_009_nothing_matches_review_rule_attaches_no_candidates():
    ctx = HqMatchContext(incoming=hq_in("UNKNOWN CO"), db=[fr(300, "ACME LLC", HQ_B)], thresholds=thresholds())
    res = rules_hq.rule_hq_no_franchisee_match(ctx)
    assert res.outcome == Outcome.REVIEW and res.hq_franchisee_candidates == []


@pytest.mark.xfail(strict=True, reason="DEFECT: evaluate_hq refills empty candidates with the top-5 brand pool, "
                                       "which the rule explicitly tries to avoid")
def test_HQ_009b_nothing_matches_engine_keeps_candidates_empty(engine):
    res = eval_hq(engine, hq_in("UNKNOWN CO"), [fr(300, "ACME LLC", HQ_B)])
    assert res.hq_franchisee_candidates == []


def test_HQ_009c_contact_alone_can_identify_franchisee(engine):
    res = eval_hq(engine, hq_in("UNKNOWN CO", "JOHN SMITH"), [fr(300, "ACME LLC", HQ_B, contact="JOHN SMITH")])
    assert res.rule_slug == "hq_unique_franchisee_new_office" and res.matched_franchisee_id == 300


def test_HQ_010_hard_fallback_when_every_rule_raises(engine, monkeypatch):
    def boom(ctx):
        raise RuntimeError("boom")
    for slug in list(engine_mod._HQ_FRANCHISEE_HANDLERS):
        monkeypatch.setitem(engine_mod._HQ_FRANCHISEE_HANDLERS, slug, boom)
    res = eval_hq(engine, hq_in("ACME LLC"), [fr(300, "ACME LLC", HQ_A, office_id=1)])
    assert res.rule_slug == "hq_hard_fallback" and res.outcome == Outcome.REVIEW


def test_hq_file_type_rejected_by_unit_evaluate(engine):
    with pytest.raises(ValueError):
        engine.evaluate(hq_in("ACME"), [], FileType.hq_address)


# ── Partial-update cu_* rules (engine partial_update path) ──────────────────

def test_PU_001_direct_contact_id(run):
    res, _ = run(incoming(ADDR_X, ContactId=77), [unit(10, ADDR_Y, ContactId=77)], FileType.partial_update)
    assert res.rule_slug == "cu_direct_contact_id" and res.outcome == Outcome.UPDATED_CONTACT


def test_PU_002_unknown_contact_id_falls_through(run):
    res, _ = run(incoming(ADDR_X, ContactId=99999), [unit(10, ADDR_Y, ContactId=77)], FileType.partial_update)
    assert res.rule_slug != "cu_direct_contact_id"


def test_PU_003_direct_franchisee_id(run):
    db = [unit(300, ADDR_Y), unit(300, ADDR_Z)]
    res, _ = run(incoming(ADDR_X, FranchiseeId=300), db, FileType.partial_update)
    assert res.rule_slug == "cu_direct_franchisee_id" and res.outcome == Outcome.NEW_CONTACT
    assert len(res.candidate_units) >= 1


def test_PU_004_franchisee_id_with_contact_id_skips_rule2():
    ctx = FakeCtx(incoming={"franchisee_id": 300, "contact_id": 5}, units=[ns_unit(1, 300)])
    assert rules.rule_cu_direct_franchisee_id(ctx) is None


def test_PU_005_contact_and_company_match(run):
    res, _ = run(incoming(ADDR_X, "ACME LLC", "JOHN SMITH"),
                 [unit(10, ADDR_Y, "ACME LLC", "ACME LLC", "JOHN SMITH")], FileType.partial_update)
    assert res.rule_slug == "cu_contact_and_company_match" and res.outcome == Outcome.EXISTING_CONTACT_UPDATED


def test_PU_006_contact_name_only(run):
    res, _ = run(incoming(ADDR_X, "OTHER CO", "JOHN SMITH"),
                 [unit(10, ADDR_Y, "ACME LLC", "ACME LLC", "JOHN SMITH")], FileType.partial_update)
    assert res.rule_slug == "cu_contact_name_only_match" and res.outcome == Outcome.EXISTING_CONTACT_UPDATED


def test_PU_007_company_match_no_contact(run):
    res, _ = run(incoming(ADDR_X, "ACME LLC", "NEW PERSON"),
                 [unit(10, ADDR_Y, "ACME LLC", "ACME LLC", "JOHN SMITH")], FileType.partial_update)
    assert res.rule_slug == "cu_company_match_no_contact" and res.outcome == Outcome.NEW_CONTACT


def test_PU_008_address_match_only(run):
    res, _ = run(incoming(ADDR_X, "OTHER CO", ""),
                 [unit(10, ADDR_X, "ACME LLC", "ACME LLC", "JOHN SMITH")], FileType.partial_update)
    assert res.rule_slug == "cu_addr_match" and res.outcome == Outcome.UPDATED_PHONE


def test_PU_009_no_match(run):
    res, _ = run(incoming(ADDR_X, "OTHER CO", "NEW PERSON"),
                 [unit(10, ADDR_Y, "ACME LLC", "ACME LLC", "JOHN SMITH")], FileType.partial_update)
    assert res.rule_slug == "cu_no_match" and res.outcome == Outcome.NEW_CONTACT
