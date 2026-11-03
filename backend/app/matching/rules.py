"""
app/matching/rules.py
──────────────────────
All rule handlers mapped to the Decision Matrix (45 rules).

Columns tested per record:
  Address | Unit Company | Franchisee Company | Contact Name

Each function:
  - Receives a MatchContext (pre-computed match buckets)
  - Returns RuleResult if the rule fires, else None
  - Never touches the DB or calls AI

"""
from __future__ import annotations

from typing import Optional

from app.matching.context import MatchContext
from app.enums import Outcome, MatchPass
from app.matching.models import RuleResult, DBUnit, A, canonical_actions


# ── Internal factory helpers ──────────────────────────────────────────────────

def _result(
    slug: str,
    name: str,
    outcome: Outcome,
    ctx: MatchContext,
    *,
    matched_unit:          Optional[DBUnit] = None,
    matched_franchisee_id: Optional[int]    = None,
    candidate_units:       Optional[list[DBUnit]] = None,
    actions:               Optional[list[str]]    = None,
    pass_override:         Optional[MatchPass]     = None,
    needs_human_review:    bool                   = False,
) -> RuleResult:
    candidates = candidate_units or []
    if matched_unit and matched_unit.match_key not in {u.match_key for u in candidates}:
        # Ensure matched_unit is always in the pool even if caller omitted it
        candidates = [matched_unit] + candidates

    # ── Balanced Candidate Selection & Interleaved Ranking (>= 75% Signals First) ───────────
    # 1. Matched unit ALWAYS comes first (index 0).
    # 2. High Signal Matches (signal >= 75%): Interleaves top Address matches (>=75%) with top
    #    Franchisee/Contact matches (>=75%, deduplicated by Franchisee ID) so strong contact matches
    #    (e.g. Contact Score 100%) appear right next to top address matches!
    # 3. Balanced Sorting for remaining candidates based on max signal across address and franchisee/contact.
    def _safe_num(v):
        if isinstance(v, (int, float)):
            return float(v)
        try:
            return float(v)
        except Exception:
            return 0.0

    def _addr_s(u):
        return _safe_num(getattr(ctx, 'addr_scores', {}).get(getattr(u, 'match_key', None), 0))

    def _fr_s(u):
        mk = getattr(u, 'match_key', None)
        return max(
            _safe_num(getattr(ctx, 'unit_company_scores', {}).get(mk, 0)),
            _safe_num(getattr(ctx, 'franchisee_company_scores', {}).get(mk, 0)),
            _safe_num(getattr(ctx, 'contact_scores', {}).get(mk, 0)),
            _safe_num(getattr(ctx, 'contact_vs_franchisee_scores', {}).get(mk, 0)),
            _safe_num(getattr(ctx, 'company_vs_franchisee_scores', {}).get(mk, 0)),
        )

    def _max_s(u):
        return max(_addr_s(u), _fr_s(u))

    def _balanced_score(u):
        a = _addr_s(u)
        f = _fr_s(u)
        return (max(a, f), a + f, a, f)

    db_pool = getattr(ctx, "db", []) or []
    initial_cands = list(candidates or [])

    selected_cands: list[DBUnit] = []
    seen_keys: set = set()
    seen_group_keys: set = set()

    def _add_cand(u) -> bool:
        if u is None:
            return False
        mk = getattr(u, 'match_key', id(u))
        fid = getattr(u, 'franchisee_id', None)
        co = (getattr(u, 'unit_company', '') or getattr(u, 'franchisee_company', '') or '').strip().lower()
        group_key = (fid, co) if fid is not None else None
        if mk in seen_keys:
            return False
        if group_key is not None and group_key in seen_group_keys:
            return False
        seen_keys.add(mk)
        if group_key is not None:
            seen_group_keys.add(group_key)
        selected_cands.append(u)
        return True

    # 1. Primary Matched Unit
    if matched_unit:
        _add_cand(matched_unit)

    # 2. Explicit candidates passed in caller candidate_units (only if max signal >= 75)
    for u in initial_cands:
        if len(selected_cands) >= 10:
            break
        if _max_s(u) >= 75:
            _add_cand(u)

    all_pool = initial_cands + db_pool

    # 3. High Signal Matches (max signal >= 75%), interleaved:
    # First, top address matches (>= 75%)
    hi_addr = [u for u in all_pool if _addr_s(u) >= 75]
    hi_addr.sort(key=lambda u: (_addr_s(u), _fr_s(u)), reverse=True)

    # Second, top franchisee/contact matches (>= 75%), grouped/deduplicated by franchisee_id
    hi_fr = [u for u in all_pool if _fr_s(u) >= 75]
    hi_fr.sort(key=lambda u: (_fr_s(u), _addr_s(u)), reverse=True)

    # Add high-signal address candidates
    for u in hi_addr:
        if len(selected_cands) >= 10:
            break
        _add_cand(u)

    # Add high-signal franchisee/contact candidates (deduplicated by franchisee_id)
    for u in hi_fr:
        if len(selected_cands) >= 10:
            break
        _add_cand(u)

    # 4. Balanced Sorting for remaining candidates with at least one signal >= 75%
    rem_candidates = [u for u in all_pool if getattr(u, 'match_key', id(u)) not in seen_keys and _max_s(u) >= 75]
    rem_candidates.sort(key=_balanced_score, reverse=True)

    for u in rem_candidates:
        if len(selected_cands) >= 10:
            break
        _add_cand(u)

    sorted_candidates = selected_cands[:10]

    candidate_scores = []
    for idx, u in enumerate(sorted_candidates[:10]):
        c_scores = {
            "addr": ctx.addr_score(u),
            "unit_company": getattr(ctx, "unit_company_scores", {}).get(u.match_key, 0),
            "franchisee_company": getattr(ctx, "franchisee_company_scores", {}).get(u.match_key, 0),
            "contact": ctx.contact_score(u),
            "contact_franchisee": getattr(ctx, "contact_vs_franchisee_scores", {}).get(u.match_key, 0),
            "company_franchisee": getattr(ctx, "company_vs_franchisee_scores", {}).get(u.match_key, 0),
        }
        candidate_scores.append({
            "candidate_index": idx,
            "unit_id": getattr(u, "unit_id", None),
            "franchisee_id": getattr(u, "franchisee_id", None),
            "scores": c_scores,
        })

    fields = ["addr", "unit_company", "franchisee_company", "contact", "contact_franchisee", "company_franchisee"]
    scores = {}
    score_sources = {}

    if sorted_candidates:
        for f in fields:
            best_idx = 0
            best_val = -1
            best_u = sorted_candidates[0]
            for idx, c_item in enumerate(candidate_scores):
                raw_val = c_item["scores"].get(f, 0)
                try:
                    val = float(raw_val) if not isinstance(raw_val, (int, float)) and hasattr(raw_val, '__float__') else (raw_val if isinstance(raw_val, (int, float)) else 0)
                except Exception:
                    val = 0
                is_matched = (matched_unit and sorted_candidates[idx].match_key == matched_unit.match_key)
                if val > best_val or (val == best_val and is_matched):
                    best_val = val
                    best_idx = idx
                    best_u = sorted_candidates[idx]

            scores[f] = max(best_val, 0)
            score_sources[f] = {
                "candidate_index": best_idx,
                "unit_id": getattr(best_u, "unit_id", None),
                "franchisee_id": getattr(best_u, "franchisee_id", None),
                "score": scores[f],
            }

    effective_mf_id = matched_franchisee_id or (
        (matched_unit.franchisee_id if matched_unit else None)
        if outcome != Outcome.EXISTING_UNIT_NEW_FRANCHISEE else None
    )

    return RuleResult(
        rule_slug             = slug,
        rule_name             = name,
        outcome               = outcome,
        match_pass            = pass_override or (
            ctx.unit_worst_pass(matched_unit) if matched_unit else ctx.addr_match_pass
        ),
        matched_unit          = matched_unit,
        matched_franchisee_id = effective_mf_id,
        MatchedFranchiseeId   = effective_mf_id,
        candidate_units       = sorted_candidates[:10],
        scores                = scores,
        score_sources         = score_sources,
        candidate_scores      = candidate_scores,
        actions               = actions or [],
        needs_human_review    = needs_human_review,
    )


def _fid_set(units: list[DBUnit]) -> set[int]:
    return {u.franchisee_id for u in units}


def _dedup_by_fid(units: list[DBUnit]) -> list[DBUnit]:
    seen_fids = set()
    deduped = []
    for u in units:
        if u.franchisee_id not in seen_fids:
            seen_fids.add(u.franchisee_id)
            deduped.append(u)
    return deduped


def _has_any_company_match(ctx: MatchContext) -> bool:
    if ctx.company_id_set:
        return True
    return any(s >= ctx.thresholds.company for s in ctx.company_vs_franchisee_scores.values())


def _has_any_contact_match(ctx: MatchContext) -> bool:
    if ctx.contact_id_set:
        return True
    return any(s >= ctx.thresholds.contact for s in ctx.contact_vs_franchisee_scores.values())


def _co_fr_match(ctx: MatchContext, u: DBUnit) -> bool:
    return ctx.company_vs_franchisee_scores.get(u.match_key, 0) >= ctx.thresholds.company


def _ct_fr_match(ctx: MatchContext, u: DBUnit) -> bool:
    return ctx.contact_vs_franchisee_scores.get(u.match_key, 0) >= ctx.thresholds.contact


# ── Decision Matrix Rules (1 to 45) ──────────────────────────────────────────

# Rule 1
def rule_1_addr_co_fr_mismatch_blank_contact(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 1 — Addr + company match, franchisee differs, contact blank."""
    if not ctx.addr_matches or not ctx.incoming.company or ctx.incoming.contacts:
        return None
    hits = [
        u for u in ctx.addr_matches 
        if u.match_key in ctx.company_id_set 
        and u.match_key not in ctx.franchisee_id_set 
        and not _co_fr_match(ctx, u)
        and not u.contact 
        and not _ct_fr_match(ctx, u)
    ]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "1_addr_co_fr_mismatch_blank_contact",
        "Rule: (1) Addr + company match, franchisee differs, contact blank — update unit",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )
# Rule 2
def rule_2_addr_co_fr_blank_contact(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 2 — Addr + company + franchisee match, contact blank."""
    if not ctx.addr_matches or not ctx.incoming.company or ctx.incoming.contacts:
        return None
    hits = [
        u for u in ctx.addr_matches 
        if u.unit_company 
        and u.match_key in ctx.company_id_set 
        and (u.match_key in ctx.franchisee_id_set or _co_fr_match(ctx, u)) 
        and not u.contact 
        and not _ct_fr_match(ctx, u)
    ]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "2_addr_co_fr_blank_contact",
        "Rule: (2) Addr + company + franchisee match, contact blank — update without contact change",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )
# Rule 3
def rule_3_addr_blank_db_co_fr_match_blank_contact(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 3 — Addr match, DB company blank, franchisee matches, contact blank."""
    if not ctx.addr_matches or not ctx.incoming.company or ctx.incoming.contacts:
        return None
    hits = [
        u for u in ctx.addr_matches 
        if not u.unit_company 
        and (u.match_key in ctx.franchisee_id_set or _co_fr_match(ctx, u)) 
        and not u.contact 
        and not _ct_fr_match(ctx, u)
    ]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "3_addr_blank_db_co_fr_match_blank_contact",
        "Rule: (3) Addr match, DB company blank, franchisee matches, contact blank",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )
# Rule 4
def rule_4_addr_co_different_franchisee_populated_db(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 4 — Addr matches FID-A, company matches franchisee FID-B (DB populated)."""
    if not ctx.addr_matches or not ctx.incoming.company:
        return None
    u_addr = ctx.addr_matches[0]
    fid_a = u_addr.franchisee_id
    if not fid_a:
        return None
    cands_b = [u for u in ctx.db if u.franchisee_id and u.franchisee_id != fid_a and u.match_key in ctx.company_id_set]
    if not cands_b:
        return None
    matching_fids = {u.franchisee_id for u in cands_b if u.franchisee_id}
    is_multi = len(matching_fids) > 1
    if is_multi:
        # Multiple distinct franchisees matched on company name — all are already
        # above the company threshold (cands_b is filtered via ctx.company_id_set),
        # so pick the single highest-scoring one as the transfer target instead of
        # leaving it unresolved. Still flagged for human review below.
        best = max(
            cands_b,
            key=lambda u: max(
                ctx.unit_company_scores.get(u.match_key, 0),
                ctx.franchisee_company_scores.get(u.match_key, 0),
            ),
        )
        matched_fid = best.franchisee_id
    else:
        matched_fid = cands_b[0].franchisee_id
    return _result(
        "4_addr_co_different_franchisee_populated_db",
        "Rule: (4) Addr matches FID-A, company matches FID-B — transfer franchisee",
        Outcome.EXISTING_UNIT_NEW_FRANCHISEE, ctx,
        matched_unit=u_addr,
        matched_franchisee_id=matched_fid,
        candidate_units=[u_addr] + cands_b,
        actions=[A.TRANSFER_UNIT, A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
        needs_human_review=is_multi,
    )

# Rule 5
def rule_5_addr_match_all_miss_new_franchisee(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 5 — Addr match, company present, all franchisee/contact signals miss across DB."""
    if not ctx.incoming.company or not ctx.addr_matches:
        return None
    if _has_any_company_match(ctx) or _has_any_contact_match(ctx):
        return None
    u = ctx.addr_matches[0]
    if ctx.incoming.contacts or u.contact:
        return None
    return _result(
        "5_addr_match_all_miss_new_franchisee",
        "Rule: (5) Addr match, company present, all franchisee signals miss, no contacts — transfer unit to new franchisee",
        Outcome.EXISTING_UNIT_NEW_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.TRANSFER_UNIT, A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )
# Rule 6
def rule_6_addr_co_fr_mismatch_db_contact(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 6 — Addr + company match, franchisee differs, DB has contact, incoming blank."""
    if not ctx.addr_matches or not ctx.incoming.company or ctx.incoming.contacts:
        return None
    hits = [
        u for u in ctx.addr_matches 
        if u.match_key in ctx.company_id_set 
        and u.match_key not in ctx.franchisee_id_set 
        and not _co_fr_match(ctx, u)
        and u.contact 
        and not _ct_fr_match(ctx, u)
    ]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "6_addr_co_fr_mismatch_db_contact",
        "Rule: (6) Addr + company match, franchisee differs, DB has contact, incoming blank — update unit, keep contact",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )
# Rule 7
def rule_7_addr_co_fr_db_contact_incoming_blank(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 7 — Addr + company + franchisee match, keep existing DB contact."""
    if not ctx.addr_matches or not ctx.incoming.company or ctx.incoming.contacts:
        return None
    hits = [
        u for u in ctx.addr_matches 
        if u.unit_company 
        and u.match_key in ctx.company_id_set 
        and (u.match_key in ctx.franchisee_id_set or _co_fr_match(ctx, u)) 
        and u.contact
    ]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "7_addr_co_fr_db_contact_incoming_blank",
        "Rule: (7) Addr + company + franchisee match, keep existing DB contact",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )
# Rule 8
def rule_8_addr_blank_db_co_fr_match_db_contact(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 8 — Addr match, DB company blank, franchisee matches, DB has contact."""
    if not ctx.addr_matches or not ctx.incoming.company or ctx.incoming.contacts:
        return None
    hits = [
        u for u in ctx.addr_matches 
        if not u.unit_company 
        and (u.match_key in ctx.franchisee_id_set or _co_fr_match(ctx, u)) 
        and u.contact
    ]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "8_addr_blank_db_co_fr_match_db_contact",
        "Rule: (8) Addr match, DB company blank, franchisee matches, DB has contact",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )
# Rule 9
def rule_9_addr_fr_different_db(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 9 — Addr matches FID-A, company matches franchisee FID-B."""
    if not ctx.addr_matches or not ctx.incoming.company:
        return None
# Rule 9
def rule_9_addr_fr_different_db(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 9 — Addr matches FID-A, company matches franchisee FID-B."""
    if not ctx.addr_matches or not ctx.incoming.company:
        return None
    u_addr = ctx.addr_matches[0]
    if u_addr.match_key in ctx.company_id_set or _co_fr_match(ctx, u_addr):
        return None
    fid_a = u_addr.franchisee_id
    cands_b = [u for u in ctx.db if u.franchisee_id and u.franchisee_id != fid_a and u.match_key in ctx.company_id_set]
    if not cands_b:
        return None
    matching_fids = {u.franchisee_id for u in cands_b if u.franchisee_id}
    is_multi = len(matching_fids) > 1
    cands_b.sort(
        key=lambda u: max(
            ctx.unit_company_scores.get(u.match_key, 0),
            ctx.franchisee_company_scores.get(u.match_key, 0),
            ctx.contact_scores.get(u.match_key, 0),
        ),
        reverse=True,
    )
    matched_fid = cands_b[0].franchisee_id
    return _result(
        "9_addr_fr_different_db",
        "Rule: (9) Addr matches FID-A, company matches franchisee FID-B — transfer franchisee",
        Outcome.EXISTING_UNIT_NEW_FRANCHISEE, ctx,
        matched_unit=u_addr,
        matched_franchisee_id=matched_fid,
        candidate_units=[u_addr] + cands_b,
        actions=[A.TRANSFER_UNIT, A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
        needs_human_review=is_multi,
    )

# Rule 10
def rule_10_addr_co_different_franchisee_blank_db_company(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 10 — Addr matches unpopulated unit FID-A, company matches franchisee FID-B."""
    if not ctx.addr_matches or not ctx.incoming.company:
        return None
    u_addr = ctx.addr_matches[0]
    if u_addr.unit_company or u_addr.franchisee_company:
        return None
    cands_b = [u for u in ctx.db if u.franchisee_id and u.franchisee_id != u_addr.franchisee_id and u.match_key in ctx.company_id_set]
    if not cands_b:
        return None
    matching_fids = {u.franchisee_id for u in cands_b if u.franchisee_id}
    is_multi = len(matching_fids) > 1
    cands_b.sort(
        key=lambda u: max(
            ctx.unit_company_scores.get(u.match_key, 0),
            ctx.franchisee_company_scores.get(u.match_key, 0),
            ctx.contact_scores.get(u.match_key, 0),
        ),
        reverse=True,
    )
    matched_fid = cands_b[0].franchisee_id
    return _result(
        "10_addr_co_different_franchisee_blank_db_company",
        "Rule: (10) Addr matches unpopulated unit FID-A, company matches franchisee FID-B — transfer franchisee",
        Outcome.EXISTING_UNIT_NEW_FRANCHISEE, ctx,
        matched_unit=u_addr,
        matched_franchisee_id=matched_fid,
        candidate_units=[u_addr] + cands_b,
        actions=[A.TRANSFER_UNIT, A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
        needs_human_review=is_multi,
    )

# Rule 11
def rule_11_addr_match_all_miss_populated_db_co(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 11 — Addr match, populated DB company, all franchisee signals miss, DB contact present."""
    if not ctx.incoming.company or ctx.company_matches or ctx.franchisee_matches or not ctx.addr_matches:
        return None
    u = ctx.addr_matches[0]
    if not u.unit_company or ctx.incoming.contacts or not u.contact:
        return None
    return _result(
        "11_addr_match_all_miss_populated_db_co",
        "Rule: (11) Addr match, populated DB company, all franchisee signals miss, DB contact present — transfer unit to new franchisee",
        Outcome.EXISTING_UNIT_NEW_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.TRANSFER_UNIT, A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )

# Rule 12
def rule_12_addr_match_all_miss_blank_db_co(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 12 — Addr match, blank DB company, all franchisee signals miss, DB contact present."""
    if not ctx.incoming.company or ctx.company_matches or ctx.franchisee_matches or not ctx.addr_matches:
        return None
    u = ctx.addr_matches[0]
    if u.unit_company or ctx.incoming.contacts or not u.contact:
        return None
    return _result(
        "12_addr_match_all_miss_blank_db_co",
        "Rule: (12) Addr match, blank DB company, all franchisee signals miss, DB contact present — transfer unit to new franchisee",
        Outcome.EXISTING_UNIT_NEW_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.TRANSFER_UNIT, A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )

# Rule 13
def rule_13_addr_fr_contact_different_records(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 13 — Address matches Candidate #1, but Contact/Contact-to-Franchisee matches Candidate #2."""
    if not ctx.addr_matches or not ctx.incoming.contacts:
        return None
    u_addr = ctx.addr_matches[0]
    fid_a = u_addr.franchisee_id
    if not fid_a:
        return None
    if u_addr.match_key in ctx.contact_id_set or ctx.contact_vs_franchisee_scores.get(u_addr.match_key, 0) >= ctx.thresholds.contact:
        return None
    cands_c = [
        u for u in ctx.db 
        if u.franchisee_id and u.franchisee_id != fid_a 
        and (u.match_key in ctx.contact_id_set or ctx.contact_vs_franchisee_scores.get(u.match_key, 0) >= ctx.thresholds.contact)
    ]
    if not cands_c:
        return None
    matching_fids = {u.franchisee_id for u in cands_c if u.franchisee_id}
    is_multi = len(matching_fids) > 1
    cands_c.sort(
        key=lambda u: max(
            ctx.contact_scores.get(u.match_key, 0),
            ctx.contact_vs_franchisee_scores.get(u.match_key, 0),
            ctx.unit_company_scores.get(u.match_key, 0),
            ctx.franchisee_company_scores.get(u.match_key, 0),
        ),
        reverse=True,
    )
    matched_fid = cands_c[0].franchisee_id
    return _result(
        "13_addr_fr_contact_different_records",
        "Rule: (13) Address matches Candidate #1, but Contact matches Candidate #2 — transfer franchisee",
        Outcome.EXISTING_UNIT_NEW_FRANCHISEE, ctx,
        matched_unit=u_addr,
        matched_franchisee_id=matched_fid,
        candidate_units=[u_addr] + cands_c,
        actions=[A.TRANSFER_UNIT, A.OVERWRITE_ADDRESS, A.OVERWRITE_CONTACT, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
        needs_human_review=is_multi,
    )

# Rule 14
def rule_14_no_addr_co_fr_match(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 14 — No addr match, company + franchisee match."""
    if ctx.addr_matches or not ctx.incoming.company:
        return None
    hits = [u for u in ctx.db if u.match_key in ctx.company_id_set and u.match_key in ctx.franchisee_id_set]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "14_no_addr_co_fr_match",
        "Rule: (14) No addr match, company + franchisee match — create new unit under existing franchisee",
        Outcome.NEW_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        matched_franchisee_id=u.franchisee_id,
        actions=["create new unit record at incoming address", "link unit to existing franchisee"],
    )

# Rule 15
def rule_15_no_addr_co_match_fr_no_match(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 15 — No addr match, company match, franchisee mismatch."""
    if ctx.addr_matches or not ctx.incoming.company:
        return None
    if _has_any_contact_match(ctx):
        return None
    hits = [
        u for u in ctx.db 
        if u.match_key in ctx.company_id_set 
        and not _co_fr_match(ctx, u)
        and u.match_key not in ctx.franchisee_id_set
    ]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "15_no_addr_co_match_fr_no_match",
        "Rule: (15) No addr match, company match, franchisee mismatch — create new unit under existing franchisee",
        Outcome.NEW_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        matched_franchisee_id=u.franchisee_id,
        actions=["create new unit record at incoming address", "link unit to company-matched franchisee"],
    )
# Rule 16
def rule_16_no_addr_co_contact_diff_franchisee(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 16 — No addr match, company matches FID-A, contact matches FID-B."""
    if ctx.addr_matches or not ctx.incoming.company or not ctx.incoming.contacts:
        return None
    cands_co = [u for u in ctx.db if u.match_key in ctx.company_id_set]
    cands_ct = [u for u in ctx.db if u.match_key in ctx.contact_id_set]
    if not cands_co or not cands_ct:
        return None
    u_co = cands_co[0]
    u_ct = cands_ct[0]
    if u_co.franchisee_id == u_ct.franchisee_id:
        return None
    return _result(
        "16_no_addr_co_contact_diff_franchisee",
        "Rule: (16) No addr match, company matches FID-A, contact matches FID-B — create unit under FID-A, append contact",
        Outcome.NEW_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u_co,
        matched_franchisee_id=u_co.franchisee_id,
        candidate_units=[u_co, u_ct],
        actions=["create new unit record at incoming address", "link unit to company-matched franchisee", "add contact"],
    )

# Rule 17
def rule_17_no_match_any_field(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 17 — No match on any field (company present)."""
    if ctx.addr_matches or _has_any_company_match(ctx) or _has_any_contact_match(ctx):
        return None
    if not ctx.incoming.company:
        return None
    return _result(
        "17_no_match_any_field",
        "Rule: (17) No match on any field (company present) — new unit + new franchisee",
        Outcome.NEW_UNIT_NEW_FRANCHISEE, ctx,
        actions=["create new franchisee record from incoming company/contact", "create new unit record at incoming address", "link unit to new franchisee"],
    )
# Rule 18
def rule_18_no_addr_no_co_fr_match(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 18 — No addr match, company blank, franchisee match."""
    if ctx.addr_matches or ctx.incoming.company:
        return None
    if _has_any_contact_match(ctx):
        return None
    hits = [u for u in ctx.db if u.match_key in ctx.franchisee_id_set or _co_fr_match(ctx, u)]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "18_no_addr_no_co_fr_match",
        "Rule: (18) No addr match, company blank, franchisee match — create new unit under franchisee",
        Outcome.NEW_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        matched_franchisee_id=u.franchisee_id,
        actions=["create new unit record at incoming address", "link unit to franchisee"],
    )
# Rule 19
def rule_19_addr_contact_match_no_co_fr_miss(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 19 — Addr + contact match, incoming contact equals DB franchisee name."""
    if not ctx.addr_matches or ctx.incoming.company or not ctx.incoming.contacts:
        return None
    hits = [u for u in ctx.addr_matches if u.franchisee_company and ctx.contact_vs_franchisee_scores.get(u.match_key, 0) >= ctx.thresholds.contact]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "19_addr_contact_match_no_co_fr_miss",
        "Rule: (19) Addr + contact match, incoming contact equals DB franchisee name",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_CONTACT, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )

# Rule 20
def rule_20_addr_match_multiple_name_matches(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 20 — Addr match, contact matches multiple DB franchisees."""
    if not ctx.addr_matches or not ctx.incoming.contacts:
        return None
    u_addr = ctx.addr_matches[0]
    if u_addr.match_key in ctx.contact_id_set or ctx.contact_vs_franchisee_scores.get(u_addr.match_key, 0) >= ctx.thresholds.contact:
        return None
    cands = [u for u in ctx.db if u.match_key in ctx.contact_id_set and u.franchisee_id]
    matching_fids = {u.franchisee_id for u in cands if u.franchisee_id}
    if not matching_fids:
        return None
    is_multi = len(matching_fids) > 1
    cands.sort(
        key=lambda u: max(
            ctx.contact_scores.get(u.match_key, 0),
            ctx.contact_vs_franchisee_scores.get(u.match_key, 0),
        ),
        reverse=True,
    )
    matched_fid = cands[0].franchisee_id
    return _result(
        "20_addr_match_multiple_name_matches",
        "Rule: (20) Addr match, contact matches DB franchisee(s) — transfer franchisee",
        Outcome.EXISTING_UNIT_NEW_FRANCHISEE, ctx,
        matched_unit=u_addr,
        matched_franchisee_id=matched_fid,
        candidate_units=[u_addr] + cands,
        actions=[A.TRANSFER_UNIT, A.OVERWRITE_ADDRESS, A.OVERWRITE_CONTACT, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
        needs_human_review=is_multi,
    )

# Rule 21
def rule_21_addr_no_co_all_miss_review(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 21 — Addr match, no company, contact person mismatch across all candidates."""
    if not ctx.addr_matches or ctx.incoming.company or not ctx.incoming.contacts:
        return None

    thresh_contact = ctx.thresholds.contact
    thresh_company = ctx.thresholds.company

    # Check franchisee signal matches across ctx.db following Rule 50 logic
    fr_candidates = []
    _seen_keys = set()
    for u in ctx.db:
        mk = u.match_key
        s_ct_ct = ctx.contact_scores.get(mk, 0)
        s_ct_fr = ctx.contact_vs_franchisee_scores.get(mk, 0)
        s_co_co = getattr(ctx, "unit_company_scores", {}).get(mk, 0)
        s_co_fr = getattr(ctx, "franchisee_company_scores", {}).get(mk, 0)

        is_fr_match = (
            mk in ctx.contact_id_set
            or mk in ctx.company_id_set
            or s_ct_ct >= thresh_contact
            or s_ct_fr >= thresh_contact
            or s_co_co >= thresh_company
            or s_co_fr >= thresh_company
            or mk in getattr(ctx, "hq_phone_set", ())
        )

        if is_fr_match and u.franchisee_id and mk not in _seen_keys:
            _seen_keys.add(mk)
            fr_candidates.append(u)

    u_addr = ctx.addr_matches[0]

    if fr_candidates:
        fr_candidates.sort(
            key=lambda u: max(
                ctx.contact_scores.get(u.match_key, 0),
                ctx.contact_vs_franchisee_scores.get(u.match_key, 0),
            ),
            reverse=True,
        )
        u_fr = fr_candidates[0]
        addr_fids = {cand.franchisee_id for cand in ctx.addr_matches if cand.franchisee_id}
        fr_fids = {cand.franchisee_id for cand in fr_candidates if cand.franchisee_id}

        if addr_fids & fr_fids:
            outcome = Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE
            matched_fid = u_fr.franchisee_id
        else:
            outcome = Outcome.EXISTING_UNIT_NEW_FRANCHISEE
            matched_fid = u_fr.franchisee_id

        is_multi = len(fr_fids) > 1
        cands = list(ctx.addr_matches)
        for u in fr_candidates:
            if u.match_key not in {x.match_key for x in cands}:
                cands.append(u)

        return _result(
            "21_addr_no_co_all_miss_review",
            "Rule: (21) Addr match, no company, franchisee signal matched — transfer franchisee",
            outcome, ctx,
            matched_unit=u_addr,
            matched_franchisee_id=matched_fid,
            candidate_units=cands,
            actions=[A.TRANSFER_UNIT, A.OVERWRITE_ADDRESS, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
            needs_human_review=is_multi,
        )
    else:
        # NO franchisee signal matches anywhere in DB -> New Franchisee at existing unit!
        hits = [u for u in ctx.addr_matches if u.match_key not in ctx.contact_id_set and ctx.contact_vs_franchisee_scores.get(u.match_key, 0) < ctx.thresholds.contact]
        if not hits:
            return None
        matching_fids = {cand.franchisee_id for cand in ctx.addr_matches if cand.franchisee_id}
        is_multi = len(matching_fids) > 1

        return _result(
            "21_addr_no_co_all_miss_review",
            "Rule: (21) Addr match, no company, no franchisee signal match — existing unit, new franchisee",
            Outcome.EXISTING_UNIT_NEW_FRANCHISEE, ctx,
            matched_unit=u_addr,
            matched_franchisee_id=None,  # New Franchisee! (No existing franchisee selected)
            candidate_units=ctx.addr_matches,
            actions=[A.TRANSFER_UNIT, A.OVERWRITE_ADDRESS, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
            needs_human_review=is_multi,
        )

# Rule 22
def rule_22_addr_no_co_all_miss_populated_db_co_review(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 22 — Addr match, no incoming company, populated DB company, contact mismatch across all candidates."""
    if not ctx.addr_matches or ctx.incoming.company or not ctx.incoming.contacts:
        return None

    thresh_contact = ctx.thresholds.contact
    thresh_company = ctx.thresholds.company

    # Check franchisee signal matches across ctx.db following Rule 50 logic
    fr_candidates = []
    _seen_keys = set()
    for u in ctx.db:
        mk = u.match_key
        s_ct_ct = ctx.contact_scores.get(mk, 0)
        s_ct_fr = ctx.contact_vs_franchisee_scores.get(mk, 0)
        s_co_co = getattr(ctx, "unit_company_scores", {}).get(mk, 0)
        s_co_fr = getattr(ctx, "franchisee_company_scores", {}).get(mk, 0)

        is_fr_match = (
            mk in ctx.contact_id_set
            or mk in ctx.company_id_set
            or s_ct_ct >= thresh_contact
            or s_ct_fr >= thresh_contact
            or s_co_co >= thresh_company
            or s_co_fr >= thresh_company
            or mk in getattr(ctx, "hq_phone_set", ())
        )

        if is_fr_match and u.franchisee_id and mk not in _seen_keys:
            _seen_keys.add(mk)
            fr_candidates.append(u)

    u_addr = ctx.addr_matches[0]

    if fr_candidates:
        fr_candidates.sort(
            key=lambda u: max(
                ctx.contact_scores.get(u.match_key, 0),
                ctx.contact_vs_franchisee_scores.get(u.match_key, 0),
            ),
            reverse=True,
        )
        u_fr = fr_candidates[0]
        addr_fids = {cand.franchisee_id for cand in ctx.addr_matches if cand.franchisee_id}
        fr_fids = {cand.franchisee_id for cand in fr_candidates if cand.franchisee_id}

        if addr_fids & fr_fids:
            outcome = Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE
            matched_fid = u_fr.franchisee_id
        else:
            outcome = Outcome.EXISTING_UNIT_NEW_FRANCHISEE
            matched_fid = u_fr.franchisee_id

        is_multi = len(fr_fids) > 1
        cands = list(ctx.addr_matches)
        for u in fr_candidates:
            if u.match_key not in {x.match_key for x in cands}:
                cands.append(u)

        return _result(
            "22_addr_no_co_all_miss_populated_db_co_review",
            "Rule: (22) Addr match, no incoming company, populated DB company, franchisee signal matched — transfer franchisee",
            outcome, ctx,
            matched_unit=u_addr,
            matched_franchisee_id=matched_fid,
            candidate_units=cands,
            actions=[A.TRANSFER_UNIT, A.OVERWRITE_ADDRESS, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
            needs_human_review=is_multi,
        )
    else:
        # NO franchisee signal matches anywhere in DB -> New Franchisee at existing unit!
        hits = [
            u for u in ctx.addr_matches 
            if u.unit_company 
            and u.match_key not in ctx.contact_id_set 
            and ctx.contact_vs_franchisee_scores.get(u.match_key, 0) < ctx.thresholds.contact
        ]
        if not hits:
            return None
        matching_fids = {cand.franchisee_id for cand in ctx.addr_matches if cand.franchisee_id}
        is_multi = len(matching_fids) > 1

        return _result(
            "22_addr_no_co_all_miss_populated_db_co_review",
            "Rule: (22) Addr match, no incoming company, populated DB company, no franchisee signal match — existing unit, new franchisee",
            Outcome.EXISTING_UNIT_NEW_FRANCHISEE, ctx,
            matched_unit=u_addr,
            matched_franchisee_id=None,  # New Franchisee! (No existing franchisee selected)
            candidate_units=ctx.addr_matches,
            actions=[A.TRANSFER_UNIT, A.OVERWRITE_ADDRESS, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
            needs_human_review=is_multi,
        )

# Rule 23
def rule_23_addr_contact_match_db_co_populated(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 23 — Addr + contact match, DB company populated."""
    if not ctx.addr_matches or ctx.incoming.company or not ctx.incoming.contacts:
        return None
    hits = [u for u in ctx.addr_matches if u.unit_company and u.match_key in ctx.contact_id_set]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "23_addr_contact_match_db_co_populated",
        "Rule: (23) Addr + contact match, DB company populated — update unit",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_CONTACT, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )

# Rule 24
def rule_24_addr_contact_match_db_co_blank(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 24 — Addr + contact match, DB company blank."""
    if not ctx.addr_matches or ctx.incoming.company or not ctx.incoming.contacts:
        return None
    hits = [u for u in ctx.addr_matches if not u.unit_company and u.match_key in ctx.contact_id_set]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "24_addr_contact_match_db_co_blank",
        "Rule: (24) Addr + contact match, DB company blank — update unit",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_CONTACT, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )

# Rule 25
def rule_25_addr_no_co_all_miss_blank_db_co_review(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 25 — Addr match, no incoming company, blank DB company."""
    if not ctx.addr_matches or ctx.incoming.company or not ctx.incoming.contacts:
        return None

    thresh_contact = ctx.thresholds.contact
    thresh_company = ctx.thresholds.company

    # Check franchisee signal matches across ctx.db following Rule 50 logic
    fr_candidates = []
    _seen_keys = set()
    for u in ctx.db:
        mk = u.match_key
        s_ct_ct = ctx.contact_scores.get(mk, 0)
        s_ct_fr = ctx.contact_vs_franchisee_scores.get(mk, 0)
        s_co_co = getattr(ctx, "unit_company_scores", {}).get(mk, 0)
        s_co_fr = getattr(ctx, "franchisee_company_scores", {}).get(mk, 0)

        is_fr_match = (
            mk in ctx.contact_id_set
            or mk in ctx.company_id_set
            or s_ct_ct >= thresh_contact
            or s_ct_fr >= thresh_contact
            or s_co_co >= thresh_company
            or s_co_fr >= thresh_company
            or mk in getattr(ctx, "hq_phone_set", ())
        )

        if is_fr_match and u.franchisee_id and mk not in _seen_keys:
            _seen_keys.add(mk)
            fr_candidates.append(u)

    u_addr = ctx.addr_matches[0]

    if fr_candidates:
        # Franchisee signal matched candidate in DB -> Transfer Franchisee to matched candidate
        fr_candidates.sort(
            key=lambda u: max(
                ctx.contact_scores.get(u.match_key, 0),
                ctx.contact_vs_franchisee_scores.get(u.match_key, 0),
            ),
            reverse=True,
        )
        u_fr = fr_candidates[0]
        addr_fids = {cand.franchisee_id for cand in ctx.addr_matches if cand.franchisee_id}
        fr_fids = {cand.franchisee_id for cand in fr_candidates if cand.franchisee_id}

        if addr_fids & fr_fids:
            outcome = Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE
            matched_fid = u_fr.franchisee_id
        else:
            outcome = Outcome.EXISTING_UNIT_NEW_FRANCHISEE
            matched_fid = u_fr.franchisee_id

        fr_fids_all = {u.franchisee_id for u in fr_candidates if u.franchisee_id}
        is_multi = len(fr_fids_all) > 1
        cands = list(ctx.addr_matches)
        for u in fr_candidates:
            if u.match_key not in {x.match_key for x in cands}:
                cands.append(u)

        return _result(
            "25_addr_no_co_all_miss_blank_db_co_review",
            "Rule: (25) Addr match, no incoming company, franchisee signal matched — transfer franchisee",
            outcome, ctx,
            matched_unit=u_addr,
            matched_franchisee_id=matched_fid,
            candidate_units=cands,
            actions=[A.TRANSFER_UNIT, A.OVERWRITE_ADDRESS, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
            needs_human_review=is_multi,
        )
    else:
        # NO franchisee signal matches anywhere in DB -> New Franchisee at existing unit!
        matching_fids = {cand.franchisee_id for cand in ctx.addr_matches if cand.franchisee_id}
        is_multi = len(matching_fids) > 1

        return _result(
            "25_addr_no_co_all_miss_blank_db_co_review",
            "Rule: (25) Addr match, no incoming company, no franchisee signal match — existing unit, new franchisee",
            Outcome.EXISTING_UNIT_NEW_FRANCHISEE, ctx,
            matched_unit=u_addr,
            matched_franchisee_id=None,  # New Franchisee! (No existing franchisee selected)
            candidate_units=ctx.addr_matches,
            actions=[A.TRANSFER_UNIT, A.OVERWRITE_ADDRESS, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
            needs_human_review=is_multi,
        )

# Rule 26
def rule_26_addr_contact_match_fr_mismatch(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 26 — Addr + contact match, DB franchisee present but contact differs."""
    if not ctx.addr_matches or ctx.incoming.company or not ctx.incoming.contacts:
        return None
    hits = [u for u in ctx.addr_matches if u.franchisee_company and u.match_key in ctx.contact_id_set and ctx.contact_vs_franchisee_scores.get(u.match_key, 0) < ctx.thresholds.contact]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "26_addr_contact_match_fr_mismatch",
        "Rule: (26) Addr + contact match, DB franchisee present but contact differs",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_CONTACT, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )

# Rule 27
def rule_27_no_addr_no_co_no_fr_contact_match(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 27 — No addr match, company blank, contact match."""
    if ctx.addr_matches or ctx.incoming.company or not ctx.incoming.contacts:
        return None
    hits = [u for u in ctx.db if u.match_key in ctx.contact_id_set or _ct_fr_match(ctx, u)]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "27_no_addr_no_co_no_fr_contact_match",
        "Rule: (27) No addr match, company blank, contact match — create new unit under contact-matched franchisee",
        Outcome.NEW_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        matched_franchisee_id=u.franchisee_id,
        actions=["create new unit record at incoming address", "link unit to contact-matched franchisee"],
    )
# Rule 28
def rule_28_no_match_any_field_no_co(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 28 — No match on any field (incoming company blank)."""
    if ctx.addr_matches or _has_any_company_match(ctx) or _has_any_contact_match(ctx):
        return None
    if ctx.incoming.company:
        return None
    return _result(
        "28_no_match_any_field_no_co",
        "Rule: (28) No match on any field (incoming company blank) — new unit + new franchisee",
        Outcome.NEW_UNIT_NEW_FRANCHISEE, ctx,
        actions=["create new franchisee record from incoming contact", "create new unit record at incoming address", "link unit to new franchisee"],
    )
# Rule 29
def rule_29_addr_contact_match_db_co_differs(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 29 — Addr + contact match, DB company differs."""
    if not ctx.addr_matches or not ctx.incoming.contacts:
        return None
    hits = [u for u in ctx.addr_matches if u.unit_company and u.match_key in ctx.contact_id_set and u.match_key not in ctx.company_id_set]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "29_addr_contact_match_db_co_differs",
        "Rule: (29) Addr + contact match, DB company differs — do NOT overwrite company name",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_CONTACT, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )

# Rule 30
def rule_30_all_fields_match_single_contact(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 30 — All fields match (single incoming contact)."""
    if not ctx.addr_matches or not ctx.incoming.company or not ctx.incoming.contacts or len(ctx.incoming.contacts) != 1:
        return None
    hits = [u for u in ctx.addr_matches if u.match_key in ctx.company_id_set and u.match_key in ctx.franchisee_id_set and u.match_key in ctx.contact_id_set]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "30_all_fields_match_single_contact",
        "Rule: (30) All fields match — full unit update",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.OVERWRITE_CONTACT, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )

# Rule 31
def rule_31_all_fields_match_multi_contact(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 31 — All fields match, multiple incoming contacts."""
    if not ctx.addr_matches or not ctx.incoming.company or not ctx.incoming.contacts or len(ctx.incoming.contacts) <= 1:
        return None
    hits = [u for u in ctx.addr_matches if u.match_key in ctx.company_id_set and u.match_key in ctx.franchisee_id_set and u.match_key in ctx.contact_id_set]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "31_all_fields_match_multi_contact",
        "Rule: (31) All fields match, multiple incoming contacts — full update + append extra contacts",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.OVERWRITE_CONTACT, "add extra contacts if incoming has multiple", A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )

# Rule 32
def rule_32_addr_co_contact_match_fr_similar(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 32 — Addr + company + contact match, franchisee name similar."""
    if not ctx.addr_matches or not ctx.incoming.company or not ctx.incoming.contacts:
        return None
    hits = [u for u in ctx.addr_matches if u.match_key in ctx.company_id_set and u.match_key in ctx.contact_id_set and u.match_key not in ctx.franchisee_id_set]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "32_addr_co_contact_match_fr_similar",
        "Rule: (32) Addr + company + contact match, franchisee name similar — update unit",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.OVERWRITE_CONTACT, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )

# Rule 33
def rule_33_addr_co_contact_match_fr_mismatch(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 33 — Addr + company + contact match, franchisee name differs."""
    if not ctx.addr_matches or not ctx.incoming.company or not ctx.incoming.contacts:
        return None
    hits = [u for u in ctx.addr_matches if u.match_key in ctx.company_id_set and u.match_key in ctx.contact_id_set and u.match_key not in ctx.franchisee_id_set]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "33_addr_co_contact_match_fr_mismatch",
        "Rule: (33) Addr + company + contact match, franchisee name differs — update unit",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.OVERWRITE_CONTACT, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )

# Rule 34
def rule_34_addr_blank_db_co_fr_match_new_contact_person(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 34 — Addr match, DB company blank, franchisee matches, new contact."""
    if not ctx.addr_matches or not ctx.incoming.contacts:
        return None
    hits = [u for u in ctx.addr_matches if not u.unit_company and u.match_key in ctx.franchisee_id_set and u.match_key not in ctx.contact_id_set]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "34_addr_blank_db_co_fr_match_new_contact_person",
        "Rule: (34) Addr match, DB company blank, franchisee matches, new contact — append contact",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, "add new contact alongside existing DB contact", A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )

# Rule 35
def rule_35_no_addr_two_franchisees_match(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 35 — Duplicate address units under two franchisees match company."""
    if ctx.addr_matches or not ctx.incoming.company:
        return None
    matching_fids = {u.franchisee_id for u in ctx.db if (u.match_key in ctx.company_id_set or u.match_key in ctx.franchisee_id_set) and u.franchisee_id}
    if not matching_fids:
        return None
    cands = [u for u in ctx.db if u.franchisee_id in matching_fids]
    is_multi = len(matching_fids) > 1
    cands.sort(
        key=lambda u: max(
            ctx.unit_company_scores.get(u.match_key, 0),
            ctx.franchisee_company_scores.get(u.match_key, 0),
            ctx.contact_scores.get(u.match_key, 0),
        ),
        reverse=True,
    )
    matched_fid = cands[0].franchisee_id
    return _result(
        "35_no_addr_two_franchisees_match",
        "Rule: (35) Duplicate address units under two franchisees match company",
        Outcome.NEW_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_franchisee_id=matched_fid,
        candidate_units=cands,
        actions=["create new unit record at incoming address", "link unit to franchisee"],
        needs_human_review=is_multi,
    )

# Rule 36
def rule_36_duplicate_addr_franchisee_matches(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 36 — Duplicate DB units at address, franchisee matches."""
    if not ctx.addr_matches or len(ctx.addr_matches) <= 1:
        return None
    hits = [u for u in ctx.addr_matches if u.match_key in ctx.franchisee_id_set]
    if not hits:
        hits = ctx.addr_matches
    matching_fids = {u.franchisee_id for u in hits if u.franchisee_id}
    is_multi = len(matching_fids) > 1
    hits.sort(
        key=lambda u: max(
            ctx.addr_scores.get(u.match_key, 0),
            ctx.franchisee_company_scores.get(u.match_key, 0),
            ctx.contact_scores.get(u.match_key, 0),
        ),
        reverse=True,
    )
    matched_fid = hits[0].franchisee_id
    outcome = Outcome.EXISTING_UNIT_NEW_FRANCHISEE if is_multi else Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE
    return _result(
        "36_duplicate_addr_franchisee_matches",
        "Rule: (36) Duplicate DB units at address, franchisee matches",
        outcome, ctx,
        matched_unit=hits[0],
        matched_franchisee_id=matched_fid,
        candidate_units=hits,
        actions=[A.OVERWRITE_ADDRESS, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
        needs_human_review=is_multi,
    )

# Rule 37
def rule_37_addr_match_co_present_all_miss(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 37 — Addr match, company present, all franchisee signals miss, contacts present."""
    if not ctx.incoming.company or _has_any_company_match(ctx) or not ctx.addr_matches:
        return None
    if _has_any_contact_match(ctx):
        return None
    u = ctx.addr_matches[0]
    if not ctx.incoming.contacts or not u.contact:
        return None
    return _result(
        "37_addr_match_co_present_all_miss",
        "Rule: (37) Addr match, company present, all franchisee signals miss, contacts present — transfer to new franchisee",
        Outcome.EXISTING_UNIT_NEW_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.TRANSFER_UNIT, A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.ADD_INCOMING_CONTACT, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )
# Rule 38
def rule_38_addr_match_co_present_blank_db_co_all_miss(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 38 — Addr match, DB company blank, all franchisee signals miss, incoming contact present."""
    if not ctx.incoming.company or _has_any_company_match(ctx) or not ctx.addr_matches:
        return None
    if _has_any_contact_match(ctx):
        return None
    u = ctx.addr_matches[0]
    if u.unit_company or not ctx.incoming.contacts or u.contact:
        return None
    return _result(
        "38_addr_match_co_present_blank_db_co_all_miss",
        "Rule: (38) Addr match, DB company blank, all franchisee signals miss, incoming contact present — transfer to new franchisee",
        Outcome.EXISTING_UNIT_NEW_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.TRANSFER_UNIT, A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.ADD_INCOMING_CONTACT, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )
# Rule 39
def rule_39_addr_match_co_present_blank_contact_all_miss(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 39 — Addr match, company present, all franchisee signals miss, contacts blank."""
    if not ctx.incoming.company or _has_any_company_match(ctx) or not ctx.addr_matches:
        return None
    if _has_any_contact_match(ctx):
        return None
    u = ctx.addr_matches[0]
    if ctx.incoming.contacts or u.contact:
        return None
    return _result(
        "39_addr_match_co_present_blank_contact_all_miss",
        "Rule: (39) Addr match, company present, all franchisee signals miss, contacts blank — transfer to new franchisee",
        Outcome.EXISTING_UNIT_NEW_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.TRANSFER_UNIT, A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )
# Rule 40
def rule_40_addr_blank_db_co_fr_match_contact_mismatch(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 40 — Addr match, franchisee matches, new contact person."""
    if not ctx.addr_matches or not ctx.incoming.company or not ctx.incoming.contacts:
        return None
    hits = [u for u in ctx.addr_matches if u.match_key in ctx.franchisee_id_set and u.match_key not in ctx.contact_id_set]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "40_addr_blank_db_co_fr_match_contact_mismatch",
        "Rule: (40) Addr match, franchisee matches, new contact person — append contact",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, "add new contact alongside existing DB contact", A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )

# Rule 41
def rule_41_addr_co_fr_match_contact_new_person(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 41 — Addr + company + franchisee match, new contact person."""
    if not ctx.addr_matches or not ctx.incoming.company or not ctx.incoming.contacts:
        return None
    hits = [u for u in ctx.addr_matches if u.unit_company and u.match_key in ctx.company_id_set and u.match_key in ctx.franchisee_id_set and u.match_key not in ctx.contact_id_set]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "41_addr_co_fr_match_contact_new_person",
        "Rule: (41) Addr + company + franchisee match, new contact person — append contact",
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        actions=[A.OVERWRITE_ADDRESS, A.OVERWRITE_COMPANY, "add new contact alongside existing DB contact", A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
    )

# Rule 42
def rule_42_no_addr_co_match_db_contact_new_person(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 42 — No addr match, company match, new contact."""
    if ctx.addr_matches or not ctx.incoming.company or not ctx.incoming.contacts:
        return None
    hits = [u for u in ctx.db if u.match_key in ctx.company_id_set and u.match_key not in ctx.contact_id_set]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "42_no_addr_co_match_db_contact_new_person",
        "Rule: (42) No addr match, company match, new contact — create unit under franchisee, append contact",
        Outcome.NEW_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        matched_franchisee_id=u.franchisee_id,
        actions=["create new unit record at incoming address", "link unit to franchisee", "add contact"],
    )

# Rule 43
def rule_43_no_addr_co_match_db_blank_contact_new(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 43 — No addr match, company match, DB contact blank."""
    if ctx.addr_matches or not ctx.incoming.company or not ctx.incoming.contacts:
        return None
    hits = [u for u in ctx.db if u.match_key in ctx.company_id_set and not u.contact]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "43_no_addr_co_match_db_blank_contact_new",
        "Rule: (43) No addr match, company match, DB contact blank — create unit under franchisee, set contact",
        Outcome.NEW_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        matched_franchisee_id=u.franchisee_id,
        actions=["create new unit record at incoming address", "link unit to franchisee", "add contact"],
    )

# Rule 44
def rule_44_no_addr_co_match_with_contact_match(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 44 — No addr match, company + contact match."""
    if ctx.addr_matches or not ctx.incoming.company or not ctx.incoming.contacts:
        return None
    hits = [u for u in ctx.db if u.match_key in ctx.company_id_set and u.match_key in ctx.contact_id_set]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "44_no_addr_co_match_with_contact_match",
        "Rule: (44) No addr match, company + contact match — create new unit under franchisee",
        Outcome.NEW_UNIT_EXISTING_FRANCHISEE, ctx,
        matched_unit=u,
        matched_franchisee_id=u.franchisee_id,
        actions=["create new unit record at incoming address", "link unit to franchisee"],
    )

# Rule 45
def rule_45_duplicate_addr_delete_scenario(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 45 — Duplicate address units requiring merge/deletion."""
    if not ctx.addr_matches or len(ctx.addr_matches) <= 1:
        return None
    matching_fids = {u.franchisee_id for u in ctx.addr_matches if u.franchisee_id}
    is_multi = len(matching_fids) > 1
    hits = list(ctx.addr_matches)
    hits.sort(
        key=lambda u: max(
            ctx.addr_scores.get(u.match_key, 0),
            ctx.franchisee_company_scores.get(u.match_key, 0),
            ctx.contact_scores.get(u.match_key, 0),
        ),
        reverse=True,
    )
    matched_fid = hits[0].franchisee_id
    outcome = Outcome.EXISTING_UNIT_NEW_FRANCHISEE if is_multi else Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE
    return _result(
        "45_duplicate_addr_delete_scenario",
        "Rule: (45) Duplicate address units requiring merge/deletion",
        outcome, ctx,
    matched_unit=ctx.addr_matches[0],
        matched_franchisee_id=matched_fid,
        candidate_units=ctx.addr_matches,
        actions=[A.OVERWRITE_ADDRESS, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED],
        needs_human_review=is_multi,
    )


# Rule 50
def rule_50_generic_fallback_resolution(ctx: MatchContext) -> Optional[RuleResult]:
    """Decision Matrix Rule: 50 — Generic fallback resolution for all outcomes using DB thresholds."""
    thresh_contact = ctx.thresholds.contact
    thresh_company = ctx.thresholds.company
    thresh_address = ctx.thresholds.address

    # 1. Address match check against DB address threshold (or pre-computed addr_matches)
    has_addr_match = bool(ctx.addr_matches) or any(
        score >= thresh_address for score in ctx.addr_scores.values()
    )

    # 2. Collect franchisee match candidates across ALL 4 franchisee signals
    fr_candidates = []
    _seen_keys = set()
    for u in ctx.db:
        mk = u.match_key
        s_ct_ct = ctx.contact_scores.get(mk, 0)
        s_ct_fr = ctx.contact_vs_franchisee_scores.get(mk, 0)
        s_co_co = getattr(ctx, "unit_company_scores", {}).get(mk, 0)
        s_co_fr = getattr(ctx, "franchisee_company_scores", {}).get(mk, 0)

        is_fr_match = (
            mk in ctx.contact_id_set
            or mk in ctx.company_id_set
            or s_ct_ct >= thresh_contact
            or s_ct_fr >= thresh_contact
            or s_co_co >= thresh_company
            or s_co_fr >= thresh_company
            or mk in getattr(ctx, "hq_phone_set", ())
        )

        if is_fr_match and u.franchisee_id and mk not in _seen_keys:
            _seen_keys.add(mk)
            fr_candidates.append(u)

    has_fr_match = bool(fr_candidates)
    addr_candidates = list(ctx.addr_matches)

    # Merge address and franchisee candidates for candidate pool
    all_candidates = []
    _merged_keys = set()
    for u in addr_candidates + fr_candidates:
        if u.match_key not in _merged_keys:
            _merged_keys.add(u.match_key)
            all_candidates.append(u)

    # Determine Outcome based on Address match and Franchisee signals match
    if has_addr_match and has_fr_match:
        addr_fids = {u.franchisee_id for u in addr_candidates if u.franchisee_id}
        fr_fids = {u.franchisee_id for u in fr_candidates if u.franchisee_id}
        if addr_fids & fr_fids:
            outcome = Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE
        else:
            # Address matches Candidate #1, but Contact/Company matches Candidate #2 -> Transfer Franchisee
            outcome = Outcome.EXISTING_UNIT_NEW_FRANCHISEE
    elif has_addr_match and not has_fr_match:
        outcome = Outcome.EXISTING_UNIT_NEW_FRANCHISEE
    elif not has_addr_match and has_fr_match:
        outcome = Outcome.NEW_UNIT_EXISTING_FRANCHISEE
    else:
        outcome = Outcome.NEW_UNIT_NEW_FRANCHISEE

    # Determine Candidate Units & Multiplicity
    ref_cands = all_candidates if all_candidates else []

    if outcome == Outcome.EXISTING_UNIT_NEW_FRANCHISEE:
        if fr_candidates:
            fr_fids = {u.franchisee_id for u in fr_candidates if u.franchisee_id}
            is_multi = len(fr_fids) > 1
        else:
            addr_fids = {u.franchisee_id for u in addr_candidates if u.franchisee_id}
            is_multi = len(addr_fids) > 1
    elif outcome == Outcome.NEW_UNIT_EXISTING_FRANCHISEE:
        fr_fids = {u.franchisee_id for u in fr_candidates if u.franchisee_id}
        is_multi = len(fr_fids) > 1
    elif outcome == Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE:
        addr_fids = {u.franchisee_id for u in addr_candidates if u.franchisee_id}
        is_multi = len(addr_fids) > 1
    else:
        is_multi = False

    if ref_cands:
        ref_cands.sort(
            key=lambda u: (
                max(
                    ctx.contact_scores.get(u.match_key, 0),
                    ctx.contact_vs_franchisee_scores.get(u.match_key, 0),
                    getattr(ctx, "unit_company_scores", {}).get(u.match_key, 0),
                    getattr(ctx, "franchisee_company_scores", {}).get(u.match_key, 0),
                ),
                ctx.addr_scores.get(u.match_key, 0),
            ),
            reverse=True,
        )
        if fr_candidates:
            # fr_candidates is built via raw iteration over ctx.db (unsorted) — when
            # multiple franchisee candidates are eligible, pick the single highest-scoring
            # one instead of an arbitrary/first one, mirroring ref_cands' sort key.
            fr_candidates_sorted = sorted(
                fr_candidates,
                key=lambda u: max(
                    ctx.contact_scores.get(u.match_key, 0),
                    ctx.contact_vs_franchisee_scores.get(u.match_key, 0),
                    getattr(ctx, "unit_company_scores", {}).get(u.match_key, 0),
                    getattr(ctx, "franchisee_company_scores", {}).get(u.match_key, 0),
                ),
                reverse=True,
            )
            u_selected = fr_candidates_sorted[0]
        else:
            u_selected = ref_cands[0]
        matched_fid = u_selected.franchisee_id
        matched_unit = ctx.addr_matches[0] if ctx.addr_matches else u_selected
    else:
        matched_unit = None
        matched_fid = None

    return _result(
        "50_generic_fallback_resolution",
        f"Rule: (50) Generic fallback resolution — {outcome.value}",
        outcome, ctx,
        matched_unit=matched_unit,
        matched_franchisee_id=matched_fid,
        candidate_units=ref_cands,
        needs_human_review=is_multi,
    )


# ── Partial Update Rules (cu_*) ───────────────────────────────────────────────

def rule_cu_direct_contact_id(ctx: MatchContext) -> Optional[RuleResult]:
    """Incoming row supplies a contact_id that directly identifies a DB contact."""
    cid = ctx.incoming.contact_id
    if cid is None:
        return None
    hit = next((u for u in ctx.db if getattr(u, "contact_id", None) == cid), None)
    if hit is None:
        return None
    return _result(
        "cu_direct_contact_id",
        "Partial Update: direct contact_id match",
        Outcome.UPDATED_CONTACT, ctx,
        matched_unit=hit,
        actions=["update contact record by contact_id"],
    )


def rule_cu_direct_franchisee_id(ctx: MatchContext) -> Optional[RuleResult]:
    """Incoming row supplies a franchisee_id but no contact_id."""
    fid = ctx.incoming.franchisee_id
    if fid is None or ctx.incoming.contact_id is not None:
        return None
    hits = [u for u in ctx.db if u.franchisee_id == fid]
    if not hits:
        return None
    return _result(
        "cu_direct_franchisee_id",
        "Partial Update: direct franchisee_id match",
        Outcome.NEW_CONTACT, ctx,
        matched_unit=hits[0],
        candidate_units=hits,
        actions=["add new contact under franchisee_id"],
    )


def rule_cu_contact_and_company_match(ctx: MatchContext) -> Optional[RuleResult]:
    """Contact name AND company/franchisee name both match the same DB record."""
    if not ctx.incoming.contacts or not ctx.incoming.company:
        return None
    hits = [u for u in ctx.db if u.match_key in ctx.contact_id_set and (u.match_key in ctx.company_id_set or u.match_key in ctx.franchisee_id_set)]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "cu_contact_and_company_match",
        "Partial Update: contact and company/franchisee match",
        Outcome.EXISTING_CONTACT_UPDATED, ctx,
        matched_unit=u,
        actions=["update existing contact record"],
    )


def rule_cu_contact_name_only_match(ctx: MatchContext) -> Optional[RuleResult]:
    """Contact name matches but no company/franchisee signal."""
    if not ctx.incoming.contacts:
        return None
    hits = [u for u in ctx.db if u.match_key in ctx.contact_id_set]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "cu_contact_name_only_match",
        "Partial Update: contact name match only",
        Outcome.EXISTING_CONTACT_UPDATED, ctx,
        matched_unit=u,
        actions=["update existing contact record"],
    )


def rule_cu_company_match_no_contact(ctx: MatchContext) -> Optional[RuleResult]:
    """Company/franchisee match, no contact (-> new insert)."""
    if not ctx.incoming.company:
        return None
    hits = [u for u in ctx.db if u.match_key in ctx.company_id_set or u.match_key in ctx.franchisee_id_set]
    if not hits:
        return None
    u = hits[0]
    return _result(
        "cu_company_match_no_contact",
        "Partial Update: company match, no contact — add new contact under franchisee",
        Outcome.NEW_CONTACT, ctx,
        matched_unit=u,
        actions=["add new contact under franchisee"],
    )


def rule_cu_addr_match(ctx: MatchContext) -> Optional[RuleResult]:
    """Unit address match (for unit-level field updates)."""
    if not ctx.addr_matches:
        return None
    u = ctx.addr_matches[0]
    return _result(
        "cu_addr_match",
        "Partial Update: unit address match",
        Outcome.UPDATED_PHONE, ctx,
        matched_unit=u,
        actions=["update unit phone/email at address"],
    )


def rule_cu_no_match(ctx: MatchContext) -> Optional[RuleResult]:
    """Absolute fallback for partial updates."""
    return _result(
        "cu_no_match",
        "Partial Update: no match — new contact / new franchisee",
        Outcome.NEW_CONTACT, ctx,
        actions=["create new contact / new franchisee"],
    )


# ── Backward-Compatible Legacy Aliases ───────────────────────────────────────

rule_all_fields_match = rule_30_all_fields_match_single_contact
rule_no_match_any_field = rule_17_no_match_any_field
rule_addr_co_fr_db_contact_incoming_blank = rule_7_addr_co_fr_db_contact_incoming_blank
rule_addr_co_fr_mismatch_blank_contact = rule_1_addr_co_fr_mismatch_blank_contact
rule_addr_co_fr_blank_contact = rule_2_addr_co_fr_blank_contact
rule_addr_co_fr_mismatch_db_contact = rule_6_addr_co_fr_mismatch_db_contact
rule_addr_blank_db_co_fr_match_new_contact_person = rule_34_addr_blank_db_co_fr_match_new_contact_person
rule_addr_blank_db_co_fr_match_db_contact = rule_8_addr_blank_db_co_fr_match_db_contact
rule_addr_blank_db_co_fr_match_blank_contact = rule_3_addr_blank_db_co_fr_match_blank_contact
rule_addr_contact_match_db_co_differs = rule_29_addr_contact_match_db_co_differs
rule_addr_contact_match_no_co_fr_miss = rule_19_addr_contact_match_no_co_fr_miss
rule_addr_contact_match_fr_mismatch = rule_26_addr_contact_match_fr_mismatch
rule_addr_co_contact_match_fr_similar = rule_32_addr_co_contact_match_fr_similar
rule_addr_co_fr_match_contact_new_person = rule_41_addr_co_fr_match_contact_new_person
rule_addr_match_all_miss_new_franchisee = rule_5_addr_match_all_miss_new_franchisee
rule_addr_no_co_all_miss_review = rule_21_addr_no_co_all_miss_review
rule_addr_co_different_franchisee_populated_db = rule_4_addr_co_different_franchisee_populated_db
rule_addr_co_different_franchisee_blank_db_company = rule_10_addr_co_different_franchisee_blank_db_company
rule_addr_fr_different_db = rule_9_addr_fr_different_db
rule_addr_fr_contact_different_records = rule_13_addr_fr_contact_different_records
rule_no_addr_co_fr_match = rule_14_no_addr_co_fr_match
rule_no_addr_co_match_fr_no_match = rule_15_no_addr_co_match_fr_no_match
rule_no_addr_co_contact_diff_franchisee = rule_16_no_addr_co_contact_diff_franchisee
rule_no_addr_no_co_fr_match = rule_18_no_addr_no_co_fr_match
rule_no_addr_no_co_no_fr_contact_match = rule_27_no_addr_no_co_no_fr_contact_match
rule_addr_match_multiple_name_matches = rule_20_addr_match_multiple_name_matches
rule_no_addr_two_franchisees_match = rule_35_no_addr_two_franchisees_match
rule_duplicate_addr_franchisee_matches = rule_36_duplicate_addr_franchisee_matches
rule_duplicate_addr_delete_scenario = rule_45_duplicate_addr_delete_scenario
rule_no_addr_co_match_db_contact_new_person = rule_42_no_addr_co_match_db_contact_new_person
rule_no_addr_co_match_db_blank_contact_new = rule_43_no_addr_co_match_db_blank_contact_new
rule_no_addr_co_match_with_contact_match = rule_44_no_addr_co_match_with_contact_match


# ── AI Signal Evaluation Resolver ──────────────────────────────────────────

def resolve_ai_signal_decision(
    ctx: MatchContext,
    decision: Any,  # AIReviewDecision from ai_reviewer.py
    candidates: list[Any],
) -> RuleResult:
    """
    Consumes signal-by-signal evaluations from AI across all 5 signals:
      1. address_signal
      2. unit_company_signal
      3. franchisee_company_signal
      4. contact_signal
      5. contact_to_franchisee_signal
    Applies Rule 50 decision matrix logic in Python to return a complete RuleResult.
    """


    cand_by_unit_id = {
        getattr(u, 'unit_id', None): u for u in candidates if getattr(u, 'unit_id', None) is not None
    }
    cand_by_fid = {}
    for u in candidates:
        fid = getattr(u, 'franchisee_id', None)
        if fid is not None and fid not in cand_by_fid:
            cand_by_fid[fid] = u

    # 1. Address Signal Analysis
    addr_sig = getattr(decision, "address_signal", None)
    u_co     = getattr(decision, "unit_company_signal", None)
    f_co     = getattr(decision, "franchisee_company_signal", None)
    ct_sig   = getattr(decision, "contact_signal", None)
    ct_fr    = getattr(decision, "contact_to_franchisee_signal", None)

    has_addr_match = False
    matched_unit = None
    if addr_sig and addr_sig.status in ("match", "multi_match"):
        has_addr_match = True
        for uid in addr_sig.matched_ids:
            if uid in cand_by_unit_id:
                matched_unit = cand_by_unit_id[uid]
                break

    if not matched_unit and candidates and has_addr_match:
        matched_unit = candidates[0]

    # 2. Franchisee Signals Analysis (Collect matching franchisee IDs across 4 franchisee signals)
    fr_fids = set()
    fr_signals = [u_co, f_co, ct_sig, ct_fr]

    for sig in fr_signals:
        if sig and sig.status in ("match", "multi_match") and sig.matched_ids:
            for fid in sig.matched_ids:
                if fid is not None:
                    fr_fids.add(fid)

    has_fr_match = bool(fr_fids) or any(
        sig and sig.status in ("match", "multi_match") for sig in fr_signals
    )

    # Selective Override Rule:
    # Preserve deterministic matches from original calculated result before AI review
    orig_res = getattr(ctx, "orig_result", None) or getattr(ctx, "rule_result", None)
    orig_outcome = getattr(orig_res, "outcome", None) if orig_res else None

    if orig_outcome == Outcome.NEW_UNIT_EXISTING_FRANCHISEE and orig_res and getattr(orig_res, "matched_franchisee_id", None) is not None:
        has_fr_match = True
        orig_fid = orig_res.matched_franchisee_id
        if orig_fid not in fr_fids:
            fr_fids.add(orig_fid)

    elif orig_outcome == Outcome.EXISTING_UNIT_NEW_FRANCHISEE and orig_res and getattr(orig_res, "matched_unit", None) is not None:
        has_addr_match = True
        if not matched_unit:
            matched_unit = orig_res.matched_unit

    elif orig_outcome == Outcome.NEW_UNIT_NEW_FRANCHISEE or orig_outcome is None:
        # Both Unit and Franchisee were NEW prior to AI. AI can overwrite both signals based on its evaluation.
        pass

    unique_fr_fids = sorted(list({fid for fid in fr_fids if fid is not None}))
    is_multi_fr = len(unique_fr_fids) > 1

    # 3. Rule 50 Outcome Determination Logic
    if has_addr_match and has_fr_match:
        addr_unit_fid = getattr(matched_unit, 'franchisee_id', None) if matched_unit else None
        if addr_unit_fid is not None and addr_unit_fid in unique_fr_fids:
            outcome = Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE
            matched_fid = addr_unit_fid
        else:
            # Transfer Franchisee: address matches Candidate #1, contact/company matches Candidate #2
            outcome = Outcome.EXISTING_UNIT_NEW_FRANCHISEE
            matched_fid = unique_fr_fids[0] if unique_fr_fids else None
    elif has_addr_match and not has_fr_match:
        outcome = Outcome.EXISTING_UNIT_NEW_FRANCHISEE
        matched_fid = None
    elif not has_addr_match and has_fr_match:
        outcome = Outcome.NEW_UNIT_EXISTING_FRANCHISEE
        matched_fid = unique_fr_fids[0] if unique_fr_fids else None
        matched_unit = None
    else:
        outcome = Outcome.NEW_UNIT_NEW_FRANCHISEE
        matched_fid = None
        matched_unit = None

    addr_matched_ids = getattr(addr_sig, "matched_ids", []) or []
    unique_addr_ids = sorted(list({uid for uid in addr_matched_ids if uid is not None}))
    is_multi_addr = len(unique_addr_ids) > 1
    is_low_conf = getattr(decision, "confidence", "low").lower() == "low"
    has_uncertain_sig = any(
        getattr(sig, "status", None) == "uncertain"
        for sig in [addr_sig, u_co, f_co, ct_sig, ct_fr]
    )

    needs_review = bool(
        is_multi_fr
        or is_multi_addr
        or has_uncertain_sig
    )

    def _sig_tag(s: Any) -> str:
        if not s:
            return "[NO_MATCH]"
        st = str(getattr(s, "status", "no_match") or "no_match").strip().upper()
        if st not in ("MATCH", "NO_MATCH", "MULTI_MATCH", "UNCERTAIN"):
            st = "NO_MATCH"
        return f"[{st}]"

    # Combine signal match descriptions into ai_notes as a clean list
    descriptions = []
    if addr_sig and addr_sig.description:
        descriptions.append(f"Address {_sig_tag(addr_sig)}: {addr_sig.description}")
    if u_co and u_co.description:
        descriptions.append(f"Unit Co {_sig_tag(u_co)}: {u_co.description}")
    if f_co and f_co.description:
        descriptions.append(f"Franchisee Co {_sig_tag(f_co)}: {f_co.description}")
    if ct_sig and ct_sig.description:
        descriptions.append(f"Contact {_sig_tag(ct_sig)}: {ct_sig.description}")
    if ct_fr and ct_fr.description:
        descriptions.append(f"Ct->Fr {_sig_tag(ct_fr)}: {ct_fr.description}")

    summary_reasoning = getattr(decision, "reasoning", "")
    if descriptions:
        notes_str = "\n".join(f"• {d}" for d in descriptions)
    else:
        notes_str = summary_reasoning

    return RuleResult(
        rule_slug="ai_signal_resolution",
        rule_name="AI Signal Evaluation with Rule 50 Resolution",
        outcome=outcome,
        match_pass=MatchPass.FUZZY_NORM,
        matched_unit=matched_unit,
        matched_franchisee_id=matched_fid,
        MatchedFranchiseeId=matched_fid,
        candidate_units=candidates,
        actions=["AI signal-based matching resolution"],
        needs_human_review=needs_review,
        ai_notes=f"[AI Evaluation]\n{notes_str}",
    )
