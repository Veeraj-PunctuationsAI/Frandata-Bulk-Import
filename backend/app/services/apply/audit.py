"""app/services/apply/audit.py"""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import update as _sa_update
from sqlalchemy.orm import Session
from app.db import crud_audit
from app.models.project import Record as _Record
from app.models.user import User


def build_changes(incoming: Optional[dict], existing: Optional[dict], final: dict) -> list[dict]:
    changes = []
    existing_row = existing[0] if isinstance(existing, list) and existing else (existing or {})
    for field, new_val in final.items():
        if field.startswith("_"):
            continue
        old_val = existing_row.get(field)
        if str(old_val or "").strip() != str(new_val or "").strip():
            changes.append({"field": field, "old_value": old_val, "new_value": new_val})
    return changes


def log_change(
    db: Session,
    record,
    action: str,
    user: User,
    batch_id: str,
    changes: Optional[list] = None,
    entity_id: Optional[int] = None,
    franchisee_id: Optional[int] = None,
) -> None:
    crud_audit.create_log(
        db,
        action=action,
        user=user,
        franchisee_id=record.MatchedFranchiseeId,
        project_id=batch_id,
        import_record_id=record.Id,
        trigger="human",
        changes=changes,
    )

    # ── Log Business Entity Change ──
    from app.db.crud_logs import log_entity_change
    from sqlalchemy import select
    outcome = getattr(record, "Outcome", None) or record.outcome_str or ""
    entity_type = "Unit"
    if record.FileTypeId == 3:
        entity_type = "Contact"
    elif outcome in ("hq_new_address", "hq_existing_address"):
        entity_type = "Franchisee"

    action_str = "UPDATE"
    if action == "created":
        action_str = "INSERT"
    elif action == "archived":
        action_str = "DELETE"
    elif action == "rejected":
        action_str = "REJECT"

    # Map change list to field dict format
    field_changes_dict = {}
    if changes:
        for c in changes:
            field_changes_dict[c["field"]] = {
                "before": c.get("old_value"),
                "after": c.get("new_value")
            }

    # Resolve franchisee_id dynamically if None
    resolved_fid = franchisee_id
    if resolved_fid is None:
        if record.MatchedFranchiseeId:
            resolved_fid = record.MatchedFranchiseeId
        else:
            # Look up based on entity type and entity_id
            if entity_type == "Unit" and entity_id:
                from app.models.existing_data import FranchiseeUnit
                fu_row = db.execute(
                    select(FranchiseeUnit.FranchiseeID).where(FranchiseeUnit.UnitID == entity_id)
                ).scalars().first()
                if fu_row:
                    resolved_fid = fu_row
            elif entity_type == "Contact" and entity_id:
                from app.models.existing_data import FranchiseeContact
                fc_row = db.execute(
                    select(FranchiseeContact.FranchiseeID).where(FranchiseeContact.ContactID == entity_id)
                ).scalars().first()
                if fc_row:
                    resolved_fid = fc_row

    log_entity_change(
        db,
        entity_type=entity_type,
        entity_id=entity_id or record.Id,
        action=action_str,
        fruns=record.Fruns,
        brand_name=record.BrandName,
        franchisee_id=resolved_fid,
        unit_id=entity_id if entity_type == "Unit" else None,
        contact_id=entity_id if entity_type == "Contact" else None,
        field_changes=field_changes_dict,
        import_record_id=record.Id,
        project_id=record.ProjectId,
        user_id=user.Id,
        user_name=user.Name,
    )




def mark_record_applied(db: Session, record_id: int, applied_by_id: str) -> None:
    from app.db.id_maps import REVIEW_STATUS_IDS, _val
    from app.enums import ReviewStatus
    db.execute(
        _sa_update(_Record)
        .where(_Record.Id == record_id)
        .values(
            ReviewStatusId=REVIEW_STATUS_IDS[_val(ReviewStatus.applied)],
            UpdatedBy=applied_by_id,
            UpdatedAt=datetime.now(timezone.utc),
        )
    )
