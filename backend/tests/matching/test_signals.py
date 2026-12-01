"""
Signal matching and normalisation ("Signals & Normalisation" sheet, SN-*).
"""
from __future__ import annotations

import pytest

from app.enums import MatchPass
from app.matching.hq_phone import normalize_hq_phone
from app.matching.matchers import (
    ContactMatcher,
    MatchThresholds,
    build_matchers,
    score_contact_vs_franchisee,
)
from app.matching.normalizer import (
    is_blank,
    normalize_address,
    normalize_company,
    normalize_contact,
    split_contacts,
)

T = MatchThresholds(address=92, company=88, contact=85, fuzzy_confirm_min=90)
ADDR_FM, COMPANY_FM, CONTACT_FM = build_matchers(T)


def addr_match(a, b):
    return ADDR_FM.match(a, b)


# ── Address passes ──────────────────────────────────────────────────────────

def test_SN_001_raw_exact_ignores_case_and_spacing():
    assert addr_match("100 MAIN ST", "100  main st") == (True, MatchPass.RAW_EXACT, 100)


def test_SN_002_norm_exact_street_suffix():
    assert addr_match("4300 Wilson Blvd", "4300 WILSON BOULEVARD") == (True, MatchPass.NORM_EXACT, 100)


def test_SN_003_suite_stripped():
    assert addr_match("124 Toms Ave", "124 TOMS AVENUE #212") == (True, MatchPass.NORM_EXACT, 100)


def test_SN_004_missing_street_type():
    assert addr_match("4002 E BROADWAY", "4002 E BROADWAY RD") == (True, MatchPass.NORM_EXACT, 100)


def test_SN_005_house_number_mismatch_capped_below_threshold():
    ok, _, score = addr_match("4002 E BROADWAY RD", "709 E BROADWAY RD")
    assert ok is False
    assert score <= 90


@pytest.mark.parametrize("score,expected", [(92, True), (91, False)])
def test_SN_006_007_address_threshold_boundary(score, expected, monkeypatch):
    import app.matching.matchers as m
    monkeypatch.setattr(m, "_token_sort", lambda a, b: score)
    monkeypatch.setattr(m, "_ratio", lambda a, b: score)
    ok, p, s = ADDR_FM.match("100 MAIN STREET SPRINGFIELD", "100 MAIN STRET SPRINGFELD")
    assert (ok, p, s) == (expected, MatchPass.FUZZY_NORM, score)


@pytest.mark.parametrize("incoming,db", [
    ("13216 W 62nd Terrace", "13216 W 62 TER"),          # SN-008 ordinals
    ("One Main St", "1 MAIN ST"),                         # SN-009 words to digits
    ("104-21 Jamaica Ave", "10421 JAMAICA AVE"),          # SN-010 digit-dash-digit
    ("104–21 Jamaica Ave", "104-21 JAMAICA AVE"),    # SN-011 unicode dash
    ("55 Park Pl 2 Floor", "55 PARK PL 2"),               # SN-012 floor words
])
def test_SN_008_012_address_normalisation_variants(incoming, db):
    ok, p, s = addr_match(incoming, db)
    assert ok and s == 100 and p in (MatchPass.RAW_EXACT, MatchPass.NORM_EXACT)


def test_normalize_address_expands_directionals_and_suffixes():
    assert normalize_address("100 N Main St") == "100 north main street"


# ── Company ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("incoming,db", [
    ("ABC, Inc.", "ABC INC"),                                   # SN-014
    ("ABC Incorporated", "ABC INC"),                            # SN-015
    ("GRAHAM RESTAURANT GROUP LLC", "GRAHAM LLC"),              # SN-016
    ("The Smith & Sons LLC", "SMITH AND SONS LLC"),             # SN-017
])
def test_SN_014_017_company_normalisation(incoming, db):
    assert normalize_company(incoming) == normalize_company(db)
    ok, _, s = COMPANY_FM.match(incoming, db)
    assert ok and s == 100


def test_SN_014b_dotted_initials_are_collapsed():
    assert normalize_company("A.B.C. Inc") == normalize_company("ABC INC")


# ── Contact ─────────────────────────────────────────────────────────────────

def test_SN_024_contact_n_by_m_against_split_db_names():
    db = split_contacts("HEIDI MUMA / JENNIFER WALIGORA / MARK WALIGORA / STEVE MUMA")
    ok, _, score = ContactMatcher(85).match(["MARK WALIGORA"], db)
    assert ok and score == 100


def test_SN_027_hyphenated_surname():
    assert normalize_contact("Maria Sinchi-Mejia") == normalize_contact("MARIA SINCHIMEJIA")


def test_SN_027b_name_order_does_not_matter():
    assert normalize_contact("DENFELD KEN") == normalize_contact("Ken Denfeld")


def test_SN_028_quoted_nickname_scores_between_85_and_90():
    _, _, score = ContactMatcher(85).match(['SHITAL "RON" CHEEMA'], ["SHITAL CHEEMA"])
    assert 85 <= score < 90, "matrix row 32: passes 85 threshold but fails 90 confirm gate"


def test_SN_029_contact_vs_franchisee_needs_name_overlap():
    assert score_contact_vs_franchisee("LIZ BROWN", "VAL AMIEL") == 0


def test_SN_030_contact_vs_franchisee_same_surname_is_scored():
    assert 0 < score_contact_vs_franchisee("LIZ AMIEL", "VAL AMIEL") < 85


def test_SN_031_contact_vs_merged_franchisee_string():
    assert score_contact_vs_franchisee("JANE DOE", "JOHN DOE / JANE DOE") == 100


@pytest.mark.parametrize("raw,names", [
    ("A SMITH / B SMITH", ["A SMITH", "B SMITH"]),
    ("A SMITH, B SMITH", ["A SMITH", "B SMITH"]),
    ("N/A", []),
])
def test_split_contacts(raw, names):
    assert [n.strip() for n in split_contacts(raw)] == names


# ── Blank synonyms ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("val", ["", "blank", "NA", "n/a", "none", "NULL", "nil", "-", "--", "nan", None, "  "])
def test_SN_032_blank_synonyms(val):
    assert is_blank(val)


def test_SN_032b_blank_values_never_match():
    assert ADDR_FM.match("N/A", "N/A")[0] is False
    assert COMPANY_FM.match("null", "null")[0] is False


# ── HQ phone ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw", ["(703) 555-0100", "703.555.0100", "7035550100.0", "1-703-555-0100"])
def test_SN_034_hq_phone_variants_normalise(raw):
    assert normalize_hq_phone(raw) == "7035550100"


@pytest.mark.parametrize("raw", ["000-000-0000", "111-111-1111", "", None, "555-0100"])
def test_SN_035_junk_hq_phone_ignored(raw):
    assert normalize_hq_phone(raw) == ""
