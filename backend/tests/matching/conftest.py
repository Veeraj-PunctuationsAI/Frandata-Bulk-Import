"""Fixtures for rule-engine tests."""
from __future__ import annotations

import pytest

from app.enums import FileType
from app.matching.engine import RuleEngine
from app.matching.matchers import MatchThresholds


def thresholds() -> MatchThresholds:
    return MatchThresholds(address=92, company=88, contact=85, fuzzy_confirm_min=90)


@pytest.fixture
def engine() -> RuleEngine:
    return RuleEngine(thresholds=thresholds(), use_ai=False)


@pytest.fixture
def run(engine):
    """run(incoming_row, [db_units]) -> (RuleResult, MatchContext) for a unit_address file."""
    def _run(inc: dict, db: list[dict], file_type: FileType = FileType.unit_address):
        return engine.evaluate(inc, db, file_type)
    return _run
