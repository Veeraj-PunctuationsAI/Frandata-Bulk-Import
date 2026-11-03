"""app/db/seed.py - Seeds the database on first startup."""
from __future__ import annotations
import structlog
from sqlalchemy.orm import Session
from sqlalchemy import select
from app.core.config import settings
from app.db import crud_audit, crud_user
from app.models.audit import SystemSetting
from app.models.project import MatchTypeLookup, OutcomeLookup, ReviewStatusLookup, FileTypeLookup

logger = structlog.get_logger(__name__)

DEFAULT_SETTINGS = [
    ("fuzzy_match_threshold", str(settings.FUZZY_MATCH_THRESHOLD), "number", "Minimum fuzzy match score (0-100)"),
    ("fuzzy_company_threshold", str(settings.FUZZY_COMPANY_THRESHOLD), "number", "Minimum fuzzy score for company/franchisee name matching (default 88)"),
    ("fuzzy_contact_threshold", str(settings.FUZZY_CONTACT_THRESHOLD), "number", "Minimum fuzzy score for contact name matching (default 85)"),
    ("ai_match_enabled", "false", "boolean", "Enable AI-based matching"),
    ("batch_chunk_size", str(settings.BATCH_CHUNK_SIZE), "number", "Rows per processing chunk"),
    ("ai_model", settings.LITELLM_MODEL, "string", "LiteLLM model string for AI matching"),
    ("ai_verify_high_min", str(settings.AI_VERIFY_HIGH_MIN), "number", "Score threshold (>=) to send new_unit_existing_franchisee to AI for verification (85-91 range)"),
    ("ai_verify_review_min", str(settings.AI_VERIFY_REVIEW_MIN), "number", "Score threshold (>=) to route borderline records to human review instead of AI (70-84 range)"),
]

LOOKUP_SEEDS = [
    (MatchTypeLookup, [
        (1, "exact_match"),
        (2, "normalized_match"),
        (3, "fuzzy_match"),
        (4, "ai_resolved"),
        (5, "need_review"),
        (6, "new_record"),
        (7, "db_only"),
    ]),
    (OutcomeLookup, [
        (1,  "existing_unit_existing_franchisee"),
        (2,  "existing_unit_new_franchisee"),
        (3,  "new_unit_existing_franchisee"),
        (4,  "new_unit_new_franchisee"),
        (5,  "review"),
        (6,  "hq_existing_address"),
        (7,  "hq_new_address"),
        (8,  "updated_phone"),
        (9,  "updated_contact"),
        (10, "new_contact"),
        (11, "existing_contact_updated"),
        (12, "db_only"),
    ]),
    (ReviewStatusLookup, [
        (1, "pending"),
        (2, "approved"),
        (3, "rejected"),
        (4, "skipped"),
        (5, "applied"),
        (6, "archived"),
    ]),
    (FileTypeLookup, [
        (1, "unit_address"),
        (2, "hq_address"),
        (3, "partial_update"),
    ]),
]


def seed_settings(db: Session) -> None:
    for key, value, data_type, description in DEFAULT_SETTINGS:
        existing = db.execute(
            select(SystemSetting).where(SystemSetting.SettingKey == key)
        ).scalar_one_or_none()
        if not existing:
            db.add(SystemSetting(
                SettingKey=key,
                SettingValue=value,
                DataType=data_type,
                Description=description,
            ))
    db.commit()
    logger.info("seed.settings_done")


def seed_admin(db: Session) -> None:
    crud_user.ensure_admin_exists(
        db,
        email=settings.ADMIN_EMAIL,
        name=settings.ADMIN_NAME,
        password=settings.ADMIN_PASSWORD,
    )
    logger.info("seed.admin_done")


def seed_lookups(db: Session) -> None:
    for model_cls, rows in LOOKUP_SEEDS:
        for row_id, name in rows:
            existing = db.get(model_cls, row_id)
            if not existing:
                db.add(model_cls(Id=row_id, Name=name))
    db.commit()
    logger.info("seed.lookups_done")


def run_seed(db: Session) -> None:
    seed_admin(db)
    seed_settings(db)
    seed_lookups(db)
    db.commit()
    logger.info("seed.complete")
