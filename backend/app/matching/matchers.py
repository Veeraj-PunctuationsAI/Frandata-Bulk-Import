"""
app/matching/matchers.py
─────────────────────────
Low-level field matchers implementing the 4-pass pipeline:

  Pass 1 — raw_exact    : lowercase + collapse whitespace, exact string compare
  Pass 2 — norm_exact   : full normalisation, exact string compare
  Pass 3 — fuzzy_norm   : rapidfuzz token_sort_ratio + partial_ratio on normalised
  Pass 4 — ai_match     : Claude decides (address field only, called by engine)

All scorers return int 0–100.
Matchers return (matched: bool, pass_used: MatchPass, score: int).

Import only what you need — nothing here touches the DB or Celery.
"""
from __future__ import annotations

import re
from typing import Optional

try:
    from rapidfuzz import fuzz as _fuzz

    def _token_sort(a: str, b: str) -> int:
        return int(_fuzz.token_sort_ratio(a, b))

    def _partial(a: str, b: str) -> int:
        return int(_fuzz.partial_ratio(a, b))

    def _ratio(a: str, b: str) -> int:
        return int(_fuzz.ratio(a, b))

except ImportError:
    import difflib

    def _token_sort(a: str, b: str) -> int:
        _a = " ".join(sorted(a.split()))
        _b = " ".join(sorted(b.split()))
        return int(difflib.SequenceMatcher(None, _a, _b).ratio() * 100)

    def _partial(a: str, b: str) -> int:
        return int(difflib.SequenceMatcher(None, a, b).ratio() * 100)

    def _ratio(a: str, b: str) -> int:
        return int(difflib.SequenceMatcher(None, a, b).ratio() * 100)


from app.matching.normalizer import (
    raw_prep,
    normalize_address,
    normalize_address_base,
    normalize_company,
    normalize_contact,
    is_blank,
    split_contacts,
)
# Scorers: contact vs franchisee and company vs franchisee
def _name_tokens(val: str) -> list[str]:
    return [t for t in normalize_contact(val).split() if len(t) >= 2]


def _has_strong_name_overlap(contact: str, franchisee_person: str) -> bool:
    ct = _name_tokens(contact)
    fr = _name_tokens(franchisee_person)
    if not ct or not fr:
        return False

    ct_set = set(ct)
    fr_set = set(fr)

    # Shared surname is the strongest cheap signal.
    if ct[-1] == fr[-1]:
        return True

    # Otherwise require at least one meaningful shared token.
    return any(len(tok) >= 4 for tok in (ct_set & fr_set))


def score_contact_vs_franchisee(contact: str, franchisee: str) -> int:
    """
    Strict person-to-person score used only as a supporting signal.

    - Split merged franchisee strings into individual names
    - Require a strong token overlap before fuzzy scoring
    - Do not use partial_ratio
    """
    if is_blank(contact) or is_blank(franchisee):
        return 0

    franchisee_people = split_contacts(franchisee)
    if not franchisee_people:
        franchisee_people = [franchisee]

    best = 0
    n_contact = normalize_contact(contact)

    for person in franchisee_people:
        if not _has_strong_name_overlap(contact, person):
            continue
        n_person = normalize_contact(person)
        score = max(_token_sort(n_contact, n_person), _ratio(n_contact, n_person))
        best = max(best, score)

    return best


def score_company_vs_franchisee(company: str, franchisee: str) -> int:
    """
    Compute a 0–100 similarity score between a unit company name and a franchisee name.
    Both sides are normalised with `normalize_company` before scoring.
    """
    if is_blank(company) or is_blank(franchisee):
        return 0
    n_co = normalize_company(company)
    n_fr = normalize_company(franchisee)
    return max(_token_sort(n_co, n_fr), _ratio(n_co, n_fr))
from app.enums import MatchPass


# ── Generic 3-pass field matcher ──────────────────────────────────────────────

class FieldMatcher:
    """
    Wraps the 3-pass logic for a single text field.

    Usage:
        fm = FieldMatcher(normalize_address, threshold=92)
        matched, pass_, score = fm.match(incoming_val, db_val)
    """

    def __init__(self, normalizer, threshold: int, base_normalizer=None, use_partial: bool = True):
        self._normalize = normalizer
        self._threshold = threshold
        self._base_normalize = base_normalizer
        self.use_partial = use_partial

    def match(
        self,
        incoming: Optional[str],
        db_val: Optional[str],
        *,
        _r_in: Optional[str] = None,
        _n_in: Optional[str] = None,
        _r_db: Optional[str] = None,
        _n_db: Optional[str] = None,
        _n_in_base: Optional[str] = None,
        _n_db_base: Optional[str] = None,
    ) -> tuple[bool, MatchPass, int]:
        """
        Returns (matched, pass_used, score).
        score is always populated even when matched=False (useful for AI ranking).
        Keyword-only _r_in / _n_in / _r_db / _n_db accept pre-computed
        raw_prep / normalised strings to skip redundant work in tight loops.
        _n_in_base / _n_db_base are pre-computed base-normalised forms used in
        Pass 2.5 (e.g. address without suite component).
        """
        if is_blank(incoming) or is_blank(db_val):
            return False, MatchPass.RAW_EXACT, 0

        # ── Pass 1: raw exact ─────────────────────────────────────────────────
        r_in = _r_in if _r_in is not None else raw_prep(incoming)
        r_db = _r_db if _r_db is not None else raw_prep(db_val)
        if r_in == r_db:
            return True, MatchPass.RAW_EXACT, 100

        # ── Pass 2: normalised exact ──────────────────────────────────────────
        n_in = _n_in if _n_in is not None else self._normalize(incoming)
        n_db = _n_db if _n_db is not None else self._normalize(db_val)
        if n_in and n_db and n_in == n_db:
            return True, MatchPass.NORM_EXACT, 100

        # ── Pass 2.5: base-normalised exact (strips suite/unit for address) ────
        # Allows '630 HOOVER ST NE' to match '630 HOOVER ST NE STE A' exactly
        # after both are reduced to their street-only normalised form.
        b_in: Optional[str] = None
        b_db: Optional[str] = None
        if self._base_normalize:
            b_in = _n_in_base if _n_in_base is not None else self._base_normalize(incoming)
            b_db = _n_db_base if _n_db_base is not None else self._base_normalize(db_val)
            if b_in and b_db and b_in == b_db:
                return True, MatchPass.NORM_EXACT, 100

        # ── Pass 3: fuzzy on normalised ───────────────────────────────────────
        # Run on BOTH the full normalised form AND the base (suite-stripped) form
        # when available, taking the best score.  This matters when:
        #   • suite numbers differ or are absent on one side → base forms match cleanly
        #   • pre/post directional position differs (e.g. "114 W" vs "W 114") →
        #     token_sort on stripped form gives 100 instead of a borderline score
        if n_in and n_db:
            if self.use_partial:
                score = max(_token_sort(n_in, n_db), _partial(n_in, n_db))
                if b_in and b_db:
                    score = max(score, _token_sort(b_in, b_db), _partial(b_in, b_db))
            else:
                score = _token_sort(n_in, n_db)
                if b_in and b_db:
                    score = max(score, _token_sort(b_in, b_db))
            if score >= self._threshold:
                return True, MatchPass.FUZZY_NORM, score
            return False, MatchPass.FUZZY_NORM, score

        return False, MatchPass.RAW_EXACT, 0

    def score(self, incoming: Optional[str], db_val: Optional[str]) -> int:
        """Convenience: return score only (for ranking candidates)."""
        _, _, s = self.match(incoming, db_val)
        return s


# ── Address-specific matcher (component scoring for Pass 3) ────────────────

class AddressFieldMatcher(FieldMatcher):
    """
    Extends FieldMatcher with plain ratio check to handle compound-word spacing.

    Pass 1 (raw exact) and Pass 2 (norm exact + base-norm exact) behave
    identically to the parent class.

    Pass 3: take best of token_sort + partial_ratio + plain ratio.
    """

    def match(
        self,
        incoming: Optional[str],
        db_val: Optional[str],
        *,
        _r_in:          Optional[str]               = None,
        _n_in:          Optional[str]               = None,
        _r_db:          Optional[str]               = None,
        _n_db:          Optional[str]               = None,
        _n_in_base:     Optional[str]               = None,
        _n_db_base:     Optional[str]               = None,
    ) -> tuple[bool, MatchPass, int]:
        if is_blank(incoming) or is_blank(db_val):
            return False, MatchPass.RAW_EXACT, 0

        # Pass 1: raw exact
        r_in = _r_in if _r_in is not None else raw_prep(incoming)
        r_db = _r_db if _r_db is not None else raw_prep(db_val)
        if r_in == r_db:
            return True, MatchPass.RAW_EXACT, 100

        # Pass 2: normalised exact
        n_in = _n_in if _n_in is not None else self._normalize(incoming)
        n_db = _n_db if _n_db is not None else self._normalize(db_val)
        if n_in and n_db and n_in == n_db:
            return True, MatchPass.NORM_EXACT, 100

        # Pass 2.5: base-normalised exact (strips suite/unit)
        b_in: Optional[str] = None
        b_db: Optional[str] = None
        if self._base_normalize:
            b_in = _n_in_base if _n_in_base is not None else self._base_normalize(incoming)
            b_db = _n_db_base if _n_db_base is not None else self._base_normalize(db_val)
            if b_in and b_db and b_in == b_db:
                return True, MatchPass.NORM_EXACT, 100

        # Pass 2.75: street-type stripped base exact match (e.g. "4002 E BROADWAY" ↔ "4002 E BROADWAY RD")
        _st_re = re.compile(r'\b(street|st|avenue|ave|road|rd|drive|dr|boulevard|blvd|lane|ln|court|ct|circle|cir|place|pl|parkway|pkwy|highway|hwy|freeway|fwy|expressway|expy|terrace|ter|trail|trl|way)\b', re.IGNORECASE)
        s_in = re.sub(r'\s+', ' ', _st_re.sub('', b_in or n_in or '')).strip()
        s_db = re.sub(r'\s+', ' ', _st_re.sub('', b_db or n_db or '')).strip()
        if s_in and s_db and s_in == s_db:
            return True, MatchPass.NORM_EXACT, 100

        # Pass 3: take best of string fuzzy.
        # House number mismatch guard: if leading house numbers differ (e.g. 4002 vs 709),
        # exclude partial_ratio (which inflates substring matches) and cap score below threshold.
        num_in_m = re.search(r'^\s*(\d+[a-z]?)', b_in or n_in or '', re.IGNORECASE)
        num_db_m = re.search(r'^\s*(\d+[a-z]?)', b_db or n_db or '', re.IGNORECASE)
        num_in = num_in_m.group(1).lower() if num_in_m else ''
        num_db = num_db_m.group(1).lower() if num_db_m else ''

        fuzzy_score = 0
        if n_in and n_db:
            if num_in and num_db and num_in != num_db:
                # Leading house numbers exist and differ — do NOT use partial_ratio
                fuzzy_score = max(_token_sort(n_in, n_db), _ratio(n_in, n_db))
                if b_in and b_db:
                    fuzzy_score = max(fuzzy_score, _token_sort(b_in, b_db), _ratio(b_in, b_db))
                fuzzy_score = min(fuzzy_score, 90)  # House number mismatch capped at 90%
            else:
                fuzzy_score = max(_token_sort(n_in, n_db), _ratio(n_in, n_db))
                if b_in and b_db:
                    fuzzy_score = max(fuzzy_score, _token_sort(b_in, b_db), _ratio(b_in, b_db))
                if s_in and s_db:
                    fuzzy_score = max(fuzzy_score, _token_sort(s_in, s_db), _ratio(s_in, s_db))

        score = fuzzy_score
        if score > 0:
            if score >= self._threshold:
                return True, MatchPass.FUZZY_NORM, score
            return False, MatchPass.FUZZY_NORM, score

        return False, MatchPass.RAW_EXACT, 0


# ── Contact matcher ───────────────────────────────────────────────────────────

class ContactMatcher:
    """
    Matches incoming contacts against a list of individual DB contact names.

    Each incoming contact is compared against every DB contact (N×M pairs).
    Returns the first pair that clears the threshold, or the highest-scoring
    pair when none do.

    This avoids the score deflation caused by fuzzy-matching a short name
    ("MARK WALIGORA") against a long merged string
    ("Heidi Muma / JENNIFER WALIGORA / MARK WALIGORA / Steve Muma").
    """

    def __init__(self, threshold: int):
        self._fm = FieldMatcher(normalize_contact, threshold, use_partial=False)

    def match(
        self,
        incoming_contacts: list[str],
        db_contacts: list[str],
        *,
        _n_in_contacts: Optional[list[str]] = None,
        _n_db_contacts: Optional[list[str]] = None,
    ) -> tuple[bool, MatchPass, int]:
        """
        Match each incoming contact against each individual DB contact (N×M pairs).

        Returns (matched, pass, score). Returns the first pair where matched=True,
        or the best-scoring pair if no pair clears the threshold.

        Example:
            incoming = ["MARK WALIGORA", "JENNIFER WALIGORA"]
            db       = ["Heidi Muma", "JENNIFER WALIGORA", "MARK WALIGORA", "Steve Muma"]
            → matches "MARK WALIGORA" vs "MARK WALIGORA" → (True, NORM_EXACT, 100)
        """
        best_pass, best_score = MatchPass.RAW_EXACT, 0
        for i, ic in enumerate(incoming_contacts):
            _n_ic = _n_in_contacts[i] if (_n_in_contacts and i < len(_n_in_contacts)) else None
            for j, dc in enumerate(db_contacts):
                _n_dc = _n_db_contacts[j] if (_n_db_contacts and j < len(_n_db_contacts)) else None
                ok, p, s = self._fm.match(ic, dc, _n_in=_n_ic, _n_db=_n_dc)
                if s > best_score:
                    best_score, best_pass = s, p
                if ok:
                    return True, p, s
        return False, best_pass, best_score

    def score(self, incoming_contacts: list[str], db_contacts: list[str]) -> int:
        """Convenience: return score only (for ranking candidates)."""
        _, _, s = self.match(incoming_contacts, db_contacts)
        return s


# ── Threshold config ──────────────────────────────────────────────────────────

from dataclasses import dataclass, field


def _s():
    from app.core.config import settings
    return settings


def _default_addr_threshold()    -> int: return _s().FUZZY_ADDR_THRESHOLD
def _default_company_threshold() -> int: return _s().FUZZY_COMPANY_THRESHOLD
def _default_contact_threshold() -> int: return _s().FUZZY_CONTACT_THRESHOLD
def _default_fuzzy_confirm_min() -> int: return _s().FUZZY_CONFIRM_MIN


@dataclass
class MatchThresholds:
    """
    Fuzzy score thresholds per field (0–100). All values sourced from Settings
    so they can be tuned via environment variables without code changes.

      FUZZY_ADDR_THRESHOLD    (default 92)
      FUZZY_COMPANY_THRESHOLD (default 88)
      FUZZY_CONTACT_THRESHOLD (default 85)
      FUZZY_CONFIRM_MIN       (default 90) — second gate for rule-bucket admission
    """
    address:           int = field(default_factory=_default_addr_threshold)
    company:           int = field(default_factory=_default_company_threshold)
    contact:           int = field(default_factory=_default_contact_threshold)

    # Minimum fuzzy score for a match to be admitted into a rule bucket
    # (company_matches, franchisee_matches, contact_matches).
    # Exact matches (score=100) always pass this gate.
    fuzzy_confirm_min: int = field(default_factory=_default_fuzzy_confirm_min)

    # Minimum fuzzy score for a candidate to be sent to AI (Pass 4).
    # Below this → not worth sending; above this → fuzzy almost matched.
    ai_candidate_min_score: int = 60

    # If the top candidate’s weighted composite score (addr×0.5 + co×0.3 + ct×0.2)
    # meets or exceeds this value, skip AI entirely and auto-resolve as a
    # high-confidence fuzzy match.  Only records below this threshold are sent
    # to AI (or to human review when AI is not configured).
    ai_skip_threshold: int = 85


# ── Factory — build all three matchers from a single config ──────────────────

def build_matchers(t: MatchThresholds) -> tuple[AddressFieldMatcher, FieldMatcher, ContactMatcher]:
    """
    Returns (addr_matcher, company_matcher, contact_matcher).
    addr_matcher is AddressFieldMatcher so component-based scoring is used for Pass 3.
    company_matcher uses normalize_company for both unit_company and franchisee_company.
    """
    addr_fm    = AddressFieldMatcher(normalize_address, t.address, base_normalizer=normalize_address_base)
    company_fm = FieldMatcher(normalize_company, t.company, use_partial=False)
    contact_fm = ContactMatcher(t.contact)
    return addr_fm, company_fm, contact_fm