"""
app/matching/engine.py
───────────────────────
RuleEngine — the single entry point for evaluating one IncomingRecord.
"""
from __future__ import annotations

import dataclasses
import logging
from typing import Callable, Optional, Any

from app.enums import FileType, MatchPass, Outcome
from app.matching.models import RuleResult, DBUnit, canonical_actions
from app.matching.context import HqMatchContext, MatchContext
from app.matching.matchers import MatchThresholds, build_matchers
from app.matching.ai_reviewer import ai_review, AIReviewDecision
import app.matching.rules as _rules
import app.matching.rules_hq as _rules_hq
from app.matching.formatter import format_rule_message, build_review_reason

log = logging.getLogger(__name__)

# Outcomes that mean "this incoming record is a brand-new unit".
# These are the only outcomes that trigger the borderline AI verification guard.
_NEW_UNIT_OUTCOMES: frozenset[Outcome] = frozenset({
    Outcome.NEW_UNIT_EXISTING_FRANCHISEE
})


# ── Evaluation order ──────────────────────────────────────────────────────────
# Reorder here without touching rule logic.
# More-specific / higher-confidence rules go first.

_UNIT_ADDRESS_RULE_ORDER: list[str] = [
    # ── Tier 1: Existing Unit & Existing Franchisee (EUEF) - Highest Priority ──
    "30_all_fields_match_single_contact",
    "31_all_fields_match_multi_contact",
    "41_addr_co_fr_match_contact_new_person",
    "7_addr_co_fr_db_contact_incoming_blank",
    "2_addr_co_fr_blank_contact",
    "6_addr_co_fr_mismatch_db_contact",
    "1_addr_co_fr_mismatch_blank_contact",
    "32_addr_co_contact_match_fr_similar",
    "33_addr_co_contact_match_fr_mismatch",
    "34_addr_blank_db_co_fr_match_new_contact_person",
    "40_addr_blank_db_co_fr_match_contact_mismatch",
    "8_addr_blank_db_co_fr_match_db_contact",
    "3_addr_blank_db_co_fr_match_blank_contact",
    "36_duplicate_addr_franchisee_matches",
    "45_duplicate_addr_delete_scenario",
    "19_addr_contact_match_no_co_fr_miss",
    "23_addr_contact_match_db_co_populated",
    "24_addr_contact_match_db_co_blank",
    "26_addr_contact_match_fr_mismatch",
    "29_addr_contact_match_db_co_differs",

    # ── Tier 2: Existing Unit & Transfer Franchisee (EUNF) / Multi-candidate ──
    "4_addr_co_different_franchisee_populated_db",
    "10_addr_co_different_franchisee_blank_db_company",
    "9_addr_fr_different_db",
    "13_addr_fr_contact_different_records",
    "20_addr_match_multiple_name_matches",
    "5_addr_match_all_miss_new_franchisee",
    "11_addr_match_all_miss_populated_db_co",
    "12_addr_match_all_miss_blank_db_co",
    "37_addr_match_co_present_all_miss",
    "38_addr_match_co_present_blank_db_co_all_miss",
    "39_addr_match_co_present_blank_contact_all_miss",
    "22_addr_no_co_all_miss_populated_db_co_review",
    "25_addr_no_co_all_miss_blank_db_co_review",
    "21_addr_no_co_all_miss_review",

    # ── Tier 3: New Unit & Existing Franchisee (NUEF) ─────────────────────────
    "35_no_addr_two_franchisees_match",
    "16_no_addr_co_contact_diff_franchisee",
    "44_no_addr_co_match_with_contact_match",
    "42_no_addr_co_match_db_contact_new_person",
    "43_no_addr_co_match_db_blank_contact_new",
    "15_no_addr_co_match_fr_no_match",
    "18_no_addr_no_co_fr_match",
    "27_no_addr_no_co_no_fr_contact_match",
    "14_no_addr_co_fr_match",

    # ── Tier 4: New Unit & New Franchisee (NUNF) / Generic Fallback ──────────────
    "50_generic_fallback_resolution",
    "17_no_match_any_field",
    "28_no_match_any_field_no_co",
]

_PARTIAL_UPDATE_RULE_ORDER: list[str] = [
    # ── Direct ID match (auto-approved, no fuzzy needed) ──────────────────────
    "cu_direct_contact_id",              # contact_id provided → direct hit
    "cu_direct_franchisee_id",           # franchisee_id provided → single or multi contact

    # ── Two-signal fuzzy matches ───────────────────────────────────────────────
    "cu_contact_and_company_match",      # contact name + company/franchisee match

    # ── Single-signal fuzzy matches ───────────────────────────────────────────
    "cu_contact_name_only_match",        # contact name match only
    "cu_company_match_no_contact",       # company/franchisee match, no contact (→ new insert)
    "cu_addr_match",                     # unit address match (for unit-level field updates)

    # ── Fallback ───────────────────────────────────────────────────────────────
    "cu_no_match",                       # nothing matched → new contact / new franchisee
]

# Build callable lookup at import time
_UNIT_RULE_HANDLERS: dict[str, Callable[[MatchContext], Optional[RuleResult]]] = {
    name: getattr(_rules, f"rule_{name}")
    for name in _UNIT_ADDRESS_RULE_ORDER
    if hasattr(_rules, f"rule_{name}")
}

_HQ_FRANCHISEE_RULE_ORDER: list[str] = [
    "hq_unique_franchisee_with_office_match",
    "hq_unique_franchisee_no_office",
    "hq_multi_franchisee_office_narrow",
    "hq_multi_franchisee_unresolved",
    "hq_addr_only_match",       # addr matched but no company/contact — review with candidates
    "hq_no_franchisee_match",
]

_HQ_FRANCHISEE_HANDLERS: dict[str, Callable[..., Optional[RuleResult]]] = {
    name: getattr(_rules_hq, f"rule_{name}")
    for name in _HQ_FRANCHISEE_RULE_ORDER
    if hasattr(_rules_hq, f"rule_{name}")
}

_CU_RULE_HANDLERS: dict[str, Callable[[MatchContext], Optional[RuleResult]]] = {
    name: getattr(_rules, f"rule_{name}")
    for name in _PARTIAL_UPDATE_RULE_ORDER
    if hasattr(_rules, f"rule_{name}")
}

def select_ai_candidates(
    candidates: list[Any],
    ctx: MatchContext,
    max_count: int = 6,
) -> list[Any]:
    """
    Smart candidate selector for AI review.
    
    Ensures AI prompt receives BOTH top physical address candidates AND top
    company/contact candidates so 'Transfer Franchisee' targets are never missed.
    """
    if not candidates:
        return candidates

    selected: list[Any] = []
    seen_keys: set[Any] = set()
    seen_group_keys: set[Any] = set()

    def _add(u):
        k = getattr(u, 'match_key', getattr(u, 'unit_id', id(u)))
        fid = getattr(u, 'franchisee_id', None)
        co = (getattr(u, 'unit_company', '') or getattr(u, 'franchisee_company', '') or '').strip().lower()
        group_key = (fid, co) if fid is not None else None
        if k not in seen_keys and len(selected) < max_count:
            if group_key is not None and group_key in seen_group_keys:
                return
            seen_keys.add(k)
            if group_key is not None:
                seen_group_keys.add(group_key)
            selected.append(u)

    # 1. Top candidates by Address score
    by_addr = sorted(candidates, key=lambda u: ctx.addr_scores.get(getattr(u, 'match_key', None), 0), reverse=True)
    for u in by_addr[:3]:
        _add(u)

    # 2. Top candidates by Company / Contact score (potential Transfer Franchisee targets) — GROUPED BY (FID, Unit Company)
    def _owner_score(u):
        mk = getattr(u, 'match_key', None)
        return max(
            ctx.unit_company_scores.get(mk, 0),
            ctx.franchisee_company_scores.get(mk, 0),
            ctx.contact_scores.get(mk, 0),
            ctx.contact_vs_franchisee_scores.get(mk, 0),
        )

    by_owner = sorted(candidates, key=_owner_score, reverse=True)
    for u in by_owner:
        if len(selected) >= max_count:
            break
        _add(u)

    # 3. Fill remaining slots
    for u in candidates:
        if len(selected) >= max_count:
            break
        _add(u)

    def _best_overall_signal(u):
        mk = getattr(u, 'match_key', None)
        return max(
            ctx.addr_scores.get(mk, 0),
            ctx.unit_company_scores.get(mk, 0),
            ctx.franchisee_company_scores.get(mk, 0),
            ctx.contact_scores.get(mk, 0),
            ctx.contact_vs_franchisee_scores.get(mk, 0),
        )

    selected.sort(key=_best_overall_signal, reverse=True)
    return selected


# ── Engine ────────────────────────────────────────────────────────────────────

class RuleEngine:
    """
    Stateless evaluator. Create once, call evaluate() for every record.

    Parameters
    ----------
    thresholds : MatchThresholds
        Fuzzy score thresholds. Defaults work for most brands; tune per brand.
    use_ai : bool
        Enable Pass 4 (AI fallback). Set False in unit tests.
    ai_fn : callable
        Inject a mock AI function for testing.
    """

    def __init__(
        self,
        thresholds: Optional[MatchThresholds] = None,
        use_ai: Optional[bool] = None,
        ai_fn=None,
    ):
        self.thresholds = thresholds or MatchThresholds()
        # Default: enable AI only when at least one API key is actually configured.
        if use_ai is None:
            from app.matching.ai_reviewer import is_ai_configured
            use_ai = is_ai_configured()
        self.use_ai = use_ai
        self._ai_fn = ai_fn or ai_review
        # Build matchers once here — passed to every MatchContext so they are
        # not re-allocated per row (MatchContext is created once per incoming row).
        self._matchers = build_matchers(self.thresholds)

    def evaluate(
        self,
        incoming: dict,
        db: list[DBUnit],
        file_type: FileType,
    ):
        if file_type == FileType.hq_address:
            raise ValueError("Use RuleEngine.evaluate_hq() for FileType.hq_address imports")

        ctx = MatchContext(
            incoming=incoming,
            db=db,
            thresholds=self.thresholds,
            _prebuilt_matchers=self._matchers,
        )
        result = self._evaluate_with_context(ctx, file_type)
        return result, ctx

    def _evaluate_with_context(
        self,
        ctx: MatchContext,
        file_type: FileType,
    ) -> RuleResult:
        """
        Run the full 4-pass pipeline for one incoming record.
        Always returns a RuleResult — never raises.
        """
        # ── Passes 1–3: rule evaluation ───────────────────────────────────────
        if file_type == FileType.unit_address:
            for slug in _UNIT_ADDRESS_RULE_ORDER:
                handler = _UNIT_RULE_HANDLERS.get(slug)
                if handler is None:
                    log.warning("Rule '%s' in _RULE_ORDER has no handler in rules.py", slug)
                    continue
                try:
                    result = handler(ctx)
                except Exception as exc:
                    log.error("Rule '%s' raised: %s", slug, exc, exc_info=True)
                    result = None

                if result is not None:
                    log.debug(
                        "Rule fired: %s | pass=%s | outcome=%s",
                        result.rule_slug, result.match_pass.value, result.outcome.value,
                    )
                    if not result.ai_notes:
                        formatted_rule = format_rule_message(result.rule_name)
                        result.ai_notes = build_review_reason(
                            ctx,
                            prefix=formatted_rule,
                            rule_fired=True
                        )
                    return self._maybe_ai_verify_new_record(ctx, result)

            # ── Pass 4: AI fallback ───────────────────────────────────────────────
            # Check if any candidate has ANY signal in range [75, max_threshold]
            def _has_ai_range_signal(u) -> bool:
                mk = getattr(u, 'match_key', None)
                addr_s = ctx.addr_scores.get(mk, 0)
                co_u_s = getattr(ctx, 'unit_company_scores', {}).get(mk, 0)
                co_f_s = getattr(ctx, 'franchisee_company_scores', {}).get(mk, 0)
                ct_s   = ctx.contact_scores.get(mk, 0)
                ct_f_s = getattr(ctx, 'contact_vs_franchisee_scores', {}).get(mk, 0)

                # Get configured max thresholds per field
                addr_max = self.thresholds.address
                co_max   = self.thresholds.company
                ct_max   = self.thresholds.contact

                # Signal must be in range [75, max_threshold] for each respective field
                addr_in_range = 75 <= addr_s <= addr_max
                co_u_in_range = 75 <= co_u_s <= co_max
                co_f_in_range = 75 <= co_f_s <= co_max
                ct_in_range   = 75 <= ct_s <= ct_max
                ct_f_in_range = 75 <= ct_f_s <= ct_max

                return (addr_in_range or co_u_in_range or co_f_in_range or ct_in_range or ct_f_in_range)

            ai_eligible_cands = [u for u in ctx.ai_candidates if _has_ai_range_signal(u)]

            if ai_eligible_cands:
                top = ai_eligible_cands[0]

                if self.use_ai:
                    return self._run_ai_pass(ctx)

                best_addr_score = ctx.addr_scores.get(top.match_key, 0)
                has_addr_match = bool(ctx.addr_matches)

                if has_addr_match:
                    log.info(
                        "No rule matched (AI off), address match present (score=%d) — REVIEW for address=%r",
                        best_addr_score, ctx.incoming.address,
                    )
                    prefix = (
                        f"Could not resolve because AI is off. Address score is {best_addr_score}/100."
                    )
                else:
                    log.info(
                        "No rule matched (AI off), no address match — REVIEW for company/contact signals on address=%r",
                        ctx.incoming.address,
                    )
                    prefix = (
                        "Could not resolve because AI is off. No address match was found."
                    )

                cand_scores_list = [
                    {
                        "candidate_index": idx,
                        "unit_id": getattr(u, "unit_id", None),
                        "franchisee_id": getattr(u, "franchisee_id", None),
                        "scores": {
                            "addr":               ctx.addr_scores.get(u.match_key, 0),
                            "unit_company":       getattr(ctx, "unit_company_scores", {}).get(u.match_key, 0),
                            "franchisee_company": getattr(ctx, "franchisee_company_scores", {}).get(u.match_key, 0),
                            "contact":            ctx.contact_scores.get(u.match_key, 0),
                            "contact_franchisee": ctx.contact_vs_franchisee_scores.get(u.match_key, 0),
                        },
                    }
                    for idx, u in enumerate(ai_eligible_cands[:10])
                ]

                return RuleResult(
                    rule_slug       = "no_ai_needs_review",
                    rule_name       = "Fuzzy candidates found — human review required (AI disabled)",
                    outcome         = Outcome.REVIEW,
                    match_pass      = MatchPass.FUZZY_NORM,
                    candidate_units = ai_eligible_cands[:10],
                    actions         = ["route to review", "AI disabled"],
                    scores          = {
                        "addr":               best_addr_score,
                        "unit_company":       getattr(ctx, "unit_company_scores", {}).get(top.match_key, 0),
                        "franchisee_company": getattr(ctx, "franchisee_company_scores", {}).get(top.match_key, 0),
                        "contact":            ctx.contact_scores.get(top.match_key, 0),
                        "contact_franchisee": ctx.contact_vs_franchisee_scores.get(top.match_key, 0),
                    },
                    candidate_scores= cand_scores_list,
                    ai_notes = build_review_reason(ctx, prefix=prefix),
                )
            else:
                # All candidates are strictly below 75% across ALL signal fields.
                # Treat as brand new unit + auto-approved.
                return RuleResult(
                    rule_slug             = "below_min_threshold_new_unit",
                    rule_name             = "No field signals >= 75% — auto-approved new unit",
                    outcome               = Outcome.NEW_UNIT_NEW_FRANCHISEE,
                    match_pass            = MatchPass.FUZZY_NORM,
                    actions               = [
                        "create new franchisee record from incoming company/contact",
                        "create new unit record at incoming address",
                        "link unit to new franchisee",
                    ],
                    needs_human_review    = False,
                    ai_notes              = "All DB candidate similarity scores are below 75%. Automatically approved as a new unit and new franchisee.",
                )

        elif file_type == FileType.partial_update:
            for slug in _PARTIAL_UPDATE_RULE_ORDER:
                handler = _CU_RULE_HANDLERS.get(slug)
                if handler is None:
                    log.warning("Rule '%s' in _PARTIAL_UPDATE_RULE_ORDER has no handler in rules.py", slug)
                    continue
                try:
                    result = handler(ctx)
                except Exception as exc:
                    log.error("Rule '%s' raised: %s", slug, exc, exc_info=True)
                    result = None

                if result is not None:
                    log.debug(
                        "Rule fired: %s | pass=%s | outcome=%s",
                        result.rule_slug, result.match_pass.value, result.outcome.value,
                    )
                    if not result.ai_notes:
                        formatted_rule = format_rule_message(result.rule_name)
                        result.ai_notes = build_review_reason(
                            ctx,
                            prefix=formatted_rule,
                            rule_fired=True
                        )
                    return result

    def evaluate_hq(self, incoming: dict, candidates: list[dict]) -> RuleResult:
        """Franchisee-centric HQ address matching (separate from unit_address rules)."""
        ctx = HqMatchContext(incoming=incoming, db=candidates, thresholds=self.thresholds)
        result = None
        for slug in _HQ_FRANCHISEE_RULE_ORDER:
            handler = _HQ_FRANCHISEE_HANDLERS.get(slug)
            if handler is None:
                log.warning("HQ rule '%s' has no handler in rules_hq.py", slug)
                continue
            try:
                result = handler(ctx)
            except Exception as exc:
                log.error("HQ rule '%s' raised: %s", slug, exc, exc_info=True)
                result = None
            if result is not None:
                log.debug(
                    "HQ rule fired: %s | pass=%s | outcome=%s",
                    result.rule_slug, result.match_pass.value, result.outcome.value,
                )
                if not result.ai_notes:
                    result.ai_notes = format_rule_message(result.rule_name)
                else:
                    result.ai_notes = format_rule_message(result.ai_notes)
                break

        if result is None:
            result = _hq_hard_fallback(ctx.incoming)

        # Check and populate hq_franchisee_candidates if empty
        if not result.hq_franchisee_candidates:
            # Sort candidates by HQ address score, company score, contact score
            def hq_score(c):
                matched_fid = result.MatchedFranchiseeId or result.matched_franchisee_id
                is_matched = 1 if matched_fid and c.franchisee_id == matched_fid else 0
                addr_s = ctx.hq_addr_scores.get(c.franchisee_id, 0)
                co_s = ctx._company_fm.score(ctx.incoming.company, c.franchisee_company) or 0
                ct_s = 0
                if ctx.incoming.contacts and getattr(c, "contacts_list", None):
                    ct_s = ctx._contact_fm.score(ctx.incoming.contacts, c.contacts_list) or 0
                return (is_matched, addr_s * 0.5 + co_s * 0.3 + ct_s * 0.2)

            sorted_db = sorted(ctx.db, key=hq_score, reverse=True)
            result.hq_franchisee_candidates = [_rules_hq._cand_snapshot(x) for x in sorted_db[:5]]

        # Check and populate scores if empty and candidates exist
        if not result.scores and result.hq_franchisee_candidates:
            top_fid = result.hq_franchisee_candidates[0]["FranchiseeId"]
            top_cand = next((c for c in ctx.db if c.franchisee_id == top_fid), None)
            if top_cand:
                addr_s = ctx.hq_addr_scores.get(top_cand.franchisee_id, 0)
                co_s = ctx._company_fm.score(ctx.incoming.company, top_cand.franchisee_company) or 0
                result.scores = {
                    "addr": float(addr_s),
                    "franchisee_company": float(co_s),
                }

        return result

    # ── AI pass ───────────────────────────────────────────────────────────────

    def _run_ai_pass(self, ctx: MatchContext) -> RuleResult:
        ai_cands = ctx.ai_candidates[:10]
        log.info(
            "Pass 4 (AI) triggered for address=%r with %d candidates (capped at 10)",
            ctx.incoming.address, len(ai_cands),
        )
        # Compute scores here so they can be forwarded to the AI prompt
        # (gives the model context on how close each field match is).
        candidate_scores = {
            u.match_key: {
                "addr":    ctx.addr_scores.get(u.match_key, 0),
                "unit_company":      ctx.unit_company_scores.get(u.match_key, 0),
                "franchisee_company": ctx.franchisee_company_scores.get(u.match_key, 0),
                "contact":           ctx.contact_scores.get(u.match_key, 0),
                "contact_franchisee": ctx.contact_vs_franchisee_scores.get(u.match_key, 0),
            }
            for u in ai_cands
        }
        cands_for_ai = select_ai_candidates(ai_cands, ctx, max_count=6)
        candidate_scores_ai = {k: v for k, v in candidate_scores.items() if k in [u.match_key for u in cands_for_ai]}
        decision: AIReviewDecision = self._ai_fn(
            ctx.incoming, cands_for_ai,
            candidate_scores=candidate_scores_ai,
        )

        # If AI is unsure, only route to review for non-new-unit outcomes
        # Pick top candidate by addr score for score population
        top_candidate = max(ai_cands, key=lambda u: ctx.addr_scores.get(u.match_key, 0), default=None) if ai_cands else None
        top_candidate_scores = candidate_scores.get(top_candidate.match_key, {}) if top_candidate else {}

        if decision.needs_human_review:
            if decision.outcome_hint in _NEW_UNIT_OUTCOMES:
                # For new unit, always auto-approve as new unit
                return RuleResult(
                    rule_slug             = "ai_auto_approved_new_unit",
                    rule_name             = "AI: auto-approved new unit",
                    outcome               = decision.outcome_hint,
                    match_pass            = MatchPass.AI_MATCH,
                    matched_unit          = None,
                    matched_franchisee_id = decision.franchisee_id,
                    MatchedFranchiseeId   = decision.MatchedFranchiseeId,
                    candidate_units       = ai_cands,
                    actions               = canonical_actions(decision.outcome_hint),
                    scores                = top_candidate_scores,
                    ai_notes              = f"[AI confidence: {decision.confidence}] {decision.reasoning}",
                    needs_human_review    = False,
                )
            else:
                # AI is uncertain — keep AI's outcome but flag for human review (pending status)
                return _build_ai_rule_result(
                    decision, ai_cands, candidate_scores,
                    rule_slug="ai_review_needed",
                    rule_name="AI: human review needed",
                )

        # AI is confident — auto-approve
        return _build_ai_rule_result(decision, ai_cands, candidate_scores)

    # ── AI guard: verify borderline new-record outcomes ───────────────────────

    def _maybe_ai_verify_new_record(
        self, ctx: MatchContext, result: RuleResult
    ) -> RuleResult:
        """
        Before committing to a new_unit_existing_franchisee outcome, check the
        best address score across all DB candidates and route in three tiers:

          Score >= AI_VERIFY_HIGH_MIN (default 85) and < address threshold (92):
            → Send to AI to verify. Outcomes:
              - AI says existing unit  → existing_unit_existing_franchisee
              - AI says new_unit_new_franchisee → clear franchisee linkage (fully new)
              - AI says new_unit_existing_franchisee → keep original outcome

          Score >= AI_VERIFY_REVIEW_MIN (default 70) and < AI_VERIFY_HIGH_MIN (85):
            → Route to human review with candidates (score too ambiguous for AI)

          Score < AI_VERIFY_REVIEW_MIN (70):
            → Definitely a new unit — pass through unchanged, no AI, no review

        Only intercepts new_unit_existing_franchisee outcomes.
        """
        from app.core.config import settings

        # Gate 1: intercept outcomes where franchisee identity may still be resolved.
        # Includes Outcome.REVIEW so that rule-driven review decisions
        # can be re-evaluated by AI when the address is a high-confidence match.
        _INTERCEPTABLE = {
            'new_unit_existing_franchisee',
            'new_unit_new_franchisee',
            'existing_unit_new_franchisee',
        }
        if result.outcome.value not in _INTERCEPTABLE:
            return result

        # Skip AI for Transfer Franchisee cases (where a transferee franchisee is already matched)
        if result.outcome.value == 'existing_unit_new_franchisee' and result.matched_franchisee_id is not None:
            return result

        min_borderline = 75
        thresh_addr = self.thresholds.address
        thresh_contact = self.thresholds.contact
        thresh_company = self.thresholds.company

        outcome_val = result.outcome.value
        is_new_unit = "new_unit" in outcome_val
        is_new_franchisee = "new_franchisee" in outcome_val

        has_borderline_addr = False
        has_borderline_franchisee = False
        borderline_candidates = []
        _seen_keys = set()

        for u in ctx.db:
            mk = u.match_key
            s_addr = ctx.addr_scores.get(mk, 0)
            s_ct_ct = ctx.contact_scores.get(mk, 0)
            s_ct_fr = ctx.contact_vs_franchisee_scores.get(mk, 0)
            s_co_co = getattr(ctx, "unit_company_scores", {}).get(mk, 0)
            s_co_fr = getattr(ctx, "franchisee_company_scores", {}).get(mk, 0)

            cand_addr_borderline = (min_borderline <= s_addr < thresh_addr)
            cand_fr_borderline = (
                (min_borderline <= s_ct_ct < thresh_contact)
                or (min_borderline <= s_ct_fr < thresh_contact)
                or (min_borderline <= s_co_co < thresh_company)
                or (min_borderline <= s_co_fr < thresh_company)
            )

            if cand_addr_borderline:
                has_borderline_addr = True
            if cand_fr_borderline:
                has_borderline_franchisee = True

            if (cand_addr_borderline or cand_fr_borderline) and mk not in _seen_keys:
                _seen_keys.add(mk)
                borderline_candidates.append(u)

        should_send_to_ai = False
        if is_new_unit and is_new_franchisee:
            should_send_to_ai = has_borderline_addr or has_borderline_franchisee
        elif is_new_unit:
            should_send_to_ai = has_borderline_addr
        elif is_new_franchisee:
            should_send_to_ai = has_borderline_franchisee

        if not should_send_to_ai:
            log.info(
                "AI verify gate: no borderline signals in [75, threshold) range for outcome '%s' — bypassing AI for address=%r",
                outcome_val, getattr(ctx.incoming, "address", "?"),
            )
            return result

        # Gate X: if the import task detected cross-brand name hits for this
        # incoming row, skip AI verification entirely and pass through the
        # original rule result (AI should not be invoked for xbrand cases).
        try:
            if getattr(ctx.incoming, "_xbrand_found", False):
                addr = getattr(ctx.incoming, "address", None)
                log.info(
                    "AI verify gate: xbrand name hits detected — skipping AI verification for address: %s",
                    addr,
                )
                return result
        except Exception as e:
            log.warning("AI verify gate: defensive check failed: %s", e)
            pass

        # Gate 2: check the best address score among candidate_units (or addr_matches if available)
        ref_cands = result.candidate_units or ctx.addr_matches
        best_addr = max((ctx.addr_scores.get(u.match_key, 0) for u in ref_cands), default=0) if ref_cands else 0

        high_min       = settings.AI_VERIFY_HIGH_MIN    # default 85
        review_min     = 75                              # min signal threshold 75
        addr_threshold = self.thresholds.address        # max address threshold, e.g. 95 or 92
        company_threshold = self.thresholds.company      # max company threshold, e.g. 85
        contact_threshold = self.thresholds.contact      # max contact threshold, e.g. 85

        # Collect candidates with ANY signal score >= 75%:
        # 1. Address matches: keep individually by unit match_key
        # 2. Franchisee signal matches: group/deduplicate by franchisee_id
        _seen_borderline: dict[any, object] = {}
        _seen_borderline_fids: set = set()
        for u in ctx.db:
            mk = u.match_key
            s_addr  = ctx.addr_scores.get(mk, 0)
            s_ct_ct = ctx.contact_scores.get(mk, 0)
            s_ct_fr = ctx.contact_vs_franchisee_scores.get(mk, 0)
            s_co_co = getattr(ctx, "unit_company_scores", {}).get(mk, 0)
            s_co_fr = getattr(ctx, "franchisee_company_scores", {}).get(mk, 0)

            is_addr_match = (s_addr >= review_min)
            is_owner_match = (
                (s_ct_ct >= review_min)
                or (s_ct_fr >= review_min)
                or (s_co_co >= review_min)
                or (s_co_fr >= review_min)
            )

            if is_addr_match:
                if mk not in _seen_borderline:
                    _seen_borderline[mk] = u
            elif is_owner_match:
                fid = getattr(u, "franchisee_id", None)
                if fid is not None:
                    if fid not in _seen_borderline_fids:
                        _seen_borderline_fids.add(fid)
                        _seen_borderline[mk] = u
                elif mk not in _seen_borderline:
                    _seen_borderline[mk] = u

        # Tier 3: no candidate matched ANY borderline signal — definitely clear new record, no interception
        if not _seen_borderline and best_addr < review_min:
            return result

        # ── High-confidence address match — franchisee-ambiguity path ─────────
        # When addr >= addr_threshold (unit is clearly existing) and _seen_borderline
        # is empty (no candidates in the 70–92 borderline band), check if the
        # franchisee identity is ambiguous: company=~0%, contact=partial.
        # In this case send to AI to try to resolve before falling back to pending.
        if not _seen_borderline and best_addr >= addr_threshold:
            _best_co = 0
            _best_contact = 0
            _hi_addr_cands = []
            for u in ctx.db:
                if ctx.addr_scores.get(u.match_key, 0) >= addr_threshold:
                    _hi_addr_cands.append(u)

            # Evaluate best contact and company scores across ALL candidates in ctx.db
            # so transferee candidates with high contact/company scores prevent false ambiguity.
            for u in ctx.db:
                _best_co = max(
                    _best_co,
                    ctx.unit_company_scores.get(u.match_key, 0),
                    ctx.franchisee_company_scores.get(u.match_key, 0),
                )
                _best_contact = max(
                    _best_contact,
                    ctx.contact_scores.get(u.match_key, 0),
                    ctx.contact_vs_franchisee_scores.get(u.match_key, 0),
                )

            contact_threshold = self.thresholds.contact  # default 85
            _franchisee_ambiguous = (
                _best_co < 30
                and review_min <= _best_contact < contact_threshold
                and _hi_addr_cands
            )

            if _franchisee_ambiguous:
                # Include both address candidates and name match candidates
                all_cands_pool = result.candidate_units or (_hi_addr_cands + ctx.contact_matches + ctx.company_matches + ctx.franchisee_matches)
                _fr_cands = select_ai_candidates(all_cands_pool, ctx, max_count=10)
                top_fa = _fr_cands[0] if _fr_cands else (_hi_addr_cands[0] if _hi_addr_cands else None)
                top_scores_fa = {
                    "addr":               ctx.addr_scores.get(top_fa.match_key, 0),
                    "unit_company":       ctx.unit_company_scores.get(top_fa.match_key, 0),
                    "franchisee_company": ctx.franchisee_company_scores.get(top_fa.match_key, 0),
                    "contact":            ctx.contact_scores.get(top_fa.match_key, 0),
                    "contact_franchisee": ctx.contact_vs_franchisee_scores.get(top_fa.match_key, 0),
                } if top_fa else {}
                candidate_scores_fa = {
                    u.match_key: {
                        "addr":               ctx.addr_scores.get(u.match_key, 0),
                        "unit_company":       ctx.unit_company_scores.get(u.match_key, 0),
                        "franchisee_company": ctx.franchisee_company_scores.get(u.match_key, 0),
                        "contact":            ctx.contact_scores.get(u.match_key, 0),
                        "contact_franchisee": ctx.contact_vs_franchisee_scores.get(u.match_key, 0),
                    }
                    for u in _fr_cands
                }

                if self.use_ai:
                    context_note = (
                        f"The address matched at {best_addr}/100 (confirmed existing unit). "
                        f"However, the franchisee identity is ambiguous: "
                        f"company score is {_best_co}/100 (no name overlap) and "
                        f"contact score is {_best_contact}/100 (partial match, below threshold). "
                        f"Determine whether the incoming record belongs to the same franchisee "
                        f"as the DB candidate or represents a new franchisee at this address."
                    )
                    log.info(
                        "AI verify gate: franchisee-ambiguous high-addr record "
                        "(addr=%d, co=%d, contact=%d) — sending to AI: address=%r",
                        best_addr, _best_co, _best_contact, ctx.incoming.address,
                    )
                    cands_ai = select_ai_candidates(_fr_cands, ctx, max_count=6)
                    cscores_ai = {k: v for k, v in candidate_scores_fa.items()
                                  if k in [u.match_key for u in cands_ai]}
                    decision: AIReviewDecision = self._ai_fn(
                        ctx.incoming, cands_ai,
                        context=context_note,
                        candidate_scores=cscores_ai,
                    )
                    return _build_ai_rule_result(
                        decision, _fr_cands, candidate_scores_fa,
                        rule_slug="ai_franchisee_ambiguity_resolved",
                        rule_name="AI: resolved franchisee identity for high-confidence address match",
                    )

                # AI not configured — route directly to pending
                log.info(
                    "AI verify gate: franchisee-ambiguous high-addr record (AI off) "
                    "— routing to pending: address=%r",
                    ctx.incoming.address,
                )
                cand_scores_fa_list = [
                    {
                        "candidate_index": idx,
                        "unit_id": getattr(u, "unit_id", None),
                        "franchisee_id": getattr(u, "franchisee_id", None),
                        "scores": {
                            "addr":               ctx.addr_scores.get(u.match_key, 0),
                            "unit_company":       getattr(ctx, "unit_company_scores", {}).get(u.match_key, 0),
                            "franchisee_company": getattr(ctx, "franchisee_company_scores", {}).get(u.match_key, 0),
                            "contact":            ctx.contact_scores.get(u.match_key, 0),
                            "contact_franchisee": ctx.contact_vs_franchisee_scores.get(u.match_key, 0),
                        },
                    }
                    for idx, u in enumerate(_fr_cands)
                ]

                return RuleResult(
                    rule_slug          = "franchisee_ambiguous_needs_review",
                    rule_name          = "Address matched but franchisee ownership ambiguous — human review required",
                    outcome            = result.outcome,
                    match_pass         = MatchPass.FUZZY_NORM,
                    matched_unit       = result.matched_unit,
                    matched_franchisee_id = result.matched_franchisee_id,
                    MatchedFranchiseeId   = result.MatchedFranchiseeId,
                    candidate_units    = _fr_cands,
                    actions            = result.actions,
                    scores             = top_scores_fa,
                    candidate_scores   = cand_scores_fa_list,
                    needs_human_review = True,
                    ai_notes           = build_review_reason(
                        ctx,
                        prefix=(
                            f"Address score {best_addr}/100 confirms an existing unit, but "
                            f"company score ({_best_co}/100) is too low to confirm franchisee "
                            f"ownership and contact score ({_best_contact}/100) is ambiguous. "
                            f"Human review required to verify franchisee identity."
                        ),
                    ),
                )

        borderline = select_ai_candidates(list(_seen_borderline.values()) or result.candidate_units or ctx.ai_candidates, ctx, max_count=10)

        if not borderline:
            return result

        # Flat scores for the top candidate (used in RuleResult.scores)
        top = borderline[0]
        top_scores = {
            "addr":               ctx.addr_scores.get(top.match_key, 0),
            "unit_company":       ctx.unit_company_scores.get(top.match_key, 0),
            "franchisee_company": ctx.franchisee_company_scores.get(top.match_key, 0),
            "contact":            ctx.contact_scores.get(top.match_key, 0),
            "contact_franchisee": ctx.contact_vs_franchisee_scores.get(top.match_key, 0),
        }

        candidate_scores = {
            u.match_key: {
                "addr":               ctx.addr_scores.get(u.match_key, 0),
                "unit_company":       getattr(ctx, "unit_company_scores", {}).get(u.match_key, 0),
                "franchisee_company": getattr(ctx, "franchisee_company_scores", {}).get(u.match_key, 0),
                "contact":            ctx.contact_scores.get(u.match_key, 0),
                "contact_franchisee": ctx.contact_vs_franchisee_scores.get(u.match_key, 0),
            }
            for u in borderline
        }

        # candidate_scores is used in RuleResult - keep it for all borderline candidates
        candidate_scores_list = [
            {
                "candidate_index": idx,
                "unit_id": getattr(u, "unit_id", None),
                "franchisee_id": getattr(u, "franchisee_id", None),
                "scores": candidate_scores.get(u.match_key, {}),
            }
            for idx, u in enumerate(borderline)
        ]

        # ── Send borderline signal candidates to AI or Human Review ───────────
        if not self.use_ai:
            # AI not configured — pass through the calculated rule result
            log.info(
                "AI verify gate: AI not configured, returning rule result '%s' (outcome=%s)",
                result.rule_slug, result.outcome.value,
            )
            return result

        context_note = (
            f"IMPORTANT: The automated matching engine could not confidently resolve this "
            f"incoming record. There are {len(borderline)} candidate DB unit(s) with similar "
            f"address or company data. You must decide which of the four outcomes applies.\n\n"
            f"DECISION HIERARCHY — work through these steps in order:\n\n"
            f"STEP 1 — ADDRESS: Is the incoming address the same physical location as a candidate?\n"
            f"  • Consider abbreviations (St/Street, Ave/Avenue), typos, suite/unit numbers, "
            f"directional prefixes (N/North), and minor formatting differences.\n"
            f"  • If YES → the unit is EXISTING. Proceed to Step 2 to determine franchisee.\n"
            f"  • If NO (clearly a different location) → the unit is NEW. Proceed to Step 3.\n\n"
            f"STEP 2 — FRANCHISEE (only if address matched in Step 1):\n"
            f"  • Compare the incoming franchisee name and company name against the matched "
            f"candidate's franchisee and company.\n"
            f"  • If they match (same owner, possibly minor name variation) →\n"
            f"      outcome: 'existing_unit_existing_franchisee', provide matched_unit_id\n"
            f"  • If they clearly differ (different company, ownership change, or no overlap) →\n"
            f"      outcome: 'existing_unit_new_franchisee', provide matched_unit_id\n\n"
            f"STEP 3 — FRANCHISEE (only if address did NOT match in Step 1):\n"
            f"  • Compare the incoming franchisee name and company name against ALL candidates.\n"
            f"  • Also check the contact name — a matching contact at a different address "
            f"suggests the same franchisee operating a new location.\n"
            f"  • If the franchisee/company (or contact acting as franchisee) matches a known "
            f"candidate's franchisee →\n"
            f"      outcome: 'new_unit_existing_franchisee' (new location, known owner)\n"
            f"  • If neither franchisee, company, nor contact matches any candidate →\n"
            f"      outcome: 'new_unit_new_franchisee' (new location, unknown owner)\n\n"
            f"OUTCOME SUMMARY:\n"
            f"  existing_unit_existing_franchisee — same address AND same franchisee/company\n"
            f"  existing_unit_new_franchisee       — same address BUT different franchisee/company\n"
            f"  new_unit_existing_franchisee       — different address BUT franchisee/company matches\n"
            f"  new_unit_new_franchisee            — different address AND no franchisee/company match\n\n"
            f"REQUIRED FIELD POPULATION:\n"
            f"  • existing_unit_* outcomes  → set matched_unit_id to the unit_id of the matching candidate.\n"
            f"  • new_unit_existing_franchisee → set franchisee_id to the franchisee_id of the matching candidate. "
            f"matched_unit_id must be null (it is a new unit, not an existing one).\n"
            f"  • new_unit_new_franchisee → both matched_unit_id and franchisee_id must be null.\n\n"
            f"RULES:\n"
            f"  • Decide based solely on the actual data fields. Numeric scores are shown as a "
            f"hint only — do NOT let them drive your outcome.\n"
            f"  • Keep your reasoning short: state what matched or did not match in each step.\n"
            f"  • Do not mention numeric scores in your reasoning."
        )

        log.info(
            "AI verify gate: sending to AI (score=%d, %d<=score<%d): address=%r, %d candidate(s) (capped at 4)",
            best_addr, high_min, addr_threshold, ctx.incoming.address, len(borderline[:4]),
        )

        borderline_ai = select_ai_candidates(borderline, ctx, max_count=6)
        candidate_scores_ai = {k: v for k, v in candidate_scores.items() if k in [u.match_key for u in borderline_ai]}
        decision: AIReviewDecision = self._ai_fn(
            ctx.incoming,
            borderline_ai,
            context=context_note,
            candidate_scores=candidate_scores_ai,  # sent to AI prompt only, not stored
        )

        return _build_ai_rule_result(ctx, decision, borderline, candidate_scores, orig_result=result)


# ── High-confidence fuzzy auto-resolve (skips AI call) ───────────────────────

# ── Shared AI result builder ─────────────────────────────────────────────────

def _build_ai_rule_result(
    ctx: MatchContext,
    decision: AIReviewDecision,
    candidates: list[DBUnit],
    candidate_scores: dict[int, dict],
    rule_slug: str = "ai_auto_approved",
    rule_name: str = "AI: auto-approved outcome (new or existing)",
    orig_result: RuleResult | None = None,
) -> RuleResult:
    """
    Build a RuleResult by delegating signal resolution to resolve_ai_signal_decision().
    """
    from app.matching.rules import resolve_ai_signal_decision

    ctx.orig_result = orig_result
    res = resolve_ai_signal_decision(ctx, decision, candidates)
    res.rule_slug = rule_slug
    res.rule_name = rule_name
    res.match_pass = MatchPass.AI_MATCH

    cand_scores_list = [
        {
            "candidate_index": idx,
            "unit_id": getattr(u, "unit_id", None),
            "franchisee_id": getattr(u, "franchisee_id", None),
            "scores": candidate_scores.get(u.match_key, {}),
        }
        for idx, u in enumerate(candidates)
    ]
    res.candidate_scores = cand_scores_list

    if res.matched_unit:
        res.scores = candidate_scores.get(res.matched_unit.match_key, {})

    return res
# Formatting and reasoning builders are imported from app.matching.formatter


# ── HQ hard fallback ─────────────────────────────────────────────────────────

def _hq_hard_fallback(incoming) -> RuleResult:
    return RuleResult(
        rule_slug  = "hq_hard_fallback",
        rule_name  = "Hard fallback — look like a new record with no address match and no company/franchisee info",
        outcome    = Outcome.REVIEW,
        match_pass = MatchPass.RAW_EXACT,
        actions    = ["discard", "create new franchisee ID"],
        ai_notes   = "Check rule coverage — this record fell through all rules.",
    )