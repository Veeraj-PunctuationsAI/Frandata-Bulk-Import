"""
AI verify gate, AI signal resolution and AI response parsing ("AI Gate & Resolution" sheet).
No real AI calls: the engine gets a fake ai_fn and litellm.completion is patched.
"""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.enums import FileType, MatchPass, Outcome
from app.matching import ai_reviewer
from app.matching.ai_reviewer import AIReviewDecision, AISignalResult
from app.matching.engine import RuleEngine
from app.matching.rules import resolve_ai_signal_decision

from tests.matching.builders import ADDR_X, ADDR_Y, ADDR_Z, FakeCtx, addr, incoming, ns_unit, unit
from tests.matching.conftest import thresholds

EUEF = Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE
EUNF = Outcome.EXISTING_UNIT_NEW_FRANCHISEE
NUEF = Outcome.NEW_UNIT_EXISTING_FRANCHISEE
NUNF = Outcome.NEW_UNIT_NEW_FRANCHISEE


def sig(status="no_match", ids=(), desc=""):
    return AISignalResult(status=status, matched_ids=list(ids), description=desc)


def decision(address=None, unit_co=None, fr_co=None, contact=None, ct_fr=None, confidence="high"):
    return AIReviewDecision(
        address_signal=address or sig(), unit_company_signal=unit_co or sig(),
        franchisee_company_signal=fr_co or sig(), contact_signal=contact or sig(),
        contact_to_franchisee_signal=ct_fr or sig(), confidence=confidence,
        reasoning="r", needs_human_review=False,
    )


class SpyAI:
    def __init__(self, result=None):
        self.calls = 0
        self.result = result or decision()

    def __call__(self, *a, **kw):
        self.calls += 1
        return self.result


def ai_engine(spy):
    return RuleEngine(thresholds=thresholds(), use_ai=True, ai_fn=spy)


# A street address that scores 87 against "100 MAIN ST" (borderline, not a match).
NEAR_X = addr("100 MAIN ST EXTENSION", "SPRINGFIELD", "IL", "62701")


def _addr_score(inc, db):
    from app.matching.matchers import build_matchers
    from app.matching.context import _incoming_ns, candidate_ns
    fm, _, _ = build_matchers(thresholds())
    return fm.match(_incoming_ns(inc).address, candidate_ns(db).full_address)[2]


# ── Gate: when is the AI called? ────────────────────────────────────────────

def test_AI_001_euef_is_never_sent_to_ai():
    spy = SpyAI()
    res, _ = ai_engine(spy).evaluate(incoming(ADDR_X, "XYZ INC", ""),
                                     [unit(1, ADDR_X, "XYZ INC", "XYZ INC", "")], FileType.unit_address)
    assert res.outcome == EUEF and spy.calls == 0


def test_AI_002_transfer_with_matched_franchisee_is_never_sent_to_ai():
    spy = SpyAI()
    res, _ = ai_engine(spy).evaluate(
        incoming(ADDR_X, "BETTER PLACE LLC", ""),
        [unit(96562, ADDR_X, "SHANE LLC", "SHANE LLC", ""), unit(356, ADDR_Y, "BETTER PLACE LLC", "BETTER PLACE LLC", "")],
        FileType.unit_address)
    assert res.rule_slug.startswith("4_") and spy.calls == 0


def test_AI_003_clear_new_record_no_borderline_skips_ai():
    spy = SpyAI()
    res, _ = ai_engine(spy).evaluate(incoming(ADDR_X, "NEWCO", ""),
                                     [unit(1, ADDR_Z, "OTHER LLC", "OTHER LLC", "SOMEONE")], FileType.unit_address)
    assert res.outcome == NUNF and spy.calls == 0


def test_AI_004_borderline_address_new_record_calls_ai():
    score = _addr_score(incoming(ADDR_X), unit(1, NEAR_X))
    assert 75 <= score < 92, f"fixture address must be borderline, got {score}"
    spy = SpyAI(decision(address=sig("match", [77]), unit_co=sig("match", [9])))
    res, _ = ai_engine(spy).evaluate(incoming(ADDR_X, "NEWCO", ""),
                                     [unit(9, NEAR_X, "OTHER LLC", "OTHER LLC", "", uid=77)], FileType.unit_address)
    assert spy.calls == 1
    assert res.rule_slug == "ai_auto_approved"
    assert res.match_pass == MatchPass.AI_MATCH
    assert res.outcome == EUEF


def test_AI_005_borderline_with_ai_off_returns_rule_result_unchanged(engine):
    res, _ = engine.evaluate(incoming(ADDR_X, "NEWCO", ""),
                             [unit(9, NEAR_X, "OTHER LLC", "OTHER LLC", "")], FileType.unit_address)
    assert res.rule_slug.startswith("50_") and res.outcome == NUNF
    assert res.needs_human_review is False


def test_AI_009_new_unit_existing_franchisee_ignores_franchisee_borderline():
    # Rule 35 (company match, no address) + contact 75-84 elsewhere; address far away -> no AI.
    spy = SpyAI()
    res, _ = ai_engine(spy).evaluate(
        incoming(ADDR_Y, "ABC INC", "DEAN FALK"),
        [unit(14562, ADDR_Z, "ABC INC", "ABC INC", "DEBRA FALK")], FileType.unit_address)
    assert res.rule_slug.startswith("35_") and spy.calls == 0


def test_AI_010_new_franchisee_with_franchisee_borderline_calls_ai():
    # Matrix row 21: LIZ AMIEL vs VAL AMIEL (~78) -> Rule 25 EUNF/new, sent to AI.
    thunder = addr("4920 W THUNDERBIRD RD STE 101", "GLENDALE", "AZ", "85306")
    spy = SpyAI(decision(address=sig("match", [55])))
    res, _ = ai_engine(spy).evaluate(incoming(thunder, "", "LIZ AMIEL"),
                                     [unit(26593, thunder, "", "VAL AMIEL", "VAL AMIEL", uid=55)], FileType.unit_address)
    assert spy.calls == 1
    assert res.outcome == EUNF and res.matched_franchisee_id is None


def test_AI_012_xbrand_flag_skips_ai():
    thunder = addr("4920 W THUNDERBIRD RD STE 101", "GLENDALE", "AZ", "85306")
    spy = SpyAI()
    res, _ = ai_engine(spy).evaluate(incoming(thunder, "", "LIZ AMIEL", _xbrand_found=True),
                                     [unit(26593, thunder, "", "VAL AMIEL", "VAL AMIEL")], FileType.unit_address)
    assert spy.calls == 0 and res.rule_slug.startswith("25_")


# ── Resolution: AI signals -> outcome (Rule 50 logic) ───────────────────────

def _res_ctx(orig=None):
    a = ns_unit(1, 10)
    b = ns_unit(2, 20)
    ctx = FakeCtx(incoming={}, units=[a, b])
    ctx.orig_result = orig
    return ctx, [a, b]


@pytest.mark.parametrize("dec,outcome,fid,review", [
    (decision(address=sig("match", [1]), contact=sig("match", [10])), EUEF, 10, False),       # AI-015
    (decision(address=sig("match", [1]), unit_co=sig("match", [20])), EUNF, 20, False),       # AI-016
    (decision(address=sig("match", [1])), EUNF, None, False),                                 # AI-017
    (decision(contact=sig("match", [20])), NUEF, 20, False),                                  # AI-018
    (decision(), NUNF, None, False),                                                          # AI-019
    (decision(unit_co=sig("match", [20]), contact=sig("match", [30])), NUEF, 20, True),       # AI-020 lowest id
    (decision(address=sig("multi_match", [1, 2])), EUNF, None, True),                        # AI-021
    (decision(address=sig("match", [1]), contact=sig("uncertain")), EUNF, None, True),       # AI-022
    (decision(address=sig("match", [1]), contact=sig("match", [10]), confidence="low"), EUEF, 10, False),  # AI-023
], ids=["AI_015", "AI_016", "AI_017", "AI_018", "AI_019", "AI_020", "AI_021", "AI_022", "AI_023"])
def test_AI_resolution(dec, outcome, fid, review):
    ctx, cands = _res_ctx()
    res = resolve_ai_signal_decision(ctx, dec, cands)
    assert (res.outcome, res.matched_franchisee_id, res.needs_human_review) == (outcome, fid, review)


def test_AI_024_original_new_unit_existing_franchisee_fid_is_kept():
    orig = SimpleNamespace(outcome=NUEF, matched_franchisee_id=14562, matched_unit=None)
    ctx, cands = _res_ctx(orig)
    res = resolve_ai_signal_decision(ctx, decision(), cands)
    assert res.outcome == NUEF and res.matched_franchisee_id == 14562


def test_AI_025_original_existing_unit_is_kept_when_ai_misses_address():
    ctx, cands = _res_ctx()
    ctx.orig_result = SimpleNamespace(outcome=EUNF, matched_franchisee_id=None, matched_unit=cands[0])
    res = resolve_ai_signal_decision(ctx, decision(), cands)
    assert res.outcome == EUNF and res.matched_unit is cands[0]


def test_AI_026_ai_notes_have_one_tagged_bullet_per_signal():
    ctx, cands = _res_ctx()
    res = resolve_ai_signal_decision(ctx, decision(address=sig("match", [1], "same street"),
                                                   contact=sig("uncertain", desc="maybe")), cands)
    assert res.ai_notes.startswith("[AI Evaluation]")
    assert "Address [MATCH]: same street" in res.ai_notes
    assert "Contact [UNCERTAIN]: maybe" in res.ai_notes


# ── Parsing the AI response (litellm patched) ───────────────────────────────

@pytest.fixture(autouse=True)
def _reset_circuit():
    ai_reviewer._rate_limit_hits = 0
    ai_reviewer._circuit_open_until = 0.0
    yield
    ai_reviewer._rate_limit_hits = 0
    ai_reviewer._circuit_open_until = 0.0


def _llm_returning(payload, monkeypatch):
    import litellm
    msg = SimpleNamespace(tool_calls=[SimpleNamespace(function=SimpleNamespace(
        arguments=payload if isinstance(payload, str) else json.dumps(payload)))], content=None)
    monkeypatch.setattr(litellm, "completion", MagicMock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=msg)])))


def _cands():
    return [SimpleNamespace(unit_id=101, franchisee_id=10, contact="JOHN SMITH", contacts_list=["JOHN SMITH"],
                            franchisee_company="ACME", full_address="1 A ST", unit_company="ACME"),
            SimpleNamespace(unit_id=202, franchisee_id=20, contact="MARY JONES", contacts_list=["MARY JONES"],
                            franchisee_company="BETA", full_address="2 B ST", unit_company="BETA")]


def _inc(contacts=("ZED ZULU",)):
    return SimpleNamespace(address="1 A ST", company="ACME", franchisee="", contacts=list(contacts),
                           UnitPhone="", UnitEmail="")


def _review(payload, monkeypatch, contacts=("ZED ZULU",)):
    _llm_returning(payload, monkeypatch)
    return ai_reviewer.ai_review(_inc(contacts), _cands())


def test_AI_027_description_saying_cannot_match_forces_no_match(monkeypatch):
    d = _review({"address_signal": {"status": "match", "matched_ids": [101], "description": "this cannot match"}}, monkeypatch)
    assert d.address_signal.status == "no_match" and d.address_signal.matched_ids == []


def test_AI_028_invalid_status_is_no_match(monkeypatch):
    d = _review({"address_signal": {"status": "maybe", "matched_ids": [101]}}, monkeypatch)
    assert d.address_signal.status == "no_match"


def test_AI_029_multi_match_with_one_id_becomes_match(monkeypatch):
    d = _review({"address_signal": {"status": "multi_match", "matched_ids": [101]}}, monkeypatch)
    assert d.address_signal.status == "match" and d.address_signal.matched_ids == [101]


def test_AI_030_multi_match_with_unknown_ids_becomes_no_match(monkeypatch):
    d = _review({"address_signal": {"status": "multi_match", "matched_ids": [999]}}, monkeypatch)
    assert d.address_signal.status == "no_match"


def test_AI_031_uncertain_clears_ids(monkeypatch):
    d = _review({"address_signal": {"status": "uncertain", "matched_ids": [101]}}, monkeypatch)
    assert d.address_signal.status == "uncertain" and d.address_signal.matched_ids == []


def test_AI_032_python_check_upgrades_same_person_contact(monkeypatch):
    d = _review({"contact_signal": {"status": "no_match"}}, monkeypatch, contacts=("JOHN SMITH",))
    assert d.contact_signal.status == "match" and d.contact_signal.matched_ids == [10]


def test_AI_033_python_check_rejects_unverified_ai_contact_match(monkeypatch):
    d = _review({"contact_signal": {"status": "match", "matched_ids": [10]}}, monkeypatch, contacts=("ZED SMITH",))
    assert d.contact_signal.status == "no_match" and d.contact_signal.matched_ids == []


def test_AI_034_defaults_when_keys_missing(monkeypatch):
    d = _review({}, monkeypatch)
    assert d.confidence == "low" and d.needs_human_review is False


@pytest.mark.xfail(strict=True, raises=NameError, reason="DEFECT: _fallback() is not defined in ai_reviewer.py")
def test_AI_038_invalid_json_falls_back_gracefully(monkeypatch):
    d = _review("not json at all", monkeypatch)
    assert d.needs_human_review is True


@pytest.mark.xfail(strict=True, raises=NameError, reason="DEFECT: _fallback() is not defined (rate-limit path)")
def test_AI_039_three_429s_open_circuit_and_fall_back(monkeypatch):
    import litellm
    err = Exception("429 Too Many Requests: rate limit")
    monkeypatch.setattr(litellm, "completion", MagicMock(side_effect=err))
    monkeypatch.setattr(ai_reviewer.time, "sleep", lambda s: None)
    monkeypatch.setattr(ai_reviewer, "_is_rate_limit_error", lambda e: True)
    d = ai_reviewer.ai_review(_inc(), _cands())
    assert d.needs_human_review is True
    assert ai_reviewer._circuit_open_until > 0
