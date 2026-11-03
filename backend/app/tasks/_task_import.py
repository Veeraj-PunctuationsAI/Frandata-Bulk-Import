"""app/tasks/_task_import.py"""
from __future__ import annotations
import structlog
import hashlib
import json
from collections import defaultdict
from app.core.config import settings
from app.db.crud_project import get_project
from app.enums import FileType, MatchPass, MatchType, ProjectStatus, ReviewStatus
from app.db.id_maps import MATCH_TYPE_IDS, OUTCOME_IDS, REVIEW_STATUS_IDS, FILE_TYPE_IDS, _val
from app.matching.engine import RuleEngine
from app.matching.matchers import MatchThresholds
from app.matching.hq_phone import (
    candidate_phone_keys, hq_two_phase_chunks, incoming_hq_key, is_enabled as _hq_group_enabled,
)
from app.matching.models import Outcome, RuleResult
from app.tasks._task_helpers import (
    resolve_brand_name,
    _combined_confidence, _result_to_match_type,
    _split_contacts,
    _parse_file_for_import,
    _duckdb_connect_staging,
    _duckdb_brand_keys,
    _duckdb_materialize_brand_rows,
    _duckdb_iter_grouped_batches,
    _duckdb_first_brandname,
    _duckdb_drop_grouped,
    cleanup_staging,
    cleanup_import_source,
    release_brand_memory,
    get_import_chunk_size,
    BoundedLRUCache,
    import_progress_meta,
    log_import_runtime_profile,
    InMemoryImport,
    _inmemory_brand_keys,
    _inmemory_first_brandname,
    iter_chunks,
)
from app.matching.context import MatchContext, candidate_ns as _to_ns
from app.tasks.load_candidates import load_candidates, load_candidates_xbrand
from sqlalchemy import select
from app.models.project import Project as DBProject, Record as DBRecord
import time
from app.db.session import SessionLocal, _is_retryable_db_error
from app.enums import ContactField
from app.services.storage import read_file
from app.db.crud_project import update_project_status, bulk_insert_records
from app.db.crud_task import upsert_task, update_task_progress, mark_task_terminal, touch_task
from app.db.crud_audit import get_setting_typed
from app.db.crud_brand import get_or_create_brand
from app.services.duckdb_resources import get_host_snapshot
from app.tasks.db_run import _db_run
from app.tasks._task_import_hq import _process_hq
from app.tasks.partial import _process_partial

logger = structlog.get_logger(__name__)

# ── Tiny session helper — open, run, commit, close ───────────────────────────


_HQ_UNIT_OUTCOMES = frozenset({
    "existing_unit_existing_franchisee", "existing_unit_new_franchisee",
    "new_unit_existing_franchisee", "new_unit_new_franchisee",
})


def _effective_franchisee_id(result, outcome: str, matched_franchisee_id):
    """Franchisee the record points at: explicit match, else the matched unit's own franchisee."""
    if matched_franchisee_id is not None:
        return matched_franchisee_id
    if outcome == "existing_unit_existing_franchisee" and result.matched_unit is not None:
        return getattr(result.matched_unit, "franchisee_id", None)
    return None


def _process_single_row(
    row_raw: dict,
    brandname: str | None,
    fruns_int: int | None,
    file_type: FileType,
    project_id: str,
    engine: RuleEngine,
    candidates_ns: list,
    _contacts_idx: dict,
    candidates: list,
    _xbrand_name_cache: BoundedLRUCache,
    hq_decisions: dict | None = None,
) -> dict:
    import json
    import hashlib
    import re
    from app.enums import Outcome, MatchType, ReviewStatus, FileType
    from app.tasks.load_candidates import load_candidates_xbrand
    from app.tasks._task_helpers import (
        _result_to_match_type,
        normalize_contact_dict,
    )
    from app.matching.models import RuleResult
    
    row_number = int(row_raw["_row_number"])
    incoming_raw = {k: v for k, v in row_raw.items() if k != "_row_number"}
    # HQ-phone grouping tags (present only when the project toggle is on)
    hq_key = incoming_raw.pop("_hq_key", None)
    hq_leader_rn = incoming_raw.pop("_hq_leader_rn", None)

    # Decode the Contacts JSON string written by staging
    _contacts_field = incoming_raw.get("Contacts")
    if isinstance(_contacts_field, str):
        try:
            incoming_raw["Contacts"] = json.loads(_contacts_field) if _contacts_field else []
        except json.JSONDecodeError:
            incoming_raw["Contacts"] = []

    incoming = incoming_raw

    stored_contacts = []
    for c in (incoming.get("Contacts") or []):
        if isinstance(c, dict):
            stored_contacts.append(normalize_contact_dict(c))
        else:
            stored_contacts.append({
                ContactField.NAME:      str(c),
                ContactField.PHONE1:    None,
                ContactField.PHONE2:    None,
                ContactField.PHONE_EXT: None,
                ContactField.EMAIL1:    None,
                ContactField.EMAIL2:    None,
                ContactField.TITLE:     None,
                ContactField.LINKEDIN:  None,
                ContactField.FACEBOOK:  None,
            })

    incoming_for_storage = dict(incoming)
    incoming_for_storage["Contacts"] = stored_contacts
    incoming["Contacts"] = [
        c.get(ContactField.NAME) or c.get("Name") or ""
        for c in stored_contacts
        if c.get(ContactField.NAME) or c.get("Name")
    ]

    if file_type == FileType.unit_address:
        _has_addr = any(
            str(incoming.get(f) or "").strip()
            for f in ("Address1", "City", "State", "Zip")
        )
        if not _has_addr:
            logger.warning(
                "process_project.skip_no_address",
                project_id=project_id, row=row_number,
            )
            return {"skipped": True}

    _hash_input = {k: v for k, v in incoming.items()}
    _data_hash = hashlib.sha256(
        json.dumps(
            {k: str(v) for k, v in sorted(_hash_input.items())}
        ).encode()
    ).hexdigest()

    row_candidates = candidates_ns
    if len(candidates_ns) > 500:
        row_candidates = list(candidates_ns)
        from app.matching.normalizer import normalize_zip as _norm_zip
        _in_zip = _norm_zip(str(incoming.get("Zip") or ""))[:5]
        _in_state = str(incoming.get("State") or "").strip().upper()
        _in_co_str = " ".join([
            str(incoming.get("UnitCompanyName") or ""),
            str(incoming.get("FranchiseeCompany") or ""),
        ])
        _in_co_words = set(
            w.lower() for w in re.findall(r"\w+", _in_co_str) if len(w) > 2
        )
        _in_ct_words = set(
            w.lower()
            for c_name in incoming.get("Contacts", [])
            for w in re.findall(r"\w+", c_name)
            if len(w) > 2
        )
        _in_addr_str = str(incoming.get("Address1") or "")
        _in_addr_words = set(
            w.lower() for w in re.findall(r"\w+", _in_addr_str) if len(w) > 2
        )

        def rough_score(c):
            score = 0
            if _in_zip and getattr(c, "Zip", None) == _in_zip:
                score += 100
            if _in_state and getattr(c, "State", None) == _in_state:
                score += 10
            if _in_addr_words and getattr(c, "_addr_words", None):
                score += len(_in_addr_words & c._addr_words) * 30
            if _in_co_words and getattr(c, "_co_words", None):
                score += len(_in_co_words & c._co_words) * 20
            if _in_ct_words and getattr(c, "_ct_words", None):
                score += len(_in_ct_words & c._ct_words) * 20
            return score

        scored_candidates = [
            (c, rough_score(c)) for c in row_candidates if rough_score(c) > 0
        ]
        scored_candidates.sort(key=lambda x: x[1], reverse=True)
        row_candidates = [x[0] for x in scored_candidates[:500]]

    _xb_cands_pre = None
    _filtered = []
    xb_ns_list = []
    _has_fr_match = False
    if row_candidates:
        _in_co = (incoming.get("UnitCompanyName") or incoming.get("FranchiseeCompany") or "").strip()
        _in_contacts = []
        _raw_cts = incoming.get("Contacts") or []
        if isinstance(_raw_cts, list):
            for _c in _raw_cts:
                _cname = (_c.get(ContactField.NAME) if isinstance(_c, dict) else str(_c or "")).strip() if _c else ""
                if _cname:
                    _in_contacts.append(_cname)

        from app.matching.matchers import score_company_vs_franchisee, score_contact_vs_franchisee

        _co_thresh = engine.thresholds.company if (engine and hasattr(engine, "thresholds")) else 95
        _ct_thresh = engine.thresholds.contact if (engine and hasattr(engine, "thresholds")) else 90

        _in_hq_key = incoming_hq_key(incoming) if hq_decisions is not None else ""

        for u in row_candidates:
            if (
                _in_hq_key
                and getattr(u, "franchisee_id", None) is not None
                and _in_hq_key in candidate_phone_keys(u)
            ):
                _has_fr_match = True        # HQ-phone signal (toggle on)
                break
            u_uco = (getattr(u, "unit_company", "") or "").strip()
            u_fco = (getattr(u, "franchisee_company", "") or "").strip()
            u_ct  = (getattr(u, "contact", "") or "").strip()
            u_cts = getattr(u, "contacts_list", []) or ([u_ct] if u_ct else [])

            # 1. Company vs Candidate Unit Company (company-to-company)
            if _in_co and u_uco and score_company_vs_franchisee(_in_co, u_uco) >= _co_thresh:
                _has_fr_match = True
                break

            # 2. Company vs Candidate Franchisee Company (company-to-franchisee)
            if _in_co and u_fco and score_company_vs_franchisee(_in_co, u_fco) >= _co_thresh:
                _has_fr_match = True
                break

            # 3. Contact vs Candidate Contact Name (contact-to-contact)
            if _in_contacts and u_cts:
                for in_ct in _in_contacts:
                    for db_ct in u_cts:
                        if db_ct and score_contact_vs_franchisee(in_ct, db_ct) >= _ct_thresh:
                            _has_fr_match = True
                            break
                    if _has_fr_match:
                        break
                if _has_fr_match:
                    break

            # 4. Contact vs Candidate Franchisee Person / Company (contact-to-franchisee)
            if _in_contacts and u_fco:
                for in_ct in _in_contacts:
                    if score_contact_vs_franchisee(in_ct, u_fco) >= _ct_thresh:
                        _has_fr_match = True
                        break
                if _has_fr_match:
                    break

    if file_type == FileType.unit_address and (not row_candidates or not _has_fr_match):
        def _do_xb_lookup(db):
            return load_candidates_xbrand(
                db, file_type, incoming, _xbrand_name_cache,
            )
        try:
            _xb_cands_pre = _db_run(_do_xb_lookup)
        except Exception:
            _xb_cands_pre = []
        _in_fruns = str(incoming.get("Fruns") or "").strip()
        _in_brand = (incoming.get("BrandName") or brandname or "")
        _filtered = [
            c for c in (_xb_cands_pre or [])
            if (str(c.get("Fruns") or "").strip() != _in_fruns)
            and (
                (c.get("BrandName") or "").strip().lower()
                != str(_in_brand).strip().lower()
            )
        ]
        incoming["_xbrand_found"] = bool(_filtered)

        if _filtered:
            for c_dict in _filtered:
                _uid = c_dict.get("UnitId")
                _fid = c_dict.get("FranchiseeId")
                _key = (_uid, _fid) if _uid is not None else (None, _fid)
                if _key not in _contacts_idx:
                    _contacts_idx[_key].append(c_dict)

            xb_ns_list = [_to_ns(c) for c in _filtered]
            seen_keys = {getattr(u, "match_key", id(u)) for u in row_candidates}
            seen_group_keys = {
                (getattr(u, "franchisee_id", None), (getattr(u, "unit_company", "") or getattr(u, "franchisee_company", "") or "").strip().lower())
                for u in row_candidates if getattr(u, "franchisee_id", None) is not None
            }
            for xb_u in xb_ns_list:
                mk = getattr(xb_u, "match_key", id(xb_u))
                fid = getattr(xb_u, "franchisee_id", None)
                co = (getattr(xb_u, "unit_company", "") or getattr(xb_u, "franchisee_company", "") or "").strip().lower()
                group_key = (fid, co) if fid is not None else None
                if mk not in seen_keys and (group_key is None or group_key not in seen_group_keys):
                    seen_keys.add(mk)
                    if group_key is not None:
                        seen_group_keys.add(group_key)
                    row_candidates.append(xb_u)

    if hq_decisions is not None:
        incoming["_hq_signal"] = True      # switches on the HQ-phone signal in MatchContext
    result, ctx = engine.evaluate(incoming, row_candidates, file_type)

    # Cross-brand franchisee: pick the best-scoring cross-brand candidate (not just the
    # first hit) and guarantee it is listed as a candidate, so whatever franchisee the
    # record points at is always visible/selectable in the grid with its scores.
    def _xb_signal(u):
        mk = u.match_key
        return max(
            ctx.contact_vs_franchisee_scores.get(mk, 0),
            ctx.franchisee_company_scores.get(mk, 0),
            ctx.unit_company_scores.get(mk, 0),
            ctx.contact_scores.get(mk, 0),
        )

    _xb_pick = max(
        (u for u in xb_ns_list if getattr(u, "franchisee_id", None) is not None),
        key=_xb_signal,
        default=None,
    )
    if _xb_pick is not None:
        _base_units = list(result.candidate_units or ([result.matched_unit] if result.matched_unit else []))
        if all(u.match_key != _xb_pick.match_key for u in _base_units):
            result.candidate_units = _base_units + [_xb_pick]

    _units_for_existing = result.candidate_units or (
        [result.matched_unit] if result.matched_unit else []
    )
    existing_list = None
    _existing_buf = []
    _seen_existing_units = set()
    for _u in _units_for_existing:
        _key = _u.match_key
        if _key in _seen_existing_units:
            continue
        _seen_existing_units.add(_key)
        _uid = _u.unit_id
        _fid = _u.franchisee_id
        _idx_key = (_uid, _fid) if _uid is not None else (None, _fid)
        _all_contacts = _contacts_idx.get(_idx_key, [])
        if not _all_contacts:
            continue
        base_dict = dict(_all_contacts[0])
        _names = []
        _seen_names = set()
        _contacts_list = []
        _actual_contacts = _rank_contacts(ctx, base_dict)
        for _cc in _actual_contacts:
            _cn = (_cc.get(ContactField.NAME) or "").strip()
            if _cn and _cn not in _seen_names:
                _seen_names.add(_cn)
                _names.append(_cn)
            _contacts_list.append({
                ContactField.ID:        _cc.get(ContactField.ID),
                ContactField.NAME:      _cc.get(ContactField.NAME),
                ContactField.PHONE1:    _cc.get(ContactField.PHONE1),
                ContactField.PHONE_EXT: _cc.get(ContactField.PHONE_EXT),
                ContactField.PHONE2:    _cc.get(ContactField.PHONE2),
                ContactField.EMAIL1:    _cc.get(ContactField.EMAIL1),
                ContactField.EMAIL2:    _cc.get(ContactField.EMAIL2),
                ContactField.TITLE:     _cc.get(ContactField.TITLE),
                "MatchScore":            _cc.get("MatchScore"),
            })
        base_dict[ContactField.NAME] = " / ".join(_names)
        base_dict["Contacts"] = _contacts_list
        _existing_buf.append(base_dict)
    existing_list = _existing_buf or None

    if not existing_list and result.outcome == Outcome.NEW_UNIT_EXISTING_FRANCHISEE:
        _fid = result.MatchedFranchiseeId or result.matched_franchisee_id
        if _fid is not None:
            _fid_cands = [
                c for c in candidates if c.get("FranchiseeId") == _fid
            ]
            existing_list = _fid_cands[:10] or None

    _xbrand_found = False
    _xbrand_brands = []
    if file_type == FileType.unit_address:
        _xb_source = _filtered if _filtered else _xb_cands_pre
        if not _xb_source and result.outcome == Outcome.NEW_UNIT_NEW_FRANCHISEE:
            def _do_xbrand_lookup(db):
                return load_candidates_xbrand(
                    db, file_type, incoming, _xbrand_name_cache,
                )
            _xb_source = _db_run(_do_xbrand_lookup)
        _xb_cands = [
            c for c in (_xb_source or [])
            if not (fruns_int is not None and str(c.get("Fruns") or "").strip() == str(fruns_int or "").strip())
        ]
        if _xb_cands:
            _xbrand_found = True
            _xbrand_brands = sorted({
                str(c.get("BrandName") or "").strip()
                for c in _xb_cands if c.get("BrandName")
            })
            if not existing_list and result.outcome == Outcome.NEW_UNIT_NEW_FRANCHISEE:
                existing_list = _xb_cands[:5]

    _engine_candidate_count = len(result.candidate_units or [])

    result = _with_fallback_candidates(ctx, result)

    # HQ-phone group follower: put the leader's franchisee candidate first so it is
    # visible and selected regardless of this row's own matching.
    _hq_dec = hq_decisions.get(hq_key) if (hq_decisions is not None and hq_key and hq_leader_rn is not None) else None
    if _hq_dec is not None and _hq_dec.get("unit") is not None:
        _lead_u = _hq_dec["unit"]
        _cur = [u for u in (result.candidate_units or []) if u.match_key != _lead_u.match_key]
        result.candidate_units = ([_lead_u] + _cur)[:10]
        _lead_key = (_lead_u.unit_id, _lead_u.franchisee_id) if _lead_u.unit_id is not None else (None, _lead_u.franchisee_id)
        if _lead_key not in _contacts_idx and _hq_dec.get("contacts"):
            _contacts_idx[_lead_key] = list(_hq_dec["contacts"])

    if result.candidate_units:
            _fb_buf = []
            _seen_fb = set()
            for _u in result.candidate_units:
                _key = _u.match_key
                if _key in _seen_fb:
                    continue
                _seen_fb.add(_key)
                _uid = _u.unit_id
                _fid = _u.franchisee_id
                _idx_key = (_uid, _fid) if _uid is not None else (None, _fid)
                _all_contacts = _contacts_idx.get(_idx_key, [])
                if not _all_contacts:
                    continue
                _base = dict(_all_contacts[0])
                _names = []
                _seen_names = set()
                _contacts_list = []
                _actual_contacts = _rank_contacts(ctx, _base)
                for _cc in _actual_contacts:
                    _cn = (_cc.get(ContactField.NAME) or "").strip()
                    if _cn and _cn not in _seen_names:
                        _seen_names.add(_cn)
                        _names.append(_cn)
                    _contacts_list.append({
                        ContactField.ID:        _cc.get(ContactField.ID),
                        ContactField.NAME:      _cc.get(ContactField.NAME),
                        ContactField.PHONE1:    _cc.get(ContactField.PHONE1),
                        ContactField.PHONE_EXT: _cc.get(ContactField.PHONE_EXT),
                        ContactField.PHONE2:    _cc.get(ContactField.PHONE2),
                        ContactField.EMAIL1:    _cc.get(ContactField.EMAIL1),
                        ContactField.EMAIL2:    _cc.get(ContactField.EMAIL2),
                        ContactField.TITLE:     _cc.get(ContactField.TITLE),
                        "MatchScore":            _cc.get("MatchScore"),
                    })
                _base[ContactField.NAME] = " / ".join(_names)
                _base["Contacts"] = _contacts_list
                _fb_buf.append(_base)
            if _fb_buf:
                existing_list = _fb_buf

    _outcome = result.outcome.value
    _matched_franchisee_id = result.MatchedFranchiseeId or result.matched_franchisee_id

    orig_outcome_str = _outcome
    if _outcome == Outcome.EXISTING_UNIT_NEW_FRANCHISEE.value and _matched_franchisee_id is not None:
        orig_outcome_str = "existing_unit_transfer_franchisee"

    if result.candidate_units:
        # Re-index to the FINAL candidate order (fallback/cross-brand steps re-sort and add
        # candidates). Reuse the engine's per-candidate score dicts where they exist so no
        # signal (e.g. company_franchisee) is lost; compute the full set for the rest.
        _prev_scores = {
            (cs.get("unit_id"), cs.get("franchisee_id")): cs.get("scores")
            for cs in (result.candidate_scores or [])
            if isinstance(cs, dict)
        }
        result.candidate_scores = [
            {
                "candidate_index": idx,
                "unit_id": getattr(u, "unit_id", None),
                "franchisee_id": getattr(u, "franchisee_id", None),
                "scores": _prev_scores.get((getattr(u, "unit_id", None), getattr(u, "franchisee_id", None))) or {
                    "addr":               ctx.addr_score(u),
                    "unit_company":       getattr(ctx, "unit_company_scores", {}).get(u.match_key, 0),
                    "franchisee_company": getattr(ctx, "franchisee_company_scores", {}).get(u.match_key, 0),
                    "contact":            ctx.contact_score(u),
                    "contact_franchisee": getattr(ctx, "contact_vs_franchisee_scores", {}).get(u.match_key, 0),
                    "company_franchisee": getattr(ctx, "company_vs_franchisee_scores", {}).get(u.match_key, 0),
                },
            }
            for idx, u in enumerate(result.candidate_units)
        ]

    if hq_decisions is not None and result.candidate_scores:
        _hq_set = getattr(ctx, "hq_phone_set", frozenset())
        for _cs in result.candidate_scores:
            if isinstance(_cs, dict) and isinstance(_cs.get("scores"), dict):
                _ck = (_cs.get("unit_id"), _cs.get("franchisee_id")) if _cs.get("unit_id") is not None else (None, _cs.get("franchisee_id"))
                _cs["scores"]["hq_phone"] = 100 if _ck in _hq_set else 0

    orig_res = getattr(ctx, "orig_result", None)
    pre_ai_rule_name = orig_res.rule_name if orig_res else None
    pre_ai_rule_slug = orig_res.rule_slug if orig_res else None

    match_detail = {
        "rule_slug":       result.rule_slug,
        "rule_name":       result.rule_name,
        "match_pass":      result.match_pass.value if result.match_pass else None,
        "scores":          result.scores or {},
        "score_sources":    result.score_sources or {},
        "candidate_scores": result.candidate_scores or [],
        "actions":         result.actions or [],
        "matched_unit_id": (
            result.matched_unit.unit_id if result.matched_unit else None
        ),
        "xbrand_found":    _xbrand_found,
        "xbrand_brands":   _xbrand_brands,
        "original_outcome": orig_outcome_str,
        "post_ai_outcome": _outcome,
        "pre_ai_rule_name": pre_ai_rule_name,
        "pre_ai_rule_slug": pre_ai_rule_slug,
    }
    _mt_str = _result_to_match_type(result)
    _ai_reasoning = [result.ai_notes] if result.ai_notes else []

    # The engine already matched an existing unit by address (e.g. Rule 25,
    # 100% address) -> keep that unit; the cross-brand hit only supplies the
    # franchisee (transfer) and still routes to review.
    _engine_matched_existing_unit = (
        result.matched_unit is not None
        and _outcome in {
            Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE.value,
            Outcome.EXISTING_UNIT_NEW_FRANCHISEE.value,
        }
    )
    if _xbrand_found:
        _xb_fid = (
            _xb_pick.franchisee_id if _xb_pick is not None
            else next((c.get("FranchiseeId") for c in _xb_cands if c.get("FranchiseeId")), None)
        )
        _xb_why = ""
        if _xb_pick is not None and _xb_pick.franchisee_id == _xb_fid:
            _mk = _xb_pick.match_key
            _xb_why = (
                f" Chosen cross-brand candidate: '{getattr(_xb_pick, 'franchisee_company', '') or getattr(_xb_pick, 'unit_company', '')}' "
                f"({getattr(_xb_pick, 'brandname', '') or ', '.join(_xbrand_brands)}), "
                f"best signal {_xb_signal(_xb_pick)}% "
                f"[company→franchisee {ctx.franchisee_company_scores.get(_mk, 0)}%, "
                f"contact→franchisee {ctx.contact_vs_franchisee_scores.get(_mk, 0)}%]."
            )
        _mt_str = MatchType.need_review.value
        if _engine_matched_existing_unit:
            if (
                _outcome == Outcome.EXISTING_UNIT_NEW_FRANCHISEE.value
                and _matched_franchisee_id is None
                and _xb_pick is not None
            ):
                _matched_franchisee_id = _xb_fid
            _ai_reasoning.append(
                f"• Cross-brand match found (brands: {', '.join(_xbrand_brands)}). "
                f"Existing unit kept; franchisee ID {_matched_franchisee_id}." + _xb_why
            )
        else:
            _outcome = Outcome.NEW_UNIT_EXISTING_FRANCHISEE.value
            _matched_franchisee_id = _xb_fid
            _ai_reasoning.append(
                f"• Cross-brand match found. Overridden to new unit existing "
                f"franchisee owned by franchisee ID {_matched_franchisee_id} "
                f"(found in brands: {', '.join(_xbrand_brands)})." + _xb_why
            )
    hq_decision_out = None
    if hq_decisions is not None and hq_key and _outcome in _HQ_UNIT_OUTCOMES:
        _grp = {
            "key": hq_key,
            "role": "leader" if hq_leader_rn is None else "follower",
            "leader_row": row_number if hq_leader_rn is None else hq_leader_rn,
            "inherited": False,
        }
        if hq_leader_rn is None:
            _g_fid = _effective_franchisee_id(result, _outcome, _matched_franchisee_id)
            _g_unit = None
            if _g_fid is not None:
                _pool = ([result.matched_unit] if result.matched_unit else []) + list(result.candidate_units or [])
                _g_unit = next((u for u in _pool if getattr(u, "franchisee_id", None) == _g_fid), None)
            _g_contacts = None
            if _g_unit is not None:
                _g_contacts = _contacts_idx.get(
                    (_g_unit.unit_id, _g_unit.franchisee_id) if _g_unit.unit_id is not None else (None, _g_unit.franchisee_id)
                )
            hq_decision_out = {
                "key": hq_key, "franchisee_id": _g_fid, "unit": _g_unit,
                "contacts": list(_g_contacts) if _g_contacts else None, "row": row_number,
            }
        elif _hq_dec is not None:
            _g_fid = _hq_dec["franchisee_id"]
            _eng_fid = _effective_franchisee_id(result, _outcome, _matched_franchisee_id)
            _has_unit = (
                result.matched_unit is not None
                and _outcome in {Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE.value, Outcome.EXISTING_UNIT_NEW_FRANCHISEE.value}
            )
            if _has_unit:
                if _g_fid is not None and getattr(result.matched_unit, "franchisee_id", None) == _g_fid:
                    _outcome = Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE.value
                else:
                    _outcome = Outcome.EXISTING_UNIT_NEW_FRANCHISEE.value   # transfer (or new) franchisee
            else:
                _outcome = (
                    Outcome.NEW_UNIT_EXISTING_FRANCHISEE.value if _g_fid is not None
                    else Outcome.NEW_UNIT_NEW_FRANCHISEE.value
                )
            _matched_franchisee_id = _g_fid
            _grp["inherited"] = True
            if _eng_fid != _g_fid:
                # Overrode a different franchisee this row matched on its own -> keep a human in the loop.
                _mt_str = MatchType.need_review.value
            _ai_reasoning.append(
                f"• HQ phone group: franchisee inherited from row {hq_leader_rn} "
                f"({'franchisee ID ' + str(_g_fid) if _g_fid is not None else 'new franchisee'})."
            )
        match_detail["hq_group"] = _grp

    _new_unit_outcomes = {Outcome.NEW_UNIT_EXISTING_FRANCHISEE.value, Outcome.NEW_UNIT_NEW_FRANCHISEE.value}
    _eff_unit_id = None if (_outcome in _new_unit_outcomes) else (result.matched_unit.unit_id if result.matched_unit else None)
    match_detail["matched_unit_id"] = _eff_unit_id
    match_detail["MatchedUnitId"] = _eff_unit_id

    _rs_val = (
        ReviewStatus.pending.value
        if _mt_str == MatchType.need_review.value
        or _xbrand_found
        or result.needs_human_review
        else ReviewStatus.approved.value
    )
    _brand_resolved = resolve_brand_name(brandname, incoming)

    row_to_insert = {
        "ProjectId":            project_id,
        "BrandName":            _brand_resolved,
        "Fruns":                fruns_int,
        "FileTypeId":           FILE_TYPE_IDS.get(_val(file_type)),
        "RowNumber":            row_number,
        "DataHash":             _data_hash,
        "IncomingData":         incoming_for_storage,
        "ExistingData":         existing_list,
        "ReviewStatusId":       REVIEW_STATUS_IDS.get(_val(_rs_val)),
        "MatchDetails":         match_detail,
        "OutcomeId":            OUTCOME_IDS.get(_val(_outcome)),
        "MatchedUnitId":        _eff_unit_id,
        "MatchedFranchiseeId":  _matched_franchisee_id,
        "MatchTypeId":          MATCH_TYPE_IDS.get(_val(_mt_str)),
        "EngineCandidateCount": _engine_candidate_count,
        "AiReasoning":          _ai_reasoning,
    }

    return {
        "row_to_insert": row_to_insert,
        "matched_unit_id": _eff_unit_id,
        "brandname": _brand_resolved,
        "hq_decision": hq_decision_out,
    }



_TOP_CONTACT_FIELDS = (
    ContactField.ID, ContactField.PHONE1, ContactField.PHONE_EXT, ContactField.PHONE2,
    ContactField.EMAIL1, ContactField.EMAIL2, ContactField.TITLE,
    ContactField.LINKEDIN, ContactField.FACEBOOK,
)


def _rank_contacts(ctx: MatchContext, base: dict) -> list[dict]:
    """
    Return base["Contacts"] ordered best-match-first against the incoming contacts,
    using the same ContactMatcher as the engine (stable: ties keep DB order).
    Each contact gets a "MatchScore"; the top-level contact fields of `base`
    are re-pointed at the best contact so they stay consistent with the name order.
    """
    contacts = [dict(c) for c in (base.get("Contacts") or [])]
    incoming = list(getattr(ctx.incoming, "contacts", None) or [])
    if not contacts or not incoming:
        return contacts
    fm = ctx._contact_fm
    for c in contacts:
        name = (c.get(ContactField.NAME) or "").strip()
        c["MatchScore"] = fm.score(incoming, [name]) if name else 0
    contacts.sort(key=lambda c: -c["MatchScore"])  # stable
    top = contacts[0]
    for f in _TOP_CONTACT_FIELDS:
        if f in top:
            base[f] = top.get(f)
    return contacts


def _with_fallback_candidates(ctx: MatchContext, result: RuleResult) -> RuleResult:
    MIN_TRESHOLD_CANDIDATE = settings.MIN_TRESHOLD_CANDIDATE
    if result:
        _uco  = getattr(ctx, "unit_company_scores", {})
        _frco = getattr(ctx, "franchisee_company_scores", {})
        _ctfr = getattr(ctx, "contact_vs_franchisee_scores", {})

        def _best_signal_score(u):
            addr    = ctx.addr_score(u)
            company = max(_uco.get(u.match_key, 0), _frco.get(u.match_key, 0))
            contact = max(ctx.contact_score(u), _ctfr.get(u.match_key, 0))
            hq = 101 if u.match_key in getattr(ctx, "hq_phone_set", ()) else 0   # HQ-phone hit (toggle on)
            return max(addr, company, contact, hq)

        existing_cands = list(result.candidate_units or [])
        if result.matched_unit and not any(u.match_key == result.matched_unit.match_key for u in existing_cands):
            existing_cands.insert(0, result.matched_unit)

        top_addr = sorted(ctx.db, key=lambda u: ctx.addr_score(u), reverse=True)[:10]
        top_company = sorted(
            ctx.db,
            key=lambda u: max(_uco.get(u.match_key, 0), _frco.get(u.match_key, 0)),
            reverse=True,
        )[:10]
        top_contact = sorted(
            ctx.db,
            key=lambda u: max(ctx.contact_score(u), _ctfr.get(u.match_key, 0)),
            reverse=True,
        )[:10]

        seen_keys: set = set()
        seen_group_keys: set = set()
        merged: list = []

        for u in existing_cands:
            seen_keys.add(u.match_key)
            fid = getattr(u, "franchisee_id", None)
            co = (getattr(u, 'unit_company', '') or getattr(u, 'franchisee_company', '') or '').strip().lower()
            if fid is not None:
                seen_group_keys.add((fid, co))
            merged.append(u)

        for u in top_addr + top_company + top_contact:
            if u.match_key in seen_keys:
                continue
            if _best_signal_score(u) < MIN_TRESHOLD_CANDIDATE:
                continue
            fid = getattr(u, "franchisee_id", None)
            co = (getattr(u, 'unit_company', '') or getattr(u, 'franchisee_company', '') or '').strip().lower()
            group_key = (fid, co) if fid is not None else None
            if group_key is not None and group_key in seen_group_keys:
                continue
            seen_keys.add(u.match_key)
            if group_key is not None:
                seen_group_keys.add(group_key)
            merged.append(u)

        sorted_candidates = sorted(merged, key=_best_signal_score, reverse=True)
        result.candidate_units = sorted_candidates[:10]

        if not result.scores and result.candidate_units:
            top = result.candidate_units[0]
            result.scores = {
                "addr":               ctx.addr_score(top),
                "unit_company":       _uco.get(top.match_key, 0),
                "franchisee_company": _frco.get(top.match_key, 0),
                "contact":            ctx.contact_score(top),
                "contact_franchisee": _ctfr.get(top.match_key, 0),
            }
    return result


def _process_streaming(
    project_id: str,
    file_path: str,
    file_type: FileType,
    uploaded_by_id: str,
    fuzzy_threshold: float,
    sheet_name: str | None = None,
    task=None,
) -> dict:
    """Disk-backed per-brand import — bounded RAM for large files."""
    task_id = task.request.id if task else None
    log_import_runtime_profile(project_id=project_id, task_id=task_id)
    chunk_size = get_import_chunk_size()
    progress_every = settings.IMPORT_PROGRESS_EVERY

    _display_name = file_path.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if "_" in _display_name:
        _display_name = "_".join(_display_name.split("_")[1:])

    db_init = SessionLocal()
    try:
        project_obj = get_project(db_init, project_id)
        if not project_obj:
            raise ValueError(f"Project {project_id} not found.")
        project_id_int = project_obj.Id
        hq_enabled = _hq_group_enabled(getattr(project_obj, "ProjectSettings", None), file_type)
    finally:
        db_init.close()

    def _setup(db):
        update_project_status(db, project_id_int, ProjectStatus.processing)
        if task_id:
            upsert_task(
                db, task_id=task_id, user_id=uploaded_by_id, task_type="import",
                project_id=project_id, file_name=_display_name, status="STARTED",
            )
    _db_run(_setup)

    _task_meta = {
        "user_id": uploaded_by_id,
        "project_id": project_id,
        "file_name": _display_name,
        "task_type": "import",
    }

    if task:
        task.update_state(
            state="PROGRESS",
            meta=import_progress_meta(0, 0, "parsing_file", **_task_meta),
        )

    file_bytes = read_file(file_path)
    source = None
    con = None
    inmemory: InMemoryImport | None = None
    staging = None
    try:
        source = _parse_file_for_import(
            file_bytes, file_path, file_type, sheet_name=sheet_name,
            project_id=project_id, task_id=task_id, group_by_address=True,
        )
        del file_bytes
        if isinstance(source, InMemoryImport):
            inmemory = source
            raw_totalRecords = inmemory.raw_total
            deduped_rows = inmemory.deduped_total
        else:
            staging = source
            con = _duckdb_connect_staging(staging)
            deduped_rows = con.execute("SELECT COUNT(*) FROM raw").fetchone()[0]
            raw_totalRecords = staging.raw_total

        if deduped_rows == 0:
            def _complete_empty(db):
                update_project_status(db, project_id_int, ProjectStatus.completed)
                project = get_project(db, project_id_int)
                if project:
                    project.totalRecords = raw_totalRecords
                if task_id:
                    mark_task_terminal(db, task_id, status="SUCCESS")
            _db_run(_complete_empty)
            logger.warning("process_project.empty_file", project_id=project_id)
            return {"project_id": project_id, "total_rows": 0}

        if inmemory:
            brand_keys = _inmemory_brand_keys(inmemory.brand_groups)
            grand_total = inmemory.deduped_total
            _host_dir = None
        else:
            brand_keys = _duckdb_brand_keys(con, staging.fruns_col)
            grand_total = staging.deduped_total
            _host_dir = staging.tmp_dir

        if task and grand_total > 0:
            task.update_state(
                state="PROGRESS",
                meta=import_progress_meta(0, grand_total, "loading_candidates", **_task_meta),
            )

        db3 = SessionLocal()
        applied_row_numbers = set()
        applied_unit_ids = set()
        try:
            fuzzy_threshold = get_setting_typed(db3, "fuzzy_match_threshold", fuzzy_threshold)
            fuzzy_company_threshold = get_setting_typed(
                db3, "fuzzy_company_threshold", settings.FUZZY_COMPANY_THRESHOLD,
            )
            fuzzy_contact_threshold = get_setting_typed(
                db3, "fuzzy_contact_threshold", settings.FUZZY_CONTACT_THRESHOLD,
            )
            use_ai = get_setting_typed(db3, "ai_match_enabled", False)
            
            project_db_id = db3.execute(
                select(DBProject.Id).where(DBProject.ProjectId == project_id)
            ).scalar()
            if project_db_id is not None:
                applied_row_numbers = set(
                    db3.execute(
                        select(DBRecord.RowNumber).where(
                            DBRecord.ProjectId == project_db_id,
                            DBRecord.ReviewStatusId == REVIEW_STATUS_IDS[_val(ReviewStatus.applied)]
                        )
                    ).scalars().all()
                )
                applied_unit_ids = set()
        finally:
            db3.close()

        thresholds = MatchThresholds(
            address=int(fuzzy_threshold),
            company=int(fuzzy_company_threshold),
            contact=int(fuzzy_contact_threshold),
        )
        engine = RuleEngine(thresholds=thresholds, use_ai=use_ai)
        _xbrand_name_cache = BoundedLRUCache(maxsize=settings.XBRAND_CACHE_MAX)
        total_processed = 0
        total_rows = 0
        records_inserted = 0
        records_skipped = 0
        next_row_number = 1

        for fruns_val in brand_keys:
            if inmemory:
                brand_rows = inmemory.brand_groups.get(fruns_val, [])
                brand_row_count = len(brand_rows)
                brandname = _inmemory_first_brandname(brand_rows, inmemory.brand_col)
            else:
                brand_row_count = _duckdb_materialize_brand_rows(
                    con, staging, fruns_val, file_type,
                    group_by_address=True,
                    project_id=project_id,
                    row_number_start=next_row_number,
                )
                brandname = _duckdb_first_brandname(
                    con, staging.fruns_col, fruns_val, staging.brand_col,
                )
            total_rows += brand_row_count
            next_row_number += brand_row_count

            if fruns_val in ("__all__", "__unknown__"):
                fruns_int = None
                brandname = None
                fruns_set = None
            else:
                try:
                    fruns_int = int(float(fruns_val))
                except (TypeError, ValueError):
                    fruns_int = None
                fruns_set = {fruns_int} if fruns_int is not None else None

            db_cand = SessionLocal()
            try:
                try:
                    candidates = load_candidates(
                        db_cand, file_type, fruns_set=fruns_set, project_id=project_id,
                    )
                except Exception as exc:
                    from app.tasks._task_helpers import _humanize_error
                    err = _humanize_error(exc)
                    logger.error(
                        "process_project.candidates_failed",
                        error=str(exc), user_message=err, project_id=project_id,
                    )
                    _mark_failed(project_id, err, task_id)
                    raise
            finally:
                db_cand.close()

            candidates_ns = [_to_ns(c) for c in candidates]

            logger.debug(
                "import.brand.started",
                project_id=project_id,
                brand=brandname,
                fruns=fruns_val,
                grouped_rows=brand_row_count,
                candidates=len(candidates),
                xbrand_cache_size=len(_xbrand_name_cache),
                host=get_host_snapshot(_host_dir),
            )

            matched_unit_ids: set[int] = set(applied_unit_ids)
            candidates_by_id: dict[int, dict] = {
                c["UnitId"]: c for c in candidates if c.get("UnitId") is not None
            }
            _contacts_idx: dict[any, list[dict]] = defaultdict(list)
            for _c in candidates:
                _uid = _c.get("UnitId")
                _fid = _c.get("FranchiseeId")
                _key = (_uid, _fid) if _uid is not None else (None, _fid)
                _contacts_idx[_key].append(_c)

            if inmemory:
                chunk_source = iter_chunks(brand_rows, chunk_size)
            else:
                chunk_source = _duckdb_iter_grouped_batches(con, chunk_size)

            # HQ-phone grouping (toggle on): leaders first, then followers; decisions stay within this brand.
            hq_decisions: dict | None = None
            if hq_enabled:
                hq_decisions = {}
                chunk_source = hq_two_phase_chunks(
                    (lambda: iter_chunks(brand_rows, chunk_size)) if inmemory
                    else (lambda: _duckdb_iter_grouped_batches(con, chunk_size)),
                    chunk_size,
                )

            from concurrent.futures import ThreadPoolExecutor
            max_workers = settings.IMPORT_MAX_WORKERS

            for chunk_rows in chunk_source:
                with SessionLocal() as db_check:
                    db_check.expire_all()
                    proj = db_check.query(DBProject).filter(DBProject.ProjectId == project_id).first()
                    if proj and proj.Status == ProjectStatus.failed and proj.ErrorMessage == "Stopped by user":
                        logger.info("process_streaming.aborted_by_user", project_id=project_id)
                        raise RuntimeError("Task stopped by user.")

                rows_to_insert = []
                rows_to_process = []
                for idx, incoming_raw in enumerate(chunk_rows):
                    row_number = int(incoming_raw["_row_number"])
                    if row_number in applied_row_numbers:
                        records_skipped += 1
                        continue
                    rows_to_process.append(incoming_raw)

                if rows_to_process:
                    executor = ThreadPoolExecutor(max_workers=max_workers)
                    try:
                        futures = [
                            executor.submit(
                                _process_single_row,
                                row,
                                brandname,
                                fruns_int,
                                file_type,
                                project_id,
                                engine,
                                candidates_ns,
                                _contacts_idx,
                                candidates,
                                _xbrand_name_cache,
                                hq_decisions,
                            )
                            for row in rows_to_process
                        ]

                        for idx, fut in enumerate(futures):
                            res = fut.result()
                            if res.get("skipped"):
                                records_skipped += 1
                                continue
                            if hq_decisions is not None and res.get("hq_decision"):
                                hq_decisions.setdefault(res["hq_decision"]["key"], res["hq_decision"])
                            rows_to_insert.append(res["row_to_insert"])
                            if res["matched_unit_id"] is not None:
                                matched_unit_ids.add(res["matched_unit_id"])

                            if task is not None and grand_total > 0:
                                _row_done = total_processed + idx + 1
                                if _row_done % progress_every == 0:
                                    _brand_for_row = res.get("brandname") or brandname
                                    _stage = (
                                        f"matching_{_brand_for_row.lower().replace(' ', '_')}"
                                        if _brand_for_row else "matching_records"
                                    )
                                    task.update_state(
                                        state="PROGRESS",
                                        meta=import_progress_meta(_row_done, grand_total, _stage, **_task_meta),
                                    )
                    except Exception:
                        executor.shutdown(wait=False, cancel_futures=True)
                        raise
                    else:
                        executor.shutdown(wait=True)

                def _write_chunk(db, _rows=rows_to_insert, _n=len(chunk_rows)):
                    nonlocal records_inserted
                    bulk_insert_records(db, _rows)
                    records_inserted += len(_rows)
                    if task_id:
                        update_task_progress(
                            db, task_id, current=total_processed + len(chunk_rows), total=grand_total, status="PROGRESS"
                        )
                _db_run(_write_chunk)
                total_processed += len(chunk_rows)
                del chunk_rows, rows_to_insert

            if fruns_int is not None and brandname:
                _db_run(lambda db: get_or_create_brand(
                    db, brand_name=brandname, file_type=file_type, fruns=fruns_int,
                ))

            if not inmemory:
                _duckdb_drop_grouped(con)
            elif fruns_val in inmemory.brand_groups:
                del inmemory.brand_groups[fruns_val]
            _xbrand_name_cache.clear()
            del candidates, candidates_ns, candidates_by_id, _contacts_idx
            release_brand_memory(
                project_id=project_id, brand=brandname, fruns=fruns_val,
            )

        def _finalize(db):
            update_project_status(db, project_id_int, ProjectStatus.review)
            project = get_project(db, project_id_int)
            if project:
                project.totalRecords = raw_totalRecords
            if task_id:
                mark_task_terminal(db, task_id, status="SUCCESS")
        _db_run(_finalize)

        if task:
            task.update_state(
                state="PROGRESS",
                meta=import_progress_meta(
                    total_processed, grand_total, "completed", complete=True, **_task_meta
                ),
            )

        logger.info(
            "process_project.completed",
            project_id=project_id,
            raw_total=raw_totalRecords,
            deduped_total=grand_total,
            grouped_total=total_rows,
            records_inserted=records_inserted,
            records_skipped=records_skipped,
            inmemory=inmemory is not None,
        )
        return {"project_id": project_id, "total_rows": total_rows}
    finally:
        if con is not None:
            con.close()
        cleanup_import_source(source)


def _process(
    project_id: str,
    file_path: str,
    file_type: FileType,
    uploaded_by_id: str,
    fuzzy_threshold: float,
    sheet_name: str | None = None,
    task=None,
) -> dict:
    if file_type == FileType.hq_address:
        return _process_hq(
            project_id, file_path, file_type, uploaded_by_id,
            fuzzy_threshold, sheet_name=sheet_name, task=task,
        )

    if file_type == FileType.partial_update:
        return _process_partial(
            project_id, file_path, file_type, uploaded_by_id,
            fuzzy_threshold, sheet_name=sheet_name, task=task,
        )

    return _process_streaming(
        project_id, file_path, file_type, uploaded_by_id,
        fuzzy_threshold, sheet_name=sheet_name, task=task,
    )


def _mark_failed(project_id: str, error: str, task_id: str | None = None) -> None:
    def _fn(db):
        from sqlalchemy import delete as sa_delete
        from app.models.project import Record
        from app.enums import ReviewStatus
        from app.db.crud_project import _REVIEW_STATUS_IDS, _val

        project = get_project(db, project_id)
        pid_int = project.Id if project else None
        if pid_int:
            applied_id = _REVIEW_STATUS_IDS.get(_val(ReviewStatus.applied))
            archived_id = _REVIEW_STATUS_IDS.get(_val(ReviewStatus.archived))
            stmt = sa_delete(Record).where(Record.ProjectId == pid_int)
            if applied_id is not None:
                stmt = stmt.where(Record.ReviewStatusId != applied_id)
            if archived_id is not None:
                stmt = stmt.where(Record.ReviewStatusId != archived_id)
            db.execute(stmt)
            update_project_status(db, pid_int, ProjectStatus.failed, error)
        if task_id:
            mark_task_terminal(db, task_id, status="FAILURE", error_message=error)

    _db_run(_fn)

