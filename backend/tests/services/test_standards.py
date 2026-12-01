"""
Apply & Standards sheet - FranData entry standards (app/services/apply/standards.py).
TC IDs AP-029 .. AP-046 plus sanitize_record coverage.
"""
from __future__ import annotations

import pytest

from app.services.apply.standards import (
    clean_address1,
    clean_address2,
    clean_company,
    clean_contact_name,
    clean_email,
    clean_ext,
    clean_linkedin,
    clean_phone,
    clean_state,
    clean_website,
    clean_zip,
    sanitize_record,
)


def test_AP_029_clean_company_strips_periods_commas():
    assert clean_company("abc, inc.") == "ABC INC"


def test_AP_030_clean_contact_name_strips_title_and_degree():
    assert clean_contact_name("Dr. John Smith, PhD") == "JOHN SMITH"


def test_AP_031_clean_contact_name_keeps_suffix():
    assert clean_contact_name("John Smith Jr.") == "JOHN SMITH JR"


def test_AP_032_clean_address1_abbreviates_and_drops_suite():
    assert clean_address1("123 North Main Street Suite 4") == "123 N MAIN ST"


@pytest.mark.xfail(
    strict=True,
    reason="DEFECT: _RE_SUITE_STRIP uses \\b before '#', which never matches after a space, "
           "so '#12' is not stripped (returns '45 PARK AVE #12').",
)
def test_AP_033_clean_address1_drops_hash_unit():
    assert clean_address1("45 Park Avenue #12") == "45 PARK AVE"


def test_AP_034_clean_address2_suite_hash():
    assert clean_address2("Suite #200") == "STE 200"


def test_AP_035_clean_state_abbrev_with_period():
    assert clean_state("Va.") == "VA"


def test_AP_036_clean_state_full_name_takes_first_two_letters():
    """Workbook records current behaviour 'VI' (first 2 letters); business intent (VA) unconfirmed."""
    assert clean_state("Virginia") == "VI"


def test_AP_037_clean_zip_pads_four_digits():
    assert clean_zip("2203") == "02203"


def test_AP_038_clean_zip_drops_plus4():
    assert clean_zip("22203-1234") == "22203"


def test_AP_039_clean_phone_strips_leading_one():
    assert clean_phone("1 (703) 555-0100") == "703-555-0100"


def test_AP_040_clean_phone_seven_digits_is_blank():
    assert clean_phone("555-0100") == ""


def test_AP_041_clean_ext_digits_only():
    assert clean_ext("x 123") == "123"


def test_AP_042_clean_email_uppercases_valid():
    assert clean_email("john@x.com") == "JOHN@X.COM"


def test_AP_043_clean_email_invalid_is_blank():
    assert clean_email("john@x") == ""


def test_AP_044_clean_website_strips_protocol_adds_www():
    assert clean_website("https://example.com") == "WWW.EXAMPLE.COM"


def test_AP_045_clean_linkedin_strips_protocol_and_query():
    assert clean_linkedin("https://linkedin.com/in/jd?trk=1") == "WWW.LINKEDIN.COM/IN/JD"


def test_AP_046_clean_linkedin_rejects_non_linkedin():
    assert clean_linkedin("https://facebook.com/jd") == ""


def test_AP_029_046_sanitize_record_applies_all_standards():
    """sanitize_record wires each clean_* to its keys and leaves unknown keys untouched."""
    out = sanitize_record({
        "FranchiseeCompany": "abc, inc.",
        "ContactName": "Dr. John Smith, PhD",
        "Address1": "123 North Main Street Suite 4",
        "Address2": "Suite #200",
        "State": "Va.",
        "Zip": "2203",
        "UnitPhone": "1 (703) 555-0100",
        "UnitPhoneExt": "x 123",
        "UnitEmail": "john@x",
        "Website": "https://example.com",
        "ContactLinkedIn": "https://linkedin.com/in/jd?trk=1",
        "Contacts": [{"ContactName": "Mr. Bob Lee", "ContactPhone1": "703.555.0199",
                      "ContactEmail1": "bob@x.com"}],
        "Untouched": "keep me",
    })
    assert out["FranchiseeCompany"] == "ABC INC"
    assert out["ContactName"] == "JOHN SMITH"
    assert out["Address1"] == "123 N MAIN ST"
    assert out["Address2"] == "STE 200"
    assert out["State"] == "VA"
    assert out["Zip"] == "02203"
    assert out["UnitPhone"] == "703-555-0100"
    assert out["UnitPhoneExt"] == "123"
    assert out["UnitEmail"] == ""
    assert out["Website"] == "WWW.EXAMPLE.COM"
    assert out["ContactLinkedIn"] == "WWW.LINKEDIN.COM/IN/JD"
    assert out["Contacts"][0] == {"ContactName": "BOB LEE", "ContactPhone1": "703-555-0199",
                                  "ContactEmail1": "BOB@X.COM"}
    assert out["Untouched"] == "keep me"
