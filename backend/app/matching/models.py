"""
app/matching/models.py
───────────────────────
Shared data-transfer types for the matching pipeline.

Kept separate from app.enums (pure Enum values) and from SQLAlchemy
models to avoid circular imports.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from app.enums import MatchPass, Outcome  # noqa: F401 — re-exported for convenience
from app.models.existing_data import Unit as DBUnit  # noqa: F401





# ── Canonical action token constants ─────────────────────────────────────────
# Single source of truth for action strings used in rules.py AND checked
# in writers.py via has(). Always use these instead of literals.

class A:
    """Action token constants."""
    OVERWRITE_ADDRESS    = "overwrite address"
    OVERWRITE_COMPANY    = "overwrite company name"
    OVERWRITE_CONTACT    = "overwrite contact"
    KEEP_CONTACT         = "keep existing db contact"
    ADD_NEW_CONTACT      = "add new contact alongside existing"
    ADD_INCOMING_CONTACT = "add incoming contact"
    UPDATE_PHONE_EMAIL   = "update phone/email if provided"
    UPDATE_LAST_UPDATED  = "update last_updated"
    TRANSFER_UNIT        = "transfer unit"
    ROUTE_REVIEW         = "route to review"
    MARK_OFFICE_HQ       = "mark franchisee office as HQ"
    UPDATE_HQ_ADDRESS    = "update HQ address fields"
    CREATE_HQ_OFFICE     = "create new HQ office"


# ── Canonical action sets per outcome ────────────────────────────────────────
# Default action lists for each outcome. Rules may extend or override these.
# AI pass uses them directly via canonical_actions().

_OUTCOME_ACTIONS: dict[str, list[str]] = {
    Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE: [
        A.OVERWRITE_ADDRESS,
        A.OVERWRITE_COMPANY,
        A.OVERWRITE_CONTACT,
        A.UPDATE_PHONE_EMAIL,
        A.UPDATE_LAST_UPDATED,
    ],
    # NEW_FRANCHISEE: _apply_one creates the Franchisee first, injects its ID,
    # then calls update_record — "transfer unit" re-links FranchiseeUnit.
    Outcome.EXISTING_UNIT_NEW_FRANCHISEE: [
        A.TRANSFER_UNIT,
        A.OVERWRITE_ADDRESS,
        A.OVERWRITE_COMPANY,
        A.ADD_INCOMING_CONTACT,
        A.UPDATE_PHONE_EMAIL,
        A.UPDATE_LAST_UPDATED,
    ],
    # Partial-update contact outcomes — must include OVERWRITE_CONTACT so
    # _update_contact() writes through all incoming contact fields.
    Outcome.UPDATED_CONTACT: [
        A.OVERWRITE_CONTACT,
        A.UPDATE_PHONE_EMAIL,
        A.UPDATE_LAST_UPDATED,
    ],
    Outcome.EXISTING_CONTACT_UPDATED: [
        A.OVERWRITE_CONTACT,
        A.UPDATE_PHONE_EMAIL,
        A.UPDATE_LAST_UPDATED,
    ],
    Outcome.REVIEW: [
        A.ROUTE_REVIEW,
    ],
    Outcome.HQ_EXISTING_ADDRESS: [
        A.MARK_OFFICE_HQ,
        A.UPDATE_HQ_ADDRESS,
        A.UPDATE_LAST_UPDATED,
    ],
    Outcome.HQ_NEW_ADDRESS: [
        A.CREATE_HQ_OFFICE,
        A.UPDATE_LAST_UPDATED,
    ],
}


def canonical_actions(outcome) -> list[str]:
    """Return the standard writer-compatible action list for a given outcome."""
    if isinstance(outcome, str):
        try:
            outcome = Outcome(outcome)
        except ValueError:
            outcome = Outcome.REVIEW
    return list(_OUTCOME_ACTIONS.get(
        outcome,
        [A.OVERWRITE_ADDRESS, A.UPDATE_PHONE_EMAIL],
    ))


@dataclass
class RuleResult:
    """
    Output of the rule engine for a single IncomingRecord.
    Carries everything needed to write the import_record row and
    display a human-readable audit message.
    """
    rule_slug:             str
    rule_name:             str
    outcome:               Outcome
    match_pass:            MatchPass

    matched_unit:          Optional[DBUnit] = None
    matched_franchisee_id: Optional[int]    = None
    MatchedFranchiseeId:   Optional[int]    = None
    matched_office_id:     Optional[int]    = None
    candidate_units:       list[DBUnit]     = field(default_factory=list)
    # HQ pipeline: franchisee-shaped candidates for review UI (optional)
    hq_franchisee_candidates: list = field(default_factory=list)

    # Field-level fuzzy scores (0–100) for transparency
    scores: dict[str, float] = field(default_factory=dict)
    # Attribution metadata: mapping score field -> {candidate_index, unit_id, franchisee_id, score}
    score_sources: dict[str, dict] = field(default_factory=dict)
    # Breakdown of scores per candidate: [{candidate_index, unit_id, franchisee_id, scores}]
    candidate_scores: list[dict] = field(default_factory=list)

    # Human-readable summary of what the engine will do
    actions: list[str] = field(default_factory=list)

    # AI narrative (populated when MatchPass.AI_MATCH is used)
    ai_notes: str = ""

    # Set to True when the AI (or a rule) explicitly flags human review is needed.
    # The persistence layer uses this to force ReviewStatus → pending.
    needs_human_review: bool = False

    # ── Audit message ─────────────────────────────────────────────────────────

    def audit_message(self) -> str:
        """
        Single human-readable string logged to import_records.message.
        Shows which rule fired, which pass matched, and what actions will run.
        """
        parts = [
            f"[{self.rule_slug}] {self.rule_name}",
            f"Pass: {self.match_pass.value}",
            f"Outcome: {self.outcome.value}",
        ]
        if self.matched_unit:
            parts.append(
                f"Matched unit_id={self.matched_unit.unit_id} "
                f"franchisee_id={self.matched_unit.franchisee_id}"
            )
        if self.matched_office_id is not None:
            parts.append(f"Matched office_id={self.matched_office_id}")
        if self.scores:
            score_str = ", ".join(f"{k}={v:.0f}" for k, v in self.scores.items())
            parts.append(f"Scores: {score_str}")
        if self.actions:
            parts.append("Actions: " + "; ".join(self.actions))
        if self.ai_notes:
            parts.append(f"AI: {self.ai_notes}")
        return " | ".join(parts)

    def __str__(self) -> str:
        return self.audit_message()
