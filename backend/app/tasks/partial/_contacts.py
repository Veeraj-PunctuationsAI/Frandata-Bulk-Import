"""Contact sub-type processors:
  - contact_social     (list6)  — global name fuzzy search
  - contact_by_id      (list7_8) — direct contact_id, auto-approved
  - contacts_for_franchisee (list9) — add contacts under a franchisee_id
  - contacts_by_company     (list10) — add contacts by company name match
"""
from __future__ import annotations

import structlog

from app.enums import MatchType, Outcome, ReviewStatus, ContactField
from app.services.apply.standards import sanitize_record
from app.tasks.partial._helpers import _MAX_IN, _base_record, _classify_match_type, _empty_counts
from app.tasks._task_helpers import _rows_have_col, _unique_col_values

logger = structlog.get_logger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# contact_social — update contact fields by name, global search
# ─────────────────────────────────────────────────────────────────────────────

def process_contact_social(db, project_id, rows, uploaded_by_id, fuzzy_threshold, fuzzy_contact_threshold=None, **_kwargs) -> tuple[list, dict]:
    fuzzy_threshold = fuzzy_contact_threshold if fuzzy_contact_threshold is not None else fuzzy_threshold
    from app.tasks.load_candidates import load_contact_candidates_by_names
    from app.matching.normalizer import normalize_contact
    from rapidfuzz import fuzz

    # Collect all contact names from the file for a single upfront batch query
    contact_names = [
        str(row.get(ContactField.NAME) or "")
        for row in rows
        if row.get(ContactField.NAME)
    ]

    # Pure contact-table search — no unit / address tables involved
    all_candidates = load_contact_candidates_by_names(db, contact_names, applied_unit_ids=set())

    logger.debug(
        "partial_update.contact_social.candidates_loaded",
        rows=len(rows), candidates=len(all_candidates),
    )

    records = []
    counts = _empty_counts()

    for idx, row in enumerate(rows):
        if idx % 50 == 0:
            from app.tasks.partial import is_project_cancelled
            if is_project_cancelled(db, project_id):
                raise RuntimeError("Task stopped by user.")
        row_number = int(row["_row_number"])
        incoming_raw = {k: v for k, v in row.items() if k != "_row_number"}
        incoming = sanitize_record(incoming_raw)

        inc_name = normalize_contact(str(incoming.get(ContactField.NAME) or ""))
        best: dict | None = None
        best_score = 0.0
        for c in all_candidates:
            score = fuzz.token_sort_ratio(inc_name, normalize_contact(str(c.get(ContactField.NAME) or "")))
            if score > best_score:
                best_score = score
                best = c

        if best and best_score >= fuzzy_threshold:
            outcome = Outcome.UPDATED_CONTACT
            match_type = _classify_match_type(
                str(incoming.get(ContactField.NAME) or ""),
                str(best.get(ContactField.NAME) or ""),
                best_score,
                normalizer=normalize_contact,
            )
            existing_data = [best]
            match_detail = {
                "rule": "contact_social_name_match",
                "score": round(best_score, 2),
                "matched_contact_id": best[ContactField.ID],
            }
            fid = best.get("FranchiseeId")
            review_status = ReviewStatus.approved
            counts["auto_approved"] += 1
        else:
            outcome = Outcome.NEW_CONTACT
            match_type = MatchType.new_record
            existing_data = []
            match_detail = {"rule": "contact_social_no_match", "score": round(best_score, 2)}
            fid = None
            review_status = ReviewStatus.pending
            counts["new_record"] += 1

        records.append(_base_record(
            project_id, row_number, incoming, outcome, match_type,
            uploaded_by_id, existing_data=existing_data,
            match_detail=match_detail,
            review_status=review_status,
            franchisee_id=fid,
            confidence=round(best_score, 2) if best else None,
            incoming_raw=incoming_raw,
        ))

    return records, counts


# ─────────────────────────────────────────────────────────────────────────────
# contact_by_id — direct contact_id lookup, auto-approved on match
# ─────────────────────────────────────────────────────────────────────────────

def process_contact_by_id(db, project_id, rows, uploaded_by_id, fuzzy_threshold, **_kwargs) -> tuple[list, dict]:
    from sqlalchemy import select
    from app.models.existing_data import Contact, FranchiseeContact

    # Batch-load all contact_ids present in the file
    contact_ids: list[int] = []
    if _rows_have_col(rows, ContactField.ID):
        for v in _unique_col_values(rows, ContactField.ID):
            try:
                contact_ids.append(int(v))
            except (TypeError, ValueError):
                pass

    contact_map: dict[int, dict] = {}
    for i in range(0, len(contact_ids), _MAX_IN):
        batch = contact_ids[i : i + _MAX_IN]
        
        db_rows = (db.execute(
            select(
                Contact.Id, 
                Contact.Name, 
                Contact.Phone1,
                Contact.Ext1,
                Contact.Phone2,
                Contact.Email,
                Contact.Email2,
                Contact.Title,
                Contact.LinkedIn,
                Contact.Facebook,
                FranchiseeContact.FranchiseeID)
            .outerjoin(FranchiseeContact, FranchiseeContact.ContactID == Contact.Id)
            .where(Contact.Id.in_(batch))
        )).all()
        seen: set[int] = set()
        for r in db_rows:
            if r.Id in seen:
                continue
            seen.add(r.Id)
            contact_map[r.Id] = {
                ContactField.ID: r.Id,
                ContactField.PHONE1: r.Phone1,
                ContactField.PHONE_EXT: r.Ext1,
                ContactField.PHONE2: r.Phone2,
                ContactField.EMAIL1: r.Email,
                ContactField.EMAIL2: r.Email2,
                ContactField.TITLE: r.Title,
                ContactField.NAME: r.Name,
                ContactField.LINKEDIN: r.LinkedIn,
                ContactField.FACEBOOK: r.Facebook,
                "FranchiseeId": r.FranchiseeID,
            }

    logger.debug("partial_update.contact_by_id.batch_loaded", contacts=len(contact_map))

    records = []
    counts = _empty_counts()

    for idx, row in enumerate(rows):
        if idx % 50 == 0:
            from app.tasks.partial import is_project_cancelled
            if is_project_cancelled(db, project_id):
                raise RuntimeError("Task stopped by user.")
        row_number = int(row["_row_number"])
        incoming_raw = {k: v for k, v in row.items() if k != "_row_number"}
        incoming = sanitize_record(incoming_raw)

        cid_raw = incoming.get(ContactField.ID)
        try:
            cid = int(cid_raw) if cid_raw else None
        except (TypeError, ValueError):
            cid = None

        if cid is None:
            records.append(_base_record(
                project_id, row_number, incoming, Outcome.REVIEW, MatchType.need_review,
                uploaded_by_id, match_detail={"rule": "contact_by_id_no_id"},
                review_status=ReviewStatus.pending,
                incoming_raw=incoming_raw,
            ))
            counts["need_review"] += 1
            continue

        hit = contact_map.get(cid)
        if hit:
            records.append(_base_record(
                project_id, row_number, incoming, Outcome.UPDATED_CONTACT, MatchType.exact_match,
                 uploaded_by_id, existing_data=[hit],
                 match_detail={"rule": "contact_by_id_match", "matched_unit_id": hit[ContactField.ID]},
                 review_status=ReviewStatus.approved,
                 franchisee_id=hit.get("FranchiseeId"),
                 incoming_raw=incoming_raw,
            ))
            counts["auto_approved"] += 1
        else:
            records.append(_base_record(
                project_id, row_number, incoming, Outcome.REVIEW, MatchType.need_review,
                uploaded_by_id,
                match_detail={"rule": "contact_by_id_not_found", "contact_id": cid},
                review_status=ReviewStatus.pending,
                incoming_raw=incoming_raw,
            ))
            counts["need_review"] += 1

    return records, counts


# ─────────────────────────────────────────────────────────────────────────────
# contacts_for_franchisee — add contacts under a given franchisee_id
# ─────────────────────────────────────────────────────────────────────────────

def process_contacts_for_franchisee(db, project_id, rows, uploaded_by_id, fuzzy_threshold, fuzzy_contact_threshold=None, **_kwargs) -> tuple[list, dict]:
    fuzzy_threshold = fuzzy_contact_threshold if fuzzy_contact_threshold is not None else fuzzy_threshold
    from app.tasks.load_candidates import load_contacts_by_franchisee_ids
    from app.matching.normalizer import normalize_contact
    from rapidfuzz import fuzz

    fids_in_file: list[int] = []
    if _rows_have_col(rows, "FranchiseeId"):
        for v in _unique_col_values(rows, "FranchiseeId"):
            try:
                fids_in_file.append(int(v))
            except (TypeError, ValueError):
                pass

    by_franchisee = load_contacts_by_franchisee_ids(db, fids_in_file, applied_unit_ids=set())

    records = []
    counts = _empty_counts()

    for idx, row in enumerate(rows):
        if idx % 50 == 0:
            from app.tasks.partial import is_project_cancelled
            if is_project_cancelled(db, project_id):
                raise RuntimeError("Task stopped by user.")
        row_number = int(row["_row_number"])
        incoming_raw = {k: v for k, v in row.items() if k != "_row_number"}
        incoming = sanitize_record(incoming_raw)

        fid_raw = incoming.get("FranchiseeId")
        try:
            fid = int(fid_raw) if fid_raw else None
        except (TypeError, ValueError):
            fid = None

        if fid is None:
            records.append(_base_record(
                project_id, row_number, incoming, Outcome.REVIEW, MatchType.need_review,
                uploaded_by_id, match_detail={"rule": "contacts_for_franchisee_no_id"},
                review_status=ReviewStatus.pending,
                incoming_raw=incoming_raw,
            ))
            counts["need_review"] += 1
            continue

        existing_contacts = by_franchisee.get(fid, [])
        inc_name = normalize_contact(str(incoming.get(ContactField.NAME) or ""))
        best: dict | None = None
        best_score = 0.0
        for c in existing_contacts:
            score = fuzz.token_sort_ratio(inc_name, normalize_contact(str(c.get(ContactField.NAME) or "")))
            if score > best_score:
                best_score = score
                best = c

        logger.debug(
            "partial_update.contacts_for_franchisee.contact_match_score",
            project_id=project_id,
            row_number=row_number,
            franchisee_id=fid,
            incoming_name=str(incoming.get(ContactField.NAME) or ""),
            matched_name=str(best.get(ContactField.NAME) or "") if best else None,
            score=best_score,
            fuzzy_threshold=fuzzy_threshold,
        )

        if best and best_score >= fuzzy_threshold:
            # Near-duplicate name — route to review
            outcome = Outcome.EXISTING_CONTACT_UPDATED
            match_type = _classify_match_type(
                str(incoming.get(ContactField.NAME) or ""),
                str(best.get(ContactField.NAME) or ""),
                best_score,
                normalizer=normalize_contact,
            )
            existing_data = [best]
            match_detail = {"rule": "contacts_for_franchisee_possible_dup", "score": best_score, "matched_unit_id": best[ContactField.ID]}
            counts["need_review"] += 1
        else:
            outcome = Outcome.NEW_CONTACT
            match_type = MatchType.new_record
            existing_data = []
            match_detail = {"rule": "contacts_for_franchisee_new_contact", "franchisee_id": fid}
            counts["new_record"] += 1

        records.append(_base_record(
            project_id, row_number, incoming, outcome, match_type,
            uploaded_by_id, existing_data=existing_data,
            match_detail=match_detail,
            review_status=ReviewStatus.pending,
            franchisee_id=fid,
            confidence=round(best_score, 2) if best else None,
            incoming_raw=incoming_raw,
        ))

    return records, counts


# ─────────────────────────────────────────────────────────────────────────────
# contacts_by_company — add contacts, match franchisee by company name
# ─────────────────────────────────────────────────────────────────────────────

def process_contacts_by_company(
    db, project_id, rows, uploaded_by_id, fuzzy_threshold,
    fuzzy_company_threshold=None, fuzzy_contact_threshold=None, **_kwargs,
) -> tuple[list, dict]:
    from sqlalchemy import select, or_
    from app.models.existing_data import Franchisee
    from app.tasks.load_candidates import load_contacts_by_franchisee_ids
    from app.matching.normalizer import normalize_company, normalize_contact, raw_prep
    from rapidfuzz import fuzz

    company_threshold = fuzzy_company_threshold if fuzzy_company_threshold is not None else fuzzy_threshold
    contact_threshold = fuzzy_contact_threshold if fuzzy_contact_threshold is not None else fuzzy_threshold

    _SKIP = {"llc", "inc", "corp", "co", "ltd", "group", "the", "and", "of", "ssr", "dba"}

    def _search_tokens(name: str) -> list[str]:
        """All meaningful words (≥3 chars, not stop-words) from normalize_company output."""
        out = []
        for word in normalize_company(name).split():
            if len(word) >= 3 and word not in _SKIP:
                out.append(word.upper())
        return out

    def _get_company_name(row: dict) -> str:
        return str(row.get("CompanyName") or row.get("FranchiseeCompany") or "").strip()

    # ── Step 1: unique company names from the file
    co_col = "CompanyName" if _rows_have_col(rows, "CompanyName") else ("FranchiseeCompany" if _rows_have_col(rows, "FranchiseeCompany") else None)
    unique_companies: list[str] = []
    if co_col and _rows_have_col(rows, co_col):
        unique_companies = [
            str(v).strip() for v in _unique_col_values(rows, co_col) if str(v).strip()
        ]

    # ── Step 2: batch franchisee lookup — OR-LIKE on all meaningful tokens
    all_tokens: set[str] = set()
    for co in unique_companies:
        all_tokens.update(_search_tokens(co))

    all_franchisees: list = []
    _TOKEN_CHUNK = 50
    token_list = sorted(all_tokens)
    for i in range(0, max(len(token_list), 1), _TOKEN_CHUNK):
        batch_toks = token_list[i : i + _TOKEN_CHUNK]
        if not batch_toks:
            break
        clauses = [Franchisee.Name.like(f"%{t}%") for t in batch_toks]
        db_rows = (db.execute(
            select(Franchisee.Id, Franchisee.Name).where(or_(*clauses)).limit(5000)
        )).all()
        all_franchisees.extend(db_rows)

    seen_fids: set[int] = set()
    franchisees: list = []
    for f in all_franchisees:
        if f.Id not in seen_fids:
            seen_fids.add(f.Id)
            franchisees.append(f)

    co_to_fid: dict[str, int | None] = {}
    co_to_score: dict[str, float] = {}
    co_to_match_type: dict[str, str] = {}
    for co in unique_companies:
        raw_co  = raw_prep(co)
        norm_co = normalize_company(co)
        best_fid: int | None = None
        best_score = 0.0
        best_mtype = "fuzzy_match"
        for f in franchisees:
            f_name = str(f.Name or "")
            # Pass 1: raw exact
            if raw_prep(f_name) == raw_co:
                best_fid   = f.Id
                best_score = 100.0
                best_mtype = "exact_match"
                break
            # Pass 2: normalized exact
            if normalize_company(f_name) == norm_co and norm_co:
                best_fid   = f.Id
                best_score = 100.0
                best_mtype = "normalized_match"
                break
            # Pass 3: fuzzy
            score = fuzz.token_sort_ratio(norm_co, normalize_company(f_name))
            if score > best_score:
                best_score = score
                best_fid   = f.Id
                best_mtype = "fuzzy_match"
        if best_fid and (best_score == 100.0 or best_score >= company_threshold):
            co_to_fid[co]        = best_fid
            co_to_score[co]      = best_score
            co_to_match_type[co] = best_mtype
        else:
            co_to_fid[co]        = None
            co_to_score[co]      = best_score
            co_to_match_type[co] = "no_match"

    # ── Step 4: batch-load contacts for all matched franchisees
    matched_fids = [fid for fid in co_to_fid.values() if fid is not None]
    contacts_by_fid: dict[int, list[dict]] = {}
    if matched_fids:
        contacts_by_fid = load_contacts_by_franchisee_ids(
            db, matched_fids, applied_unit_ids=set()
        )

    logger.debug(
        "partial_update.contacts_by_company.batch_loaded",
        unique_companies=len(unique_companies),
        franchisees_loaded=len(franchisees),
        matched_franchisees=len(matched_fids),
    )

    # ── Step 5: loop rows — all lookups in memory
    records = []
    counts = _empty_counts()

    for idx, row in enumerate(rows):
        if idx % 50 == 0:
            from app.tasks.partial import is_project_cancelled
            if is_project_cancelled(db, project_id):
                raise RuntimeError("Task stopped by user.")
        row_number = int(row["_row_number"])
        incoming_raw = {k: v for k, v in row.items() if k != "_row_number"}
        incoming = sanitize_record(incoming_raw)

        co_name = _get_company_name(incoming)
        if not co_name:
            records.append(_base_record(
                project_id, row_number, incoming, Outcome.REVIEW, MatchType.need_review,
                uploaded_by_id, match_detail={"rule": "contacts_by_company_no_company_name"},
                review_status=ReviewStatus.pending,
                incoming_raw=incoming_raw,
            ))
            counts["need_review"] += 1
            continue

        best_fid = co_to_fid.get(co_name)
        best_score = co_to_score.get(co_name, 0.0)

        if best_fid is None:
            records.append(_base_record(
                project_id, row_number, incoming, Outcome.REVIEW, MatchType.need_review,
                uploaded_by_id,
                match_detail={"rule": "contacts_by_company_no_franchisee_match", "company": co_name, "score": best_score},
                review_status=ReviewStatus.pending,
                incoming_raw=incoming_raw,
            ))
            counts["need_review"] += 1
            continue

        inc_name = normalize_contact(str(incoming.get(ContactField.NAME) or ""))
        existing_contacts = contacts_by_fid.get(best_fid, [])
        ct_best_score = 0.0
        ct_best: dict | None = None
        for c in existing_contacts:
            s = fuzz.token_sort_ratio(inc_name, normalize_contact(str(c.get(ContactField.NAME) or "")))
            if s > ct_best_score:
                ct_best_score = s
                ct_best = c

        if ct_best and ct_best_score >= contact_threshold:
            outcome = Outcome.EXISTING_CONTACT_UPDATED
            match_type = _classify_match_type(
                str(incoming.get(ContactField.NAME) or ""),
                str(ct_best.get(ContactField.NAME) or ""),
                ct_best_score,
                normalizer=normalize_contact,
            )
            existing_data = [ct_best]
            match_detail = {
                "rule": "contacts_by_company_existing_dup",
                "company_match_type": co_to_match_type.get(co_name, "fuzzy_match"),
                "company_score": best_score,
                "score": ct_best_score,
                "matched_unit_id": ct_best.get(ContactField.ID),
            }
            counts["need_review"] += 1
        else:
            outcome = Outcome.NEW_CONTACT
            match_type = MatchType.new_record
            existing_data = []
            match_detail = {
                "rule": "contacts_by_company_new_contact",
                "franchisee_id": best_fid,
                "company_match_type": co_to_match_type.get(co_name, "fuzzy_match"),
                "company_score": best_score,
            }
            counts["new_record"] += 1

        records.append(_base_record(
            project_id, row_number, incoming, outcome, match_type,
            uploaded_by_id, existing_data=existing_data,
            match_detail=match_detail,
            review_status=ReviewStatus.pending,
            franchisee_id=best_fid,
            confidence=round(best_score, 2),
            incoming_raw=incoming_raw,
        ))

    return records, counts
