"""
app/services/db_apply.py
-------------------------
Backward-compatibility shim.

The apply logic has been split into the app/services/apply/ sub-package:

  apply/actions.py  � parse_actions / has / blocked
  apply/writers.py  � insert_record / update_record / archive_record
  apply/audit.py    � build_changes / log_change / mark_record_applied
  apply/batch.py    � apply_batch_to_db / apply_brand_to_db  (public API)

Import from app.services.apply (or directly from the sub-modules) going forward.
This file re-exports the two public entry-points so existing call-sites continue
to work without changes.
"""
from app.services.apply.batch import apply_batch_to_db, apply_brand_to_db  # noqa: F401

__all__ = ["apply_batch_to_db", "apply_brand_to_db"]
