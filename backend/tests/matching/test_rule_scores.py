"""
Rule tests at exact scores, using FakeCtx instead of real string matching.

Covers the score-injected rows of the "Unit Address Rules" sheet, the result
builder rows (UA_081-086) and an exhaustive unreachable-rule detector.
"""
from __future__ import annotations

import itertools

import pytest

from app.enums import FileType, Outcome
from app.matching import engine as engine_mod
from app.matching import rules
from app.matching.context import MatchContext

from tests.matching.builders import ADDR_X, ADDR_Y, FakeCtx, incoming, ns_unit, unit

EUEF = Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE
EUNF = Outcome.EXISTING_UNIT_NEW_FRANCHISEE
NUEF = Outcome.NEW_UNIT_EXISTING_FRANCHISEE


def first_rule(ctx):
    """Evaluate the unit_address rule order exactly like the engine does."""
    for slug in engine_mod._UNIT_ADDRESS_RULE_ORDER:
        res = engine_mod._UNIT_RULE_HANDLERS[slug](ctx)
        if res is not None:
            return res
    return None


# ── Rule 22 / 25 franchisee-signal branch (contact 85-89: signal, not a bucket hit) ──

def test_UA_054_rule22_franchisee_signal_other_fid():
    a = ns_unit(1, 26593, uco="LV PETROLEUM", fco="X CO", contact="ANN LEE")
    b = ns_unit(2, 777, uco="Y CO", fco="Y CO", contact="JON DOE")
    ctx = FakeCtx(incoming={"contacts": ["JOHN DOE"]}, units=[a, b], addr=[1],
                  contact_scores={2: 87})
    res = first_rule(ctx)
    assert res.rule_slug.startswith("22_")
    assert res.outcome == EUNF
    assert res.matched_franchisee_id == 777


def test_UA_055_rule22_franchisee_signal_same_fid_is_euef():
    a = ns_unit(1, 26593, uco="LV PETROLEUM", fco="X CO", contact="ANN LEE")
    b = ns_unit(2, 26593, uco="X CO", fco="X CO", contact="JON DOE")
    ctx = FakeCtx(incoming={"contacts": ["JOHN DOE"]}, units=[a, b], addr=[1], contact_scores={2: 87})
    res = first_rule(ctx)
    assert res.rule_slug.startswith("22_")
    assert res.outcome == EUEF


def test_UA_057_two_signal_franchisees_review_best_score_wins():
    """Rule 22's franchisee-signal branch ignores the DB company, so it also wins when the
    DB company is blank: Rule 25's franchisee-signal branch can never fire."""
    a = ns_unit(1, 54, uco="", fco="Q CO", contact="ANN LEE")
    b = ns_unit(2, 700, contact="JON DOE")
    c = ns_unit(3, 701, contact="JOHN DOW")
    ctx = FakeCtx(incoming={"contacts": ["JOHN DOE"]}, units=[a, b, c], addr=[1],
                  contact_scores={2: 87, 3: 86})
    res = first_rule(ctx)
    assert res.rule_slug.startswith("22_")
    assert res.matched_franchisee_id == 700
    assert res.needs_human_review is True


@pytest.mark.parametrize("score,is_signal", [(84, False), (85, True)])
def test_rule22_contact_signal_threshold_boundary(score, is_signal):
    a = ns_unit(1, 26593, uco="LV PETROLEUM", fco="X CO", contact="ANN LEE")
    b = ns_unit(2, 777, contact="JON DOE")
    ctx = FakeCtx(incoming={"contacts": ["JOHN DOE"]}, units=[a, b], addr=[1], contact_scores={2: score})
    res = first_rule(ctx)
    assert res.rule_slug.startswith("22_")
    assert res.matched_franchisee_id == (777 if is_signal else None)


# ── Rule 50 ─────────────────────────────────────────────────────────────────

def test_UA_079_rule50_addr_match_plus_other_fid_signal_is_transfer():
    a = ns_unit(1, 10, uco="A CO", fco="A CO")
    b = ns_unit(2, 20, uco="B CO", fco="B CO", contact="JON DOE")
    ctx = FakeCtx(incoming={"company": "NEW CO", "contacts": ["JOHN DOE"]}, units=[a, b], addr=[1],
                  contact_scores={2: 86})
    res = rules.rule_50_generic_fallback_resolution(ctx)
    assert res.outcome == EUNF
    assert res.matched_franchisee_id == 20
    assert res.matched_unit is a


def test_UA_080_rule50_two_franchisee_signals_needs_review():
    b = ns_unit(2, 20, contact="JON DOE")
    c = ns_unit(3, 30, contact="JOHN DOW")
    ctx = FakeCtx(incoming={"contacts": ["JOHN DOE"]}, units=[b, c], contact_scores={2: 86, 3: 90})
    res = rules.rule_50_generic_fallback_resolution(ctx)
    assert res.outcome == NUEF
    assert res.matched_franchisee_id == 30
    assert res.needs_human_review is True


def test_rule50_hq_phone_counts_as_franchisee_signal():
    b = ns_unit(2, 20)
    ctx = FakeCtx(incoming={}, units=[b], hq_phone=[2])
    res = rules.rule_50_generic_fallback_resolution(ctx)
    assert res.outcome == NUEF
    assert res.matched_franchisee_id == 20


# ── Result builder (_result) ────────────────────────────────────────────────

def _many_units(n, score):
    return [ns_unit(i, 100 + i, uco=f"CO {i}", fco=f"CO {i}") for i in range(1, n + 1)], {i: score for i in range(1, n + 1)}


def test_UA_081_matched_unit_is_candidate_zero():
    units, scores = _many_units(5, 80)
    ctx = FakeCtx(incoming={}, units=units, addr_scores=scores)
    res = rules._result("x", "x", EUEF, ctx, matched_unit=units[3], candidate_units=units)
    assert res.candidate_units[0] is units[3]


def test_UA_082_candidates_capped_at_10():
    units, scores = _many_units(15, 80)
    ctx = FakeCtx(incoming={}, units=units, addr_scores=scores)
    res = rules._result("x", "x", EUEF, ctx, matched_unit=units[0], candidate_units=units)
    assert len(res.candidate_units) == 10
    assert len(res.candidate_scores) == 10


def test_UA_083_candidates_below_75_excluded():
    a = ns_unit(1, 10, uco="A")
    b = ns_unit(2, 20, uco="B")
    ctx = FakeCtx(incoming={}, units=[a, b], addr_scores={1: 100, 2: 74})
    res = rules._result("x", "x", EUEF, ctx, matched_unit=a, candidate_units=[a, b])
    assert b not in res.candidate_units


def test_UA_084_candidates_deduped_by_franchisee_and_company():
    a = ns_unit(1, 10, uco="SAME CO")
    b = ns_unit(2, 10, uco="SAME CO")
    ctx = FakeCtx(incoming={}, units=[a, b], addr_scores={1: 100, 2: 95})
    res = rules._result("x", "x", EUEF, ctx, matched_unit=a, candidate_units=[a, b])
    assert [u.match_key for u in res.candidate_units] == [1]


def test_UA_085_scores_take_best_per_signal_with_source():
    a = ns_unit(1, 10, uco="A")
    b = ns_unit(2, 20, uco="B")
    ctx = FakeCtx(incoming={}, units=[a, b], addr_scores={1: 100, 2: 80}, contact_scores={1: 0, 2: 95})
    res = rules._result("x", "x", EUEF, ctx, matched_unit=a, candidate_units=[a, b])
    assert res.scores["addr"] == 100
    assert res.scores["contact"] == 95
    assert res.score_sources["contact"]["franchisee_id"] == 20


def test_UA_086_new_franchisee_outcome_carries_no_fid():
    a = ns_unit(1, 10, uco="A")
    ctx = FakeCtx(incoming={}, units=[a], addr=[1])
    res = rules._result("x", "x", EUNF, ctx, matched_unit=a)
    assert res.matched_franchisee_id is None
    res2 = rules._result("x", "x", EUEF, ctx, matched_unit=a)
    assert res2.matched_franchisee_id == 10


# ── Context buckets at exact scores (UA_014, signal boundaries) ─────────────

class _Stub:
    """Company matcher stub returning a fixed score for one (incoming, DB value) pair."""

    def __init__(self, threshold, scores):
        self.threshold, self.scores = threshold, scores

    def match(self, inc, db_val, **_):
        s = self.scores.get((inc, db_val), 0) if inc and db_val else 0
        return s >= self.threshold, MatchPassFuzzy, s


from app.enums import MatchPass as _MP  # noqa: E402
MatchPassFuzzy = _MP.FUZZY_NORM


def _ctx_with_company_scores(engine, unit_co_score, fr_co_score, explicit_franchisee=""):
    addr_fm, _, contact_fm = engine._matchers
    company = _Stub(88, {("INCOMING CO", "DB UNIT CO"): unit_co_score, ("INCOMING CO", "DB FR CO"): fr_co_score})
    inc = incoming(ADDR_X, "INCOMING CO", "", FranchiseeCompany=explicit_franchisee)
    return MatchContext(incoming=inc, db=[unit(1, ADDR_Y, "DB UNIT CO", "DB FR CO", "")],
                        thresholds=engine.thresholds, _prebuilt_matchers=(addr_fm, company, contact_fm))


@pytest.mark.parametrize("score,in_bucket", [(89, False), (90, True)])
def test_UA_014_unit_company_needs_confirm_min_90(engine, score, in_bucket):
    ctx = _ctx_with_company_scores(engine, unit_co_score=score, fr_co_score=0)
    assert bool(ctx.company_id_set) is in_bucket


@pytest.mark.parametrize("score,in_bucket", [(87, False), (88, True)])
def test_SN_franchisee_company_threshold_88(engine, score, in_bucket):
    ctx = _ctx_with_company_scores(engine, unit_co_score=0, fr_co_score=score)
    assert bool(ctx.company_id_set) is in_bucket
    assert bool(ctx.franchisee_id_set) is in_bucket  # promoted when FranchiseeCompany blank


def test_SN_explicit_franchisee_disables_promotion(engine):
    ctx = _ctx_with_company_scores(engine, unit_co_score=0, fr_co_score=100, explicit_franchisee="SOMEONE ELSE")
    assert ctx.company_id_set
    assert not ctx.franchisee_id_set


# ── Engine robustness ───────────────────────────────────────────────────────

def test_UA_088_rule_exception_is_logged_and_next_rule_runs(engine, monkeypatch):
    def boom(ctx):
        raise RuntimeError("boom")
    monkeypatch.setitem(engine_mod._UNIT_RULE_HANDLERS, "30_all_fields_match_single_contact", boom)
    res, _ = engine.evaluate(incoming(ADDR_X, "GRAHAM LLC", "BRANDON GRAHAM"),
                             [unit(8525, ADDR_X, "GRAHAM LLC", "GRAHAM LLC", "BRANDON GRAHAM")],
                             FileType.unit_address)
    # 30 raised; no other specific rule covers "all fields match, one contact", so Rule 50 resolves it.
    assert res.rule_slug.startswith("50_")
    assert res.outcome == EUEF


def test_UA_089_pass4_only_reached_when_every_rule_raises(engine, monkeypatch):
    def boom(ctx):
        raise RuntimeError("boom")
    for slug in list(engine_mod._UNIT_RULE_HANDLERS):
        monkeypatch.setitem(engine_mod._UNIT_RULE_HANDLERS, slug, boom)
    res, _ = engine.evaluate(incoming(ADDR_X, "ZZZ", ""), [unit(1, ADDR_Y, "AAA", "AAA", "")], FileType.unit_address)
    assert res.rule_slug == "below_min_threshold_new_unit"


# ── Unreachable-rule detector ───────────────────────────────────────────────
# Rules that can never be the first to fire, whatever the signals.
DEAD_ALWAYS = {"17", "21", "26", "28", "33", "39", "43", "45"}
# Rules that only fire when a DB unit has no FranchiseeId (orphan units).
ORPHAN_ONLY = {"9", "10", "14", "15", "16", "20", "42", "44"}


def _enumerate_contexts(allow_orphans: bool):
    flags = itertools.product(
        [False, True],          # incoming company
        [0, 1, 2],              # incoming contacts
        [False, True],          # explicit incoming franchisee
        [False, True],          # unit A is at the incoming address
        [False, True] if allow_orphans else [False],  # unit A has no FranchiseeId
        [False, True],          # unit A: unit company
        [False, True],          # unit A: franchisee company
        [False, True],          # unit A: contact
        [False, True],          # unit A in company bucket
        [False, True],          # unit A in franchisee bucket
        [False, True],          # unit A in contact bucket
        [False, True],          # unit A contact->franchisee >= 85
        [False, True],          # other franchisee B in company bucket
        [False, True],          # other franchisee B in contact bucket
        [False, True],          # second unit at same address (other FID)
    )
    for (co, nct, fr, has_a, a_nofid, a_uco, a_fco, a_ct, a_co, a_fr, a_ctm, a_cvf, b_co, b_ct, dup) in flags:
        a = ns_unit(1, None if a_nofid else 10, uco="A CO" if a_uco else "", fco="A FR" if a_fco else "",
                    contact="ANN" if a_ct else "")
        b = ns_unit(2, 20, uco="B CO", fco="B FR", contact="BOB")
        d = ns_unit(3, 30, uco="D CO", fco="D FR", contact="DAN")
        addr = ([1] + ([3] if dup else [])) if has_a else []
        yield FakeCtx(
            incoming={"company": "IN CO" if co else "", "franchisee": "IN FR" if fr else "",
                      "contacts": ["X Y", "Z W"][:nct]},
            units=[a, b, d], addr=addr,
            company=[k for k, on in ((1, a_co), (2, b_co)) if on],
            franchisee=[1] if a_fr else [],
            contact=[k for k, on in ((1, a_ctm), (2, b_ct)) if on],
            contact_vs_franchisee_scores={1: 100 if a_cvf else 0},
        )


def _dead_rules(allow_orphans):
    fired = {first_rule(ctx).rule_slug.split("_", 1)[0] for ctx in _enumerate_contexts(allow_orphans)}
    return {s.split("_", 1)[0] for s in engine_mod._UNIT_ADDRESS_RULE_ORDER} - fired


def test_unreachable_rule_detector_all_units_have_franchisee():
    dead = _dead_rules(allow_orphans=False)
    expected = DEAD_ALWAYS | ORPHAN_ONLY
    assert dead == expected, f"newly dead: {sorted(dead - expected)}; now reachable: {sorted(expected - dead)}"


def test_unreachable_rule_detector_with_orphan_units():
    dead = _dead_rules(allow_orphans=True)
    assert dead == DEAD_ALWAYS, f"newly dead: {sorted(dead - DEAD_ALWAYS)}; now reachable: {sorted(DEAD_ALWAYS - dead)}"
