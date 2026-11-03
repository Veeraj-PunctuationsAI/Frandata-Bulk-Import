"""HQ-address import rules (franchisee-centric). See HqMatchContext in context.py."""
from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from app.enums import MatchPass, Outcome
from app.matching.models import RuleResult, canonical_actions

if TYPE_CHECKING:
    from app.matching.context import HqMatchContext


def _cand_snapshot(c) -> dict:
    if hasattr(c, "_raw_dict") and isinstance(c._raw_dict, dict):
        return dict(c._raw_dict)
    if isinstance(c, dict):
        return dict(c)
    return {
        "FranchiseeId":      getattr(c, "franchisee_id", None),
        "FranchiseeCompany": getattr(c, "franchisee_company", None) or "",
        "BrandName":         getattr(c, "brand_name", None) or "",
        "Fruns":             getattr(c, "fruns", None),
        "OfficeId":          getattr(c, "office_id", None),
        "ContactName":       getattr(c, "contact_name", None) or "",
        "HQAddress1":        getattr(c, "hq_address1", None),
        "HQAddress2":        getattr(c, "hq_address2", None),
        "HQCity":            getattr(c, "hq_city", None),
        "HQState":           getattr(c, "hq_state", None),
        "HQZip":             getattr(c, "hq_zip", None),
        "HQPhone1":          getattr(c, "hq_phone1", None),
        "HQPhone2":          getattr(c, "hq_phone2", None),
        "HQEmail":           getattr(c, "hq_email", None),
        "HQWebsite":         getattr(c, "hq_website", None),
    }


def _hq_existing_result(
    ctx: "HqMatchContext",
    c,
    mp: MatchPass,
    scores: dict,
    *,
    rule_slug: str,
    rule_name: str,
) -> RuleResult:
    oid = c.office_id
    return RuleResult(
        rule_slug=rule_slug,
        rule_name=rule_name,
        outcome=Outcome.HQ_EXISTING_ADDRESS,
        match_pass=mp,
        matched_franchisee_id=c.franchisee_id,
        MatchedFranchiseeId=c.franchisee_id,
        matched_office_id=oid,
        scores=scores,
        actions=canonical_actions(Outcome.HQ_EXISTING_ADDRESS),
    )


def _hq_new_result(ctx: "HqMatchContext", c, mp: MatchPass, scores: dict, slug: str, name: str) -> RuleResult:
    return RuleResult(
        rule_slug=slug,
        rule_name=name,
        outcome=Outcome.HQ_NEW_ADDRESS,
        match_pass=mp,
        matched_franchisee_id=c.franchisee_id,
        MatchedFranchiseeId=c.franchisee_id,
        matched_office_id=None,
        scores=scores,
        actions=canonical_actions(Outcome.HQ_NEW_ADDRESS),
    )


def _hq_review_result(ctx: "HqMatchContext", slug: str, name: str, pool: list) -> RuleResult:
    return RuleResult(
        rule_slug=slug,
        rule_name=name,
        outcome=Outcome.REVIEW,
        match_pass=MatchPass.FUZZY_NORM,
        matched_franchisee_id=None,
        matched_office_id=None,
        hq_franchisee_candidates=[_cand_snapshot(x) for x in pool[:8]],
        scores={},
        actions=canonical_actions(Outcome.REVIEW),
        ai_notes=name,
    )


def rule_hq_unique_franchisee_with_office_match(ctx: "HqMatchContext") -> Optional[RuleResult]:
    if len(ctx.survivors) != 1:
        return None
    c = ctx.survivors[0]
    if not c.office_id:
        return None
    if c.franchisee_id not in ctx.hq_addr_id_set:
        return None
    mp = ctx.hq_addr_passes.get(c.franchisee_id, MatchPass.FUZZY_NORM)
    sc = ctx.hq_addr_scores.get(c.franchisee_id, 0)
    return _hq_existing_result(
        ctx, c, mp,
        {"addr": float(sc), "franchisee_company": float(ctx._company_fm.score(ctx.incoming.company, c.franchisee_company))},
        rule_slug="hq_unique_franchisee_with_office_match",
        rule_name="Single franchisee — incoming HQ matches existing IsHQ office address",
    )


def rule_hq_unique_franchisee_no_office(ctx: "HqMatchContext") -> Optional[RuleResult]:
    if len(ctx.survivors) != 1:
        return None
    c = ctx.survivors[0]
    # If an existing office is already matched by HQ address, the other rule handles it
    if c.office_id and c.franchisee_id in ctx.hq_addr_id_set:
        return None
    mp = MatchPass.NORM_EXACT
    return _hq_new_result(
        ctx, c, mp,
        {"franchisee_company": float(ctx._company_fm.score(ctx.incoming.company, c.franchisee_company) or 0)},
        slug="hq_unique_franchisee_new_office",
        name="Single franchisee match — create or refresh HQ office address",
    )


def rule_hq_multi_franchisee_office_narrow(ctx: "HqMatchContext") -> Optional[RuleResult]:
    if len(ctx.survivors) <= 1:
        return None
    om = [c for c in ctx.survivors if c.office_id and c.franchisee_id in ctx.hq_addr_id_set]
    if len(om) != 1:
        return None
    c = om[0]
    mp = ctx.hq_addr_passes.get(c.franchisee_id, MatchPass.FUZZY_NORM)
    sc = ctx.hq_addr_scores.get(c.franchisee_id, 0)
    return _hq_existing_result(
        ctx, c, mp, {"addr": float(sc)},
        rule_slug="hq_multi_franchisee_office_narrow",
        rule_name="Multiple franchisees — narrowed by existing HQ office address match",
    )


def rule_hq_multi_franchisee_unresolved(ctx: "HqMatchContext") -> Optional[RuleResult]:
    if len(ctx.survivors) <= 1:
        return None
    om = [c for c in ctx.survivors if c.office_id and c.franchisee_id in ctx.hq_addr_id_set]
    if len(om) == 1:
        return None
    return _hq_review_result(
        ctx,
        "hq_multi_unresolved",
        "Multiple franchisee matches — could not narrow by office address",
        ctx.survivors,
    )


def rule_hq_addr_only_match(ctx: "HqMatchContext") -> Optional[RuleResult]:
    """
    Fires when HQ address matched existing records but no company/contact confirmed it.
    Routes to review with the address-matched candidates shown so a human can decide.
    """
    if ctx.survivors:
        return None  # company/contact matched — handled by rules above
    if not ctx.hq_addr_matches:
        return None  # nothing matched at all — handled by no_franchisee_match below
    return _hq_review_result(
        ctx,
        "hq_addr_only_match",
        "HQ address matched existing record — no company/contact confirmation, needs review",
        ctx.hq_addr_matches,
    )


def rule_hq_no_franchisee_match(ctx: "HqMatchContext") -> Optional[RuleResult]:
    if ctx.survivors or ctx.hq_addr_matches:
        return None
    # Do not attach the whole brand pool — unrelated franchisees read as false candidates.
    return _hq_review_result(
        ctx,
        "hq_no_franchisee_match",
        "No franchisee matched company, contact, or HQ address for this brand scope",
        [],
    )
