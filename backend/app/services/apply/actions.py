"""app/services/apply/actions.py"""
from __future__ import annotations
from app.matching.models import canonical_actions


def parse_actions(record) -> list[str]:
    md = record.MatchDetail or {} if record else {}
    rule_actions = [a.lower() for a in md.get("actions", [])]
    outcome = getattr(record, "outcome_str", None)
    if not outcome:
        return rule_actions
    merged = list(canonical_actions(outcome))
    for a in rule_actions:
        if a not in merged:
            merged.append(a)
    return merged


def has(actions: list[str], *tokens: str) -> bool:
    return any(all(t in a for t in tokens) for a in actions)


def blocked(actions: list[str], *tokens: str) -> bool:
    return has(actions, "do not", *tokens) or has(actions, "keep", *tokens)