"""
Replays every row of "final Decision Matrix (1).xlsx" through the engine and checks the
outcome the MATRIX expects. Rows where the code currently disagrees with the matrix are
strict xfails, so they turn red as soon as either side changes ("Matrix Replay" sheet).
"""
from __future__ import annotations

import pytest

from app.enums import Outcome

from tests.matching.builders import addr, incoming, unit

EUEF = Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE
EUNF = Outcome.EXISTING_UNIT_NEW_FRANCHISEE
NUEF = Outcome.NEW_UNIT_EXISTING_FRANCHISEE
NUNF = Outcome.NEW_UNIT_NEW_FRANCHISEE
REVIEW = "review"   # matrix says "pending review": needs_human_review must be True


def a(line):
    return addr(line, "ANYTOWN", "VA", "22203")


NO_ADDR = {"Address1": "", "City": "", "State": "", "Zip": ""}
OTHER = a("1 UNRELATED PLAZA")

# (matrix_row, incoming, db, matrix_outcome, matrix_fid_or_None/"any", divergence_reason_or_None)
ROWS = [
    (1, incoming(a("123 Main St"), "ABC Inc."), [unit(14562, a("123 Main St"), "ABC Inc.", "XYZ inc.")], EUEF, 14562, None),
    (2, incoming(a("1000 Fern St"), "XYZ Inc."), [unit(12568, a("1000 Fern St"), "XYZ Inc.", "XYZ Inc.")], EUEF, 12568, None),
    (3, incoming(a("4300 Wilson Blvd"), "FRANdata"), [unit(26593, a("4300 Wilson Boulevard"), "", "FRANdata")], EUEF, 26593, None),
    (4, incoming(a("124  Toms Ave"), "Better Place LLC"),
     [unit(96562, a("124 Toms Avenue #212"), "Shane LLC", "Shane LLC"), unit(356, OTHER, "Better Place LLC", "Better Place LLC")],
     EUNF, 356, None),
    (5, incoming(a("13216 W 62 TERRACE"), "CULEBRA LLC"), [unit(565, a("13216 W 62 TER"), "", "ZAB INC")], EUNF, None, None),
    (6, incoming(a("123 Main St"), "ABC Inc."), [unit(14562, a("123 Main St"), "ABC Inc.", "XYZ inc.", "Andrew Smith")], EUEF, 14562, None),
    (7, incoming(a("1000 Fern St"), "XYZ Inc."), [unit(12568, a("1000 Fern St"), "XYZ Inc.", "XYZ Inc.", "Andrew Smith")], EUEF, 12568, None),
    (8, incoming(a("4300 Wilson Blvd"), "FRANdata"), [unit(26593, a("4300 Wilson Boulevard"), "", "FRANdata", "Andrew Smith")], EUEF, 26593, None),
    (9, incoming(a("4300 Wilson Blvd"), "FRANdata"),
     [unit(26593, a("4300 Wilson Boulevard"), "", "1234 LLC", "Andrew Smith"), unit(5665, OTHER, "FRANdata", "FRANdata")], EUNF, 5665, None),
    (10, incoming(a("4300 Wilson Blvd"), "FRANdata"),
     [unit(26593, a("4300 Wilson Boulevard"), "", "", "Andrew Smith"), unit(5665, OTHER, "FRANdata", "FRANdata")], EUNF, 5665, None),
    (11, incoming(a("124  Toms Ave"), "Better Place LLC"), [unit(96562, a("124 Toms Avenue #212"), "Shane LLC", "Shane LLC", "Andrew Smith")], EUNF, None, None),
    (12, incoming(a("13216 W 62 TERRACE"), "CULEBRA LLC"), [unit(565, a("13216 W 62 TER"), "", "ZAB INC", "Andrew Smith")], EUNF, None, None),
    (13, incoming(a("4300 Wilson Blvd"), "FRANdata", "Andrew Smith"),
     [unit(26593, a("4300 Wilson Boulevard"), "", "ABC"), unit(4563, OTHER, "", "Andrew Smith", "Andrew Smith")], EUNF, 4563, None),
    (14, incoming(a("123 Main St"), "ABC Inc."), [unit(14562, NO_ADDR, "ABC Inc.", "ABC Inc.")], NUEF, 14562, None),
    (15, incoming(a("123 Main St"), "ABC Inc."), [unit(6566, NO_ADDR, "ABC Inc.", "XYZ inc.")], NUEF, 6566, None),
    (16, incoming(a("123 Main St"), "ABC Inc.", "Andrew"),
     [unit(5513, NO_ADDR, "ABC Inc.", "ABC Inc."), unit(7888, NO_ADDR, "", "Q CO", "Andrew")], REVIEW, "any",
     "code approves under the company franchisee (Rule 35); contact-matched franchisee is ignored"),
    (17, incoming(a("124  Toms Ave"), "Better Place LLC"), [unit(1, OTHER, "Other Co", "Other Co", "Someone Else")], NUNF, None, None),
    (18, incoming(a("4300 Wilson Blvd"), "", FranchiseeCompany="FRANdata"), [unit(26593, NO_ADDR, "", "FRANdata")], NUEF, 26593, None),
    (19, incoming(a("3342 NATIONAL AVE"), "", "Phil Gibbin/ Gil Gibbin"),
     [unit(565, a("3342 NATIONAL AVE"), "", "Phil Gibbin", "Phil Gibbin")], EUEF, 565, None),
    (20, incoming(a("3342 NATIONAL AVE"), "", "Phil Gibbin/ Gil Gibbin"),
     [unit(565, a("3342 NATIONAL AVE"), "", "Phil Gibbin", "Phil Gibbin"), unit(655, OTHER, "", "Gil Gibbin", "Gil Gibbin")],
     REVIEW, "any", "contact also matches the address unit, so Rule 19 approves EUEF instead of a reviewed transfer"),
    (21, incoming(a("4920 W THUNDERBIRD RD STE 101"), "", "LIZ AMIEL"),
     [unit(26593, a("4920 W THUNDERBIRD RD STE 101"), "", "VAL AMIEL", "VAL AMIEL")], EUNF, None, None),
    (22, incoming(a("4920 W THUNDERBIRD RD STE 101"), "", "LIZ AMIEL"),
     [unit(26593, a("4920 W THUNDERBIRD RD STE 101"), "LV PETROLEUM", "VAL AMIEL", "VAL AMIEL")], EUNF, None, None),
    (23, incoming(a("4920 W THUNDERBIRD RD STE 101"), "", "LIZ AMIEL/VAL AMIEL"),
     [unit(56765, a("4920 W THUNDERBIRD RD STE 101"), "LV PETROLEUM", "VAL AMIEL", "VAL AMIEL")], EUEF, 56765, None),
    (24, incoming(a("4920 W THUNDERBIRD RD STE 101"), "", "DEAN FALK"),
     [unit(456, a("4920 W THUNDERBIRD RD STE 101"), "", "DEAN FALK", "DEAN FALK")], EUEF, 456, None),
    (25, incoming(a("6250 JOHNSON DR"), "", "DEAN FALK"),
     [unit(54, a("6250 JOHNSON DR"), "", "HARMANDIP GILL", "HARMANDIP GILL")], EUNF, None, None),
    (26, incoming(a("2712 CORNHUSKER HWY"), "", "SCOTT RITTER"),
     [unit(345, a("2712 CORNHUSKER HWY"), "", "ARD INC", "SCOTT RITTER")], EUEF, 345, None),
    (27, incoming(a("4333 S 70 ST"), "", "ERIC LESSARD"), [unit(5665, NO_ADDR, "", "", "ERIC LESSARD")], NUEF, 5665, None),
    (28, incoming(a("4333 S 70 ST"), "", "ERIC LESSARD"), [unit(1, OTHER, "Other Co", "Other Co", "Someone Else")], NUNF, None, None),
    (29, incoming(a("2712 CORNHUSKER HWY"), "", "SCOTT RITTER"),
     [unit(567567, a("2712 CORNHUSKER HWY"), "ARD INC", "ARD INC", "SCOTT RITTER")], EUEF, 567567, None),
    (30, incoming(a("2060 N TOPEKA BLVD"), "GRAHAM RESTAURANT GROUP LLC", "BRANDON GRAHAM"),
     [unit(8525, a("2060 NW TOPEKA BLVD"), "GRAHAM RESTAURANT GROUP LLC", "GRAHAM RESTAURANT GROUP LLC", "BRANDON GRAHAM")], EUEF, 8525, None),
    (31, incoming(a("2060 N TOPEKA BLVD"), "GRAHAM RESTAURANT GROUP LLC", "BRANDON GRAHAM/ANDREA GRAHAM"),
     [unit(1725, a("2060 NW TOPEKA BLVD"), "GRAHAM RESTAANT GROUP LLC", "GRAHAM RESTAURANT GROUP LLC", "ANDREA GRAHAM")], EUEF, 1725, None),
    (32, incoming(a("3870 VOGEL RD"), "1601 M LLC", 'SHITAL "RON" CHEEMA'),
     [unit(45645, a("3870 VOGEL RD"), "1601 M LLC", "1600 LLC", "SHITAL CHEEMA")], EUEF, 45645, None),
    (33, incoming(a("4315 COMMONWEALTH CT"), "AKALDD LLC", "HARDIP DOSANJH"),
     [unit(4564, a("4315 COMMONWEALTH CT"), "AKALDD LLC", "AKAL LLC", "HARDIP DOSANJH")], EUEF, 4564, None),
    (34, incoming(a("4920 W THUNDERBIRD RD STE 101"), "FRANdata", "DEAN FALK"),
     [unit(456, a("4920 W THUNDERBIRD RD STE 101"), "", "FRANdata", "DEBRA FALK")], EUEF, 456, None),
    (36, incoming(a("4333 S 70 ST"), "FRANdata", "SHITAL CHEEMA"),
     [unit(456, a("4333 S 70 ST"), "FRANdata", "FRANdata"), unit(895, a("4333 S 70 ST"), "Other LLC", "Other LLC")],
     REVIEW, "any", "Rule 41 (all fields match on unit 456, new contact) approves before Rule 36 sees the duplicate address"),
    (37, incoming(a("4920 W THUNDERBIRD RD STE 101"), "1600 LLC", "DEAN FALK"),
     [unit(456, a("4920 W THUNDERBIRD RD STE 101"), "", "FRANdata", "DEBRA FALK")], EUNF, None, None),
    (38, incoming(a("4920 W THUNDERBIRD RD STE 101"), "1600 LLC", "DEAN FALK"),
     [unit(456, a("4920 W THUNDERBIRD RD STE 101"), "", "AKAL LLC", "")], EUNF, None, None),
    (39, incoming(a("4920 W THUNDERBIRD RD STE 101"), "1600 LLC", ""),
     [unit(456, a("4920 W THUNDERBIRD RD STE 101"), "", "AKAL LLC", "")], EUNF, None, None),
    (40, incoming(a("3342 NATIONAL AVE"), "ABC Inc.", "DEAN FALK"),
     [unit(4564, a("3342 NATIONAL AVE"), "ABC Inc.", "ABC Inc.", "Phil Gibbin")], EUEF, 4564, None),
    (41, incoming(a("3342 NATIONAL AVE"), "ABC Inc.", "DEAN FALK", FranchiseeCompany="BCG GROUP"),
     [unit(45645, a("3342 NATIONAL AVE"), "ABC Inc.", "BCG GROUP", "Phil Gibbin")], EUEF, 45645, None),
    (42, incoming(a("4300 Wilson Blvd"), "ABC Inc.", "DEAN FALK"), [unit(123, NO_ADDR, "ABC Inc.", "BCG GROUP", "Phil Gibbin")], NUEF, 123, None),
    (43, incoming(a("4300 Wilson Blvd"), "ABC Inc.", "DEAN FALK"), [unit(123, NO_ADDR, "ABC Inc.", "BCG GROUP", "")], NUEF, 123, None),
    (44, incoming(a("4300 Wilson Blvd"), "ABC Inc.", "DEAN FALK/DEBBIE FALK"),
     [unit(123, NO_ADDR, "ABC Inc.", "BCG GROUP", "DEBBIE FALK")], NUEF, 123, None),
    (45, incoming(a("1234 Vine St"), "ABC Inc.", "Ann Smith/ Ron Smith"),
     [unit(123, a("1234 Vine St"), "ABC Inc.", "BCG GROUP", "Ann Smith"), unit(5555, a("1234 Vine St"), "ABC Inc.", "XYZ LLC", "")],
     REVIEW, "any", "a Tier-1 rule (all fields match on unit 123) approves before the duplicate-address rules run"),
]


def _params():
    for row, inc, db, outcome, fid, why in ROWS:
        marks = [pytest.mark.xfail(strict=True, reason=f"MATRIX DIVERGENCE: {why}")] if why else []
        yield pytest.param(inc, db, outcome, fid, id=f"matrix_row_{row:02d}", marks=marks)


@pytest.mark.parametrize("inc,db,outcome,fid", list(_params()))
def test_decision_matrix_row(run, inc, db, outcome, fid):
    res, _ = run(inc, db)
    if outcome == REVIEW:
        assert res.needs_human_review is True, f"{res.rule_slug} -> {res.outcome.value}, not sent to review"
        return
    assert res.outcome == outcome, f"{res.rule_slug} gave {res.outcome.value}"
    if fid != "any":
        assert res.matched_franchisee_id == fid
    assert res.needs_human_review is False
