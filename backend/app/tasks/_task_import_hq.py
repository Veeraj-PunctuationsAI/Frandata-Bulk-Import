"""HQ-address import pipeline — franchisee-centric matching (see load_hq_candidates, evaluate_hq)."""
from __future__ import annotations

import hashlib
import json
import threading
from collections import defaultdict
import structlog
from app.core.config import settings
from app.enums import FileType, MatchPass, MatchType, Outcome, ProjectStatus, ReviewStatus, ContactField
from app.db.id_maps import MATCH_TYPE_IDS, OUTCOME_IDS, REVIEW_STATUS_IDS, FILE_TYPE_IDS, _val
from app.matching.context import candidate_ns as _unit_to_ns
from app.matching.engine import RuleEngine
from app.matching.matchers import MatchThresholds
from app.matching.models import RuleResult, canonical_actions
from app.tasks._task_helpers import (
    resolve_brand_name,
    _combined_confidence,
    _result_to_match_type,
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
from app.tasks.load_candidates import load_candidates, load_candidates_xbrand
from app.tasks.load_hq_candidates import load_hq_candidates, load_hq_candidates_xbrand
from app.db.session import SessionLocal
from app.db.crud_project import update_project_status, bulk_insert_records, get_project
from app.db.crud_task import upsert_task, update_task_progress, mark_task_terminal, touch_task
from app.db.crud_audit import get_setting_typed
from app.db.crud_brand import get_or_create_brand
from app.services.duckdb_resources import get_host_snapshot
from app.services.storage import read_file
from app.tasks.db_run import _db_run
from sqlalchemy import select
from app.models.project import Project as DBProject, Record as DBRecord

logger = structlog.get_logger(__name__)


def _franchisee_ids_from_pool(pool: list[dict]) -> set[int]:
    out: set[int] = set()
    for c in pool:
        fid = c.get("FranchiseeId")
        if fid is not None:
            out.add(int(fid))
    return out


# ── Unit address detection (Scenario A) ──────────────────────────────────────

_UNIT_ADDR_FIELDS = ("Address1", "Address2", "City", "State", "Zip")


def _has_unit_address(incoming: dict) -> bool:
    """True if ANY unit address field is non-empty — triggers Scenario A (unit decision tree)."""
    return any(str(incoming.get(f) or "").strip() for f in _UNIT_ADDR_FIELDS)


def _hq_outcome_from_unit_result(
    result: RuleResult,
    frid_has_hq_office: frozenset,
) -> tuple[Outcome, None]:
    """
    Map a unit-address RuleResult to an HQ outcome.

    EXISTING_UNIT outcomes → HQ_EXISTING_ADDRESS (franchisee already has IsHQ office)
                           or HQ_NEW_ADDRESS (no IsHQ office yet).
    NEW_UNIT outcomes and anything else → REVIEW.
    Cannot safely create a new franchisee from an HQ-address file.
    """
    frid = (
        getattr(result.matched_unit, "franchisee_id", None)
        if result.matched_unit is not None else None
    ) or result.matched_franchisee_id

    if result.outcome in (
        Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE,
        Outcome.EXISTING_UNIT_NEW_FRANCHISEE,
    ):
        if frid is not None and int(frid) in frid_has_hq_office:
            return Outcome.HQ_EXISTING_ADDRESS, None
        return Outcome.HQ_NEW_ADDRESS, None

    return Outcome.REVIEW, None


def _process_hq_single_row(
    row_raw: dict,
    brand_name: str | None,
    fruns_int: int | None,
    file_type: FileType,
    project_id: str,
    uploaded_by_id: str,
    engine: RuleEngine,
    candidates: list,
    applied_unit_ids: set,
    _xbrand_name_cache: BoundedLRUCache,
    unit_candidates_ns: list,
    _unit_blocking_idx: dict,
    _unit_candidates_by_id: dict,
    frid_has_hq_office: frozenset,
    candidates_by_frid_shared: dict,
    evaluated_franchisee_ids_shared: set,
    hq_lock: threading.Lock,
    _xbrand_cache: BoundedLRUCache,
) -> dict:
    import json
    import hashlib
    import threading
    from app.enums import Outcome, MatchType, ReviewStatus, FileType, MatchPass
    from app.tasks.load_candidates import load_candidates_xbrand
    from app.tasks.load_hq_candidates import load_hq_candidates_xbrand
    from app.tasks._task_helpers import (
        _result_to_match_type,
        _split_contacts,
        _combined_confidence,
        normalize_contact_dict,
    )
    from app.tasks._task_import import _db_run
    from app.matching.models import RuleResult
    
    row_number = int(row_raw["_row_number"])
    incoming_raw = {k: v for k, v in row_raw.items() if k != "_row_number"}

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
                ContactField.NAME: str(c),
                ContactField.PHONE1: None,
                ContactField.PHONE2: None,
                ContactField.PHONE_EXT: None,
                ContactField.EMAIL1: None,
                ContactField.EMAIL2: None,
                ContactField.TITLE: None,
                ContactField.LINKEDIN: None,
                ContactField.FACEBOOK: None,
            })
    if not stored_contacts and (
        incoming.get("ContactName")
    ):
        names = _split_contacts(incoming.get("ContactName"))
        for name in names:
            stored_contacts.append({
                ContactField.NAME: name,
                ContactField.PHONE1: incoming.get("ContactPhone1") or incoming.get("UnitPhone"),
                ContactField.PHONE2: incoming.get("ContactPhone2") or incoming.get("UnitPhone2"),
                ContactField.PHONE_EXT: incoming.get("ContactPhoneExt") or incoming.get("UnitPhoneExt"),
                ContactField.EMAIL1: incoming.get("ContactEmail1") or incoming.get("UnitEmail"),
                ContactField.EMAIL2: incoming.get("ContactEmail2"),
                ContactField.TITLE: incoming.get("ContactTitle"),
                ContactField.LINKEDIN: incoming.get("ContactLinkedIn"),
                ContactField.FACEBOOK: incoming.get("ContactFacebook"),
            })

    incoming_for_storage = dict(incoming)
    incoming_for_storage["Contacts"] = stored_contacts
    incoming["Contacts"] = [
        c.get(ContactField.NAME) or c.get("Name") or ""
        for c in stored_contacts
        if c.get(ContactField.NAME) or c.get("Name")
    ]
    _brand_for_row = resolve_brand_name(brand_name, incoming)
    incoming["BrandName"] = _brand_for_row

    _hash_input = {k: v for k, v in incoming.items()}
    _data_hash = hashlib.sha256(
        json.dumps(
            {k: str(v) for k, v in sorted(_hash_input.items())}
        ).encode()
    ).hexdigest()

    _matched_unit_id = None
    _scenario_a_existing = None
    if _has_unit_address(incoming):
        _row_zip = str(incoming.get("Zip") or "").strip()[:5]
        _row_state = str(incoming.get("State") or "").strip().upper()
        if _row_zip and _unit_blocking_idx.get(f"zip:{_row_zip}"):
            unit_pool = _unit_blocking_idx[f"zip:{_row_zip}"]
        elif _row_state and _unit_blocking_idx.get(f"state:{_row_state}"):
            unit_pool = _unit_blocking_idx[f"state:{_row_state}"]
        else:
            unit_pool = unit_candidates_ns

        unit_result, _ = engine.evaluate(incoming, unit_pool, FileType.unit_address)
        _matched_unit = unit_result.matched_unit
        if _matched_unit is not None:
            _matched_unit_id = getattr(_matched_unit, "unit_id", None)
            _frid = getattr(_matched_unit, "franchisee_id", None)
        else:
            _frid = unit_result.matched_franchisee_id

        if _matched_unit_id and _matched_unit_id in _unit_candidates_by_id:
            _scenario_a_existing = [_unit_candidates_by_id[_matched_unit_id]]
        elif unit_result.candidate_units:
            _scenario_a_existing = [
                _unit_candidates_by_id[u.unit_id]
                for u in unit_result.candidate_units
                if u.unit_id in _unit_candidates_by_id
            ] or None

        hq_outcome, _ = _hq_outcome_from_unit_result(unit_result, frid_has_hq_office)
        hq_office_id = None
        if _frid is not None and hq_outcome == Outcome.HQ_EXISTING_ADDRESS:
            with hq_lock:
                hq_office_id = (candidates_by_frid_shared.get(int(_frid)) or {}).get("OfficeId")

        result = RuleResult(
            rule_slug=unit_result.rule_slug,
            rule_name=unit_result.rule_name,
            outcome=hq_outcome,
            match_pass=unit_result.match_pass,
            matched_franchisee_id=_frid,
            matched_office_id=hq_office_id,
            scores=unit_result.scores or {},
            actions=canonical_actions(hq_outcome),
        )
        _all_exact = (
            unit_result.match_pass == MatchPass.RAW_EXACT
            and hq_outcome != Outcome.REVIEW
            and all(v == 100 for v in (unit_result.scores or {}).values())
        )
        _review_status = (
            ReviewStatus.approved.value if _all_exact
            else ReviewStatus.pending.value
        )
    else:
        pool = list(candidates)
        if not pool:
            pool = _db_run(lambda session: load_hq_candidates_xbrand(
                session, incoming, _xbrand_cache, applied_unit_ids,
            ))
            with hq_lock:
                evaluated_franchisee_ids_shared.update(_franchisee_ids_from_pool(pool))
                candidates_by_frid_shared.update({
                    int(c["FranchiseeId"]): c
                    for c in pool if c.get("FranchiseeId") is not None
                })

        result = engine.evaluate_hq(incoming, pool)
        _all_exact = (
            result.match_pass == MatchPass.RAW_EXACT
            and result.outcome != Outcome.REVIEW
            and all(v == 100 for v in (result.scores or {}).values())
        )
        _review_status = (
            ReviewStatus.approved.value if _all_exact
            else ReviewStatus.pending.value
        )

    matched_office_id_to_add = None
    if result.outcome == Outcome.HQ_EXISTING_ADDRESS and result.matched_office_id:
        matched_office_id_to_add = int(result.matched_office_id)

    _xbrand_found = False
    _xbrand_brands = []
    if result.outcome == Outcome.REVIEW:
        _xb_cands = _db_run(lambda session: load_candidates_xbrand(
            session, file_type, incoming, _xbrand_name_cache,
        ))
        _xb_cands = [
            c for c in _xb_cands
            if not (fruns_int is not None and c.get("Fruns") == fruns_int)
        ]
        if _xb_cands:
            _xbrand_found = True
            _xbrand_brands = sorted({
                str(c.get("BrandName") or "").strip()
                for c in _xb_cands if c.get("BrandName")
            })

    existing_list = None
    if _scenario_a_existing:
        existing_list = _scenario_a_existing
    elif result.matched_franchisee_id:
        with hq_lock:
            if int(result.matched_franchisee_id) in candidates_by_frid_shared:
                existing_list = [candidates_by_frid_shared[int(result.matched_franchisee_id)]]
    if not existing_list and result.hq_franchisee_candidates:
        existing_list = list(result.hq_franchisee_candidates)

    mfid = result.MatchedFranchiseeId or result.matched_franchisee_id
    orig_outcome_str = result.outcome.value
    if result.outcome == Outcome.EXISTING_UNIT_NEW_FRANCHISEE and mfid is not None:
        orig_outcome_str = "existing_unit_transfer_franchisee"

    orig_res = getattr(ctx, "orig_result", None)
    pre_ai_rule_name = orig_res.rule_name if orig_res else None
    pre_ai_rule_slug = orig_res.rule_slug if orig_res else None

    match_detail = {
        "rule_slug":              result.rule_slug,
        "rule_name":              result.rule_name,
        "match_pass":             result.match_pass.value if result.match_pass else None,
        "scores":                 result.scores or {},
        "score_sources":          result.score_sources or {},
        "candidate_scores":       result.candidate_scores or [],
        "actions":                result.actions or [],
        "matched_franchisee_id":  mfid,
        "matched_office_id":      result.matched_office_id,
        "matched_unit_id":        _matched_unit_id,
        "xbrand_found":           _xbrand_found,
        "xbrand_brands":          _xbrand_brands,
        "original_outcome":       orig_outcome_str,
        "post_ai_outcome":        result.outcome.value,
        "pre_ai_rule_name":       pre_ai_rule_name,
        "pre_ai_rule_slug":       pre_ai_rule_slug,
    }

    row_to_insert = {
        "ProjectId":            project_id,
        "BrandName":            _brand_for_row,
        "Fruns":                fruns_int,
        "FileTypeId":           FILE_TYPE_IDS.get(_val(file_type)),
        "RowNumber":            row_number,
        "DataHash":             _data_hash,
        "MatchTypeId":          MATCH_TYPE_IDS.get(_val(_result_to_match_type(result))),
        "OutcomeId":            OUTCOME_IDS.get(_val(result.outcome.value)),
        "ConfidenceScore":      _combined_confidence(result),
        "MatchedFranchiseeId":  result.MatchedFranchiseeId or result.matched_franchisee_id,
        "MatchedUnitId":        _matched_unit_id,
        "IncomingData":         incoming_for_storage,
        "ExistingData":         existing_list or None,
        "MatchDetail":          match_detail,
        "AiReasoning":          [result.ai_notes] if result.ai_notes else None,
        "ReviewStatusId":       REVIEW_STATUS_IDS.get(_val(_review_status)),
        "CreatedBy":            uploaded_by_id,
    }

    return {
        "row_to_insert": row_to_insert,
        "matched_office_id_to_add": matched_office_id_to_add,
        "brand_for_row": _brand_for_row,
    }


def _process_hq(
    project_id: str,
    file_path: str,
    file_type: FileType,
    uploaded_by_id: str,
    fuzzy_threshold: float,
    sheet_name: str | None = None,
    task=None,
) -> dict:
    """Disk-backed per-brand HQ import — bounded RAM for large files."""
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

    if task:
        task.update_state(
            state="PROGRESS",
            meta={"current": 0, "total": 0, "percent": 0, "stage": "parsing_file"},
        )

    file_bytes = read_file(file_path)
    source = None
    con = None
    inmemory: InMemoryImport | None = None
    staging = None
    db = SessionLocal()
    try:
        source = _parse_file_for_import(
            file_bytes, file_path, file_type, sheet_name=sheet_name,
            project_id=project_id, task_id=task_id, group_by_address=False,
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
            update_project_status(db, project_id_int, ProjectStatus.completed)
            project = get_project(db, project_id)
            if project:
                project.totalRecords = raw_totalRecords
            if task_id:
                mark_task_terminal(db, task_id, status="SUCCESS")
            db.commit()
            return {"project_id": project_id, "total_rows": 0}

        if inmemory:
            brand_keys = _inmemory_brand_keys(inmemory.brand_groups)
            grand_total = inmemory.deduped_total
            _host_dir = None
        else:
            brand_keys = _duckdb_brand_keys(con, staging.fruns_col)
            grand_total = staging.deduped_total
            _host_dir = staging.tmp_dir
        applied_unit_ids = set()
        project_db_id = db.execute(
            select(DBProject.Id).where(DBProject.ProjectId == project_id)
        ).scalar()
        
        applied_row_numbers = set()
        if project_db_id is not None:
            applied_row_numbers = set(
                db.execute(
                    select(DBRecord.RowNumber).where(
                        DBRecord.ProjectId == project_db_id,
                        DBRecord.ReviewStatusId == REVIEW_STATUS_IDS[_val(ReviewStatus.applied)]
                    )
                ).scalars().all()
            )

        if task and grand_total > 0:
            task.update_state(
                state="PROGRESS",
                meta=import_progress_meta(0, grand_total, "loading_candidates"),
            )

        fuzzy_threshold = get_setting_typed(db, "fuzzy_match_threshold", fuzzy_threshold)
        fuzzy_company_threshold = get_setting_typed(
            db, "fuzzy_company_threshold", settings.FUZZY_COMPANY_THRESHOLD,
        )
        fuzzy_contact_threshold = get_setting_typed(
            db, "fuzzy_contact_threshold", settings.FUZZY_CONTACT_THRESHOLD,
        )
        use_ai = get_setting_typed(db, "ai_match_enabled", False)

        thresholds = MatchThresholds(
            address=int(fuzzy_threshold),
            company=int(fuzzy_company_threshold),
            contact=int(fuzzy_contact_threshold),
        )
        engine = RuleEngine(thresholds=thresholds, use_ai=use_ai)
        _xbrand_cache = BoundedLRUCache(maxsize=settings.XBRAND_CACHE_MAX)
        _xbrand_name_cache = BoundedLRUCache(maxsize=settings.XBRAND_CACHE_MAX)
        total_processed = 0
        total_rows = 0
        records_inserted = 0
        next_row_number = 1

        for fruns_val in brand_keys:
            if inmemory:
                brand_rows = inmemory.brand_groups.get(fruns_val, [])
                brand_row_count = len(brand_rows)
                brand_name = _inmemory_first_brandname(brand_rows, inmemory.brand_col)
            else:
                brand_row_count = _duckdb_materialize_brand_rows(
                    con, staging, fruns_val, file_type,
                    group_by_address=False,
                    project_id=project_id,
                    row_number_start=next_row_number,
                )
                brand_name = _duckdb_first_brandname(
                    con, staging.fruns_col, fruns_val, staging.brand_col,
                )
            total_rows += brand_row_count
            next_row_number += brand_row_count

            if fruns_val in ("__all__", "__unknown__"):
                fruns_int = None
                brand_name = None
                fruns_set = None
            else:
                try:
                    fruns_int = int(float(fruns_val))
                except (TypeError, ValueError):
                    fruns_int = None
                fruns_set = {fruns_int} if fruns_int is not None else None

            candidates = load_hq_candidates(db, fruns_set)
            unit_all_candidates = load_candidates(
                db, FileType.unit_address, fruns_set=fruns_set, project_id=project_id,
            )
            unit_all_ns = [_unit_to_ns(c) for c in unit_all_candidates]
            _unit_candidates_by_id: dict[int, dict] = {
                c["UnitId"]: c for c in unit_all_candidates if c.get("UnitId") is not None
            }

            logger.debug(
                "import.brand.started",
                project_id=project_id,
                brand=brand_name,
                fruns=fruns_val,
                grouped_rows=brand_row_count,
                candidates=len(candidates),
                unit_candidates=len(unit_all_candidates),
                xbrand_cache_size=len(_xbrand_cache),
                host=get_host_snapshot(_host_dir),
            )

            import threading
            hq_lock = threading.Lock()

            matched_office_ids: set[int] = set()
            evaluated_franchisee_ids = _franchisee_ids_from_pool(candidates)
            candidates_by_frid = {
                int(c["FranchiseeId"]): c
                for c in candidates if c.get("FranchiseeId") is not None
            }

            unit_candidates_ns = unit_all_ns
            _unit_blocking_idx: dict[str, list] = defaultdict(list)
            _unit_unlocated_ns: list = []
            for _uc in unit_candidates_ns:
                _uz = (_uc.zip or "").strip()[:5]
                _us = (_uc.state or "").strip().upper()
                if _uz:
                    _unit_blocking_idx[f"zip:{_uz}"].append(_uc)
                elif _us:
                    _unit_blocking_idx[f"state:{_us}"].append(_uc)
                else:
                    _unit_unlocated_ns.append(_uc)

            frid_has_hq_office: frozenset = frozenset(
                int(c["FranchiseeId"])
                for c in candidates
                if c.get("OfficeId") is not None and c.get("FranchiseeId") is not None
            )

            from concurrent.futures import ThreadPoolExecutor
            max_workers = settings.IMPORT_MAX_WORKERS

            for chunk_rows in (
                iter_chunks(brand_rows, chunk_size)
                if inmemory
                else _duckdb_iter_grouped_batches(con, chunk_size)
            ):
                db.expire_all()
                proj = db.query(DBProject).filter(DBProject.ProjectId == project_id).first()
                if proj and proj.Status == ProjectStatus.failed:
                    logger.info("process_hq.aborted_by_user", project_id=project_id)
                    raise RuntimeError("Task stopped by user.")

                rows_to_insert = []
                rows_to_process = []
                for idx, row in enumerate(chunk_rows):
                    row_number = int(row["_row_number"])
                    if row_number in applied_row_numbers:
                        continue
                    rows_to_process.append(row)

                if rows_to_process:
                    with ThreadPoolExecutor(max_workers=max_workers) as executor:
                        futures = [
                            executor.submit(
                                _process_hq_single_row,
                                row,
                                brand_name,
                                fruns_int,
                                file_type,
                                project_id,
                                uploaded_by_id,
                                engine,
                                candidates,
                                applied_unit_ids,
                                _xbrand_name_cache,
                                unit_candidates_ns,
                                _unit_blocking_idx,
                                _unit_candidates_by_id,
                                frid_has_hq_office,
                                candidates_by_frid,
                                evaluated_franchisee_ids,
                                hq_lock,
                                _xbrand_cache,
                            )
                            for row in rows_to_process
                        ]

                        for idx, fut in enumerate(futures):
                            res = fut.result()
                            rows_to_insert.append(res["row_to_insert"])
                            if res["matched_office_id_to_add"] is not None:
                                matched_office_ids.add(res["matched_office_id_to_add"])

                            if task is not None and grand_total > 0:
                                _row_done = total_processed + idx + 1
                                if _row_done % progress_every == 0:
                                    _brand_for_row = res["brand_for_row"]
                                    _stage = (
                                        f"matching_{_brand_for_row.lower().replace(' ', '_')}"
                                        if _brand_for_row else "matching_records"
                                    )
                                    task.update_state(
                                        state="PROGRESS",
                                        meta=import_progress_meta(_row_done, grand_total, _stage),
                                    )

                bulk_insert_records(db, rows_to_insert)
                records_inserted += len(rows_to_insert)
                total_processed += len(chunk_rows)
                if task_id:
                    touch_task(db, task_id)
                db.commit()
                del chunk_rows, rows_to_insert

            if fruns_int is not None and brand_name:
                get_or_create_brand(db, brand_name=brand_name, file_type=file_type, fruns=fruns_int)
                db.commit()

            if not inmemory:
                _duckdb_drop_grouped(con)
            elif fruns_val in inmemory.brand_groups:
                del inmemory.brand_groups[fruns_val]
            _xbrand_cache.clear()
            _xbrand_name_cache.clear()
            del candidates, unit_all_candidates, unit_all_ns
            del _unit_candidates_by_id, _unit_blocking_idx
            release_brand_memory(
                project_id=project_id, brand=brand_name, fruns=fruns_val,
            )

        update_project_status(db, project_id_int, ProjectStatus.review)
        project = get_project(db, project_id)
        if project:
            project.totalRecords = raw_totalRecords
        if task_id:
            mark_task_terminal(db, task_id, status="SUCCESS")
        db.commit()

        if task:
            task.update_state(
                state="PROGRESS",
                meta=import_progress_meta(
                    total_processed, grand_total, "completed", complete=True,
                ),
            )

        logger.info(
            "process_project_hq.completed",
            project_id=project_id,
            raw_total=raw_totalRecords,
            deduped_total=grand_total,
            grouped_total=total_rows,
            records_inserted=records_inserted,
            inmemory=inmemory is not None,
        )
        return {"project_id": project_id, "total_rows": total_rows}
    except Exception:
        db.rollback()
        raise
    finally:
        if con is not None:
            con.close()
        cleanup_import_source(source)
        db.close()
