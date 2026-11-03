"""
app/matching/ai_reviewer.py
────────────────────────────
Pass 4 — AI-based address matching via LiteLLM.

Called only when Passes 1–3 all fail to find an address match but there are
fuzzy candidates above the ai_candidate_min_score threshold.

Returns AIReviewDecision with:
  - matched_unit_id    → AI's best guess (None = no match)
  - franchisee_id      → AI's best guess for franchisee owner (None = no match)
  - outcome_hint       → suggested Outcome enum value
  - confidence         → "high" | "medium" | "low"
  - reasoning          → Bulleted analysis + 1-line summary
  - needs_human_review → True when AI is uncertain or critical rules trigger
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from app.enums import Outcome
from app.core.config import settings
from app.matching.normalizer import normalize_contact, split_contacts

log = logging.getLogger(__name__)

_MAX_TOKENS = 3500

# ── Rate-limit circuit breaker ────────────────────────────────────────────────
# If the API returns too many 429s in quick succession, pause AI calls for a
# cooldown window so the import batch doesn't keep hammering a throttled endpoint.

_AI_RETRY_ATTEMPTS   = 3          # max retries per call before giving up
_AI_RETRY_BASE_DELAY = 2.0        # seconds — first backoff delay
_AI_COOLDOWN_AFTER   = 3          # consecutive 429s before circuit opens
_AI_COOLDOWN_SECONDS = 60         # how long the circuit stays open (seconds)

_rate_limit_hits   = 0            # consecutive 429 counter (module-level)
_circuit_open_until: float = 0.0  # epoch time when circuit closes again


def _is_rate_limit_error(exc: Exception) -> bool:
    """Return True for HTTP 429 / RateLimitError from LiteLLM or raw httpx."""
    name = type(exc).__name__
    if "RateLimit" in name or "rate_limit" in name.lower():
        return True
    # LiteLLM wraps some errors; check status_code attribute
    status = getattr(exc, "status_code", None) or getattr(exc, "response", None)
    if status == 429:
        return True
    if hasattr(status, "status_code") and status.status_code == 429:
        return True
    return False


def _ai_model() -> str:
    return settings.LITELLM_MODEL


def is_ai_configured() -> bool:
    """Return True only when at least one AI API key is present in settings."""
    return bool(settings.AZURE_API_KEY)


def _parse_bool(val: Any, default: bool = True) -> bool:
    """Safely parse boolean values, preventing string 'false' from evaluating to True."""
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() in ("true", "1", "yes", "t")
    return default

from pydantic import BaseModel, Field


class AISignalEvaluationSchema(BaseModel):
    description: str = Field(default="", description="Concise step-by-step explanation of match evaluation FIRST before deciding status")
    status: str = Field(description="Match status based on your description: 'match', 'no_match', 'multi_match', or 'uncertain'")
    matched_ids: list[int] = Field(default_factory=list, description="Matching UnitIds for address signal, or FranchiseeIds for franchisee signals (MUST be [] if status is 'no_match' or 'uncertain')")


class AISignalReviewSchema(BaseModel):
    address_signal: AISignalEvaluationSchema
    unit_company_signal: AISignalEvaluationSchema
    franchisee_company_signal: AISignalEvaluationSchema
    contact_signal: AISignalEvaluationSchema
    contact_to_franchisee_signal: AISignalEvaluationSchema
    confidence: str = Field(description="Confidence level: 'high', 'medium', or 'low'")
    reasoning: str = Field(description="Overall summary reasoning string")
    needs_human_review: bool = Field(description="True if human review is needed")


@dataclass
class AISignalResult:
    status: str = "no_match"                              # "match" | "no_match" | "multi_match"
    matched_ids: list[int] = field(default_factory=list)  # unit_ids for address, franchisee_ids for company/contact
    description: str = ""                                 # concise summary of match evaluation


@dataclass
class AIReviewDecision:
    address_signal:              AISignalResult
    unit_company_signal:         AISignalResult
    franchisee_company_signal:   AISignalResult
    contact_signal:              AISignalResult
    contact_to_franchisee_signal: AISignalResult
    confidence:                  str          # "high" | "medium" | "low"
    reasoning:                   str
    needs_human_review:          bool


def _build_messages(
    incoming: Any,
    candidates: list[Any],
    context: str = "",
    conflict_reason: str = "",
    candidate_scores: dict | None = None,
) -> list[dict[str, str]]:
    def _fmt(u: Any) -> str:
        u_phone         = getattr(u, 'UnitPhone', '') or getattr(u, 'phone', '') or ''
        u_email         = getattr(u, 'UnitEmail', '') or getattr(u, 'email', '') or ''
        u_contact_ph    = getattr(u, 'ContactPhone1', '') or getattr(u, 'contact_phone', '') or ''
        u_contact_email = getattr(u, 'ContactEmail1', '') or getattr(u, 'contact_email', '') or ''
        sc = (candidate_scores or {}).get(getattr(u, 'match_key', None))
        score_line = (
            f"\n  SimilarityScores (reference only): "
            f"Address={sc.get('addr', 0):.0f}  "
            f"UnitCompanyName={sc.get('unit_company', 0):.0f}  "
            f"FranchiseeCompany={sc.get('franchisee_company', 0):.0f}  "
            f"ContactName={sc.get('contact', 0):.0f}  "
            f"ContactFranchisee={sc.get('contact_franchisee', 0):.0f}"
            if sc else ""
        )
        raw_c = getattr(u, 'contact', '') or ""
        contacts_list = getattr(u, "contacts_list", None)

        # Format with [Person 1] | [Person 2] ONLY if '/' is present in the raw contact string
        if "/" in raw_c:
            items = [c.strip() for c in raw_c.split('/') if c.strip()]
            contact_display = " | ".join(f"[Person {idx+1}] {name}" for idx, name in enumerate(items))
        elif contacts_list and len(contacts_list) > 1:
            contact_display = " | ".join(f"[Person {idx+1}] {name}" for idx, name in enumerate(contacts_list))
        else:
            contact_display = raw_c

        return (
            f"  UnitId={u.unit_id}  FranchiseeId={u.franchisee_id}\n"
            f"  Address={u.full_address!r}\n"
            f"  UnitCompanyName={u.unit_company!r}  DBFranchiseeName={u.franchisee_company!r}\n"
            f"  DBContactName={contact_display!r}  ContactPhone1={u_contact_ph!r}  ContactEmail1={u_contact_email!r}\n"
            f"  UnitPhone={u_phone!r}  UnitEmail={u_email!r}"
            f"{score_line}"
        )

    candidate_count = len(candidates)
    candidates_txt = "\n\n".join(
        f"Candidate #{i + 1}:\n{_fmt(c)}" for i, c in enumerate(candidates)
    )

    system_prompt = """You are a strict data quality specialist for a franchisee import system.
Your task is to evaluate an incoming record against candidate DB records across ALL 5 SIGNALS independently.

Call the tool function 'evaluate_matching_signals' with your evaluation of all 5 signals.

## CRITICAL CONSERVATIVE MATCHING DIRECTIVE:
1. STRICTNESS & CONSISTENCY: You MUST strictly follow all 5 signal matching rules. Do NOT speculate, guess, or make soft assumptions.
2. CONSERVATIVE DEFAULT: If you are uncertain or if a signal has any partial mismatch or low confidence, you MUST set status = "no_match" for that signal and set confidence = "low".
3. NO HALLUCINATION: Never match partial names across different contact persons or mismatch building numbers. When in doubt, output "no_match".
4. SEPARATE INDIVIDUAL PERSONS RULE: DBContactName lists distinct individual persons formatted as '[Person 1] Name | [Person 2] Name'. You are STRICTLY FORBIDDEN from cross-matching first names and last names between different numbered persons (e.g. combining first name 'MIKE' from Person #3 and last name 'HEFLIN' from Person #1 is INVALID and STRICTLY "no_match"). Both first and last name MUST match on the exact SAME single numbered person.

## DETAILED MATCHING RULES FOR ALL 5 SIGNALS:

1. ADDRESS SIGNAL (`address_signal`):
   - Compare incoming Address vs candidate Unit Address.
   - Physical location comparison: Allow standard street/suite abbreviations (St, Ave, Ste, Suite, Rd, Blvd, Pkwy, Hwy, N, S, E, W) and minor typos/OCR errors.
   - RURAL & NON-STREET ADDRESSES: If incoming address or candidate address lacks a formal street building number (e.g. 'SHIPROCK, NM 87420' vs 'SHIPROCK BURGER KING, SHIPROCK, NM 87420' or 'HWY 160, KAYENTA, AZ'), but aligns in City, State, ZIP (e.g., Shiprock, NM 87420), evaluate it as a MATCH! Do not reject rural or non-street addresses simply because a building number is absent.
   - RANGE & COMBINED BUILDING NUMBERS RULE: Multi-number building ranges or plaza addresses (e.g., '38 40 WALNUT BOTTOM RD', '38-40 WALNUT BOTTOM RD', or '100-104 MAIN ST') that contain or overlap the candidate building number ('38 WALNUT BOTTOM RD' or '100 MAIN ST') MUST be evaluated as a MATCH! Do not treat combined plaza range numbers as a mismatch.
   - STRICT DIFFERENT BUILDING NUMBER RULE: Reject as "no_match" ONLY if the building numbers are completely different physical locations with no range overlap (e.g., '100 Main St' vs '102 Main St').
   - CITY vs ZIP FLEXIBILITY RULE (VICE-VERSA):
     * If street address and ZIP code match properly, ignore minor city spelling mistakes or adjacent city aliases (e.g., '100 Main St, Smyrna, GA 30080' matches '100 Main St, Atlanta, GA 30080' if ZIP matches).
     * Conversely, if street address and City match properly, ignore minor ZIP code digit mistakes (e.g., '100 Main St, Smyrna, GA 30080' matches '100 Main St, Smyrna, GA 30081').
   - If a candidate matches, set matched_ids to [<UnitId>]. If multiple candidates match the same physical address, mark status as "multi_match" and set matched_ids to [<UnitId1>, <UnitId2>].

2. UNIT COMPANY SIGNAL (`unit_company_signal`):
   - Compare incoming UnitCompanyName vs candidate DB UnitCompanyName.
   - Ignore corporate entity suffixes (LLC, Inc, Corp, Ltd, Group, Enterprises, Holdings).
   - Missing Field Rule: If incoming UnitCompanyName is empty/missing, mark status as "no_match" (neutral signal).

3. FRANCHISEE COMPANY SIGNAL (`franchisee_company_signal` - co->fr):
   - Compare incoming UnitCompanyName vs candidate DBFranchiseeName.
   - Ignore corporate suffixes (LLC, Inc, Corp, Ltd, Group, Enterprises, Holdings).
   
4. CONTACT SIGNAL (`contact_signal` - ct->ct):
   - Compare incoming Contacts vs candidate DB Contact List / DBContactName.
   - MANDATORY MIDDLE NAME & INITIAL FLEXIBILITY: If First Name (e.g. 'BRIAN') and Last Name (e.g. 'SCARI') match on the same individual person, ANY difference in middle initials, middle names, maternal surnames, or suffixes (e.g., 'BRIAN J ALVES SCARI' vs 'BRIAN A SCARI' or 'BRIAN SCARI') MUST BE EVALUATED AS A MATCH! Do NOT reject same-person matches simply because middle initials or middle names differ.
   - NICKNAME EQUIVALENCE RULE: You MUST treat standard recognized nicknames/diminutives as explicit matches (e.g., Tommy = Thomas, Matt = Matthew, Mike = Michael, Bob = Robert, Bill = William, Dan = Daniel, Chris = Christopher, Dave = David, Jim = James).
   - SINGLE INDIVIDUAL PERSON RULE: Both first name (or nickname) AND last name MUST match on a SINGLE individual contact person in the candidate contact list! You are STRICTLY FORBIDDEN from piecing together a first name from one contact (e.g. 'Richard P MIKE') and a last name from a different contact (e.g. 'Nina HEFLIN').
   - SINGLE-WORD / SURNAME-ONLY CONTACT NO MATCH RULE: If an incoming contact contains only a single word / surname (e.g., 'GIANGRANDE', 'SMITH') and lacks a first name, it is STRICTLY "no_match". Both first name AND last name must be present on both sides to match.
   - SURNAME-ONLY & FIRST-NAME-ONLY NO MATCH RULE: Surname-only matches with different first names (e.g., Contact 'Tommy Howley' vs candidate contact 'David Howley') or first-name-only matches with different last names are STRICTLY "no_match".
   - TYPO & OCR TOLERANCE: Allow 1-2 letter spelling mistakes or visual OCR errors (e.g., 'JOHN PLASKOWY' = 'JOHN PIASKOWY').

5. CONTACT TO FRANCHISEE SIGNAL (`contact_to_franchisee_signal` - ct->fr):
   - Compare incoming Contacts vs candidate DBFranchiseeName.
   - MANDATORY MIDDLE NAME & INITIAL FLEXIBILITY: When comparing Contact vs DBFranchiseeName, if First Name ('BRIAN') and Last Name ('SCARI') match, differences in middle initials or middle names ('BRIAN J ALVES SCARI' vs 'BRIAN A SCARI') MUST BE EVALUATED AS A MATCH!
   - FULL FIRST + LAST NAME IN CORPORATE NAME RULE: When matching an incoming Contact vs DBFranchiseeName, the corporate franchisee name MUST contain BOTH the first name (or recognized nickname) AND the last name (e.g., Contact 'John Smith' matching DBFranchiseeName 'John Smith Enterprises LLC').
   - SINGLE-WORD / SURNAME-ONLY CORPORATE NO MATCH RULE: If incoming contact contains only a single word / surname without a first name (e.g., Contact 'GIANGRANDE' vs DBFranchiseeName 'Jeffrey Giangrande Corporation'), it is STRICTLY "no_match".
   - SURNAME-ONLY CORPORATE NAME NO MATCH RULE: If DBFranchiseeName contains only the surname/last name without the first name (e.g., Contact 'MIKE HEFLIN' vs DBFranchiseeName 'HEFLIN NOTES LIMITED' where 'MIKE' is missing), it is STRICTLY "no_match".
   - Same nickname equivalence, middle name flexibility, and first+last name requirements apply.

For each signal, set:
- status: "match" (single clear matching ID), "multi_match" (multiple candidate IDs match), "no_match" (definitively no match), or "uncertain" (borderline, ambiguous, or doubtful evaluation).
- matched_ids: [<UnitId>] for address_signal, or [<FranchiseeId>] for franchisee signals (MUST be [] if status is "no_match" or "uncertain").
- description: 1 concise sentence explaining your signal evaluation.
"""

    inc_address = getattr(incoming, 'address', '')
    inc_company = getattr(incoming, 'company', '')
    inc_contacts_raw = getattr(incoming, 'contacts', [])
    inc_phone = getattr(incoming, 'UnitPhone', '') or getattr(incoming, 'phone', '') or ''
    inc_email = getattr(incoming, 'UnitEmail', '') or getattr(incoming, 'email', '') or ''

    # Format incoming contacts with [Person 1] | [Person 2] ONLY if slash '/' is present
    if isinstance(inc_contacts_raw, str):
        raw_items = [c.strip() for c in inc_contacts_raw.split('/') if c.strip()]
        if "/" in inc_contacts_raw:
            inc_contacts_display = " | ".join(f"[Person {idx+1}] {c}" for idx, c in enumerate(raw_items))
        else:
            inc_contacts_display = inc_contacts_raw
    elif isinstance(inc_contacts_raw, list):
        flattened = []
        has_slash = False
        for item in inc_contacts_raw:
            s_item = str(item).strip()
            if "/" in s_item:
                has_slash = True
                flattened.extend([c.strip() for c in s_item.split('/') if c.strip()])
            elif s_item:
                flattened.append(s_item)

        if has_slash:
            inc_contacts_display = " | ".join(f"[Person {idx+1}] {c}" for idx, c in enumerate(flattened))
        else:
            inc_contacts_display = inc_contacts_raw
    else:
        inc_contacts_display = str(inc_contacts_raw)

    user_prompt = f"""## Incoming record
- Address         : {inc_address!r}
- UnitCompanyName : {inc_company!r}
- Contacts        : {inc_contacts_display}
- UnitPhone       : {inc_phone!r}
- UnitEmail       : {inc_email!r}
{f"- Context        : {context}" if context else ""}
{f"- Engine Error   : {conflict_reason}" if conflict_reason else ""}

## Top fuzzy candidates from DB ({candidate_count} total)
{candidates_txt}"""

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


_NICKNAME_MAP: dict[str, set[str]] = {
    'mike': {'mike', 'michael'}, 'michael': {'mike', 'michael'},
    'tommy': {'tommy', 'thomas'}, 'thomas': {'tommy', 'thomas'},
    'matt': {'matt', 'matthew'}, 'matthew': {'matt', 'matthew'},
    'bob': {'bob', 'robert'}, 'robert': {'bob', 'robert'},
    'bill': {'bill', 'william'}, 'william': {'bill', 'william'},
    'dan': {'dan', 'daniel'}, 'daniel': {'dan', 'daniel'},
    'chris': {'chris', 'christopher'}, 'christopher': {'chris', 'christopher'},
    'dave': {'dave', 'david'}, 'david': {'dave', 'david'},
    'jim': {'jim', 'james'}, 'james': {'jim', 'james'},
}

def _expand_tokens(tokens: set[str]) -> set[str]:
    res = set(tokens)
    for t in tokens:
        if t in _NICKNAME_MAP:
            res.update(_NICKNAME_MAP[t])
    return res

def verify_single_person_contact_match(inc_contacts: Any, cand_contacts: list[str]) -> bool:
    if isinstance(inc_contacts, str):
        inc_contacts_list = [c.strip() for c in inc_contacts.split('/') if c.strip()]
    elif isinstance(inc_contacts, list):
        inc_contacts_list = []
        for item in inc_contacts:
            s_item = str(item).strip()
            if '/' in s_item:
                inc_contacts_list.extend([c.strip() for c in s_item.split('/') if c.strip()])
            elif s_item:
                inc_contacts_list.append(s_item)
    else:
        inc_contacts_list = []

    if not inc_contacts_list or not cand_contacts:
        return False

    for ic in inc_contacts_list:
        inc_norm = normalize_contact(ic)
        inc_words = set(re.findall(r'\w+', inc_norm))
        if len(inc_words) < 2:
            continue  # Single-word contact missing first name

        for dc in cand_contacts:
            dc_norm = normalize_contact(dc)
            dc_words = set(re.findall(r'\w+', dc_norm))

            matching_inc_words = [
                w for w in inc_words
                if (w in dc_words or (_expand_tokens({w}) & _expand_tokens(dc_words)))
            ]
            if len(matching_inc_words) >= 2:
                return True

    return False


def ai_review(
    incoming: Any,
    candidates: list[Any],
    context: str = "",
    conflict_reason: str = "",
    candidate_scores: dict | None = None,
) -> AIReviewDecision:
    global _rate_limit_hits, _circuit_open_until

    messages = _build_messages(incoming, candidates, context, conflict_reason=conflict_reason, candidate_scores=candidate_scores)

    # ── Circuit breaker check ─────────────────────────────────────────────────
    now = time.monotonic()
    if now < _circuit_open_until:
        remaining = int(_circuit_open_until - now)
        log.warning(
            "AI reviewer: circuit open (rate-limited), skipping call — "
            "resumes in %ds for address=%r",
            remaining, getattr(incoming, "address", "?"),
        )
        return _fallback(f"AI rate-limit circuit open — retrying after {remaining}s cooldown")

    tools = [
        {
            "type": "function",
            "function": {
                "name": "evaluate_matching_signals",
                "description": "Evaluate 5 matching signals against candidate DB records",
                "parameters": AISignalReviewSchema.model_json_schema(),
            }
        }
    ]
    tool_choice = {"type": "function", "function": {"name": "evaluate_matching_signals"}}

    # ── Call with retry/backoff ───────────────────────────────────────────────
    last_exc: Exception | None = None
    for attempt in range(1, _AI_RETRY_ATTEMPTS + 1):
        try:
            import litellm
            litellm.drop_params = True

            response = litellm.completion(
                model=_ai_model(),
                messages=messages,
                tools=tools,
                tool_choice=tool_choice,
                max_tokens=_MAX_TOKENS,
                temperature=0,
                seed=42,
                api_key=settings.AZURE_API_KEY,
                api_base=settings.AZURE_API_BASE,
                api_version=settings.AZURE_API_VERSION,
            )

            # Successful call — reset the consecutive 429 counter
            _rate_limit_hits = 0

            msg = response.choices[0].message
            if hasattr(msg, "tool_calls") and msg.tool_calls:
                raw = msg.tool_calls[0].function.arguments
            elif getattr(msg, "content", None):
                raw = msg.content
            else:
                raw = "{}"

            # Clean JSON fences if model adds them despite json_object mode
            clean_json = raw.strip()
            if clean_json.startswith("```"):
                clean_json = "\n".join(clean_json.split("\n")[1:])
            if clean_json.endswith("```"):
                clean_json = "\n".join(clean_json.split("\n")[:-1])
            clean_json = clean_json.strip()

            data = json.loads(clean_json)

            # Build flexible candidate ID resolvers (handles UnitId, FranchiseeId, or 1-based Candidate Index)
            unit_id_map: dict[int, int] = {}
            franchisee_id_map: dict[int, int] = {}

            for idx, c in enumerate(candidates):
                uid = getattr(c, 'unit_id', None)
                fid = getattr(c, 'franchisee_id', None)
                cand_idx = idx + 1

                if uid is not None:
                    unit_id_map[uid] = uid
                    if fid is not None:
                        franchisee_id_map[uid] = fid

                if fid is not None:
                    franchisee_id_map[fid] = fid
                    if uid is not None and fid not in unit_id_map:
                        unit_id_map[fid] = uid

                # 1-based candidate index mapping fallback
                if cand_idx not in unit_id_map and uid is not None:
                    unit_id_map[cand_idx] = uid
                if cand_idx not in franchisee_id_map and fid is not None:
                    franchisee_id_map[cand_idx] = fid

            def _parse_sig(key: str, id_map: dict[int, int]) -> AISignalResult:
                sig_data = data.get(key) or {}
                if not isinstance(sig_data, dict):
                    return AISignalResult(status="no_match", matched_ids=[], description="")
                desc = str(sig_data.get("description", "")).strip()
                desc_lower = desc.lower()
                raw_status = str(sig_data.get("status", "no_match")).strip().lower()

                # Text Reconciliation Guard: If description explicitly states no_match / cannot match, override status
                if any(phrase in desc_lower for phrase in [
                    "is no_match", "is no-match", "treats as no_match", "evaluates to no_match",
                    "cannot match", "cannot be confirmed", "strictly no_match", "neutral signal cannot match"
                ]):
                    raw_status = "no_match"

                if raw_status not in ("match", "no_match", "multi_match", "uncertain"):
                    raw_status = "no_match"

                # If status is no_match or uncertain, matched_ids MUST be empty
                if raw_status in ("no_match", "uncertain"):
                    clean_ids = []
                else:
                    raw_ids = sig_data.get("matched_ids") or []
                    if not isinstance(raw_ids, list):
                        raw_ids = [raw_ids]
                    clean_ids = []
                    for i in raw_ids:
                        try:
                            val = int(i)
                            if val in id_map:
                                mapped_val = id_map[val]
                                if mapped_val not in clean_ids:
                                    clean_ids.append(mapped_val)
                        except (ValueError, TypeError):
                            pass

                    if raw_status == "multi_match":
                        if len(clean_ids) == 1:
                            raw_status = "match"
                        elif len(clean_ids) == 0:
                            raw_status = "no_match"
                return AISignalResult(status=raw_status, matched_ids=clean_ids, description=desc)

            addr_sig = _parse_sig("address_signal", unit_id_map)
            u_co_sig = _parse_sig("unit_company_signal", franchisee_id_map)
            f_co_sig = _parse_sig("franchisee_company_signal", franchisee_id_map)
            ct_sig   = _parse_sig("contact_signal", franchisee_id_map)
            ct_fr_sig = _parse_sig("contact_to_franchisee_signal", franchisee_id_map)

            inc_contacts = getattr(incoming, 'contacts', None) or getattr(incoming, 'contact', '') or []

            # Python Verification Guard: Ensure same-person first & last name matches are verified and enforced
            inc_contacts = getattr(incoming, 'contacts', None) or getattr(incoming, 'contact', '') or []

            # 1. Contact Signal (ct -> ct)
            all_fids = {getattr(c, 'franchisee_id', None) for c in candidates if getattr(c, 'franchisee_id', None) is not None}
            verified_ct_fids = []
            for fid in all_fids:
                c_cands = [c for c in candidates if getattr(c, 'franchisee_id', None) == fid]
                c_contacts = []
                for c in c_cands:
                    c_contacts.extend(getattr(c, 'contacts_list', []) or split_contacts(getattr(c, 'contact', '') or ''))
                if verify_single_person_contact_match(inc_contacts, c_contacts):
                    if fid not in verified_ct_fids:
                        verified_ct_fids.append(fid)

            if verified_ct_fids:
                unique_ct_fids = list(dict.fromkeys(verified_ct_fids))
                ct_sig.status = "match" if len(unique_ct_fids) == 1 else "multi_match"
                ct_sig.matched_ids = unique_ct_fids
            elif ct_sig.matched_ids:
                # Filter out any AI matched_ids that failed Python verification
                ct_sig.status = "no_match"
                ct_sig.matched_ids = []

            # 2. Contact-to-Franchisee Signal (ct -> fr)
            verified_ct_fr_fids = []
            for fid in all_fids:
                c_cands = [c for c in candidates if getattr(c, 'franchisee_id', None) == fid]
                c_companies = [getattr(c, 'franchisee_company', '') or '' for c in c_cands]
                c_contacts = []
                for c in c_cands:
                    c_contacts.extend(getattr(c, 'contacts_list', []) or split_contacts(getattr(c, 'contact', '') or ''))
                if verify_single_person_contact_match(inc_contacts, c_companies + c_contacts):
                    if fid not in verified_ct_fr_fids:
                        verified_ct_fr_fids.append(fid)

            if verified_ct_fr_fids:
                unique_fr_fids = list(dict.fromkeys(verified_ct_fr_fids))
                ct_fr_sig.status = "match" if len(unique_fr_fids) == 1 else "multi_match"
                ct_fr_sig.matched_ids = unique_fr_fids
            elif ct_fr_sig.matched_ids:
                # Filter out any AI matched_ids that failed Python verification
                ct_fr_sig.status = "no_match"
                ct_fr_sig.matched_ids = []

            confidence = str(data.get("confidence") or data.get("Confidence") or "low").strip().lower()
            reasoning = str(data.get("reasoning") or data.get("Reasoning") or "").strip()
            raw_review = data.get("needs_human_review") if "needs_human_review" in data else data.get("NeedsHumanReview")
            needs_human_review = _parse_bool(raw_review, default=False)

            return AIReviewDecision(
                address_signal=addr_sig,
                unit_company_signal=u_co_sig,
                franchisee_company_signal=f_co_sig,
                contact_signal=ct_sig,
                contact_to_franchisee_signal=ct_fr_sig,
                confidence=confidence,
                reasoning=reasoning,
                needs_human_review=needs_human_review,
            )

        except json.JSONDecodeError as exc:
            log.error("AI reviewer returned non-JSON: %s. Raw output: %s", exc, raw[:200] if 'raw' in locals() else "")
            return _fallback(f"JSON parse error: {exc}")

        except Exception as exc:
            last_exc = exc

            if _is_rate_limit_error(exc):
                _rate_limit_hits += 1
                delay = _AI_RETRY_BASE_DELAY * (2 ** (attempt - 1))  # 2s, 4s, 8s

                # Open the circuit breaker if consecutive 429s exceed threshold
                if _rate_limit_hits >= _AI_COOLDOWN_AFTER:
                    _circuit_open_until = time.monotonic() + _AI_COOLDOWN_SECONDS
                    log.warning(
                        "AI reviewer: %d consecutive rate-limit errors — "
                        "opening circuit for %ds",
                        _rate_limit_hits, _AI_COOLDOWN_SECONDS,
                    )
                    return _fallback(
                        f"Rate limited ({_rate_limit_hits}x consecutive) — "
                        f"AI suspended for {_AI_COOLDOWN_SECONDS}s"
                    )

                if attempt < _AI_RETRY_ATTEMPTS:
                    log.warning(
                        "AI reviewer: rate limited (attempt %d/%d) — "
                        "retrying in %.1fs for address=%r",
                        attempt, _AI_RETRY_ATTEMPTS, delay,
                        getattr(incoming, "address", "?"),
                    )
                    time.sleep(delay)
                    continue

                # Exhausted retries
                log.error(
                    "AI reviewer: rate limited after %d attempts — "
                    "falling back for address=%r",
                    _AI_RETRY_ATTEMPTS, getattr(incoming, "address", "?"),
                )
                return _fallback(f"Rate limited after {_AI_RETRY_ATTEMPTS} retries: {exc}")

            # Non-rate-limit error — log and fall back immediately
            log.error("AI reviewer error: %s", exc)
            return _fallback(str(exc))

    return _fallback(f"AI call failed after {_AI_RETRY_ATTEMPTS} attempts: {last_exc}")


