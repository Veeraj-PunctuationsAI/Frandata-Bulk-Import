"""
app/matching/context.py
────────────────────────
MatchContext: pre-computes all field-match buckets for one IncomingRecord
against the full brand DB snapshot (list[DBUnit]).

Run once per record. Rule handlers then do cheap set-membership checks
(u in ctx.addr_matches) rather than calling matchers themselves.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace

from app.matching.models import DBUnit, MatchPass
from app.enums import ContactField
from app.matching.hq_phone import candidate_phone_keys, normalize_hq_phone
from app.matching.matchers import (
    FieldMatcher,
    AddressFieldMatcher,
    ContactMatcher,
    MatchThresholds,
    build_matchers,
)
from app.matching.normalizer import (
    raw_prep,
    normalize_address,
    normalize_address_base,
    normalize_company,
    normalize_contact,
    normalize_zip,
    split_contacts,
    _RE_HASH_STREET,
)

import re

_RE_HASH_ANYWHERE = re.compile(r"#\s*")       # # anywhere in a field
_RE_BARE_UNIT_ID  = re.compile(r"^[a-z0-9]{1,10}$", re.IGNORECASE)

# Matches a bare secondary designator at the very end of a field (no unit number follows)
_RE_TRAILING_SUITE_RAW = re.compile(
    r"\b(ste|suite|apt|apartment|unit|bldg|building|fl|flr|floor|rm|room|"
    r"spc|space|pmb|dept|lot|stop|trlr?|trailer)\.?\s*$",
    re.IGNORECASE
)

def _clean_addr1(val: str) -> str:
    """
    Strip '#' from anywhere inside an address1 / primary-address string.
    '514 DANIELS ST #304' → '514 DANIELS ST 304'
    Also strips trailing bare suite words: '466 49 ST APT' → '466 49 ST'
    """
    # Protect street name hashes like "#6 HWY" -> "number 6 HWY" before stripping general #
    val_clean = _RE_HASH_STREET.sub(r"number \1 \2", val)
    v = _RE_HASH_ANYWHERE.sub("", val_clean).strip()
    return _RE_TRAILING_SUITE_RAW.sub("", v).strip()


def _clean_addr2(val: str) -> str:
    """
    Normalise an address2 / secondary-address field so that '#304', '304',
    'STE 304', and 'Suite 304' all produce 'suite 304' after normalize_address().

    1. Strip '#' anywhere in the value  → '#304' / '# 304' → '304'
    2. Strip trailing bare designators  → 'APT' → ''
    3. Bare alphanumeric unit-ID        → '304' / 'A2'    → 'suite 304' / 'suite A2'
    4. Has spaces (existing designator) → 'STE 304'       → unchanged, normalizer handles it
    """
    v = _RE_HASH_ANYWHERE.sub("", val).strip()
    if not v:
        return v
    v = _RE_TRAILING_SUITE_RAW.sub("", v).strip()
    if not v:
        return v
    if _RE_BARE_UNIT_ID.match(v):
        return f"suite {v}"
    return v


def _build_address(d: dict,
                   a1_key: str = "address1",
                   a2_key: str = "address2",
                   city_key: str = "city",
                   state_key: str = "state",
                   zip_key:  str = "zip") -> str:
    """
    Build a cleaned, joined address string from all address fields.
    Applies _clean_addr1 / _clean_addr2 so that '#' appearing anywhere —
    in address1, address2, or both — is handled uniformly before normalization.
    """
    parts = [
        _clean_addr1(str(d.get(a1_key) or "")),
        _clean_addr2(str(d.get(a2_key) or "")),
        str(d.get(city_key)  or "").strip(),
        str(d.get(state_key) or "").strip(),
        normalize_zip(str(d.get(zip_key) or "")),   # pad "2766" → "02766"
    ]
    return ", ".join(p for p in parts if p)


def _incoming_ns(d: dict) -> SimpleNamespace:
    """Convert an incoming row dict to a namespace for MatchContext."""
    address = _build_address(d, a1_key="Address1", a2_key="Address2", city_key="City", state_key="State", zip_key="Zip")
    _addr1_only = _build_address(d, a1_key="Address1", a2_key="_nonexistent_field_", city_key="City", state_key="State", zip_key="Zip")

    raw_contacts = d.get("Contacts") or []
    c_names = []
    if isinstance(raw_contacts, list):
        for c in raw_contacts:
            if isinstance(c, dict):
                # ContactField.NAME = "ContactName" (PascalCase stored key)
                name = c.get(ContactField.NAME) or c.get("Name") or ""
                if name:
                    c_names.extend(split_contacts(name))
            elif isinstance(c, str):
                if c:
                    c_names.extend(split_contacts(c))
    elif isinstance(raw_contacts, str):
        c_names.extend(split_contacts(raw_contacts))

    if not c_names:
        for k in [ContactField.NAME, "Name"]:
            v = d.get(k)
            if v and isinstance(v, str):
                c_names.extend(split_contacts(v))

    return SimpleNamespace(
        address=address,
        company=d.get("UnitCompanyName") or "",
        franchisee=d.get("FranchiseeCompany") or "",
        contacts=c_names,
        UnitPhone=d.get("UnitPhone") or "",
        UnitEmail=d.get("UnitEmail") or "",
        contact_id=d.get("ContactId"),
        franchisee_id=d.get("FranchiseeId"),
        # HQ-phone signal (only evaluated when the project toggle sets _hq_signal)
        HQPhone1=d.get("HQPhone1") or "",
        _hq_signal=bool(d.get("_hq_signal")),

        # address1-only normalized base (used for scoring when address2 contains mall names)
        _n_addr1_base=normalize_address_base(_addr1_only),
        # xbrand indicator (set by import task when cross-brand name hits are found)
        _xbrand_found=d.get("_xbrand_found", False),
    )



def candidate_ns(d: dict) -> SimpleNamespace:
    """
    Convert a candidate (DB row) dict to a namespace for MatchContext and rules.
    Candidate dicts use PascalCase keys matching the DB model columns
    (e.g. UnitId, FranchiseeCompany, Address1, BrandName).
    Contact sub-fields use ContactField enum values (e.g. ContactName, ContactPhone1).
    """
    full_address = _build_address(
        d, a1_key="Address1", a2_key="Address2",
        city_key="City", state_key="State", zip_key="Zip",
    )
    unit_company       = d.get("UnitCompanyName") or ""
    franchisee_company = d.get("FranchiseeCompany") or ""
    contact            = d.get(ContactField.NAME) or ""   # "ContactName"
    # Build address1-only string for base comparison (excludes address2 mall names etc.)
    _addr1_only = _build_address(
        d, a1_key="Address1", a2_key="_nonexistent_field_",
        city_key="City", state_key="State", zip_key="Zip",
    )

    # ── Individual contact names ──────────────────────────────────────────────
    # The DB row carries a contacts[] sub-list when units are grouped by address
    # and their contacts merged. We store individual names so ContactMatcher.match()
    # can compare each incoming contact against each DB contact separately,
    # avoiding the score deflation that occurs when matching a short name like
    # "MARK WALIGORA" against a long merged string like
    # "Heidi Muma / JENNIFER WALIGORA / MARK WALIGORA / Steve Muma".
    _raw_contacts_list: list[dict] = d.get("Contacts") or d.get("contacts") or []
    if _raw_contacts_list:
        # contacts[] is a list of dicts with ContactField keys (PascalCase)
        _contacts_list: list[str] = [
            c.get(ContactField.NAME) or ""
            for c in _raw_contacts_list
            if c.get(ContactField.NAME)
        ]
    else:
        # Fallback: split the merged ContactName string "A / B / C"
        _contacts_list = split_contacts(contact) if contact else []

    _n_contacts_list: list[str] = [normalize_contact(c) for c in _contacts_list]

    uid = d.get("UnitId")
    fid = d.get("FranchiseeId")
    match_key = (uid, fid) if uid is not None else (None, fid)

    # Pre-compute lowercase words/tokens (length > 2) for rough ranking
    _co_words = set(w.lower() for w in re.findall(r"\w+", unit_company + " " + franchisee_company) if len(w) > 2)
    _ct_words = set(w.lower() for name in (_contacts_list + [franchisee_company]) for w in re.findall(r"\w+", name) if len(w) > 2)
    _addr_words = set(w.lower() for w in re.findall(r"\w+", d.get("Address1") or "") if len(w) > 2)

    return SimpleNamespace(
        unit_id=uid,
        contact_id=d.get(ContactField.ID),   # "ContactId"
        match_key=match_key,
        _co_words=_co_words,
        _ct_words=_ct_words,
        _addr_words=_addr_words,
        full_address=full_address,
        unit_company=unit_company,
        franchisee_company=franchisee_company,
        franchisee_id=fid,
        contact=contact,
        # Individual contact names (used by ContactMatcher.match() for granular scoring)
        contacts_list=_contacts_list,
        # Unit-level contact details (used by AI reviewer)
        UnitPhone=d.get("UnitPhone") or "",
        UnitEmail=d.get("UnitEmail") or "",
        # Franchisee phones (HQ-phone signal)
        HQPhone1=d.get("HQPhone1") or "",
        HQPhone2=d.get("HQPhone2") or "",
        ContactPhone1=d.get(ContactField.PHONE1) or "",   # "ContactPhone1"
        ContactEmail1=d.get(ContactField.EMAIL1) or "",   # "ContactEmail1"
        # Geographic fields for blocking index — zip is normalised to 5 digits
        # so that blocking key "zip:02766" matches both "2766" and "02766".
        zip=normalize_zip(d.get("Zip") or ""),
        state=d.get("State") or "",
        brandname=d.get("BrandName") or "",
        # Pre-normalized fields — eliminates re-computation per incoming row
        _r_addr=raw_prep(full_address),
        _n_addr=normalize_address(full_address),
        _n_addr_base=normalize_address_base(full_address),
        _n_addr1_base=normalize_address_base(_addr1_only),  # address1-only base
        _r_co=raw_prep(unit_company),
        _n_co=normalize_company(unit_company),
        _r_fr=raw_prep(franchisee_company),
        _n_fr=normalize_company(franchisee_company),
        _r_contact=raw_prep(contact),
        _n_contact=normalize_contact(contact),
        # Pre-normalized individual contact names (for ContactMatcher.match())
        _n_contacts_list=_n_contacts_list,
    )



# Private alias kept for internal backward-compat (MatchContext.__post_init__)
_candidate_ns = candidate_ns



@dataclass
class MatchContext:
    """
    All field-level match results for one IncomingRecord vs. the brand DB.

    Attributes
    ----------
    incoming            The record being processed.
    db                  Full list of active DB units for this brand.
    thresholds          Score thresholds used for Pass 3.

    addr_matches        DB units whose address matched (any pass ≤ 3).
    company_matches     DB units whose unit_company OR franchisee_company matched.
    franchisee_matches  DB units whose franchisee_company matched.
    contact_matches     DB units whose contact matched.

    addr_scores         {unit_id: score} for every DB unit (needed for AI ranking).
    addr_match_pass     Worst pass used across all addr_matches (RAW < NORM < FUZZY).

    ai_candidates       Union of all conflicting match buckets, for Pass 4 fallback.
    """

    incoming:   dict
    db:         list[DBUnit]
    thresholds: MatchThresholds = field(default_factory=MatchThresholds)
    # Pass prebuilt matchers from RuleEngine (built once, not per row)
    _prebuilt_matchers: tuple | None = field(default=None, repr=False)

    # ── Match buckets (populated by __post_init__) ────────────────────────────
    addr_matches:       list[DBUnit] = field(default_factory=list, init=False)
    company_matches:    list[DBUnit] = field(default_factory=list, init=False)
    franchisee_matches: list[DBUnit] = field(default_factory=list, init=False)
    contact_matches:    list[DBUnit] = field(default_factory=list, init=False)

    # ── O(1) membership sets — derived from match lists in _compute() ─────────
    # Rules use `u.unit_id in ctx.X_id_set` instead of `u in ctx.X_matches` (O(N)).
    addr_id_set:        frozenset = field(default_factory=frozenset, init=False)
    company_id_set:     frozenset = field(default_factory=frozenset, init=False)
    franchisee_id_set:  frozenset = field(default_factory=frozenset, init=False)
    contact_id_set:     frozenset = field(default_factory=frozenset, init=False)

    # ── Scores (unit_id → score) for every DB unit ────────────────────────────
    addr_scores:    dict[int, int] = field(default_factory=dict, init=False)
    contact_scores: dict[int, int] = field(default_factory=dict, init=False)

    addr_match_pass: MatchPass = field(default=MatchPass.RAW_EXACT, init=False)

    # ── Per-unit pass quality (unit_id → best/most-exact MatchPass used) ─────
    # Used by unit_worst_pass() to determine the overall match quality across
    # all fields, not just address.  Populated in _compute().
    addr_passes:    dict[int, MatchPass] = field(default_factory=dict, init=False)
    company_passes: dict[int, MatchPass] = field(default_factory=dict, init=False)
    contact_passes: dict[int, MatchPass] = field(default_factory=dict, init=False)

    # Conflicting candidates for AI pass / review (union of all match buckets)
    ai_candidates: list[DBUnit] = field(default_factory=list, init=False)

    # ── Matchers (built once, reused per unit) ────────────────────────────────
    _addr_fm:    AddressFieldMatcher = field(init=False, repr=False)
    _company_fm: FieldMatcher   = field(init=False, repr=False)
    _contact_fm: ContactMatcher = field(init=False, repr=False)

    def __post_init__(self):
        # Convert plain dicts to attribute-accessible namespaces so that
        # all rule handlers can use dotted access (u.unit_id, incoming.company…)
        if isinstance(self.incoming, dict):
            self.incoming = _incoming_ns(self.incoming)
        # Fast path: skip re-wrapping when candidates are already SimpleNamespace
        # objects (normal pipeline: engine always passes pre-converted ns objects).
        if self.db and isinstance(self.db[0], dict):
            self.db = [_candidate_ns(u) for u in self.db]
        # Use prebuilt matchers when provided (RuleEngine builds them once, not per row)
        if self._prebuilt_matchers is not None:
            self._addr_fm, self._company_fm, self._contact_fm = self._prebuilt_matchers
        else:
            self._addr_fm, self._company_fm, self._contact_fm = build_matchers(self.thresholds)
        self._compute()

    def _compute(self):
        worst_pass = MatchPass.RAW_EXACT
        pass_rank  = {MatchPass.RAW_EXACT: 0, MatchPass.NORM_EXACT: 1, MatchPass.FUZZY_NORM: 2}

        # ── Pre-compute normalised forms of incoming fields ───────────────────
        # These are identical for every DB unit, so computing them once avoids
        # N redundant normalize_* calls (N = candidate count per brand).
        _r_in_addr     = raw_prep(self.incoming.address)
        _n_in_addr     = normalize_address(self.incoming.address)
        _n_in_addr_base = normalize_address_base(self.incoming.address)
        # address1-only base — avoids score penalty from address2 mall names
        _n_in_addr1_base = getattr(self.incoming, "_n_addr1_base", None) or _n_in_addr_base
        _r_in_co       = raw_prep(self.incoming.company)
        _n_in_co       = normalize_company(self.incoming.company)
        _r_in_fr       = raw_prep(self.incoming.franchisee)
        _n_in_fr       = normalize_company(self.incoming.franchisee)
        _n_in_contacts = [normalize_contact(c) for c in (self.incoming.contacts or [])]


        # Per-candidate scores keyed by Python object id(u).
        # Needed so the dedup step below can pick the best candidate
        # when a unit has multiple contacts loaded (e.g. ALLEN + PAMELA).
        _cand_ct_score: dict[int, int] = {}
        _cand_addr_pass: dict[int, int] = {}  # 0=RAW_EXACT, 1=NORM_EXACT, 2=FUZZY_NORM

        # New: store contact-vs-franchisee and company-vs-franchisee scores
        from app.matching.matchers import score_contact_vs_franchisee, score_company_vs_franchisee
        self.contact_vs_franchisee_scores = {}
        self.company_vs_franchisee_scores = {}
        self.unit_company_scores = {}
        self.franchisee_company_scores = {}

        # Optional HQ-phone franchisee signal — empty (no effect) unless the project toggle is on.
        _hq_key = normalize_hq_phone(self.incoming.HQPhone1) if getattr(self.incoming, "_hq_signal", False) else ""
        _hq_hits: set = set()
        self.hq_phone_set = frozenset()

        for u in self.db:
            # contact_vs_franchisee: take best score across ALL incoming contacts, not just
            # contacts[0]. When incoming is "MARK WALIGORA / JENNIFER WALIGORA", either name
            # might match the franchisee company string — we want the strongest signal.
            _fr_company = getattr(u, "franchisee_company", None)
            if self.incoming.contacts:
                _cvf_score = max(
                    score_contact_vs_franchisee(ic, _fr_company)
                    for ic in self.incoming.contacts
                )
            else:
                _cvf_score = 0
            self.contact_vs_franchisee_scores[u.match_key] = _cvf_score
            self.company_vs_franchisee_scores[u.match_key] = score_company_vs_franchisee(self.incoming.company, _fr_company)

            # Address — also try address1-only bases (best score wins).
            # This prevents address2 mall names (e.g. "HINESVILLE SQ") from hurting
            # the score when the DB record has a blank address2.
            _n_db_addr1_base = getattr(u, "_n_addr1_base", None) or getattr(u, "_n_addr_base", None)
            # Use the best base: full-address base OR address1-only base
            _best_in_base = _n_in_addr1_base if _n_in_addr1_base else _n_in_addr_base
            _best_db_base = _n_db_addr1_base if _n_db_addr1_base else getattr(u, "_n_addr_base", None)
            addr_ok, addr_p, addr_s = self._addr_fm.match(
                self.incoming.address, u.full_address,
                _r_in=_r_in_addr, _n_in=_n_in_addr,
                _r_db=getattr(u, "_r_addr", None), _n_db=getattr(u, "_n_addr", None),
                _n_in_base=_best_in_base, _n_db_base=_best_db_base,
            )
            self.addr_scores[u.match_key] = max(self.addr_scores.get(u.match_key, 0), addr_s)
            _cand_addr_pass[id(u)] = pass_rank.get(addr_p, 0) if addr_ok else -1
            if addr_ok:
                self.addr_matches.append(u)
                if pass_rank[addr_p] > pass_rank[worst_pass]:
                    worst_pass = addr_p
                # Keep most-exact (lowest rank) pass per match_key
                prev = self.addr_passes.get(u.match_key)
                if prev is None or pass_rank[addr_p] < pass_rank[prev]:
                    self.addr_passes[u.match_key] = addr_p


            # ── Company: match against BOTH unit_company AND franchisee_company
            # simultaneously (per client spec: "run a match of the unit company
            # first with the DB_unit company name and the DB_Franchiseename")
            co_unit_ok, co_unit_p, co_unit_s = self._company_fm.match(
                self.incoming.company, u.unit_company,
                _r_in=_r_in_co, _n_in=_n_in_co,
                _r_db=getattr(u, "_r_co", None), _n_db=getattr(u, "_n_co", None),
            )
            co_fr_ok, co_fr_p, co_fr_s = self._company_fm.match(
                self.incoming.company, u.franchisee_company,
                _r_in=_r_in_co, _n_in=_n_in_co,
                _r_db=getattr(u, "_r_fr", None), _n_db=getattr(u, "_n_fr", None),
            )
            # Store per-source company scores (unit-company vs franchisee-company)
            self.unit_company_scores[u.match_key] = co_unit_s
            self.franchisee_company_scores[u.match_key] = co_fr_s
            _confirm = self.thresholds.fuzzy_confirm_min
            _co_unit_confirmed = co_unit_ok and co_unit_s >= _confirm
            _co_fr_confirmed   = co_fr_ok   and co_fr_s   >= self.thresholds.company
            if _co_unit_confirmed or _co_fr_confirmed:
                self.company_matches.append(u)
                # Keep most-exact pass among the two company sub-matches
                co_best_p = (
                    co_unit_p if _co_unit_confirmed and (not _co_fr_confirmed or pass_rank[co_unit_p] <= pass_rank[co_fr_p])
                    else co_fr_p
                )
                prev = self.company_passes.get(u.match_key)
                if prev is None or pass_rank[co_best_p] < pass_rank[prev]:
                    self.company_passes[u.match_key] = co_best_p

            # ── Franchisee name only (separate bucket used by transfer rules) ─
            # Promote via company-to-franchisee match ONLY when the incoming record
            # has no explicit franchisee field (blank). If incoming.franchisee is
            # non-blank and didn't match, the user is telling us the franchisee
            # changed — do NOT promote, let R6/R32-33 handle it.
            fr_ok, _, _ = self._company_fm.match(
                self.incoming.franchisee, u.franchisee_company,
                _r_in=_r_in_fr, _n_in=_n_in_fr,
                _r_db=getattr(u, "_r_fr", None), _n_db=getattr(u, "_n_fr", None),
            )
            _promote_via_company = _co_fr_confirmed and not self.incoming.franchisee
            _promote_via_contact = (
                _cvf_score >= self.thresholds.contact
                and not self.incoming.franchisee
            )
            if fr_ok or _promote_via_company or _promote_via_contact:
                self.franchisee_matches.append(u)
            if _hq_key and u.franchisee_id is not None and _hq_key in candidate_phone_keys(u):
                _hq_hits.add(u.match_key)
                self.franchisee_matches.append(u)

            # ── Contact ───────────────────────────────────────────────────────
            # contacts_list is always populated: from the contacts[] sub-array
            # when present, or by splitting the merged contact_name string.
            # Match each incoming contact against each individual DB contact (N×M).
            _db_contacts_list  = getattr(u, "contacts_list",   []) or []
            _n_db_contacts_list = getattr(u, "_n_contacts_list", []) or []
            ct_ok, ct_p, ct_s = self._contact_fm.match(
                self.incoming.contacts, _db_contacts_list,
                _n_in_contacts=_n_in_contacts,
                _n_db_contacts=_n_db_contacts_list,
            )
            _cand_ct_score[id(u)] = ct_s
            # Keep max contact score per match_key (best across all its contacts)
            self.contact_scores[u.match_key] = max(self.contact_scores.get(u.match_key, 0), ct_s)
            if ct_ok and ct_s >= _confirm:
                self.contact_matches.append(u)
                # Keep most-exact pass per match_key
                prev = self.contact_passes.get(u.match_key)
                if prev is None or pass_rank[ct_p] < pass_rank[prev]:
                    self.contact_passes[u.match_key] = ct_p

        self.addr_match_pass = worst_pass
        self.hq_phone_set = frozenset(_hq_hits)

        # Deduplicate every match list so each candidate appears exactly ONCE,
        # keeping the best candidate by: (1) address pass quality — exact beats fuzzy,
        # (2) contact score as tiebreaker.
        def _best_candidate_dedup(lst: list) -> list:
            best: dict[any, tuple] = {}  # match_key → (addr_quality, ct_score, candidate)
            for u in lst:
                addr_p = _cand_addr_pass.get(id(u), -1)
                addr_q = {0: 3, 1: 2, 2: 1, -1: 0}.get(addr_p, 0)
                ct_s   = _cand_ct_score.get(id(u), 0)
                if u.match_key not in best or (addr_q, ct_s) > (best[u.match_key][0], best[u.match_key][1]):
                    best[u.match_key] = (addr_q, ct_s, u)
            return [cand for _, _, cand in best.values()]

        # Sort addr_matches by pass quality ascending (RAW_EXACT=0 best, FUZZY_NORM=2 worst),
        # then by addr score descending — so rules that do hits[0] always get the
        # highest-quality address match first (e.g. exact "2077" beats fuzzy "2079").
        self.addr_matches = sorted(
            _best_candidate_dedup(self.addr_matches),
            key=lambda u: (_cand_addr_pass.get(id(u), 99), -self.addr_scores.get(u.match_key, 0)),
        )
        
        # If there are exact address matches (RAW_EXACT or NORM_EXACT),
        # remove any fuzzy address matches (FUZZY_NORM) to prevent fuzzy matches
        # from stealing the match from a physically exact location.
        has_exact = any(
            self.addr_passes.get(u.match_key) in (MatchPass.RAW_EXACT, MatchPass.NORM_EXACT)
            for u in self.addr_matches
        )
        if has_exact:
            self.addr_matches = [
                u for u in self.addr_matches
                if self.addr_passes.get(u.match_key) != MatchPass.FUZZY_NORM
            ]


        # Sort company/franchisee/contact matches by their score descending so that
        # rules using [0] (no-addr fallbacks) always pick the highest-confidence unit.
        self.company_matches = sorted(
            _best_candidate_dedup(self.company_matches),
            key=lambda u: -max(
                self.unit_company_scores.get(u.match_key, 0),
                self.franchisee_company_scores.get(u.match_key, 0),
            ),
        )
        self.franchisee_matches = sorted(
            _best_candidate_dedup(self.franchisee_matches),
            key=lambda u: -max(
                self.unit_company_scores.get(u.match_key, 0),
                self.franchisee_company_scores.get(u.match_key, 0),
                101 if u.match_key in self.hq_phone_set else 0,   # exact phone outranks a 100% fuzzy score
            ),
        )
        self.contact_matches = sorted(
            _best_candidate_dedup(self.contact_matches),
            key=lambda u: -self.contact_scores.get(u.match_key, 0),
        )

        # AI candidates = union of all conflicting match buckets, deduped by match_key,
        # sorted by address score descending so the closest match comes first.
        seen: dict = {}
        for u in (self.addr_matches + self.company_matches +
                  self.franchisee_matches + self.contact_matches):
            seen.setdefault(u.match_key, u)
        self.ai_candidates = sorted(
            seen.values(),
            key=lambda u: self.addr_scores.get(u.match_key, 0),
            reverse=True,
        )

        # O(1) membership sets — rules use these instead of `u in list` (O(N) scan)
        self.addr_id_set       = frozenset(u.match_key for u in self.addr_matches)
        self.company_id_set    = frozenset(u.match_key for u in self.company_matches)
        self.franchisee_id_set = frozenset(u.match_key for u in self.franchisee_matches)
        self.contact_id_set    = frozenset(u.match_key for u in self.contact_matches)

    # ── Convenience helpers ───────────────────────────────────────────────────

    def addr_score(self, u: DBUnit) -> int:
        return self.addr_scores.get(u.match_key, 0)
    

    def company_score(self, u: DBUnit) -> int:
        return max(
            self.unit_company_scores.get(u.match_key, 0),
            self.franchisee_company_scores.get(u.match_key, 0),
        ) 

    def contact_score(self, u: DBUnit) -> int:
        return self.contact_scores.get(u.match_key, 0)

    def unit_worst_pass(self, u: DBUnit) -> MatchPass:
        """
        Determine the match type label from field scores:
          - Score 0:    field not involved (blank or no match) → skip
          - Score 1–99: fuzzy comparison used, imperfect result → FUZZY_NORM
          - Score 100:  perfect match regardless of algorithm → at most NORM_EXACT

        This means a contact that matched via token-sort with score=100
        (e.g. "DOE JOHN" vs "JOHN DOE") is treated as a perfect/exact match,
        NOT fuzzy — because the end result is identical.

        RAW_EXACT < NORM_EXACT < FUZZY_NORM.
        """
        uid = u.match_key
        _rank = {MatchPass.RAW_EXACT: 0, MatchPass.NORM_EXACT: 1, MatchPass.FUZZY_NORM: 2}

        # Step 1: any field with a score in (0, 100) used fuzzy and was imperfect → FUZZY_NORM
        for score_dict in (
            self.addr_scores,
            self.unit_company_scores,
            self.franchisee_company_scores,
            self.contact_scores,
        ):
            s = score_dict.get(uid, 0)
            if 0 < s < 100:
                return MatchPass.FUZZY_NORM

        # Step 2: all non-zero scores are 100 — distinguish RAW_EXACT vs NORM_EXACT.
        # A FUZZY_NORM pass that produced score=100 is effectively a perfect match;
        # treat it as NORM_EXACT so the label stays "Exact" not "Fuzzy".
        worst = MatchPass.RAW_EXACT
        for passes_dict in (self.addr_passes, self.company_passes, self.contact_passes):
            p = passes_dict.get(uid)
            if p is None:
                continue
            effective_p = MatchPass.NORM_EXACT if p == MatchPass.FUZZY_NORM else p
            if _rank[effective_p] > _rank[worst]:
                worst = effective_p

        return worst

    def best_score(self, u: DBUnit) -> float:
        """Weighted composite score for ranking candidates in review UI."""
        return (
            self.addr_score(u)    * 0.5 +
            self.company_score(u) * 0.3 +
            self.contact_score(u) * 0.2
        )


# ── HQ address matching context ───────────────────────────────────────────────

def _hq_incoming_ns(d: dict) -> SimpleNamespace:
    """Convert an incoming HQ row dict to a namespace for HqMatchContext."""
    hq_addr = _build_address(d, a1_key="HQAddress1", a2_key="HQAddress2", city_key="HQCity", state_key="HQState", zip_key="HQZip")
    raw_contacts = d.get("Contacts") or []
    c_names = []
    for c in raw_contacts:
        if isinstance(c, dict):
            name = c.get("ContactName") or c.get("Name") or ""
            if name:
                c_names.extend(split_contacts(name))

    return SimpleNamespace(
        hq_address=hq_addr,
        company=d.get("UnitCompanyName") or d.get("FranchiseeCompany") or "",
        contacts=c_names,
    )


def _hq_candidate_ns(d: dict) -> SimpleNamespace:
    """Convert a flat franchisee candidate dict (from load_hq_candidates) to a namespace.
    Candidate dicts use PascalCase keys (HQAddress1, HQCity, FranchiseeId, BrandName, etc.).
    """
    hq_addr = _build_address(
        d,
        a1_key="HQAddress1",
        a2_key="HQAddress2",
        city_key="HQCity",
        state_key="HQState",
        zip_key="HQZip",
    )
    if not hq_addr:
        hq_addr = _build_address(
            d,
            a1_key="Address1",
            a2_key="Address2",
            city_key="City",
            state_key="State",
            zip_key="Zip",
        )
    contact_name = d.get(ContactField.NAME) or ""   # "ContactName"
    # Split contact_name into individual names so ContactMatcher.match() can do
    # N×M comparison instead of matching against the whole merged string.
    _contacts_list: list[str] = split_contacts(contact_name) if contact_name else []
    return SimpleNamespace(
        franchisee_id=d.get("FranchiseeId"),
        franchisee_company=d.get("FranchiseeCompany") or "",
        brand_name=d.get("BrandName") or "",
        fruns=d.get("Fruns"),
        office_id=d.get("OfficeId"),
        hq_address=hq_addr,
        hq_address1=d.get("HQAddress1") or d.get("Address1"),
        hq_address2=d.get("HQAddress2") or d.get("Address2"),
        hq_city=d.get("HQCity") or d.get("City"),
        hq_state=d.get("HQState") or d.get("State"),
        hq_zip=d.get("HQZip") or d.get("Zip"),
        hq_phone1=d.get("HQPhone1"),
        hq_phone2=d.get("HQPhone2"),
        hq_email=d.get("HQEmail"),
        hq_website=d.get("HQWebsite"),
        contact_name=contact_name,
        contacts_list=_contacts_list,
        _n_contacts_list=[normalize_contact(c) for c in _contacts_list],
        # Pre-normalised HQ address — avoids redundant normalization per incoming row
        _r_hq_addr=d.get("_r_hq_addr") or raw_prep(hq_addr),
        _n_hq_addr=d.get("_n_hq_addr") or normalize_address(hq_addr),
        _raw_dict=d,
    )


@dataclass
class HqMatchContext:
    """
    Pre-computes company/contact match buckets for one incoming HQ record
    against all franchisee candidates (from load_hq_candidates).

    Candidates are flat dicts: franchisee_id, franchisee_company, fruns,
    brandname, contact_name, office_id, hq_address1/2/city/state/zip.
    """

    incoming:   dict
    db:         list[dict]
    thresholds: MatchThresholds = field(default_factory=MatchThresholds)

    survivors:   list = field(default_factory=list, init=False)

    # ── HQ address match buckets (populated by _compute, separate from survivors) ──────
    # Survivors = company/contact matches only. hq_addr_* track address matches
    # so rules can use them for narrowing or the addr-only-match fallback rule.
    hq_addr_matches: list      = field(default_factory=list,      init=False)
    hq_addr_scores:  dict      = field(default_factory=dict,      init=False)
    hq_addr_passes:  dict      = field(default_factory=dict,      init=False)
    hq_addr_id_set:  frozenset = field(default_factory=frozenset, init=False)

    _addr_fm:    FieldMatcher   = field(init=False, repr=False)
    _company_fm: FieldMatcher   = field(init=False, repr=False)
    _contact_fm: ContactMatcher = field(init=False, repr=False)

    def __post_init__(self):
        if isinstance(self.incoming, dict):
            self.incoming = _hq_incoming_ns(self.incoming)
        self.db = [_hq_candidate_ns(c) if isinstance(c, dict) else c for c in self.db]
        self._addr_fm, self._company_fm, self._contact_fm = build_matchers(self.thresholds)
        self._compute()

    def _compute(self):
        seen: dict = {}      # company/contact survivors
        seen_hq: dict = {}   # hq_address matches (separate — not added to survivors)

        # Pre-compute normalised forms of incoming HQ address once (avoids N redundant calls)
        _r_in_hq = raw_prep(self.incoming.hq_address)
        _n_in_hq = normalize_address(self.incoming.hq_address)

        for c in self.db:
            # ── Company / contact → survivors ────────────────────────────────
            co_ok, _, _ = self._company_fm.match(self.incoming.company, c.franchisee_company)
            ct_ok = False
            if not co_ok and self.incoming.contacts:
                ct_ok, _, _ = self._contact_fm.match(
                    self.incoming.contacts,
                    getattr(c, "contacts_list", []) or [],
                    _n_db_contacts=getattr(c, "_n_contacts_list", None),
                )
            if co_ok or ct_ok:
                seen.setdefault(c.franchisee_id, c)

            # ── HQ address (separate bucket — rules use for narrowing / addr-only fallback) ─
            hq_ok, hq_p, hq_s = self._addr_fm.match(
                self.incoming.hq_address, c.hq_address,
                _r_in=_r_in_hq, _n_in=_n_in_hq,
                _r_db=getattr(c, "_r_hq_addr", None),
                _n_db=getattr(c, "_n_hq_addr", None),
            )
            self.hq_addr_scores[c.franchisee_id] = hq_s
            self.hq_addr_passes[c.franchisee_id] = hq_p
            if hq_ok:
                seen_hq.setdefault(c.franchisee_id, c)

        self.survivors = list(seen.values())
        self.hq_addr_matches = list(seen_hq.values())
        self.hq_addr_id_set = frozenset(c.franchisee_id for c in self.hq_addr_matches)

    def office_address_matches(self, c) -> tuple[bool, MatchPass, int]:
        """Check if the incoming HQ address matches the franchisee's existing IsHQ office."""
        if not c.office_id:
            return False, MatchPass.RAW_EXACT, 0
        return self._addr_fm.match(self.incoming.hq_address, c.hq_address)