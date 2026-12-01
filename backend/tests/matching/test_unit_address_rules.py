"""
Decision-matrix rules for unit_address files, run end to end through RuleEngine.

Each test name starts with its TC ID from Rule_Test_Cases.xlsx ("Unit Address Rules").
Rules that can never fire are asserted as *current* behaviour (the earlier rule that
wins) so a reorder or fix shows up as a deliberate test change.
"""
from __future__ import annotations

import pytest

from app.enums import Outcome
from app.matching.models import A

from tests.matching.builders import ADDR_W, ADDR_X, ADDR_Y, ADDR_Z, addr, incoming, slug_num, unit

EUEF = Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE
EUNF = Outcome.EXISTING_UNIT_NEW_FRANCHISEE
NUEF = Outcome.NEW_UNIT_EXISTING_FRANCHISEE
NUNF = Outcome.NEW_UNIT_NEW_FRANCHISEE

TOMS_DB = addr("124 TOMS AVENUE #212", "TAMPA", "FL", "33601")
TOMS_IN = addr("124 Toms Ave", "TAMPA", "FL", "33601")
CULEBRA_DB = addr("13216 W 62 TER", "SHAWNEE", "KS", "66216")
CULEBRA_IN = addr("13216 W 62 TERRACE", "SHAWNEE", "KS", "66216")
NATIONAL = addr("3342 NATIONAL AVE", "SAN DIEGO", "CA", "92113")
THUNDER = addr("4920 W THUNDERBIRD RD STE 101", "GLENDALE", "AZ", "85306")
CORN = addr("2712 CORNHUSKER HWY", "LINCOLN", "NE", "68504")


def expect(result, rule: str, outcome: Outcome, fid="__any__", review: bool = False):
    assert slug_num(result) == rule, f"expected rule {rule}, got {result.rule_slug}"
    assert result.outcome == outcome
    if fid != "__any__":
        assert result.matched_franchisee_id == fid
    assert result.needs_human_review is review


# (tc_id, incoming, db, rule, outcome, matched_fid, needs_review)
CASES = [
    # ── Tier 1: existing unit, existing franchisee ──────────────────────────
    ("UA_001_rule30_all_fields_single_contact",
     incoming(ADDR_X, "GRAHAM LLC", "BRANDON GRAHAM"),
     [unit(8525, ADDR_X, "GRAHAM LLC", "GRAHAM LLC", "BRANDON GRAHAM")], "30", EUEF, 8525, False),
    ("UA_002_rule30_two_contacts_goes_to_31",
     incoming(ADDR_X, "GRAHAM LLC", "BRANDON GRAHAM / ANDREA GRAHAM"),
     [unit(8525, ADDR_X, "GRAHAM LLC", "GRAHAM LLC", "BRANDON GRAHAM")], "31", EUEF, 8525, False),
    ("UA_003_rule30_different_person_goes_to_41",
     incoming(ADDR_X, "GRAHAM LLC", "PHIL GIBBIN"),
     [unit(8525, ADDR_X, "GRAHAM LLC", "GRAHAM LLC", "BRANDON GRAHAM")], "41", EUEF, 8525, False),
    ("UA_004_rule31_multi_contact",
     incoming(ADDR_X, "GRAHAM LLC", "BRANDON GRAHAM / ANDREA GRAHAM"),
     [unit(1725, ADDR_X, "GRAHAM LLC", "GRAHAM LLC", "ANDREA GRAHAM")], "31", EUEF, 1725, False),
    ("UA_005_rule31_comma_separated_contacts",
     incoming(ADDR_X, "GRAHAM LLC", "BRANDON GRAHAM, ANDREA GRAHAM"),
     [unit(1725, ADDR_X, "GRAHAM LLC", "GRAHAM LLC", "ANDREA GRAHAM")], "31", EUEF, 1725, False),
    ("UA_006_rule41_new_contact_person",
     incoming(ADDR_X, "ABC INC", "DEAN FALK"),
     [unit(45645, ADDR_X, "ABC INC", "ABC INC", "PHIL GIBBIN")], "41", EUEF, 45645, False),
    ("UA_007_rule41_blank_db_company_goes_to_34",
     incoming(ADDR_X, "ABC INC", "DEAN FALK"),
     [unit(456, ADDR_X, "", "ABC INC", "PHIL GIBBIN")], "34", EUEF, 456, False),
    ("UA_008_rule7_keep_db_contact",
     incoming(ADDR_X, "XYZ INC", ""),
     [unit(12568, ADDR_X, "XYZ INC", "XYZ INC", "ANDREW SMITH")], "7", EUEF, 12568, False),
    ("UA_010_rule2_both_contacts_blank",
     incoming(ADDR_X, "XYZ INC", ""),
     [unit(12568, ADDR_X, "XYZ INC", "XYZ INC", "")], "2", EUEF, 12568, False),
    ("UA_011_rule6_franchisee_differs_db_contact",
     incoming(ADDR_X, "ABC INC", ""),
     [unit(14562, ADDR_X, "ABC INC", "XYZ HOLDINGS", "ANDREW SMITH")], "6", EUEF, 14562, False),
    ("UA_012_rule6_explicit_franchisee_goes_to_7",
     incoming(ADDR_X, "ABC INC", "", FranchiseeCompany="XYZ HOLDINGS"),
     [unit(14562, ADDR_X, "ABC INC", "XYZ HOLDINGS", "ANDREW SMITH")], "7", EUEF, 14562, False),
    ("UA_013_rule1_franchisee_differs_contact_blank",
     incoming(ADDR_X, "ABC INC", ""),
     [unit(14562, ADDR_X, "ABC INC", "XYZ HOLDINGS", "")], "1", EUEF, 14562, False),
    ("UA_015_rule32_addr_co_contact_match",
     incoming(ADDR_X, "1601 M LLC", "SHITAL CHEEMA"),
     [unit(45645, ADDR_X, "1601 M LLC", "AKAL HOLDINGS", "SHITAL CHEEMA")], "32", EUEF, 45645, False),
    ("UA_016_rule33_unreachable_32_wins",
     incoming(ADDR_X, "AKALDD LLC", "HARDIP DOSANJH"),
     [unit(4564, ADDR_X, "AKALDD LLC", "AKAL LLC", "HARDIP DOSANJH")], "32", EUEF, 4564, False),
    ("UA_017_rule34_blank_db_co_new_contact",
     incoming(ADDR_X, "FRANDATA", "JOHN MILLER"),
     [unit(456, ADDR_X, "", "FRANDATA", "DEBRA FALK")], "34", EUEF, 456, False),
    ("UA_018_rule34_no_incoming_company_explicit_franchisee",
     incoming(ADDR_X, "", "JOHN MILLER", FranchiseeCompany="FRANDATA"),
     [unit(456, ADDR_X, "", "FRANDATA", "DEBRA FALK")], "34", EUEF, 456, False),
    ("UA_019_rule40_explicit_franchisee_new_contact",
     incoming(ADDR_X, "BETTER PLACE LLC", "DEAN FALK", FranchiseeCompany="BCG GROUP"),
     [unit(45645, ADDR_X, "SHANE LLC", "BCG GROUP", "PHIL GIBBIN")], "40", EUEF, 45645, False),
    ("UA_020_rule40_contact_to_franchisee_promotion",
     incoming(ADDR_X, "NEWCO LLC", "PHIL GIBBIN"),
     [unit(45645, ADDR_X, "SHANE LLC", "PHIL GIBBIN", "MARY JONES")], "40", EUEF, 45645, False),
    ("UA_021_rule8_blank_db_co_db_contact",
     incoming(ADDR_X, "FRANDATA", ""),
     [unit(26593, ADDR_X, "", "FRANDATA", "ANDREW SMITH")], "8", EUEF, 26593, False),
    ("UA_022_rule3_blvd_vs_boulevard",
     incoming(addr("4300 Wilson Blvd", "ARLINGTON", "VA", "22203"), "FRANdata", ""),
     [unit(26593, addr("4300 WILSON BOULEVARD", "ARLINGTON", "VA", "22203"), "", "FRANDATA", "")], "3", EUEF, 26593, False),
    ("UA_023_rule36_duplicate_addr_two_franchisees",
     incoming(ADDR_X, "", "ZED ZULU"),
     [unit(456, ADDR_X, "ALPHA LLC", "ALPHA LLC", "ANN LEE"), unit(895, ADDR_X, "BETA LLC", "BETA LLC", "BOB RAY")],
     "36", EUNF, "__any__", True),
    ("UA_024_rule36_duplicate_addr_same_franchisee",
     incoming(ADDR_X, "", "ZED ZULU"),
     [unit(456, ADDR_X, "ALPHA LLC", "ALPHA LLC", "ANN LEE"), unit(456, ADDR_X, "ALPHA LLC", "ALPHA LLC", "BOB RAY")],
     "36", EUEF, 456, False),
    ("UA_025_rule36_keeps_franchisee_matched_unit",
     incoming(ADDR_X, "", "ZED ZULU", FranchiseeCompany="BETA LLC"),
     [unit(456, ADDR_X, "ALPHA LLC", "ALPHA LLC", "ANN LEE"), unit(895, ADDR_X, "BETA LLC", "BETA LLC", "BOB RAY")],
     "36", EUEF, 895, False),
    ("UA_027_rule19_contact_equals_franchisee_name",
     incoming(NATIONAL, "", "PHIL GIBBIN / GIL GIBBIN"),
     [unit(565, NATIONAL, "", "PHIL GIBBIN", "PHIL GIBBIN")], "19", EUEF, 565, False),
    ("UA_028_rule23_contact_match_db_co_populated",
     incoming(CORN, "", "SCOTT RITTER"),
     [unit(345, CORN, "ARD INC", "ARD INC", "SCOTT RITTER")], "23", EUEF, 345, False),
    ("UA_029_rule23_person_franchisee_goes_to_19",
     incoming(THUNDER, "", "LIZ AMIEL / VAL AMIEL"),
     [unit(56765, THUNDER, "LV PETROLEUM", "VAL AMIEL", "VAL AMIEL")], "19", EUEF, 56765, False),
    ("UA_030_rule24_contact_match_db_co_blank",
     incoming(CORN, "", "SCOTT RITTER"),
     [unit(345, CORN, "", "ARD INC", "SCOTT RITTER")], "24", EUEF, 345, False),
    ("UA_031_rule26_unreachable_24_wins",
     incoming(CORN, "", "SCOTT RITTER"),
     [unit(345, CORN, "", "ARD INC", "SCOTT RITTER")], "24", EUEF, 345, False),
    ("UA_032_rule29_company_differs",
     incoming(CORN, "BETTER PLACE LLC", "SCOTT RITTER"),
     [unit(567567, CORN, "ARD INC", "ARD INC", "SCOTT RITTER")], "29", EUEF, 567567, False),
    ("UA_033_rule29_no_incoming_company_goes_to_23",
     incoming(CORN, "", "SCOTT RITTER"),
     [unit(567567, CORN, "ARD INC", "ARD INC", "SCOTT RITTER")], "23", EUEF, 567567, False),

    # ── Tier 2: existing unit, transfer / new franchisee ────────────────────
    ("UA_034_rule4_transfer_to_company_franchisee",
     incoming(TOMS_IN, "BETTER PLACE LLC", ""),
     [unit(96562, TOMS_DB, "SHANE LLC", "SHANE LLC", ""), unit(356, ADDR_Y, "BETTER PLACE LLC", "BETTER PLACE LLC", "")],
     "4", EUNF, 356, False),
    ("UA_035_rule4_two_target_franchisees_review",
     incoming(ADDR_X, "BETTER PLACE LLC", ""),
     [unit(96562, ADDR_X, "SHANE LLC", "SHANE LLC", ""),
      unit(356, ADDR_Y, "BETTER PLACE LLC", "BETTER PLACE LLC", ""),
      unit(357, ADDR_Z, "BETTER PLACE LLC", "BETTER PLACE LLC", "")],
     "4", EUNF, "__any__", True),
    ("UA_036_rule4_same_franchisee_falls_to_50_euef",
     incoming(ADDR_X, "BETTER PLACE LLC", ""),
     [unit(96562, ADDR_X, "SHANE LLC", "SHANE LLC", ""), unit(96562, ADDR_Y, "BETTER PLACE LLC", "BETTER PLACE LLC", "")],
     "50", EUEF, 96562, False),
    ("UA_037_rule10_orphan_unit_blank_company",
     incoming(ADDR_X, "FRANDATA", ""),
     [unit(None, ADDR_X, "", "", ""), unit(5665, ADDR_Y, "FRANDATA", "FRANDATA", "")], "10", EUNF, 5665, False),
    ("UA_038_rule10_matrix_input_goes_to_4",
     incoming(ADDR_X, "FRANDATA", ""),
     [unit(26593, ADDR_X, "", "", "ANDREW SMITH"), unit(5665, ADDR_Y, "FRANDATA", "FRANDATA", "")], "4", EUNF, 5665, False),
    ("UA_039_rule9_orphan_unit_populated_company",
     incoming(ADDR_X, "FRANDATA", ""),
     [unit(None, ADDR_X, "1234 LLC", "1234 LLC", ""), unit(5665, ADDR_Y, "FRANDATA", "FRANDATA", "")], "9", EUNF, 5665, False),
    ("UA_040_rule9_matrix_input_goes_to_4",
     incoming(ADDR_X, "FRANDATA", ""),
     [unit(26593, ADDR_X, "", "1234 LLC", "ANDREW SMITH"), unit(5665, ADDR_Y, "FRANDATA", "FRANDATA", "")], "4", EUNF, 5665, False),
    ("UA_041_rule13_contact_matches_other_franchisee",
     incoming(ADDR_X, "FRANDATA", "ANDREW SMITH"),
     [unit(26593, ADDR_X, "", "ABC", ""), unit(4563, ADDR_Y, "", "ANDREW SMITH", "ANDREW SMITH")], "13", EUNF, 4563, False),
    ("UA_042_rule13_two_contact_franchisees_review",
     incoming(ADDR_X, "FRANDATA", "ANDREW SMITH"),
     [unit(26593, ADDR_X, "", "ABC", ""), unit(4563, ADDR_Y, "", "X CO", "ANDREW SMITH"),
      unit(4600, ADDR_Z, "", "Y CO", "ANDREW SMITH")], "13", EUNF, "__any__", True),
    ("UA_043_rule13_contact_on_address_unit_goes_to_50",
     incoming(ADDR_X, "FRANDATA", "ANDREW SMITH"),
     [unit(26593, ADDR_X, "", "ABC", "ANDREW SMITH"), unit(4563, ADDR_Y, "", "X CO", "ANDREW SMITH")],
     "50", EUEF, "__any__", False),
    ("UA_044_rule20_orphan_unit_contact_match",
     incoming(ADDR_X, "", "PHIL GIBBIN"),
     [unit(None, ADDR_X, "", "", ""), unit(655, ADDR_Y, "", "X CO", "PHIL GIBBIN")], "20", EUNF, 655, False),
    ("UA_045_rule20_matrix_input_goes_to_19",
     incoming(NATIONAL, "", "PHIL GIBBIN / GIL GIBBIN"),
     [unit(565, NATIONAL, "", "PHIL GIBBIN", "PHIL GIBBIN"), unit(655, ADDR_Y, "", "Q CO", "PHIL GIBBIN")],
     "19", EUEF, 565, False),
    ("UA_046_rule5_all_miss_new_franchisee",
     incoming(CULEBRA_IN, "CULEBRA LLC", ""),
     [unit(565, CULEBRA_DB, "", "ZAB INC", "")], "5", EUNF, None, False),
    ("UA_047_rule39_unreachable_5_wins",
     incoming(THUNDER, "1600 LLC", ""),
     [unit(456, THUNDER, "", "AKAL LLC", "")], "5", EUNF, None, False),
    ("UA_048_rule11_populated_db_co_db_contact",
     incoming(TOMS_IN, "BETTER PLACE LLC", ""),
     [unit(96562, TOMS_DB, "SHANE LLC", "SHANE LLC", "ANDREW SMITH")], "11", EUNF, None, False),
    ("UA_049_rule12_blank_db_co_db_contact",
     incoming(CULEBRA_IN, "CULEBRA LLC", ""),
     [unit(565, CULEBRA_DB, "", "ZAB INC", "ANDREW SMITH")], "12", EUNF, None, False),
    ("UA_050_rule37_contacts_both_sides",
     incoming(ADDR_X, "1600 LLC", "DEAN FALK"),
     [unit(456, ADDR_X, "", "FRANDATA", "MARY JONES")], "37", EUNF, None, False),
    ("UA_051_rule38_blank_db_co_and_contact",
     incoming(THUNDER, "1600 LLC", "DEAN FALK"),
     [unit(456, THUNDER, "", "AKAL LLC", "")], "38", EUNF, None, False),
    pytest.param(
        incoming(ADDR_X, "1600 LLC", "DEAN FALK"),
        [unit(456, ADDR_X, "SHANE LLC", "AKAL LLC", "")], "50", EUNF, None, False,
        id="UA_052_rule38_gap_populated_db_co_goes_to_50",
        marks=pytest.mark.xfail(strict=True, reason="DEFECT: Rule 50 'address only' sets MatchedFranchiseeId to the "
                                                    "OLD franchisee (456), so apply treats a new franchisee as a transfer "
                                                    "back to the same owner and the AI gate is skipped")),
    ("UA_053_rule22_no_franchisee_signal",
     incoming(ADDR_X, "", "LIZ BROWN"),
     [unit(26593, ADDR_X, "LV PETROLEUM", "VAL AMIEL", "VAL AMIEL")], "22", EUNF, None, False),
    ("UA_056_rule25_blank_db_co_no_signal",
     incoming(addr("6250 JOHNSON DR", "MISSION", "KS", "66202"), "", "DEAN FALK"),
     [unit(54, addr("6250 JOHNSON DR", "MISSION", "KS", "66202"), "", "HARMANDIP GILL", "HARMANDIP GILL")],
     "25", EUNF, None, False),
    ("UA_058_rule21_unreachable_25_wins",
     incoming(ADDR_X, "", "LIZ BROWN"),
     [unit(26593, ADDR_X, "", "VAL AMIEL", "VAL AMIEL")], "25", EUNF, None, False),

    # ── Tier 3: new unit, existing franchisee ───────────────────────────────
    ("UA_059_rule35_company_match_single",
     incoming(ADDR_Y, "ABC INC", ""),
     [unit(14562, ADDR_Z, "ABC INC", "ABC INC", "")], "35", NUEF, 14562, False),
    ("UA_060_rule35_company_match_two_franchisees_review",
     incoming(ADDR_Y, "FRANDATA", "SHITAL CHEEMA"),
     [unit(456, ADDR_Z, "FRANDATA", "FRANDATA", ""), unit(895, ADDR_W, "FRANDATA", "FRANDATA", "")],
     "35", NUEF, "__any__", True),
    ("UA_061_rule35_matrix16_contact_franchisee_ignored",
     incoming(ADDR_Y, "ABC INC", "ANDREW SMITH"),
     [unit(5513, ADDR_Z, "ABC INC", "ABC INC", ""), unit(7888, ADDR_W, "", "Q CO", "ANDREW SMITH")],
     "35", NUEF, 5513, False),
    ("UA_062_rule16_unreachable_35_wins",
     incoming(ADDR_Y, "ABC INC", "ANDREW SMITH"),
     [unit(5513, ADDR_Z, "ABC INC", "ABC INC", "PHIL GIBBIN"), unit(7888, ADDR_W, "", "Q CO", "ANDREW SMITH")],
     "35", NUEF, 5513, False),
    ("UA_063_rule44_unreachable_35_wins",
     incoming(ADDR_Y, "ABC INC", "DEAN FALK / DEBBIE FALK"),
     [unit(123, ADDR_Z, "ABC INC", "BCG GROUP", "DEBBIE FALK")], "35", NUEF, 123, False),
    ("UA_064_rule42_unreachable_35_wins",
     incoming(ADDR_Y, "ABC INC", "DEAN FALK"),
     [unit(123, ADDR_Z, "ABC INC", "BCG GROUP", "PHIL GIBBIN")], "35", NUEF, 123, False),
    ("UA_065_rule43_unreachable_35_wins",
     incoming(ADDR_Y, "ABC INC", "DEAN FALK"),
     [unit(123, ADDR_Z, "ABC INC", "BCG GROUP", "")], "35", NUEF, 123, False),
    ("UA_066_rule15_unreachable_35_wins",
     incoming(ADDR_Y, "ABC INC", ""),
     [unit(6566, ADDR_Z, "ABC INC", "XYZ INC", "")], "35", NUEF, 6566, False),
    ("UA_067_rule14_unreachable_35_wins",
     incoming(ADDR_Y, "ABC INC", ""),
     [unit(14562, ADDR_Z, "ABC INC", "ABC INC", "")], "35", NUEF, 14562, False),
    ("UA_068_rule18_explicit_franchisee_no_company",
     incoming(ADDR_Y, "", "", FranchiseeCompany="FRANDATA"),
     [unit(26593, ADDR_Z, "", "FRANDATA", "")], "18", NUEF, 26593, False),
    ("UA_069_rule18_hq_phone_signal",
     incoming(ADDR_Y, "", "", HQPhone1="(703) 555-0100", _hq_signal=True),
     [unit(26593, ADDR_Z, "", "FRANDATA", "", HQPhone1="703-555-0100")], "18", NUEF, 26593, False),
    ("UA_070_rule18_hq_phone_toggle_off",
     incoming(ADDR_Y, "", "", HQPhone1="(703) 555-0100"),
     [unit(26593, ADDR_Z, "", "FRANDATA", "", HQPhone1="703-555-0100")], "50", NUNF, None, False),
    ("UA_071_rule27_contact_match_no_company",
     incoming(addr("4333 S 70 ST", "LINCOLN", "NE", "68506"), "", "ERIC LESSARD"),
     [unit(5665, ADDR_Z, "", "", "ERIC LESSARD")], "27", NUEF, 5665, False),
    ("UA_072_rule27_contact_matches_franchisee_name",
     incoming(addr("4333 S 70 ST", "LINCOLN", "NE", "68506"), "", "ERIC LESSARD"),
     [unit(5665, ADDR_Z, "", "ERIC LESSARD", "")], "27", NUEF, 5665, False),

    # ── Tier 4: Rule 50 fallback ────────────────────────────────────────────
    ("UA_073_rule50_contact_match_company_unmatched",
     incoming(ADDR_Y, "NEWCO LLC", "ERIC LESSARD"),
     [unit(5665, ADDR_Z, "X CO", "X CO", "ERIC LESSARD")], "50", NUEF, 5665, False),
    ("UA_074_rule50_nothing_matches_with_company",
     incoming(TOMS_IN, "BETTER PLACE LLC", ""),
     [unit(999, ADDR_Z, "OTHER LLC", "OTHER LLC", "SOMEONE ELSE")], "50", NUNF, None, False),
    ("UA_076_rule50_nothing_matches_no_company",
     incoming(addr("4333 S 70 ST", "LINCOLN", "NE", "68506"), "", "ERIC LESSARD"),
     [unit(999, ADDR_Z, "OTHER LLC", "OTHER LLC", "SOMEONE ELSE")], "50", NUNF, None, False),
    ("UA_078_rule50_empty_candidate_pool",
     incoming(ADDR_X, "ABC INC", "JOHN SMITH"), [], "50", NUNF, None, False),
]


def _case_params():
    for c in CASES:
        yield c if hasattr(c, "marks") else pytest.param(*c[1:], id=c[0])


@pytest.mark.parametrize("inc,db,rule,outcome,fid,review", list(_case_params()))
def test_unit_address_rule(run, inc, db, rule, outcome, fid, review):
    result, _ = run(inc, db)
    expect(result, rule, outcome, fid, review)


# ── Assertions beyond rule/outcome ──────────────────────────────────────────

def test_UA_001_rule30_actions_and_match_pass(run):
    result, _ = run(incoming(ADDR_X, "GRAHAM LLC", "BRANDON GRAHAM"),
                    [unit(8525, ADDR_X, "GRAHAM LLC", "GRAHAM LLC", "BRANDON GRAHAM")])
    assert result.actions == [A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.OVERWRITE_CONTACT,
                              A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED]
    assert result.match_pass.value == "raw_exact"


def test_UA_004_rule31_adds_extra_contacts(run):
    result, _ = run(incoming(ADDR_X, "GRAHAM LLC", "BRANDON GRAHAM / ANDREA GRAHAM"),
                    [unit(1725, ADDR_X, "GRAHAM LLC", "GRAHAM LLC", "ANDREA GRAHAM")])
    assert "add extra contacts if incoming has multiple" in result.actions


def test_UA_008_rule7_does_not_overwrite_contact(run):
    result, _ = run(incoming(ADDR_X, "XYZ INC", ""),
                    [unit(12568, ADDR_X, "XYZ INC", "XYZ INC", "ANDREW SMITH")])
    assert A.OVERWRITE_CONTACT not in result.actions


def test_UA_022_rule3_address_pass_is_norm_exact(run):
    _, ctx = run(incoming(addr("4300 Wilson Blvd", "ARLINGTON", "VA", "22203"), "FRANdata", ""),
                 [unit(26593, addr("4300 WILSON BOULEVARD", "ARLINGTON", "VA", "22203"), "", "FRANDATA", "")])
    assert ctx.addr_match_pass.value == "norm_exact"


def test_UA_032_rule29_keeps_db_company(run):
    result, _ = run(incoming(CORN, "BETTER PLACE LLC", "SCOTT RITTER"),
                    [unit(567567, CORN, "ARD INC", "ARD INC", "SCOTT RITTER")])
    assert A.OVERWRITE_COMPANY not in result.actions
    assert A.OVERWRITE_CONTACT in result.actions


def test_UA_034_rule4_transfer_actions_and_matched_unit(run):
    u_addr = unit(96562, TOMS_DB, "SHANE LLC", "SHANE LLC", "", uid=1001)
    result, _ = run(incoming(TOMS_IN, "BETTER PLACE LLC", ""),
                    [u_addr, unit(356, ADDR_Y, "BETTER PLACE LLC", "BETTER PLACE LLC", "")])
    assert result.actions[0] == A.TRANSFER_UNIT
    assert result.matched_unit.unit_id == 1001
    assert result.MatchedFranchiseeId == 356


def test_UA_046_rule5_new_franchisee_has_no_fid_even_though_unit_has_one(run):
    result, _ = run(incoming(CULEBRA_IN, "CULEBRA LLC", ""), [unit(565, CULEBRA_DB, "", "ZAB INC", "")])
    assert result.matched_unit.franchisee_id == 565
    assert result.MatchedFranchiseeId is None
    assert A.TRANSFER_UNIT in result.actions


def test_UA_050_rule37_adds_incoming_contact(run):
    result, _ = run(incoming(ADDR_X, "1600 LLC", "DEAN FALK"), [unit(456, ADDR_X, "", "FRANDATA", "MARY JONES")])
    assert A.ADD_INCOMING_CONTACT in result.actions


def test_UA_059_rule35_has_no_matched_unit(run):
    result, _ = run(incoming(ADDR_Y, "ABC INC", ""), [unit(14562, ADDR_Z, "ABC INC", "ABC INC", "")])
    assert result.matched_unit is None


def test_UA_078_rule50_empty_pool_has_no_candidates(run):
    result, _ = run(incoming(ADDR_X, "ABC INC", "JOHN SMITH"), [])
    assert result.candidate_units == []
    assert result.scores == {}


@pytest.mark.xfail(strict=True, reason="DEFECT: '100 MAPLE ST' matches '100 MAIN ST' at 93 (>= 92) because the "
                                       "shared house number/city/state/zip dominate the fuzzy score")
def test_UA_090_different_street_same_number_is_not_an_address_match(run):
    _, ctx = run(incoming(ADDR_X, "NEWCO", ""), [unit(1, addr("100 MAPLE ST"), "OTHER", "OTHER", "")])
    assert ctx.addr_matches == []
