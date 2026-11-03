# app/services/apply/
# ──────────────────────────────────────────────────────────────────────────
# Sub-package that handles writing approved import records back to the
# production existing_data tables.
#
# Modules:
#   actions.py   – parse rule action tokens from match_detail
#   writers.py   – _insert_record / _update_record / _archive_record
#   audit.py     – _build_changes / _log_change / _mark_record_applied
#   batch.py     – apply_batch_to_db / apply_brand_to_db (orchestrators)
#
# Public surface (re-exported for backward compatibility):
from app.services.apply.batch import apply_batch_to_db, apply_brand_to_db

__all__ = ["apply_batch_to_db", "apply_brand_to_db"]
